/**
 * popup.js
 * --------
 * Drives the CitationSkipper toolbar popup.
 */

(async () => {
  // ── Load state ────────────────────────────────────────────────────────────
  let { papers = [], enabled = true, insertedCount = 0 } =
    await chrome.storage.session.get(['papers', 'enabled', 'insertedCount']);

  // ── Toggle ─────────────────────────────────────────────────────────────────
  const toggle    = document.getElementById('enabled-toggle');
  const toggleLbl = document.getElementById('toggle-label');
  const statusTxt = document.getElementById('status-text');

  function applyEnabled(val) {
    toggle.checked        = val;
    toggleLbl.textContent = val ? 'on' : 'off';
    statusTxt.innerHTML   = `<span class="status-dot${val ? '' : ' off'}"></span>${val ? 'active' : 'paused'}`;
  }
  applyEnabled(enabled);
  toggle.addEventListener('change', async () => {
    const val = toggle.checked;
    await chrome.storage.session.set({ enabled: val });
    applyEnabled(val);
  });

  // ── Stats ──────────────────────────────────────────────────────────────────
  function refreshStats() {
    document.getElementById('stat-cached').textContent   = papers.length;
    document.getElementById('stat-inserted').textContent = insertedCount;
    const sites = new Set(papers.map(p => {
      try { return new URL(p.url || 'https://unknown').hostname.replace(/^www\./, ''); } catch { return '?'; }
    }));
    document.getElementById('stat-sites').textContent = sites.size;
  }
  refreshStats();

  // ── Paper list ─────────────────────────────────────────────────────────────
  const list = document.getElementById('paper-list');

  function renderList() {
    if (!papers.length) {
      list.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">📄</div>
          No papers cached yet.<br>
          Visit arXiv, Semantic Scholar, or ACM —<br>
          or import a .bib file below.
        </div>`;
      return;
    }
    list.innerHTML = '';
    papers.forEach(p => {
      const item = document.createElement('div');
      item.className = 'paper-item';
      const ageStr  = formatAge(Date.now() - (p.accessedAt ?? 0));
      const authors = (p.authors ?? []).slice(0, 2).join(', ') +
                      (p.authors?.length > 2 ? ' et al.' : '');
      item.innerHTML = `
        <span class="paper-age">${ageStr}</span>
        <div class="paper-cite">\\cite{${p.citeKey ?? '?'}}</div>
        <div class="paper-title">${escapeHtml(p.title ?? 'Untitled')}</div>
        <div class="paper-meta">${escapeHtml(authors)}${p.year ? ' · ' + p.year : ''}</div>
      `;
      if (p.url) item.addEventListener('click', () => chrome.tabs.create({ url: p.url }));
      list.appendChild(item);
    });
  }
  renderList();

  // ── Clear cache ────────────────────────────────────────────────────────────
  document.getElementById('clear-btn').addEventListener('click', async () => {
    await chrome.storage.session.set({ papers: [], insertedCount: 0 });
    window.close();
  });

  // ── References tab ─────────────────────────────────────────────────────────
  // Scope to the active tab's document so different docs have independent lists.
  const [activeTab]  = await chrome.tabs.query({ active: true, currentWindow: true });
  const activeUrl    = activeTab?.url ?? '';
  const docIdMatch   = activeUrl.match(/\/document\/d\/([^/]+)/) ?? activeUrl.match(/\/project\/([^/]+)/);
  const activeDocId  = docIdMatch
    ? (activeUrl.includes('docs.google') ? `docs_${docIdMatch[1]}` : `overleaf_${docIdMatch[1]}`)
    : null;

  const { citedPapers = [] } = activeDocId
    ? await chrome.runtime.sendMessage({ type: 'GET_CITED', payload: { docId: activeDocId } }).catch(() => ({ citedPapers: [] }))
    : { citedPapers: [] };

  // Tab switching
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tab-btn').forEach(b => {
        b.style.borderBottomColor  = 'transparent';
        b.style.color = '#6c7086';
      });
      btn.style.borderBottomColor = '#89b4fa';
      btn.style.color = '#89b4fa';
      const tab = btn.dataset.tab;
      document.getElementById('pane-cached').style.display = tab === 'cached' ? 'block' : 'none';
      document.getElementById('pane-refs').style.display   = tab === 'refs'   ? 'block' : 'none';
    });
  });

  function buildPlainTextBib(cited) {
    return 'References\n\n' + cited.map((p, i) => {
      const authors = (p.authors ?? []).join(', ') || 'Unknown';
      const doi = p.doi ? ` https://doi.org/${p.doi}` : (p.url ? ` ${p.url}` : '');
      return `[${i+1}] ${authors} (${p.year ?? 'n.d.'}). ${p.title}.${doi}`;
    }).join('\n\n');
  }

  function renderRefList(cited) {
    const badge = document.getElementById('ref-badge');
    badge.textContent = cited.length ? `(${cited.length})` : '';

    const refList = document.getElementById('ref-list');
    if (!cited.length) {
      refList.innerHTML = '<div class="empty-state"><div class="empty-icon">📚</div>No citations inserted yet.<br>Press <b>(</b> in your doc to start.</div>';
      return;
    }
    refList.innerHTML = '';
    cited.forEach((p, i) => {
      const row = document.createElement('div');
      row.className = 'paper-item';
      const authors = (p.authors ?? []).slice(0, 3).join(', ') + (p.authors?.length > 3 ? ' et al.' : '');
      row.innerHTML = `
        <span class="paper-age">[${i+1}]</span>
        <div class="paper-cite">\\cite{${p.citeKey}}</div>
        <div class="paper-title">${escapeHtml(p.title)}</div>
        <div class="paper-meta">${escapeHtml(authors)}${p.year ? ' · ' + p.year : ''}</div>
      `;
      refList.appendChild(row);
    });
  }
  renderRefList(citedPapers);

  document.getElementById('ref-copy-btn').addEventListener('click', () => {
    navigator.clipboard.writeText(buildPlainTextBib(citedPapers));
    const btn = document.getElementById('ref-copy-btn');
    btn.textContent = '✓ copied';
    setTimeout(() => { btn.textContent = 'copy text'; }, 1500);
  });

  document.getElementById('ref-insert-btn').addEventListener('click', async () => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab) chrome.tabs.sendMessage(tab.id, { type: 'INSERT_BIBLIOGRAPHY', citedPapers });
    window.close();
  });

  document.getElementById('ref-clear-btn').addEventListener('click', async () => {
    if (activeDocId)
      await chrome.runtime.sendMessage({ type: 'CLEAR_CITED', payload: { docId: activeDocId } });
    window.close();
  });

  // ── BibTeX import ──────────────────────────────────────────────────────────
  const importBtn   = document.getElementById('import-btn');
  const importPanel = document.getElementById('import-panel');
  const importArea  = document.getElementById('import-area');
  const importDo    = document.getElementById('import-do');
  const importMsg   = document.getElementById('import-msg');

  importBtn.addEventListener('click', () => {
    const open = importPanel.style.display !== 'none';
    importPanel.style.display = open ? 'none' : 'block';
    if (!open) importArea.focus();
  });

  importDo.addEventListener('click', async () => {
    const raw = importArea.value.trim();
    if (!raw) return;

    const entries = parseBibtex(raw);
    if (!entries.length) {
      importMsg.textContent = 'No valid entries found.';
      return;
    }

    // Merge: skip entries whose citeKey already exists
    const existing = new Set(papers.map(p => p.citeKey));
    const added = entries.filter(e => !existing.has(e.citeKey));
    papers = [...papers, ...added];

    await chrome.storage.session.set({ papers });
    refreshStats();
    renderList();
    importArea.value = '';
    importPanel.style.display = 'none';
    importMsg.textContent = `Imported ${added.length} paper${added.length !== 1 ? 's' : ''}.`;
    setTimeout(() => { importMsg.textContent = ''; }, 3000);
  });

  // ── BibTeX parser ──────────────────────────────────────────────────────────
  function parseBibtex(text) {
    const entries = [];
    // Match @type{citekey, ...fields... }
    // Use a simple brace-depth scanner to handle nested braces
    const typeKeyRe = /@(\w+)\s*\{\s*([^,\s]+)\s*,/g;
    let m;
    while ((m = typeKeyRe.exec(text)) !== null) {
      const citeKey = m[2].trim();
      // Find the matching closing brace by scanning from after the match
      const start = m.index;
      let depth = 0, end = -1;
      for (let i = start; i < text.length; i++) {
        if (text[i] === '{') depth++;
        else if (text[i] === '}') { depth--; if (depth === 0) { end = i; break; } }
      }
      if (end === -1) continue;
      const body    = text.slice(m.index + m[0].length, end);
      const bibtex  = text.slice(start, end + 1);

      const getField = name => {
        const r = new RegExp(`\\b${name}\\s*=\\s*(?:\\{([^{}]*)\\}|"([^"]*)")`, 'i');
        const fm = body.match(r);
        return (fm?.[1] ?? fm?.[2] ?? '').trim();
      };

      const title = getField('title');
      if (!title) continue;

      const year    = parseInt(getField('year')) || null;
      const doi     = getField('doi') || null;
      const url     = getField('url') || (doi ? `https://doi.org/${doi}` : '');
      const authorRaw = getField('author');
      const authors = authorRaw
        ? authorRaw.split(/\s+and\s+/i).map(a => a.split(',')[0].trim()).filter(Boolean)
        : [];

      entries.push({
        citeKey, title, authors, year, doi, url, bibtex,
        id: doi ? `doi:${doi}` : `url:${url}`,
        accessedAt: Date.now(),
      });
    }
    return entries;
  }

  // ── Helpers ────────────────────────────────────────────────────────────────
  function formatAge(ms) {
    const s = Math.floor(ms / 1000);
    if (s < 60)  return 'just now';
    const m = Math.floor(s / 60);
    if (m < 60)  return `${m}m ago`;
    const h = Math.floor(m / 60);
    if (h < 24)  return `${h}h ago`;
    return `${Math.floor(h / 24)}d ago`;
  }

  function escapeHtml(str) {
    return str.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }
})();
