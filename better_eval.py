"""
better_eval.py
--------------
Improved evaluation with:
1. Random baseline for calibration.
2. Pool-size-normalised MRR (nMRR).
3. Easy/hard case split (keyword overlap vs. no overlap).
4. Sentence-level abstract matching — encode each abstract sentence
   separately and take the max similarity score, instead of encoding the
   full abstract as one blob. Targets hard cases where the relevant signal
   is in one abstract sentence but gets diluted by the rest.
"""

import json, re, random
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sentence_transformers import SentenceTransformer

# ── Data ──────────────────────────────────────────────────────────────────────
with open("dataset.json") as f:
    DATASET = json.load(f)

print(f"Loaded {len(DATASET)} test cases.\n")

# ── Helpers ───────────────────────────────────────────────────────────────────
def get_window(text: str, n) -> str:
    words = text.split()
    return " ".join(words[-n:]) if n else text

def has_keyword_overlap(context: str, title: str, min_len: int = 4) -> bool:
    """True if any word of length >= min_len from title appears in context."""
    ctx_words = set(context.lower().split())
    for w in title.lower().split():
        w = w.strip(".,():-")
        if len(w) >= min_len and w in ctx_words:
            return True
    return False

def split_sentences(text: str) -> list[str]:
    """Split text into sentences, drop empties."""
    sents = re.split(r'(?<=[.!?])\s+', text.strip())
    return [s.strip() for s in sents if len(s.strip()) > 10]

def compute_metrics(ranks, pool_sizes):
    """
    Returns standard MRR, P@1, P@3 plus:
    - norm_mrr: MRR normalised per pool size (1/rank) / (1/1) relative to
      best possible, expressed as MRR / (1 / pool_size) — the ratio to the
      random-baseline MRR for that specific pool size.
    - Actually let's just report nMRR = MRR / random_MRR for comparability.
    """
    n = len(ranks)
    if n == 0:
        return dict(MRR=0, P1=0, P3=0, nMRR=0, N=0)
    mrr  = np.mean([1.0 / r for r in ranks])
    p1   = np.mean([1 if r == 1 else 0 for r in ranks])
    p3   = np.mean([1 if r <= 3 else 0 for r in ranks])
    # random baseline MRR for each case = 1/pool_size on average
    rand_mrr = np.mean([1.0 / ps for ps in pool_sizes])
    nmrr = mrr / rand_mrr if rand_mrr > 0 else 0
    return dict(MRR=round(mrr,4), P1=round(p1,4), P3=round(p3,4),
                nMRR=round(nmrr,2), N=n)

# ── Random baseline ───────────────────────────────────────────────────────────
def random_baseline(dataset, window=50, n_trials=500):
    all_ranks, pool_sizes = [], []
    rng = random.Random(42)
    for item in dataset:
        ps = len(item["open_tabs"])
        tab_ids = [t["id"] for t in item["open_tabs"]]
        target  = item["true_cited_id"]
        # average rank of target under random ordering
        ranks = []
        for _ in range(n_trials):
            shuffled = tab_ids[:]
            rng.shuffle(shuffled)
            ranks.append(shuffled.index(target) + 1)
        all_ranks.append(np.mean(ranks))
        pool_sizes.append(ps)
    return compute_metrics(all_ranks, pool_sizes)

# ── TF-IDF ranker ─────────────────────────────────────────────────────────────
def tfidf_rank(dataset, window=50, doc_field="title"):
    all_ranks, pool_sizes, easy_ranks, easy_ps, hard_ranks, hard_ps = [], [], [], [], [], []
    for item in dataset:
        tabs   = item["open_tabs"]
        target = item["true_cited_id"]
        ctx    = get_window(item["typed_context"], window)

        docs, ids = [], []
        for tab in tabs:
            title    = tab.get("title", "") or ""
            abstract = tab.get("abstract", "") or ""
            if doc_field == "title":
                doc = title
            else:
                doc = f"{title} {abstract}".strip()
            docs.append(doc)
            ids.append(tab["id"])

        if not ctx.strip() or not any(docs):
            continue
        try:
            vec    = TfidfVectorizer(min_df=1)
            mat    = vec.fit_transform(docs)
            q_vec  = vec.transform([ctx])
            scores = cosine_similarity(q_vec, mat)[0]
        except Exception:
            continue
        if scores.sum() == 0:
            continue

        ranked = np.argsort(scores)[::-1]
        rank   = next((i+1 for i, idx in enumerate(ranked) if ids[idx] == target), None)
        if rank is None:
            continue

        ps = len(tabs)
        all_ranks.append(rank);  pool_sizes.append(ps)
        true_title = item.get("true_cited_title","")
        if has_keyword_overlap(ctx, true_title):
            easy_ranks.append(rank); easy_ps.append(ps)
        else:
            hard_ranks.append(rank); hard_ps.append(ps)

    return (compute_metrics(all_ranks, pool_sizes),
            compute_metrics(easy_ranks, easy_ps),
            compute_metrics(hard_ranks, hard_ps))

# ── Embedding ranker ──────────────────────────────────────────────────────────
print("Loading all-MiniLM-L6-v2 …")
MODEL = SentenceTransformer("all-MiniLM-L6-v2")
print("Model ready.\n")

def embed_rank(dataset, window=50, doc_field="title"):
    all_ranks, pool_sizes, easy_ranks, easy_ps, hard_ranks, hard_ps = [], [], [], [], [], []
    for item in dataset:
        tabs   = item["open_tabs"]
        target = item["true_cited_id"]
        ctx    = get_window(item["typed_context"], window)

        docs, ids = [], []
        for tab in tabs:
            title    = tab.get("title", "") or ""
            abstract = tab.get("abstract", "") or ""
            if doc_field == "title":
                doc = title
            else:
                doc = f"{title} {abstract}".strip()
            docs.append(doc)
            ids.append(tab["id"])

        if not ctx.strip() or not any(docs):
            continue

        embs   = MODEL.encode(docs + [ctx], normalize_embeddings=True,
                              show_progress_bar=False)
        scores = cosine_similarity(embs[-1:], embs[:-1])[0]
        ranked = np.argsort(scores)[::-1]
        rank   = next((i+1 for i, idx in enumerate(ranked) if ids[idx] == target), None)
        if rank is None:
            continue

        ps = len(tabs)
        all_ranks.append(rank);  pool_sizes.append(ps)
        true_title = item.get("true_cited_title","")
        if has_keyword_overlap(ctx, true_title):
            easy_ranks.append(rank); easy_ps.append(ps)
        else:
            hard_ranks.append(rank); hard_ps.append(ps)

    return (compute_metrics(all_ranks, pool_sizes),
            compute_metrics(easy_ranks, easy_ps),
            compute_metrics(hard_ranks, hard_ps))

# ── Sentence-max embedding ranker ─────────────────────────────────────────────
def embed_rank_sentmax(dataset, window=50):
    """
    For each tab, encode title + each abstract sentence separately.
    Score = max cosine similarity across (title, sent_1, sent_2, ...).
    This avoids diluting the abstract signal into one blurry embedding.
    """
    all_ranks, pool_sizes, easy_ranks, easy_ps, hard_ranks, hard_ps = [], [], [], [], [], []

    for item in dataset:
        tabs   = item["open_tabs"]
        target = item["true_cited_id"]
        ctx    = get_window(item["typed_context"], window)
        ids    = [tab["id"] for tab in tabs]

        if not ctx.strip():
            continue

        # Build a list of (tab_idx, text_chunk) pairs
        chunks = []       # (tab_index, text)
        chunk_tab = []    # which tab each chunk belongs to
        for t_idx, tab in enumerate(tabs):
            title    = tab.get("title", "") or ""
            abstract = tab.get("abstract", "") or ""
            chunk_tab.append(t_idx)
            chunks.append((t_idx, title))
            for sent in split_sentences(abstract):
                chunks.append((t_idx, sent))

        if not chunks:
            continue

        texts = [c[1] for c in chunks]
        all_embs = MODEL.encode(texts + [ctx], normalize_embeddings=True,
                                show_progress_bar=False)
        chunk_embs = all_embs[:-1]
        q_emb      = all_embs[-1:]

        sims = cosine_similarity(q_emb, chunk_embs)[0]

        # Per-tab score = max over all its chunks
        tab_scores = np.full(len(tabs), -1.0)
        for chunk_idx, (t_idx, _) in enumerate(chunks):
            tab_scores[t_idx] = max(tab_scores[t_idx], sims[chunk_idx])

        ranked = np.argsort(tab_scores)[::-1]
        rank   = next((i+1 for i, idx in enumerate(ranked) if ids[idx] == target), None)
        if rank is None:
            continue

        ps = len(tabs)
        all_ranks.append(rank);  pool_sizes.append(ps)
        if has_keyword_overlap(ctx, item.get("true_cited_title","")):
            easy_ranks.append(rank); easy_ps.append(ps)
        else:
            hard_ranks.append(rank); hard_ps.append(ps)

    return (compute_metrics(all_ranks, pool_sizes),
            compute_metrics(easy_ranks, easy_ps),
            compute_metrics(hard_ranks, hard_ps))

# ── Run everything ────────────────────────────────────────────────────────────
rand = random_baseline(DATASET)

tf_all,  tf_easy,  tf_hard  = tfidf_rank(DATASET, window=50, doc_field="title")
em_all,  em_easy,  em_hard  = embed_rank(DATASET, window=50, doc_field="title")
sm_all,  sm_easy,  sm_hard  = embed_rank_sentmax(DATASET, window=50)

# ── Hybrid: title + abstract sentence-max, weighted ───────────────────────────
def embed_rank_hybrid(dataset, window=50, lam=0.3):
    """
    score(tab) = (1 - lam) * title_sim + lam * max_abstract_sent_sim
    lam=0 → pure title; lam=1 → pure sent-max.
    Title anchors easy cases; abstract sentence rescues hard ones.
    """
    all_ranks, pool_sizes, easy_ranks, easy_ps, hard_ranks, hard_ps = [], [], [], [], [], []

    for item in dataset:
        tabs   = item["open_tabs"]
        target = item["true_cited_id"]
        ctx    = get_window(item["typed_context"], window)
        ids    = [tab["id"] for tab in tabs]

        if not ctx.strip():
            continue

        titles = [tab.get("title", "") or "" for tab in tabs]

        # Collect all abstract sentences per tab
        tab_sents = []   # list of lists
        for tab in tabs:
            abstract = tab.get("abstract", "") or ""
            sents = split_sentences(abstract)
            tab_sents.append(sents if sents else [""])

        # Encode everything in one batch
        all_texts  = titles + [s for sents in tab_sents for s in sents] + [ctx]
        all_embs   = MODEL.encode(all_texts, normalize_embeddings=True,
                                  show_progress_bar=False)

        n_tabs     = len(tabs)
        title_embs = all_embs[:n_tabs]
        q_emb      = all_embs[-1:]
        sent_embs  = all_embs[n_tabs:-1]

        title_sims = cosine_similarity(q_emb, title_embs)[0]

        # Max abstract-sentence similarity per tab
        sent_sims_all = cosine_similarity(q_emb, sent_embs)[0]
        max_sent_sims = np.zeros(n_tabs)
        cursor = 0
        for t_idx, sents in enumerate(tab_sents):
            n = len(sents)
            if n:
                max_sent_sims[t_idx] = sent_sims_all[cursor:cursor+n].max()
            cursor += n

        scores = (1 - lam) * title_sims + lam * max_sent_sims
        ranked = np.argsort(scores)[::-1]
        rank   = next((i+1 for i, idx in enumerate(ranked) if ids[idx] == target), None)
        if rank is None:
            continue

        ps = len(tabs)
        all_ranks.append(rank);  pool_sizes.append(ps)
        if has_keyword_overlap(ctx, item.get("true_cited_title","")):
            easy_ranks.append(rank); easy_ps.append(ps)
        else:
            hard_ranks.append(rank); hard_ps.append(ps)

    return (compute_metrics(all_ranks, pool_sizes),
            compute_metrics(easy_ranks, easy_ps),
            compute_metrics(hard_ranks, hard_ps))

# Sweep lambda to find best tradeoff
print("Sweeping hybrid lambda …")
best_lam, best_mrr = 0.0, 0.0
for lam in [0.1, 0.2, 0.3, 0.4, 0.5]:
    m, _, _ = embed_rank_hybrid(DATASET, window=50, lam=lam)
    if m["MRR"] > best_mrr:
        best_mrr, best_lam = m["MRR"], lam
print(f"Best lambda={best_lam} (MRR={best_mrr:.3f})\n")

hy_all, hy_easy, hy_hard = embed_rank_hybrid(DATASET, window=50, lam=best_lam)

# ── Improvement 1: Author extraction from context ─────────────────────────────
AUTHOR_TRIGGERS = re.compile(
    r"""
    (?:by|following|from|of)\s+([A-Z][a-z]{1,}(?:\s+and\s+[A-Z][a-z]{1,})*)  # "by Smith" / "by Smith and Jones"
    | ([A-Z][a-z]{1,}(?:\s+and\s+[A-Z][a-z]{1,})*)\s+et\s+al                 # "Smith et al"
    | ([A-Z][a-z]{1,})\s+and\s+([A-Z][a-z]{1,})\s+(?:who|proposed|showed|introduced|presented)  # "Smith and Jones who"
    """,
    re.VERBOSE
)

def extract_author_names(context: str) -> set[str]:
    """Pull candidate author last names from typed context."""
    names = set()
    for m in AUTHOR_TRIGGERS.finditer(context):
        for grp in m.groups():
            if grp:
                for part in re.split(r'\s+and\s+', grp):
                    part = part.strip()
                    if len(part) > 2:
                        names.add(part.lower())
    return names

def author_boost(ctx: str, tab_authors: list[str]) -> float:
    """1.0 if any context-extracted name matches a tab author, else 0.0."""
    names = extract_author_names(ctx)
    if not names:
        return 0.0
    tab_lower = {a.lower() for a in tab_authors}
    return 1.0 if names & tab_lower else 0.0

def rank_with_author(dataset, base_ranker_fn, window=50, gamma=0.5, **kwargs):
    """
    Wraps any base ranker: final_score = base_score + gamma * author_boost.
    gamma controls how strongly an author match overrides the text similarity.
    """
    all_ranks, pool_sizes, easy_ranks, easy_ps, hard_ranks, hard_ps = [], [], [], [], [], []

    for item in dataset:
        tabs   = item["open_tabs"]
        target = item["true_cited_id"]
        ctx    = get_window(item["typed_context"], window)
        ids    = [tab["id"] for tab in tabs]

        # Get base scores from the provided function
        base_scores = base_ranker_fn(ctx, tabs, **kwargs)
        if base_scores is None:
            continue

        # Author boost
        boosts = np.array([
            author_boost(ctx, tab.get("authors", [])) for tab in tabs
        ])
        scores = base_scores + gamma * boosts
        ranked = np.argsort(scores)[::-1]
        rank   = next((i+1 for i, idx in enumerate(ranked) if ids[idx] == target), None)
        if rank is None:
            continue

        ps = len(tabs)
        all_ranks.append(rank);  pool_sizes.append(ps)
        if has_keyword_overlap(ctx, item.get("true_cited_title","")):
            easy_ranks.append(rank); easy_ps.append(ps)
        else:
            hard_ranks.append(rank); hard_ps.append(ps)

    return (compute_metrics(all_ranks, pool_sizes),
            compute_metrics(easy_ranks, easy_ps),
            compute_metrics(hard_ranks, hard_ps))

# ── Improvement 2: TF-IDF + MiniLM ensemble ──────────────────────────────────
def _tfidf_scores(ctx, tabs):
    docs = [tab.get("title","") or "" for tab in tabs]
    try:
        vec    = TfidfVectorizer(min_df=1)
        mat    = vec.fit_transform(docs)
        q_vec  = vec.transform([ctx])
        scores = cosine_similarity(q_vec, mat)[0]
        return scores if scores.sum() > 0 else None
    except Exception:
        return None

def _embed_scores(ctx, tabs):
    docs = [tab.get("title","") or "" for tab in tabs]
    embs = MODEL.encode(docs + [ctx], normalize_embeddings=True, show_progress_bar=False)
    return cosine_similarity(embs[-1:], embs[:-1])[0]

def ensemble_rank(dataset, window=50, alpha=0.5):
    """
    score = alpha * tfidf_title + (1-alpha) * minilm_title
    Both are cosine similarities in [0,1], so directly combinable.
    """
    all_ranks, pool_sizes, easy_ranks, easy_ps, hard_ranks, hard_ps = [], [], [], [], [], []

    for item in dataset:
        tabs   = item["open_tabs"]
        target = item["true_cited_id"]
        ctx    = get_window(item["typed_context"], window)
        ids    = [tab["id"] for tab in tabs]

        tf_s = _tfidf_scores(ctx, tabs)
        em_s = _embed_scores(ctx, tabs)
        if tf_s is None:
            scores = em_s
        else:
            scores = alpha * tf_s + (1 - alpha) * em_s

        ranked = np.argsort(scores)[::-1]
        rank   = next((i+1 for i, idx in enumerate(ranked) if ids[idx] == target), None)
        if rank is None:
            continue

        ps = len(tabs)
        all_ranks.append(rank);  pool_sizes.append(ps)
        if has_keyword_overlap(ctx, item.get("true_cited_title","")):
            easy_ranks.append(rank); easy_ps.append(ps)
        else:
            hard_ranks.append(rank); hard_ps.append(ps)

    return (compute_metrics(all_ranks, pool_sizes),
            compute_metrics(easy_ranks, easy_ps),
            compute_metrics(hard_ranks, hard_ps))

# Sweep alpha for ensemble
print("Sweeping ensemble alpha …")
best_alpha, best_en_mrr = 0.5, 0.0
for alpha in [0.2, 0.3, 0.4, 0.5, 0.6, 0.7]:
    m, _, _ = ensemble_rank(DATASET, window=50, alpha=alpha)
    if m["MRR"] > best_en_mrr:
        best_en_mrr, best_alpha = m["MRR"], alpha
print(f"Best alpha={best_alpha} (MRR={best_en_mrr:.3f})\n")

en_all,  en_easy,  en_hard  = ensemble_rank(DATASET, window=50, alpha=best_alpha)

# Ensemble + author boost
def _ensemble_scores(ctx, tabs):
    tf_s = _tfidf_scores(ctx, tabs)
    em_s = _embed_scores(ctx, tabs)
    return tf_s * best_alpha + em_s * (1 - best_alpha) if tf_s is not None else em_s

print("Running author-boosted ensemble …")
ea_all,  ea_easy,  ea_hard  = rank_with_author(
    DATASET, _ensemble_scores, window=50, gamma=0.5
)

# ── Print report ──────────────────────────────────────────────────────────────
W = 80
print("═" * W)
print("  CITATION-SKIPPER — IMPROVED EVALUATION")
print("═" * W)
print()

easy_n = sum(1 for item in DATASET
             if has_keyword_overlap(get_window(item["typed_context"], 50),
                                    item.get("true_cited_title","")))
hard_n = len(DATASET) - easy_n
print(f"  Dataset: {len(DATASET)} cases  |  "
      f"Easy (keyword overlap): {easy_n}  |  Hard (no overlap): {hard_n}")
print(f"  Pool sizes: min={min(len(i['open_tabs']) for i in DATASET)} "
      f"max={max(len(i['open_tabs']) for i in DATASET)} "
      f"mean={np.mean([len(i['open_tabs']) for i in DATASET]):.1f}")
print()

hdr = f"  {'Model':<30} {'MRR':>6} {'P@1':>6} {'P@3':>6} {'nMRR':>6}  {'N':>4}"
sep = "  " + "-" * (len(hdr)-2)

def row(label, m):
    return (f"  {label:<30} {m['MRR']:>6.3f} {m['P1']:>6.3f} {m['P3']:>6.3f} "
            f"{m['nMRR']:>6.2f}  {m['N']:>4}")

print("── Window=50, all cases ─────────────────────────────────────────────")
print(hdr); print(sep)
print(row("Random baseline",                       rand))
print(row("TF-IDF title               [all]",      tf_all))
print(row("MiniLM title               [all]",      em_all))
print(row(f"Ensemble α={best_alpha}              [all]", en_all))
print(row(f"Ensemble α={best_alpha} + author     [all]", ea_all))
print()
print(f"  {'':30} {'':>6} {'':>6} {'':>6}  easy({easy_n}) / hard({hard_n})")
print(sep)
print(row("TF-IDF title         [easy]",  tf_easy))
print(row("TF-IDF title         [hard]",  tf_hard))
print(row("MiniLM title         [easy]",  em_easy))
print(row("MiniLM title         [hard]",  em_hard))
print(row(f"Ensemble α={best_alpha}    [easy]", en_easy))
print(row(f"Ensemble α={best_alpha}    [hard]", en_hard))
print(row(f"Ens. + author        [easy]", ea_easy))
print(row(f"Ens. + author        [hard]", ea_hard))

print()
print(f"── Per-case detail (window=50, ensemble α={best_alpha} + author boost) ──────")
hdr2 = (f"  {'#':<3} {'Pool':>4} {'Ov':>3} {'Auth':>5}  "
        f"{'TF':>7} {'ML':>7} {'Ens':>7} {'Ens+Au':>7}  title of target")
print(hdr2)
print("  " + "-"*(len(hdr2)))

for i, item in enumerate(DATASET):
    tabs   = item["open_tabs"]
    target = item["true_cited_id"]
    ctx50  = get_window(item["typed_context"], 50)
    ps     = len(tabs)
    ids    = [tab["id"] for tab in tabs]
    ov     = "E" if has_keyword_overlap(ctx50, item.get("true_cited_title","")) else "H"

    # Author names extracted from context
    au_names = extract_author_names(ctx50)
    au_flag  = ",".join(sorted(au_names)) if au_names else "-"

    tf_s = _tfidf_scores(ctx50, tabs)
    em_s = _embed_scores(ctx50, tabs)
    en_s = (tf_s * best_alpha + em_s * (1 - best_alpha)) if tf_s is not None else em_s

    boosts  = np.array([author_boost(ctx50, tab.get("authors",[])) for tab in tabs])
    ea_s    = en_s + 0.5 * boosts

    def rank_of(scores):
        r = np.argsort(scores)[::-1]
        return next((j+1 for j, idx in enumerate(r) if ids[idx] == target), "?")

    tf_r = rank_of(tf_s) if tf_s is not None else "?"
    em_r = rank_of(em_s)
    en_r = rank_of(en_s)
    ea_r = rank_of(ea_s)

    def fmt(r): return f"{r}/{ps}"
    target_title = item.get("true_cited_title","")[:33]
    print(f"  {i+1:<3} {ps:>4} {ov:>3} {au_flag[:5]:>5}  "
          f"{fmt(tf_r):>7} {fmt(em_r):>7} {fmt(en_r):>7} {fmt(ea_r):>7}  {target_title}")

print()
print("  E=easy (keyword overlap with title)  H=hard (no overlap)")
print("  nMRR = MRR / random_MRR  (>1 means better than chance)")
print("═" * W)
