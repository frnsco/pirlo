/**
 * editor-watcher.js
 * -----------------
 * Runs inside Overleaf and Google Docs. Watches for ( keypresses,
 * captures the surrounding prose context, queries the service worker
 * for suggestions, and renders an inline suggestion UI.
 *
 * Overleaf uses CodeMirror 6 under the hood; Google Docs uses a
 * contenteditable div with its own input model. Both are handled.
 */

(function () {
  'use strict';

  // Diagnostic: log every frame this script runs in so we can find the editor
  console.log('[CitationSkipper] injected into frame:',
    window.location.href.slice(0, 120),
    '| isTop:', window === window.top,
    '| kix:', !!document.querySelector('.kix-paragraphrenderer'),
    '| iframes:', document.querySelectorAll('iframe').length
  );

  // ── Frame + timing guard ─────────────────────────────────────────────
  // all_frames:true injects into every sub-frame.
  // Overleaf: CM6 lives in the top frame — bail in child frames immediately.
  // Google Docs: the shell frame is empty; the editor canvas iframe contains
  //   .kix-paragraphrenderer, but those elements are added by JS *after*
  //   document_idle, so we must wait for them rather than check synchronously.
  const isOverleaf = window.location.hostname.includes('overleaf.com');
  const isDocs     = window.location.hostname.includes('docs.google.com');

  // Only activate in the top frame for Overleaf, and in the top frame for Docs.
  // Sub-frames (offline/iframeapi, bscframe, about:blank capture iframe) don't
  // have the editor content and should not run any listeners.
  if (window !== window.top) return;

  const CONTEXT_WORDS = 50;
  const SUGGESTION_Z  = 99999;


  // Stable ID for this specific document — scopes all citation state.
  const docId = (() => {
    const d = window.location.pathname.match(/\/document\/d\/([^/]+)/);
    if (d) return `docs_${d[1]}`;
    const o = window.location.pathname.match(/\/project\/([^/]+)/);
    if (o) return `overleaf_${o[1]}`;
    return `page_${window.location.hostname}`;
  })();

  // Track last mouse position so we can anchor the suggestion box in Docs
  // (where document.activeElement is the hidden off-screen input iframe).
  let _lastMouseX = 80, _lastMouseY = 160;
  document.addEventListener('mousemove', e => { _lastMouseX = e.clientX; _lastMouseY = e.clientY; }, { passive: true });

  // ── Keepalive ────────────────────────────────────────────────────────
  const keepaliveTimer = setInterval(() => {
    try {
      chrome.runtime.sendMessage({ type: 'PING' }).catch(() => {});
    } catch {
      clearInterval(keepaliveTimer);
    }
  }, 25_000);

  // ── Pre-embed debounce ───────────────────────────────────────────────
  // Send context to service worker ~500ms after typing stops, so the
  // embedding is warm by the time ( fires. Falls back gracefully if SW
  // hasn't finished by then.
  let preEmbedTimer;
  function schedulePreEmbed(context) {
    clearTimeout(preEmbedTimer);
    preEmbedTimer = setTimeout(() => {
      chrome.runtime.sendMessage({ type: 'PRE_EMBED', payload: { context } }).catch(() => {});
    }, 500);
  }

  // ── Context extraction ───────────────────────────────────────────────
  function getOverleafContext() {
    const lines = [...document.querySelectorAll('.cm-line')];
    console.log('[CitationSkipper:OL] .cm-line count:', lines.length);
    if (!lines.length) return '';

    let focused = -1;
    const cursor = document.querySelector('.cm-cursor, .cm-cursor-primary');
    console.log('[CitationSkipper:OL] cursor el:', cursor);
    if (cursor) {
      const cy = cursor.getBoundingClientRect().top;
      focused = lines.findIndex(l => {
        const r = l.getBoundingClientRect();
        return cy >= r.top - 4 && cy <= r.bottom + 4;
      });
    }

    if (focused === -1) {
      const active = document.activeElement;
      focused = lines.findIndex(l => l.contains(active));
    }
    if (focused === -1) focused = lines.length - 1;
    console.log('[CitationSkipper:OL] focused line idx:', focused, '/', lines.length);

    const relevant = lines.slice(Math.max(0, focused - 5), focused + 1);
    const text = relevant.map(l => l.textContent).join(' ');
    console.log('[CitationSkipper:OL] raw text:', JSON.stringify(text.slice(0, 120)));
    return text.split(/\s+/).slice(-CONTEXT_WORDS).join(' ');
  }

  // ── Keystroke buffer (Google Docs canvas mode) ───────────────────────
  // Google Docs renders text on <canvas> — no DOM text nodes exist to query.
  // We maintain a rolling buffer of recent keystrokes as the context source.
  const _docsBuf = [];
  const DOCS_BUF_MAX = 600; // characters

  function updateDocsBuffer(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Backspace') { _docsBuf.pop(); return; }
    if (e.key === 'Enter')     { _docsBuf.push(' '); return; }
    if (e.key === 'Delete')    { return; } // can't track forward-delete position
    // Arrow keys or other specials — treat as a word boundary
    if (e.key.length > 1)      { _docsBuf.push(' '); return; }
    _docsBuf.push(e.key);
    if (_docsBuf.length > DOCS_BUF_MAX) _docsBuf.shift();
  }

  function getDocsContext() {
    const text = _docsBuf.join('').trim();
    console.log('[CitationSkipper:GD] buffer chars:', _docsBuf.length,
                '| preview:', JSON.stringify(text.slice(-80)));
    return text.split(/\s+/).slice(-CONTEXT_WORDS).join(' ');
  }

  function getContext() {
    if (window.location.hostname.includes('overleaf.com')) return getOverleafContext();
    return getDocsContext();
  }

  // ── Suggestion UI ────────────────────────────────────────────────────
  let suggestionBox  = null;
  let _selectedIdx   = 0;

  function getSuggestionItems() {
    return suggestionBox ? [...suggestionBox.querySelectorAll('[data-suggestion]')] : [];
  }

  function setSelected(idx) {
    const items = getSuggestionItems();
    if (!items.length) return;
    _selectedIdx = Math.max(0, Math.min(idx, items.length - 1));
    items.forEach((item, i) => {
      item.style.background = i === _selectedIdx ? '#45475a' : '';
    });
    items[_selectedIdx].scrollIntoView({ block: 'nearest' });
  }

  function removeSuggestion() {
    suggestionBox?.remove();
    suggestionBox  = null;
    _selectedIdx   = 0;
  }

  function showSuggestions(suggestions, anchorEl) {
    removeSuggestion();
    if (!suggestions.length) return;

    const box = document.createElement('div');
    box.id = 'citation-skipper-suggestions';
    box.style.cssText = `
      position: fixed;
      z-index: ${SUGGESTION_Z};
      background: #1e1e2e;
      color: #cdd6f4;
      border: 1px solid #45475a;
      border-radius: 8px;
      padding: 6px 0;
      font-family: 'JetBrains Mono', 'Fira Code', monospace;
      font-size: 13px;
      box-shadow: 0 4px 24px rgba(0,0,0,0.4);
      min-width: 360px;
      max-width: 520px;
    `;

    suggestions.forEach((s, idx) => {
      const item = document.createElement('div');
      item.dataset.citeKey = s.citeKey;
      item.dataset.suggestion = JSON.stringify(s);
      item.style.cssText = `
        padding: 8px 14px;
        cursor: pointer;
        border-bottom: 1px solid #313244;
        display: flex;
        flex-direction: column;
        gap: 2px;
      `;
      const preview = isOverleaf ? `\\cite{${s.citeKey}}` : `(${formatAPA(s)}`;
      item.innerHTML = `
        <span style="color:#89b4fa;font-weight:600">${preview}</span>
        <span style="color:#a6adc8;font-size:11px">${s.title.slice(0, 72)}${s.title.length > 72 ? '…' : ''}</span>
        <span style="color:#6c7086;font-size:10px">${s.authors.slice(0,3).join(', ')}${s.authors.length > 3 ? ' et al.' : ''} · ${s.year ?? '?'}</span>
      `;

      item.addEventListener('mouseenter', () => {
        _selectedIdx = idx;
        item.style.background = '#45475a';
        getSuggestionItems().forEach((it, i) => { if (i !== idx) it.style.background = ''; });
      });
      item.addEventListener('mouseleave', () => { item.style.background = _selectedIdx === idx ? '#45475a' : ''; });
      item.addEventListener('mousedown', e => {
        e.preventDefault();
        acceptSuggestion(JSON.parse(item.dataset.suggestion));
      });

      box.appendChild(item);
    });

    // Position near cursor.
    // In Google Docs the active element is the hidden off-screen input iframe,
    // so fall back to the last known mouse position inside the viewport.
    let top = 160, left = 80;
    const rect = anchorEl?.getBoundingClientRect();
    if (rect && rect.bottom > 0 && rect.bottom < window.innerHeight) {
      top  = rect.bottom + 4;
      left = Math.max(8, rect.left);
    } else if (_lastMouseY > 0) {
      top  = Math.min(_lastMouseY + 24, window.innerHeight - 20);
      left = Math.max(8, _lastMouseX);
    }
    box.style.top  = `${top}px`;
    box.style.left = `${left}px`;

    document.body.appendChild(box);
    suggestionBox = box;
    _selectedIdx  = 0;
    setSelected(0);
  }

  // ── Citation formatting ───────────────────────────────────────────────
  function formatAPA(s) {
    const authors = s.authors ?? [];
    let authorStr;
    if (authors.length === 0)     authorStr = 'Unknown';
    else if (authors.length === 1) authorStr = authors[0];
    else if (authors.length === 2) authorStr = `${authors[0]} & ${authors[1]}`;
    else                           authorStr = `${authors[0]} et al.`;
    // Opening ( already in the document from the keypress that triggered the popup.
    // Insert only the content + closing paren so the doc reads (Vaswani et al., 2017)
    return `${authorStr}, ${s.year ?? 'n.d.'})`;
  }

  // ── Insertion ────────────────────────────────────────────────────────
  async function acceptSuggestion(suggestion) {
    const citeKey = suggestion.citeKey ?? suggestion; // handle legacy string calls
    removeSuggestion();

    const citStr = isOverleaf ? `\\cite{${citeKey}}` : formatAPA(suggestion);

    if (isOverleaf) {
      const el = document.querySelector('.cm-content, .cm-editor');
      if (el) {
        el.focus();
        if (!document.execCommand('insertText', false, citStr)) {
          el.dispatchEvent(new InputEvent('beforeinput', {
            inputType: 'insertText', data: citStr, bubbles: true, cancelable: true,
          }));
        }
      }
    } else {
      // Google Docs: synthesise a paste ClipboardEvent; Docs' paste handler
      // reads text/plain and inserts it at the cursor.
      const targetDoc = _docsInputDoc ?? document;
      const target    = targetDoc.activeElement ?? targetDoc.body;
      const dt        = new DataTransfer();
      dt.setData('text/plain', citStr);
      dt.setData('text/html',  citStr);
      target.dispatchEvent(new ClipboardEvent('paste', {
        clipboardData: dt, bubbles: true, cancelable: true,
      }));
      // Mirror into keystroke buffer — paste doesn't fire keydown.
      for (const ch of citStr) _docsBuf.push(ch);
      while (_docsBuf.length > DOCS_BUF_MAX) _docsBuf.shift();
    }

    // Register with shadow log after insertion so a failed insert doesn't
    // create a ghost entry.
    const resp = await chrome.runtime.sendMessage({
      type: 'ACCEPTED', payload: { citeKey, docId },
    }).catch(() => null);
    if (resp?.citedPapers) updateRefPanel(resp.citedPapers);
  }

  // ── Reference panel ──────────────────────────────────────────────────
  // A collapsible side panel listing every accepted citation in order.
  // Auto-updates whenever a new citation is accepted.
  let _refPanel = null;
  let _refCollapsed = false;

  function ensureRefPanel() {
    if (_refPanel && document.contains(_refPanel)) return _refPanel;

    const panel = document.createElement('div');
    panel.id = 'cs-ref-panel';
    panel.style.cssText = `
      position: fixed;
      bottom: 24px; right: 24px;
      z-index: ${SUGGESTION_Z + 2};
      width: 360px;
      background: #1e1e2e;
      color: #cdd6f4;
      border: 1px solid #45475a;
      border-radius: 10px;
      font-family: 'JetBrains Mono', 'Fira Code', monospace;
      font-size: 12px;
      box-shadow: 0 6px 32px rgba(0,0,0,0.5);
      overflow: hidden;
      transition: height 0.15s;
    `;

    panel.innerHTML = `
      <div id="cs-ref-header" style="
        display:flex; align-items:center; justify-content:space-between;
        padding: 8px 12px; background:#181825; cursor:pointer;
        border-bottom: 1px solid #313244; user-select:none;">
        <span style="font-weight:700; color:#89b4fa; font-size:11px; letter-spacing:.5px;">
          REFERENCES <span id="cs-ref-count" style="color:#6c7086">(0)</span>
        </span>
        <div style="display:flex; gap:8px; align-items:center;">
          <button id="cs-ref-insert" title="Insert into document" style="
            background:none; border:1px solid #45475a; color:#a6e3a1;
            font-family:inherit; font-size:10px; padding:2px 8px;
            border-radius:4px; cursor:pointer;">insert</button>
          <button id="cs-ref-copy" title="Copy as plain text" style="
            background:none; border:1px solid #45475a; color:#89b4fa;
            font-family:inherit; font-size:10px; padding:2px 8px;
            border-radius:4px; cursor:pointer;">copy</button>
          <span id="cs-ref-toggle" style="color:#6c7086; font-size:14px; line-height:1">▾</span>
        </div>
      </div>
      <div id="cs-ref-body" style="
        max-height: 280px; overflow-y: auto; padding: 6px 0;">
      </div>
    `;

    document.body.appendChild(panel);
    _refPanel = panel;

    document.getElementById('cs-ref-header').addEventListener('click', e => {
      if (e.target.closest('button')) return;
      _refCollapsed = !_refCollapsed;
      const body   = document.getElementById('cs-ref-body');
      const toggle = document.getElementById('cs-ref-toggle');
      body.style.display   = _refCollapsed ? 'none' : 'block';
      toggle.textContent   = _refCollapsed ? '▸' : '▾';
    });

    document.getElementById('cs-ref-copy').addEventListener('click', e => {
      e.stopPropagation();
      const text = buildPlainTextBib(_currentCited);
      navigator.clipboard.writeText(text);
      const btn = document.getElementById('cs-ref-copy');
      btn.textContent = '✓';
      setTimeout(() => { btn.textContent = 'copy'; }, 1500);
    });

    document.getElementById('cs-ref-insert').addEventListener('click', e => {
      e.stopPropagation();
      insertBibIntoDoc(_currentCited);
    });

    return panel;
  }

  let _currentCited = [];

  function updateRefPanel(citedPapers) {
    _currentCited = citedPapers;
    if (!citedPapers.length) return;

    const panel = ensureRefPanel();
    document.getElementById('cs-ref-count').textContent = `(${citedPapers.length})`;

    const body = document.getElementById('cs-ref-body');
    body.innerHTML = '';
    citedPapers.forEach((p, i) => {
      const row = document.createElement('div');
      row.style.cssText = 'padding:6px 12px; border-bottom:1px solid #181825; line-height:1.5';
      const authors = (p.authors ?? []).slice(0, 3).join(', ') +
                      (p.authors?.length > 3 ? ' et al.' : '');
      row.innerHTML = `
        <span style="color:#6c7086">[${i + 1}]</span>
        <span style="color:#89b4fa"> \\cite{${p.citeKey}}</span><br>
        <span style="color:#cdd6f4; font-size:11px">${escapeHtml(p.title)}</span><br>
        <span style="color:#6c7086; font-size:10px">${escapeHtml(authors)}${p.year ? ' · ' + p.year : ''}${p.doi ? ' · <a href="https://doi.org/' + p.doi + '" target="_blank" style="color:#45475a">' + p.doi + '</a>' : ''}</span>
      `;
      body.appendChild(row);
    });
  }

  function buildPlainTextBib(citedPapers) {
    const lines = ['References\n'];
    citedPapers.forEach((p, i) => {
      const authors = (p.authors ?? []).join(', ') || 'Unknown';
      const doi     = p.doi ? ` https://doi.org/${p.doi}` : (p.url ? ` ${p.url}` : '');
      lines.push(`[${i + 1}] ${authors} (${p.year ?? 'n.d.'}). ${p.title}.${doi}`);
    });
    return lines.join('\n');
  }

  function insertBibIntoDoc(citedPapers) {
    if (!citedPapers.length) return;
    const text = '\n\n' + buildPlainTextBib(citedPapers) + '\n';

    if (isOverleaf) {
      const el = document.querySelector('.cm-content, .cm-editor');
      if (el) { el.focus(); document.execCommand('insertText', false, text); }
    } else {
      const targetDoc = _docsInputDoc ?? document;
      // Move to end of doc then insert
      targetDoc.execCommand('selectAll', false, null);
      // Fire Ctrl+End equivalent to deselect and move to end
      const endEvt = new KeyboardEvent('keydown', { key: 'End', ctrlKey: true, bubbles: true });
      targetDoc.dispatchEvent(endEvt);
      setTimeout(() => targetDoc.execCommand('insertText', false, text), 50);
    }
  }

  // Remove the old per-citation bibtex toast — the panel replaces it
  function showBibToast(_bibtex) { /* superseded by reference panel */ }

  // ── Keyboard handler ─────────────────────────────────────────────────
  async function handleKeydown(e) {
    // Dismiss on Escape
    if (e.key === 'Escape' && suggestionBox) {
      e.preventDefault();
      e.stopPropagation();
      removeSuggestion();
      return;
    }

    // Arrow keys navigate the suggestion list
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && suggestionBox) {
      e.preventDefault();
      e.stopPropagation();
      setSelected(_selectedIdx + (e.key === 'ArrowDown' ? 1 : -1));
      return;
    }

    // Tab or Enter accept the highlighted suggestion
    if ((e.key === 'Tab' || e.key === 'Enter') && suggestionBox) {
      const items = getSuggestionItems();
      const target = items[_selectedIdx] ?? items[0];
      if (target) {
        e.preventDefault();
        e.stopPropagation();
        await acceptSuggestion(JSON.parse(target.dataset.suggestion));
      }
      return;
    }

    // Feed the Docs keystroke buffer on every keypress
    if (isDocs) updateDocsBuffer(e);

    // ( triggers citation query
    if (e.key !== '(') {
      const ctx = getContext();
      if (ctx.split(/\s+/).length >= 10) schedulePreEmbed(ctx);
      return;
    }

    const rawContext = getContext();
    const context = rawContext
      .replace(/\([A-Z][a-zÀ-ž'-]+(?:\s+et\s+al\.|\s+&\s+[A-Z][a-zÀ-ž'-]+)?,\s*\d{4}\)/g, '')
      .replace(/\s{2,}/g, ' ').trim();

    console.log('[CitationSkipper] ( fired — words:', context.split(/\s+/).filter(Boolean).length, '| preview:', context.slice(-80));
    if (context.split(/\s+/).length < 5) {
      console.warn('[CitationSkipper] context too short, not querying');
      return;
    }

    // Reconcile the stored bibliography with what's actually in the document.
    syncCitations().catch(() => {});

    const anchorEl = document.activeElement;

    try {
      const resp = await chrome.runtime.sendMessage({
        type: 'QUERY',
        payload: { context, docId },
      });
      console.log('[CitationSkipper] QUERY response:', resp);
      showSuggestions(resp?.suggestions ?? [], anchorEl);
    } catch (err) {
      console.warn('[CitationSkipper] Query failed:', err);
    }
  }

  // Google Docs routes all keyboard input through a hidden same-origin
  // iframe (.docs-texteventtarget-iframe). Events never bubble to the main
  // document, so we must attach directly to that iframe's contentDocument.
  // The iframe is added after DOMContentLoaded, so we wait via MutationObserver.
  let _docsInputDoc = null; // used by acceptSuggestion to insert text

  function attachDocsListener() {
    const attach = iframe => {
      try {
        const doc = iframe.contentDocument;
        if (!doc) return false;
        _docsInputDoc = doc;
        doc.addEventListener('keydown', handleKeydown, true);
        console.log('[CitationSkipper] Attached keydown to Docs input iframe');
        return true;
      } catch { return false; }
    };

    const existing = document.querySelector('iframe.docs-texteventtarget-iframe');
    if (existing && attach(existing)) return;

    const obs = new MutationObserver(() => {
      const iframe = document.querySelector('iframe.docs-texteventtarget-iframe');
      if (iframe && attach(iframe)) obs.disconnect();
    });
    obs.observe(document.documentElement, { childList: true, subtree: true });
  }

  // Hand the full document text to the service worker, which runs the
  // shadow-log cascade (ZW-ID match → \cite{} match → APA pattern match).
  async function syncCitations() {
    let fullText = '';

    if (isDocs) {
      // Prefer the export endpoint: it's the ground truth and preserves the
      // ZW markers we embedded. The keystroke buffer is a fallback if the
      // network call fails (offline, rate-limited, etc.).
      try {
        const rawDocId = docId.replace(/^docs_/, '');
        const res = await fetch(`/document/d/${rawDocId}/export?format=txt`);
        if (res.ok) fullText = await res.text();
      } catch { /* fall through */ }
      if (!fullText) fullText = _docsBuf.join('');
    } else {
      fullText = [...document.querySelectorAll('.cm-line')]
        .map(l => l.textContent).join('\n');
    }

    const resp = await chrome.runtime.sendMessage({
      type: 'SYNC_CITATIONS', payload: { docId, fullText },
    }).catch(() => null);
    if (resp?.citedPapers) updateRefPanel(resp.citedPapers);
  }

  function escapeHtml(str) {
    return (str ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }

  // Seed the keystroke buffer with the document's existing text.
  async function seedExistingText() {
    if (isOverleaf) return;

    // docId already defined in outer scope — reuse it
    try {
      const resp = await fetch(`/document/d/${docId.replace('docs_', '')}/export?format=txt`);
      if (!resp.ok) { console.warn('[CitationSkipper:GD] Export fetch failed:', resp.status); return; }
      const text = await resp.text();
      const trimmed = text.replace(/\s+/g, ' ').trim();
      const chars = [...trimmed.slice(-DOCS_BUF_MAX)];
      _docsBuf.length = 0;
      _docsBuf.push(...chars);
      console.log('[CitationSkipper:GD] Seeded', _docsBuf.length,
                  'chars from export | preview:', trimmed.slice(-80));
    } catch (e) {
      console.warn('[CitationSkipper:GD] Seed failed:', e);
    }
  }

  function init() {
    if (isDocs) {
      attachDocsListener();
      seedExistingText();
    } else {
      document.addEventListener('keydown', handleKeydown, true);
    }

    document.addEventListener('mousedown', e => {
      if (suggestionBox && !suggestionBox.contains(e.target)) removeSuggestion();
    });

    // Restore panel for this specific document (ignore other docs' citations),
    // then reconcile the shadow log against the current document text.
    chrome.runtime.sendMessage({ type: 'GET_CITED', payload: { docId } }).then(r => {
      if (r?.citedPapers?.length) updateRefPanel(r.citedPapers);
    }).catch(() => {});
    // Delay the first sync so the Docs export endpoint / CM6 DOM are ready.
    setTimeout(() => { syncCitations().catch(() => {}); }, 1500);

    // Listen for popup-triggered reference inserts
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type === 'SHOW_REFERENCES') updateRefPanel(msg.citedPapers ?? []);
      if (msg.type === 'INSERT_BIBLIOGRAPHY') insertBibIntoDoc(msg.citedPapers ?? []);
    });

    console.log('[CitationSkipper] Editor watcher active on', window.location.hostname,
                isDocs ? '(docs canvas frame)' : '');
  }

  init();
})();
