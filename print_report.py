"""
print_report.py — prints a clean side-by-side summary report to stdout
"""
import pandas as pd

tfidf = pd.read_csv("results.csv")
embed = pd.read_csv("results_embed.csv")
tfidf["Model"] = "TF-IDF"
embed["Model"] = "MiniLM"

combined = pd.concat([tfidf, embed], ignore_index=True)
combined["Window"] = pd.Categorical(combined["Window"],
    categories=["5","10","20","50","All"], ordered=True)
combined = combined.sort_values(["Window","Preprocess","DocField"])

print("\n═══════════════════════════════════════════════════════════════════")
print("  CITATION-SKIPPER FEASIBILITY RESULTS")
print("═══════════════════════════════════════════════════════════════════")

for (w, p, d), grp in combined.groupby(["Window","Preprocess","DocField"], sort=False):
    row = grp.set_index("Model")
    tf  = row.loc["TF-IDF"]  if "TF-IDF" in row.index else None
    em  = row.loc["MiniLM"]  if "MiniLM"  in row.index else None
    label = f"W={str(w):>3} | Preproc={str(p):>5} | Doc={str(d):>14}"
    tf_s  = f"TF-IDF  MRR={tf['MRR']:.3f}  P@1={tf['P@1']:.2f}  P@3={tf['P@3']:.2f}" if tf is not None else ""
    em_s  = f"MiniLM  MRR={em['MRR']:.3f}  P@1={em['P@1']:.2f}  P@3={em['P@3']:.2f}" if em is not None else ""
    print(f"  {label}")
    print(f"    {tf_s}   |   {em_s}")

print()
print("── Best configuration per model ─────────────────────────────────")
for model in ["TF-IDF","MiniLM"]:
    best = combined[combined["Model"]==model].sort_values("MRR",ascending=False).iloc[0]
    print(f"  {model:<8}  Window={best['Window']:<4}  Preproc={str(best['Preprocess']):<5}  "
          f"Doc={str(best['DocField']):<14}  "
          f"MRR={best['MRR']:.3f}  P@1={best['P@1']:.2f}  P@3={best['P@3']:.2f}")
