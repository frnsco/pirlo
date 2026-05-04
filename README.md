# CitationSkipper

A Chrome extension that silently caches BibTeX entries from research paper tabs you visit, then inserts `\cite{key}` inline when you press `(` while writing in Overleaf or Google Docs.

**No copy-pasting. No Zotero. No DOI lookup mid-sentence.**

---

## How it works

1. You open a paper on arXiv, Semantic Scholar, ACM, PubMed, OpenReview, or most other academic publisher sites. The extension extracts the metadata in the background and caches a formatted `.bib` entry.
2. You switch to Overleaf or Google Docs and start writing. When you type `(`, the extension ranks your cached papers against the surrounding prose context and shows the top 3 suggestions inline.
3. Press **Tab** to accept the top suggestion — `\cite{Vaswani2017Attention}` is inserted and the BibTeX entry is shown in a toast you can copy.

The cache holds up to 20 papers in session storage, ordered by recency. Papers you visited recently score higher even if the text match is weaker.

---

## Extension architecture

```
extension/
├── manifest.json                  # MV3, module service worker
├── background/
│   └── service-worker.js          # Paper cache, ranker, message router
├── content/
│   ├── page-extractor.js          # Runs on paper sites — extracts metadata
│   └── editor-watcher.js          # Runs on Overleaf/Docs — handles ( keypress
├── lib/
│   ├── ranking/
│   │   ├── tfidf.js               # Zero-dependency TF-IDF cosine ranker
│   │   └── embed.js               # MiniLM-L6-v2 via ONNX Runtime Web
│   └── bibtex/
│       └── formatter.js           # Cite key generation + BibTeX formatting
├── popup/
│   ├── popup.html                 # Toolbar popup UI
│   └── popup.js                   # Stats, paper list, BibTeX import, refs pane
├── models/                        # (not committed — see setup below)
│   ├── minilm-l6-v2-int8.onnx
│   └── vocab.json
└── icons/
```

### Ranking

Suggestions are scored by an ensemble of three signals:

| Signal | Weight | Purpose |
|---|---|---|
| TF-IDF cosine (title) | 60% | Lexical match — strong on named methods |
| MiniLM-L6-v2 (title) | 40% | Semantic match — handles paraphrases |
| Author name boost | +0.5 additive | Regex-extracted surnames from context |
| Recency multiplier | ×(0.4–1.0) | 4-hour half-life exponential decay |

The ensemble weights (α = 0.6) and author boost (γ = 0.5) were tuned on a 29-case evaluation dataset. TF-IDF is weighted heavier because academic writing tends to repeat domain-specific terminology verbatim.

### Metadata extraction

Site-specific extractors (Highwire meta tags + DOM) for:
- arxiv.org
- semanticscholar.org
- dl.acm.org
- pubmed.ncbi.nlm.nih.gov
- openreview.net

Generic fallback for any other site using `citation_title` / Dublin Core / JSON-LD `ScholarlyArticle` — covers Springer, Elsevier, PLOS, IEEE, Nature, etc.

When a DOI is available, a CrossRef content-negotiation request (`Accept: application/x-bibtex`) runs asynchronously to replace the locally generated BibTeX with the canonical publisher entry.

---

## Setup

### 1. Model files (required for semantic ranking)

The MiniLM ONNX model is not committed. Export it once with `optimum`:

```bash
pip install optimum[onnxruntime]
optimum-cli export onnx \
  --model sentence-transformers/all-MiniLM-L6-v2 \
  --task feature-extraction \
  --quantize \
  extension/models/
```

Then copy the vocab from the exported tokenizer:

```bash
# The export creates tokenizer.json — extract the vocab section:
python3 -c "
import json
tok = json.load(open('extension/models/tokenizer.json'))
json.dump(tok['model']['vocab'], open('extension/models/vocab.json', 'w'))
"
```

The ONNX model is ~5.5 MB. Without it the extension falls back to TF-IDF-only, which is still useful.

### 2. Bundle onnxruntime-web

The service worker imports `ort` as a global. Before loading the extension, bundle it:

```bash
npm install onnxruntime-web
cp node_modules/onnxruntime-web/dist/ort.min.js extension/
cp node_modules/onnxruntime-web/dist/ort-wasm*.wasm extension/
```

Then add to `manifest.json` → `background.scripts` or use an import map. (Full webpack/rollup build config is a pending task.)

### 3. Load in Chrome

```
chrome://extensions → Developer mode → Load unpacked → select extension/
```

The extension is functional for metadata extraction and TF-IDF ranking immediately. MiniLM kicks in once the model files are present.

---

## Feasibility study

The `better_eval.py` script and `dataset.json` contain a 29-case evaluation of the ranking pipeline on real papers from a range of ML/CV subfields. Each case has a typed context and a pool of ~15–40 candidate papers sourced from OpenAlex reference lists.

Results at best configuration (α = 0.6 ensemble + author boost):

| Split | MRR | nMRR (vs. random) |
|---|---|---|
| Easy (keyword overlap) | 0.71 | 3.4× |
| Hard (no keyword overlap) | 0.38 | 1.8× |
| Overall | 0.54 | 2.6× |

Build the dataset from scratch:

```bash
pip install requests sentence-transformers numpy
python build_dataset.py   # fetches from OpenAlex; writes dataset.json
python better_eval.py     # prints MRR table and per-case breakdown
```
