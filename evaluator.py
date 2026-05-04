"""
evaluator.py
------------
Runs a grid of TF-IDF citation recommendation experiments over dataset.json.

Grid:
  - Context window sizes: last 5, 10, 20, 50 words, or the full typed context
  - Preprocessing: raw vs. lowercase + stopword removal + Porter stemming
  - Tab field:  Title only  vs.  Title + Abstract

Metrics per configuration:
  - P@1  (Precision@1 / accuracy)
  - P@3  (Precision@3)
  - MRR  (Mean Reciprocal Rank)
"""

import json, string
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import nltk
from nltk.corpus import stopwords
from nltk.stem import PorterStemmer

# ── NLTK setup ────────────────────────────────────────────────────────────────
for resource in ["stopwords", "punkt"]:
    try:
        nltk.data.find(f"corpora/{resource}")
    except LookupError:
        nltk.download(resource, quiet=True)

STEMMER = PorterStemmer()
STOP_EN = set(stopwords.words("english"))

# ── Text helpers ──────────────────────────────────────────────────────────────
def preprocess(text: str, do_preprocess: bool) -> str:
    if not do_preprocess:
        return text
    text = text.lower().translate(str.maketrans("", "", string.punctuation))
    tokens = [STEMMER.stem(w) for w in text.split() if w not in STOP_EN]
    return " ".join(tokens)

def get_context_window(typed_context: str, window) -> str:
    words = typed_context.split()
    if window is None:
        return typed_context
    return " ".join(words[-window:])

# ── Core experiment ───────────────────────────────────────────────────────────
def run_experiment(dataset, window, do_preprocess, doc_field="title_abstract"):
    """
    doc_field options:
      'title'          - title only
      'title_abstract' - title + abstract
      'full_text'      - title + full PDF text (when available; fallback to abstract)
    """
    metrics = {"mrr": 0.0, "p1": 0, "p3": 0, "n": 0}
    failures = []

    for item in dataset:
        target_id = item["true_cited_id"]
        tabs       = item["open_tabs"]

        # --- Build document corpus (one doc per tab) ---
        docs, doc_ids = [], []
        for tab in tabs:
            title    = tab.get("title", "") or ""
            abstract = tab.get("abstract", "") or ""
            full_txt = tab.get("full_text", "") or ""

            if doc_field == "title":
                doc_text = title
            elif doc_field == "title_abstract":
                doc_text = f"{title} {abstract}".strip()
            else:  # full_text: use full PDF text if available, else fall back
                doc_text = f"{title} {full_txt}".strip() if full_txt else f"{title} {abstract}".strip()

            doc_text = preprocess(doc_text, do_preprocess)
            docs.append(doc_text)
            doc_ids.append(tab["id"])

        # --- Build query ---
        ctx = get_context_window(item["typed_context"], window)
        query = preprocess(ctx, do_preprocess)

        if not query.strip() or not any(docs):
            continue

        try:
            vec = TfidfVectorizer(min_df=1)
            mat = vec.fit_transform(docs)
            q_vec = vec.transform([query])
            scores = cosine_similarity(q_vec, mat)[0]
        except Exception:
            continue

        if scores.sum() == 0:
            continue

        ranked = np.argsort(scores)[::-1]
        rank = None
        for i, idx in enumerate(ranked):
            if doc_ids[idx] == target_id:
                rank = i + 1
                break

        if rank is None:
            continue

        metrics["mrr"] += 1.0 / rank
        if rank == 1: metrics["p1"] += 1
        if rank <= 3: metrics["p3"] += 1
        metrics["n"]  += 1

        if rank > 3 and len(failures) < 5:
            failures.append({
                "paper": item.get("paper", ""),
                "typed_context": item["typed_context"][:120],
                "true_title":    item.get("true_cited_title", "")[:80],
                "predicted_title": docs[ranked[0]][:80],
                "rank": rank,
                "pool_size": len(tabs),
            })

    n = metrics["n"]
    if n == 0:
        return {"MRR": 0, "P@1": 0, "P@3": 0, "N": 0}, failures
    return {
        "MRR":  round(metrics["mrr"] / n, 4),
        "P@1":  round(metrics["p1"]  / n, 4),
        "P@3":  round(metrics["p3"]  / n, 4),
        "N":    n,
    }, failures

# ── Grid ──────────────────────────────────────────────────────────────────────
WINDOWS         = [5, 10, 20, 50, None]
PREPROCESS_OPTS = [False, True]
DOC_FIELDS      = ["title", "title_abstract", "full_text"]

if __name__ == "__main__":
    with open("dataset.json") as f:
        dataset = json.load(f)
    print(f"Loaded {len(dataset)} test cases.\n")

    rows, all_failures = [], []

    header = f"{'Window':<8} {'Preproc':<9} {'DocField':<16} {'MRR':>6} {'P@1':>6} {'P@3':>6} {'N':>4}"
    print(header)
    print("-" * len(header))

    for w in WINDOWS:
        for p in PREPROCESS_OPTS:
            for d in DOC_FIELDS:
                res, fails = run_experiment(dataset, window=w, do_preprocess=p, doc_field=d)
                all_failures.extend(fails)
                w_str = str(w) if w is not None else "All"
                print(f"{w_str:<8} {str(p):<9} {d:<16} {res['MRR']:>6.3f} {res['P@1']:>6.3f} {res['P@3']:>6.3f} {res['N']:>4}")
                rows.append({"Window": w_str, "Preprocess": p, "DocField": d, **res})

    df = pd.DataFrame(rows)
    df.to_csv("results.csv", index=False)
    print("\n✓ Saved results.csv")

    # Print a few failure cases
    if all_failures:
        print("\n── Sample Failure Cases ──────────────────────────")
        seen = set()
        for f in all_failures:
            key = f["typed_context"][:40]
            if key in seen: continue
            seen.add(key)
            print(f"\n  Paper: {f['paper']}")
            print(f"  Context: ...{f['typed_context'][-80:]}")
            print(f"  True:      {f['true_title']}")
            print(f"  Predicted: {f['predicted_title']}")
            print(f"  Rank: {f['rank']} / {f['pool_size']}")
