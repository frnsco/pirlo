/**
 * page-extractor.js
 * -----------------
 * Runs on research paper pages at document_idle. Extracts structured
 * metadata and sends it to the service worker for caching.
 *
 * Extraction strategy (in priority order):
 *   1. Site-specific extractor (most reliable — we know the DOM)
 *   2. <meta> tags using Zotero/Highwire/Dublin Core conventions
 *   3. JSON-LD structured data
 *   4. Open Graph tags (title / description only — last resort)
 *
 * Zotero integration note:
 *   Zotero's translator JS files (github.com/zotero/translators, AGPL-3.0)
 *   run inside Zotero's sandboxed XPCom environment and cannot be dropped
 *   directly into a content script. The practical path is to use
 *   translation-server (github.com/zotero/translation-server) as a local
 *   companion, OR to replicate the relevant meta-tag logic here (which is
 *   what most translators do for well-structured academic sites anyway).
 *   The site-specific extractors below mirror the logic of the corresponding
 *   Zotero translators for arXiv, Semantic Scholar, ACM, PubMed, etc.
 */

(function () {
  'use strict';

  // ── Shared helpers ─────────────────────────────────────────────────────

  // Normalize an author string to last name only, handling three common formats:
  //   "Smith, John A."  →  "Smith"
  //   "John A. Smith"   →  "Smith"
  //   "Smith JA"        →  "Smith"  (PubMed-style: last name then initials)
  function normalizeLastName(raw) {
    const s = (raw ?? '').trim();
    if (!s) return '';
    if (s.includes(',')) return s.split(',')[0].trim();          // "Last, First"
    const parts = s.split(/\s+/);
    // If last token is all uppercase letters it's initials — last name is first token
    if (parts.length > 1 && /^[A-Z]+$/.test(parts.at(-1))) return parts[0];
    return parts.at(-1) ?? s;                                    // "First Last"
  }

  // ── Site-specific extractors ───────────────────────────────────────────
  // Each returns { title, authors, year, doi, abstract, url } or null.

  const EXTRACTORS = {

    // arXiv — meta tags are authoritative (Highwire Press format)
    'arxiv.org': () => {
      const get  = name => document.querySelector(`meta[name="${name}"]`)?.content?.trim();
      const title = get('citation_title');
      if (!title) return null;

      const authorMetas = [...document.querySelectorAll('meta[name="citation_author"]')];
      const authors = authorMetas.map(m => m.content.trim().split(',')[0].trim()); // last names

      const arxivId = window.location.pathname.match(/abs\/(.+)/)?.[1];
      const doi     = arxivId ? `10.48550/arXiv.${arxivId}` : get('citation_doi');

      return {
        title,
        authors,
        year:     parseInt(get('citation_date')?.slice(0, 4)) || null,
        doi:      doi || null,
        abstract: document.querySelector('.abstract')?.textContent?.replace('Abstract:', '').trim() || '',
        url:      window.location.href,
      };
    },

    // Semantic Scholar
    'semanticscholar.org': () => {
      const get = sel => document.querySelector(sel)?.textContent?.trim();
      const title = get('h1[data-test-id="paper-detail-title"]') ||
                    document.querySelector('meta[name="citation_title"]')?.content;
      if (!title) return null;

      const authorEls = [...document.querySelectorAll('meta[name="citation_author"]')];
      const authors   = authorEls.map(m => m.content.trim().split(' ').at(-1));

      const doi = document.querySelector('meta[name="citation_doi"]')?.content || null;

      return {
        title,
        authors,
        year:     parseInt(document.querySelector('meta[name="citation_date"]')?.content?.slice(0, 4)) || null,
        doi,
        abstract: get('[data-test-id="paper-detail-abstract"]') || '',
        url:      window.location.href,
      };
    },

    // ACM Digital Library
    'dl.acm.org': () => {
      const get = name => document.querySelector(`meta[name="${name}"]`)?.content?.trim();
      const title = get('citation_title');
      if (!title) return null;

      const authors = [...document.querySelectorAll('meta[name="citation_author"]')]
        .map(m => m.content.split(',')[0].trim());

      return {
        title,
        authors,
        year:     parseInt(get('citation_date')?.slice(0, 4)) || null,
        doi:      get('citation_doi') || null,
        abstract: document.querySelector('.abstractSection p')?.textContent?.trim() || '',
        url:      window.location.href,
      };
    },

    // PubMed — uses citation_authors (plural, semicolon-separated, "LastName Initials" format)
    'pubmed.ncbi.nlm.nih.gov': () => {
      const get = name => document.querySelector(`meta[name="${name}"]`)?.content?.trim();
      const title = document.querySelector('h1.heading-title')?.textContent?.trim() ||
                    get('citation_title');
      if (!title) return null;

      const authorsRaw = get('citation_authors') || '';
      const authors = authorsRaw
        ? authorsRaw.split(';').map(a => a.split(',')[0].trim()).filter(Boolean)
        : [...document.querySelectorAll('meta[name="citation_author"]')]
            .map(m => normalizeLastName(m.content));

      return {
        title,
        authors,
        year:     parseInt(get('citation_date')?.slice(0, 4)) || null,
        doi:      get('citation_doi') || null,
        abstract: document.querySelector('#abstract-1 p, .abstract-content p')?.textContent?.trim() || '',
        url:      window.location.href,
      };
    },

    // OpenReview (NeurIPS, ICLR, etc.)
    'openreview.net': () => {
      const get = name => document.querySelector(`meta[name="${name}"]`)?.content?.trim();
      const title = get('citation_title') ||
                    document.querySelector('.note-content-title, h2.citation_title')?.textContent?.trim();
      if (!title) return null;

      const authors = [...document.querySelectorAll('meta[name="citation_author"]')]
        .map(m => m.content.trim().split(' ').at(-1));

      return {
        title,
        authors,
        year:     parseInt(get('citation_date')?.slice(0, 4)) || null,
        doi:      get('citation_doi') || null,
        abstract: document.querySelector('.note-content-value')?.textContent?.trim() || '',
        url:      window.location.href,
      };
    },

  };

  // ── Generic fallback: meta tags + JSON-LD ─────────────────────────────
  function genericExtract() {
    // 1. Highwire / Dublin Core meta tags (used by most academic publishers)
    const getMeta = name => document.querySelector(
      `meta[name="${name}"], meta[property="${name}"]`
    )?.content?.trim();

    const title = getMeta('citation_title') || getMeta('dc.title') || getMeta('og:title');
    if (!title) return null;

    // citation_authors (plural, semicolon-separated) takes priority over repeated
    // citation_author tags because some publishers emit only the plural form.
    const authorsPlural = getMeta('citation_authors');
    const authorMetas   = [...document.querySelectorAll('meta[name="citation_author"], meta[name="dc.creator"]')];
    const authors = authorsPlural
      ? authorsPlural.split(';').map(normalizeLastName).filter(Boolean)
      : authorMetas.map(m => normalizeLastName(m.content));

    // 2. JSON-LD fallback
    let jsonld = null;
    for (const el of document.querySelectorAll('script[type="application/ld+json"]')) {
      try {
        const data = JSON.parse(el.textContent);
        if (data['@type'] === 'ScholarlyArticle' || data['@type'] === 'Article') {
          jsonld = data;
          break;
        }
      } catch { /* ignore malformed JSON-LD */ }
    }

    return {
      title,
      authors: authors.length ? authors : (jsonld?.author?.map(a => a.familyName || a.name?.split(' ').at(-1)) ?? []),
      year:     parseInt(getMeta('citation_date')?.slice(0, 4) || jsonld?.datePublished?.slice(0, 4)) || null,
      doi:      getMeta('citation_doi') || jsonld?.identifier || null,
      abstract: getMeta('citation_abstract') || getMeta('description') || jsonld?.description || '',
      url:      window.location.href,
    };
  }

  // ── DOI → BibTeX via CrossRef content negotiation ─────────────────────
  // CrossRef provides free BibTeX for any DOI with a simple Accept header.
  // This runs async after the metadata is sent, to enrich the cache entry.
  async function fetchBibtexFromCrossref(doi) {
    if (!doi) return null;
    try {
      const r = await fetch(`https://doi.org/${doi}`, {
        headers: { Accept: 'application/x-bibtex' },
      });
      if (r.ok) return await r.text();
    } catch { /* network failure — fall through to local generation */ }
    return null;
  }

  // ── Stable ID generation ────────────────────────────────────────────────
  function pageId(meta) {
    if (meta.doi)  return `doi:${meta.doi}`;
    // hash URL without query/hash
    const clean = meta.url.replace(/[?#].*$/, '');
    return `url:${clean}`;
  }

  // ── Main ───────────────────────────────────────────────────────────────
  async function run() {
    const hostname  = window.location.hostname.replace(/^www\./, '');
    const extractor = Object.entries(EXTRACTORS).find(([k]) => hostname.includes(k))?.[1];
    const meta      = extractor ? extractor() : genericExtract();

    if (!meta?.title) {
      console.debug('[CitationSkipper] No metadata found on this page.');
      return;
    }

    meta.id = pageId(meta);

    // Send to service worker — it will generate BibTeX locally first,
    // then we enrich it with CrossRef if a DOI is available.
    chrome.runtime.sendMessage({ type: 'PAPER_EXTRACTED', payload: meta });

    if (meta.doi) {
      const bibtex = await fetchBibtexFromCrossref(meta.doi);
      if (bibtex) {
        chrome.runtime.sendMessage({
          type: 'BIBTEX_ENRICHED',
          payload: { id: meta.id, bibtex },
        });
      }
    }
  }

  run();
})();
