/**
 * service-worker.js
 * -----------------
 * Central brain of CitationSkipper. Manages the paper cache, runs the
 * ensemble ranker, and handles messages from both content scripts.
 *
 * Paper cache structure (chrome.storage.session, max 20 entries):
 * {
 *   papers: [
 *     {
 *       id:        string,   // openalex / doi / url hash
 *       url:       string,
 *       title:     string,
 *       authors:   string[], // last names
 *       abstract:  string,
 *       year:      number,
 *       doi:       string,
 *       bibtex:    string,   // pre-formatted .bib entry
 *       citeKey:   string,   // e.g. "Vaswani2017"
 *       titleEmb:  number[], // 384-dim MiniLM embedding of title
 *       accessedAt: number,  // Date.now() — for recency scoring
 *     },
 *     ...
 *   ]
 * }
 */

import { TFIDFRanker }    from '../lib/ranking/tfidf.js';
import { EmbedRanker }    from '../lib/ranking/embed.js';
import { generateBibtex, generateCiteKey } from '../lib/bibtex/formatter.js';

const CACHE_MAX   = 20;
const KEEPALIVE_INTERVAL_MS = 25_000; // prevent service worker eviction

// ── Keepalive ──────────────────────────────────────────────────────────────
// Chrome MV3 kills service workers after ~5min of inactivity. We prevent
// this by having the editor content script send a ping every 25s.
let keepaliveTimer;
function resetKeepalive() {
  clearInterval(keepaliveTimer);
  keepaliveTimer = setInterval(() => {
    // no-op — just keeps the event loop alive
  }, KEEPALIVE_INTERVAL_MS);
}

// ── Ranker initialisation ──────────────────────────────────────────────────
const tfidf = new TFIDFRanker();
let   embed = null;   // lazy-loaded; null until first use

async function getEmbedRanker() {
  if (!embed) {
    embed = new EmbedRanker();
    await embed.load();  // loads ONNX model from extension bundle
  }
  return embed;
}

// ── Cache helpers ──────────────────────────────────────────────────────────
async function getPapers() {
  const { papers = [] } = await chrome.storage.session.get('papers');
  return papers;
}

async function setPapers(papers) {
  await chrome.storage.session.set({ papers });
}

// ── Per-document citation state ────────────────────────────────────────────
// docData = {
//   citedPapers: [{citeKey, title, authors, year, doi, url, bibtex}, ...],
//     unique by citeKey — what the ref panel/popup displays.
//   shadowLog:   [{id, citeKey, createdAt}, ...],
//     ordered log of every citation inserted. `id` is a small integer encoded
//     as an invisible ZW-char marker inside the citation text, so each
//     textual occurrence can be matched back to its shadow entry after edits.
//   nextId:      monotonic ID allocator.
// }
async function getDocCited(docId) {
  const key = `doc_${docId}`;
  const result = await chrome.storage.session.get(key);
  return result[key] ?? { citedPapers: [], shadowLog: [], nextId: 1 };
}

async function setDocCited(docId, data) {
  await chrome.storage.session.set({ [`doc_${docId}`]: data });
}

// ── Shadow log helpers ─────────────────────────────────────────────────────

function escapeRegex(s) {
  return (s ?? '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// Count how many times an APA-style citation for `paper` appears in `text`.
// Used by SYNC_CITATIONS to detect deletion: shadow entries are trimmed
// proportionally when the in-document count drops below the logged count.
function countAPAMatches(text, paper) {
  const authors = paper.authors ?? [];
  let authorPart;
  if (authors.length === 0)      authorPart = 'Unknown';
  else if (authors.length === 1) authorPart = escapeRegex(authors[0]);
  else if (authors.length === 2) authorPart = `${escapeRegex(authors[0])}\\s*&\\s*${escapeRegex(authors[1])}`;
  else                           authorPart = `${escapeRegex(authors[0])}\\s+et\\s+al\\.?`;
  const year = paper.year ? String(paper.year) : 'n\\.d\\.';
  const re   = new RegExp(`\\(\\s*${authorPart}\\s*,\\s*${year}\\s*\\)`, 'g');
  return (text.match(re) ?? []).length;
}

async function addPaper(paper) {
  let papers = await getPapers();

  // Deduplicate by id
  papers = papers.filter(p => p.id !== paper.id);

  // Stamp access time and prepend (most recent first)
  paper.accessedAt = Date.now();
  papers.unshift(paper);

  // Keep cache bounded
  if (papers.length > CACHE_MAX) papers = papers.slice(0, CACHE_MAX);

  await setPapers(papers);
  return papers;
}

// ── Ranking ────────────────────────────────────────────────────────────────
const ALPHA   = 0.6;   // TF-IDF weight in ensemble (from feasibility study)
const GAMMA   = 0.5;   // author boost weight
const RECENCY_HALF_LIFE_MS = 4 * 60 * 60 * 1000; // 4 hours

function recencyWeight(accessedAt) {
  const age = Date.now() - accessedAt;
  return Math.exp(-age / RECENCY_HALF_LIFE_MS);
}

function authorBoost(context, authors) {
  // Regex: names before "et al.", "who", "proposed", or after "by"/"following"
  const pattern = /(?:by|following|of)\s+([A-Z][a-z]{1,}(?:\s+and\s+[A-Z][a-z]{1,})*)|([A-Z][a-z]{1,}(?:\s+and\s+[A-Z][a-z]{1,})*)\s+et\s+al|([A-Z][a-z]{1,})\s+and\s+([A-Z][a-z]{1,})\s+(?:who|proposed|showed|introduced)/g;
  const extracted = new Set();
  for (const m of context.matchAll(pattern)) {
    for (const grp of m.slice(1)) {
      if (grp) grp.split(/\s+and\s+/).forEach(n => extracted.add(n.trim().toLowerCase()));
    }
  }
  if (!extracted.size) return 0;
  const authorSet = new Set(authors.map(a => a.toLowerCase()));
  return [...extracted].some(n => authorSet.has(n)) ? 1.0 : 0;
}

async function rankPapers(context, papers) {
  if (!papers.length) return [];

  const titles    = papers.map(p => p.title);
  const tfScores  = tfidf.score(context, titles);

  let emScores;
  try {
    const er = await getEmbedRanker();
    emScores = await er.score(context, titles);
  } catch {
    // MiniLM not ready — fall back to TF-IDF only
    emScores = tfScores;
  }

  return papers
    .map((p, i) => {
      const text  = ALPHA * tfScores[i] + (1 - ALPHA) * emScores[i];
      const auth  = GAMMA * authorBoost(context, p.authors ?? []);
      const recen = recencyWeight(p.accessedAt);
      // Final score: text signal + author boost, both decayed by recency
      // Recency multiplies rather than adds so it can't override a zero-signal paper
      return { paper: p, score: (text + auth) * (0.4 + 0.6 * recen) };
    })
    .sort((a, b) => b.score - a.score);
}

// ── Message handler ────────────────────────────────────────────────────────
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  resetKeepalive();

  switch (msg.type) {

    // page-extractor.js → "I extracted metadata from a research page"
    case 'PAPER_EXTRACTED': {
      const meta = msg.payload;
      (async () => {
        const citeKey = generateCiteKey(meta);
        const bibtex  = await generateBibtex({ ...meta, citeKey });
        const paper   = { ...meta, citeKey, bibtex };
        const papers  = await addPaper(paper);
        console.log(`[CitationSkipper] Cached "${meta.title}" (${papers.length} papers total)`);
        sendResponse({ ok: true, citeKey });
      })();
      return true; // keep channel open for async response
    }

    // editor-watcher.js → "user pressed ( with this context"
    case 'QUERY': {
      const { context, docId } = msg.payload;
      (async () => {
        const papers  = await getPapers();
        const ranked  = await rankPapers(context, papers);

        // Push papers already cited in THIS document to the back.
        const docData = await getDocCited(docId);
        const citedKeys = new Set(docData.shadowLog.map(e => e.citeKey));
        const uncited      = ranked.filter(r => !citedKeys.has(r.paper.citeKey));
        const alreadyCited = ranked.filter(r =>  citedKeys.has(r.paper.citeKey));
        const reranked = [...uncited, ...alreadyCited];

        const top3 = reranked.slice(0, 3).map(r => ({
          citeKey:  r.paper.citeKey,
          title:    r.paper.title,
          authors:  r.paper.authors,
          year:     r.paper.year,
          bibtex:   r.paper.bibtex,
          score:    r.score,
        }));
        sendResponse({ suggestions: top3 });
      })();
      return true;
    }

    // editor-watcher.js → "user accepted a suggestion"
    // editor-watcher.js → "user accepted a suggestion"
    // Appends a shadow-log entry (citeKey + timestamp) and adds the paper
    // to citedPapers if not already listed.
    case 'ACCEPTED': {
      const { citeKey, docId } = msg.payload;
      (async () => {
        const papers  = await getPapers();
        const paper   = papers.find(p => p.citeKey === citeKey);
        const docData = await getDocCited(docId);

        if (!paper) {
          sendResponse({ bibtex: null, citedPapers: docData.citedPapers });
          return;
        }

        docData.shadowLog.push({ citeKey, createdAt: Date.now() });

        if (!docData.citedPapers.some(p => p.citeKey === citeKey)) {
          docData.citedPapers.push({
            citeKey: paper.citeKey,
            title:   paper.title,
            authors: paper.authors,
            year:    paper.year,
            doi:     paper.doi,
            url:     paper.url,
            bibtex:  paper.bibtex,
          });
        }
        await setDocCited(docId, docData);

        const { insertedCount = 0 } = await chrome.storage.session.get('insertedCount');
        await chrome.storage.session.set({ insertedCount: insertedCount + 1 });
        sendResponse({ bibtex: paper.bibtex, citedPapers: docData.citedPapers });
      })();
      return true;
    }

    // editor-watcher.js → "reconcile bibliography with what's actually in the doc"
    // Counts occurrences of each citeKey in the document text (via \cite{} for
    // Overleaf, APA pattern for Docs) and trims the shadow log proportionally.
    // If a paper drops to zero occurrences it's removed from citedPapers.
    case 'SYNC_CITATIONS': {
      const { docId, fullText = '' } = msg.payload;
      (async () => {
        const docData = await getDocCited(docId);
        const paperByKey = new Map(docData.citedPapers.map(p => [p.citeKey, p]));

        // Build occurrence counts for each citeKey currently in the shadow log.
        const counts = new Map();
        for (const { citeKey } of docData.shadowLog) {
          if (counts.has(citeKey)) continue; // count once per unique key
          // Overleaf: count \cite{KEY} occurrences
          const latexMatches = (fullText.match(
            new RegExp(`\\\\cite\\{[^}]*\\b${escapeRegex(citeKey)}\\b[^}]*\\}`, 'g')
          ) ?? []).length;
          if (latexMatches > 0) { counts.set(citeKey, latexMatches); continue; }
          // Google Docs: count APA pattern occurrences
          const paper = paperByKey.get(citeKey);
          if (paper) counts.set(citeKey, countAPAMatches(fullText, paper));
        }

        // Keep shadow entries proportionally: trim from the tail when occurrences
        // in the document fell below the number of logged insertions.
        const kept = new Map();
        const surviving = [];
        for (const entry of docData.shadowLog) {
          const present = counts.get(entry.citeKey) ?? 0;
          const soFar   = kept.get(entry.citeKey) ?? 0;
          if (soFar < present) {
            surviving.push(entry);
            kept.set(entry.citeKey, soFar + 1);
          }
        }

        docData.shadowLog   = surviving;
        const survivingKeys = new Set(surviving.map(e => e.citeKey));
        docData.citedPapers = docData.citedPapers.filter(p => survivingKeys.has(p.citeKey));
        await setDocCited(docId, docData);
        sendResponse({ citedPapers: docData.citedPapers });
      })();
      return true;
    }

    // popup.js or content script → "give me this document's reference list"
    case 'GET_CITED': {
      const { docId } = msg.payload;
      (async () => {
        const { citedPapers } = await getDocCited(docId);
        sendResponse({ citedPapers });
      })();
      return true;
    }

    // popup.js → "clear this document's cited list"
    case 'CLEAR_CITED': {
      const { docId } = msg.payload;
      (async () => {
        await setDocCited(docId, { citedPapers: [], shadowLog: [], nextId: 1 });
        sendResponse({ ok: true });
      })();
      return true;
    }

    // page-extractor.js → "CrossRef returned canonical BibTeX — update cache entry"
    case 'BIBTEX_ENRICHED': {
      const { id, bibtex } = msg.payload;
      (async () => {
        const papers = await getPapers();
        const idx    = papers.findIndex(p => p.id === id);
        if (idx !== -1) {
          papers[idx].bibtex = bibtex;
          await setPapers(papers);
          console.log(`[CitationSkipper] BibTeX enriched for id=${id}`);
        }
        sendResponse({ ok: true });
      })();
      return true;
    }

    // editor-watcher.js → "user is typing, warm up the embedder"
    case 'PRE_EMBED': {
      // Fire-and-forget: load the ONNX model so it's warm when ( fires.
      getEmbedRanker().catch(() => {});
      sendResponse({ ok: true });
      return false;
    }

    // keepalive ping from editor-watcher.js
    case 'PING':
      sendResponse({ ok: true });
      return false;

    default:
      sendResponse({ error: 'unknown message type' });
  }
});

console.log('[CitationSkipper] Service worker started.');
