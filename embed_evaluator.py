"""
embed_evaluator.py
------------------
Citation recommendation using sentence embeddings (all-MiniLM-L6-v2, ~22MB).
Runs the same grid as evaluator.py and prints a side-by-side comparison.

The model encodes each tab's (Title + Abstract) once per paper, then encodes
the context window at query time — exactly what the browser extension would do.
"""

import json, string
import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
import nltk
from nltk.corpus import stopwords
from nltk.stem import PorterStemmer

# ── NLTK setup ────────────────────────────────────────────────────────────────
for resource in ["stopwords"]:
    try:
        nltk.data.find(f"corpora/{resource}")
    except LookupError:
        nltk.download(resource, quiet=True)

STEMMER = PorterStemmer()
STOP_EN = set(stopwords.words("english"))

print("Loading all-MiniLM-L6-v2 …")
MODEL = SentenceTransformer("all-MiniLM-L6-v2")
print("Model ready.\n")


# ── Helpers ───────────────────────────────────────────────────────────────────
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
def run_embed_experiment(dataset, window, do_preprocess, doc_field="title_abstract"):
    mrr_sum, p1, p3, n = 0.0, 0, 0, 0
    failures = []

    for item in dataset:
        target_id = item["true_cited_id"]
        tabs       = item["open_tabs"]

        # Build documents
        docs, doc_ids = [], []
        for tab in tabs:
            title    = tab.get("title", "") or ""
            abstract = tab.get("abstract", "") or ""
            full_txt = tab.get("full_text", "") or ""

            if doc_field == "title":
                doc_text = title
            elif doc_field == "title_abstract":
                doc_text = f"{title} {abstract}".strip()
            else:  # full_text
                doc_text = f"{title} {full_txt}".strip() if full_txt else f"{title} {abstract}".strip()

            doc_text = preprocess(doc_text, do_preprocess)
            docs.append(doc_text)
            doc_ids.append(tab["id"])

        ctx   = get_context_window(item["typed_context"], window)
        query = preprocess(ctx, do_preprocess)

        if not query.strip() or not any(docs):
            continue

        # Encode with the model
        all_texts  = docs + [query]
        embeddings = MODEL.encode(all_texts, show_progress_bar=False,
                                  normalize_embeddings=True)
        doc_embs   = embeddings[:-1]
        q_emb      = embeddings[-1:] 

        scores = cosine_similarity(q_emb, doc_embs)[0]
        ranked = np.argsort(scores)[::-1]

        rank = None
        for i, idx in enumerate(ranked):
            if doc_ids[idx] == target_id:
                rank = i + 1
                break

        if rank is None:
            continue

        mrr_sum += 1.0 / rank
        if rank == 1: p1 += 1
        if rank <= 3: p3 += 1
        n += 1

        if rank > 3 and len(failures) < 5:
            failures.append({
                "paper":            item.get("paper", ""),
                "typed_context":    item["typed_context"][:120],
                "true_title":       item.get("true_cited_title", "")[:80],
                "predicted_title":  (tabs[ranked[0]].get("title") or "")[:80],
                "rank":             rank,
                "pool_size":        len(tabs),
            })

    if n == 0:
        return {"MRR": 0, "P@1": 0, "P@3": 0, "N": 0}, failures
    return {
        "MRR": round(mrr_sum / n, 4),
        "P@1": round(p1 / n, 4),
        "P@3": round(p3 / n, 4),
        "N":   n,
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
    sep    = "-" * len(header)
    print("═" * len(header))
    print("  EMBEDDING MODEL: all-MiniLM-L6-v2")
    print("═" * len(header))
    print(header)
    print(sep)

    for w in WINDOWS:
        for p in PREPROCESS_OPTS:
            for d in DOC_FIELDS:
                res, fails = run_embed_experiment(
                    dataset, window=w, do_preprocess=p, doc_field=d
                )
                all_failures.extend(fails)
                w_str = str(w) if w is not None else "All"
                print(f"{w_str:<8} {str(p):<9} {d:<16} "
                      f"{res['MRR']:>6.3f} {res['P@1']:>6.3f} {res['P@3']:>6.3f} {res['N']:>4}")
                rows.append({
                    "Model": "MiniLM",
                    "Window": w_str, "Preprocess": p,
                    "DocField": d, **res
                })

    df = pd.DataFrame(rows)
    df.to_csv("results_embed.csv", index=False)
    print("\n✓ Saved results_embed.csv")

    # ── Side-by-side best configs ─────────────────────────────────────────────
    try:
        tfidf_df = pd.read_csv("results.csv")
        tfidf_df["Model"] = "TF-IDF"
        combined = pd.concat([tfidf_df, df], ignore_index=True)
        cols = ["Model","Window","Preprocess","DocField","MRR","P@1","P@3","N"]
        best = (combined.sort_values("MRR", ascending=False)
                        .groupby("Model").head(3)[cols])
        print("\n── Top 3 configs per model ────────────────────────────────")
        print(best.to_string(index=False))
        combined.to_csv("results_all.csv", index=False)
        print("\n✓ Saved results_all.csv (combined)")
    except (FileNotFoundError, KeyError):
        pass

    if all_failures:
        print("\n── Sample Failure Cases (embedding model) ─────────────────")
        seen = set()
        for f in all_failures:
            key = f["typed_context"][:40]
            if key in seen: continue
            seen.add(key)
            print(f"\n  Paper:     {f['paper']}")
            print(f"  Context:   ...{f['typed_context'][-80:]}")
            print(f"  True:      {f['true_title']}")
            print(f"  Predicted: {f['predicted_title']}")
            print(f"  Rank: {f['rank']} / {f['pool_size']}")
