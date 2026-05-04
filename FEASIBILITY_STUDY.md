# Citation-Skipper: Feasibility Study Results

This document summarizes the findings from the feasibility study for the Citation-Skipper browser extension.

## 📁 File Directory

| File | Description |
| :--- | :--- |
| **Data Pipeline** | |
| `build_dataset.py` | Core script that fetches reference pools via OpenAlex API and pairs them with curated citation contexts. |
| `fetch_full_text.py` | Enriches the dataset by downloading and extracting text from PDFs using PyMuPDF (fitz) block extraction. |
| `data_pipeline.py` | (Legacy) Early experimental script for SciCite dataset extraction. |
| **Evaluators** | |
| `evaluator.py` | TF-IDF based recommendation engine and grid search logic. |
| `embed_evaluator.py` | Semantic search engine using the `all-MiniLM-L6-v2` model (embedding-based). |
| `print_report.py` | Utility to combine results from both evaluators and print a formatted side-by-side comparison. |
| **Verification & Testing** | |
| `verify_dataset.py` | Audit tool to check for broken formatting, missing abstracts, and data integrity in `dataset.json`. |
| `test_pdf_parsing_blocks.py`| Diagnostic tool for testing PyMuPDF's handling of multi-column PDF layouts. |
| **Data & Cache** | |
| `dataset.json` | The final 19-case test suite including context, reference pools, and full texts. |
| `openalex_cache.json` | API cache to avoid redundant network calls to OpenAlex. |
| `pdf_cache/` | Local storage for downloaded research PDFs. |
| `text_cache/` | Local storage for extracted, cleaned full-text files. |

---

## 📊 Final Findings

We tested 60 unique configurations across two recommendation models (**TF-IDF** and **MiniLM**) to determine if the "silent pre-load" citation extension concept is technically feasible.

### 1. Model Performance
Both models are highly viable. **MiniLM (Semantic)** provides the best "out of the box" accuracy, while **TF-IDF (Heuristic)** is surprisingly competitive when given full text.

*   **Best Top-1 Accuracy:** **37%** (MiniLM, Title-only)
*   **Best Top-3 Accuracy:** **58%** (TF-IDF, Full Text)
*   **Best Overall MRR:** **0.515** (MiniLM, Title-only)

### 2. Full-Text Extraction (The "Multi-Column" Fix)
Initial tests failed on full text because standard PDF parsers mashed columns together (creating garbage tokens like `downstreamtask`). Switching to **PyMuPDF block extraction** fixed this, significantly boosting TF-IDF's performance.

### 3. Key Insight: Titles are High Signal
Despite the fix to full-text extraction, **matching against Titles alone still provides the highest Top-1 precision for semantic models.** 
> [!TIP]
> This is great for the extension: scraping just the `<title>` of open tabs is far lighter and safer than downloading and parsing full PDFs.

### 4. Context Window Sensitivity
A context window of **20-50 words** is the "sweet spot." Attempting to recommend based on only 5-10 words results in high noise and poor rankings.

---

## 🚀 How to Run the Pipeline

1. **Rebuild Dataset:**
   `python build_dataset.py`
2. **Fetch Full Texts:**
   `python fetch_full_text.py`
3. **Run Evaluation:**
   `python evaluator.py`
   `python embed_evaluator.py`
4. **View Summary:**
   `python print_report.py`


## 📈 Full Performance Metrics (Grid Search)

| Window   | Preproc   | Field          |    MRR |    P@1 |    P@3 |   N | Model   |
|:---------|:----------|:---------------|-------:|-------:|-------:|----:|:--------|
| 5        | False     | full_text      | 0.2431 | 0.1053 | 0.2105 |  19 | MiniLM  |
| 5        | False     | title          | 0.2984 | 0.1053 | 0.3684 |  19 | MiniLM  |
| 5        | False     | title_abstract | 0.2288 | 0.1053 | 0.1579 |  19 | MiniLM  |
| 5        | True      | full_text      | 0.2728 | 0.1053 | 0.3158 |  19 | MiniLM  |
| 5        | True      | title          | 0.3119 | 0.1579 | 0.3158 |  19 | MiniLM  |
| 5        | True      | title_abstract | 0.2911 | 0.1053 | 0.3684 |  19 | MiniLM  |
| 10       | False     | full_text      | 0.286  | 0.1579 | 0.3158 |  19 | MiniLM  |
| 10       | False     | title          | 0.2781 | 0.1053 | 0.3158 |  19 | MiniLM  |
| 10       | False     | title_abstract | 0.2634 | 0.1053 | 0.3158 |  19 | MiniLM  |
| 10       | True      | full_text      | 0.2801 | 0.1579 | 0.2632 |  19 | MiniLM  |
| 10       | True      | title          | 0.2435 | 0.0526 | 0.3158 |  19 | MiniLM  |
| 10       | True      | title_abstract | 0.2785 | 0.1579 | 0.2632 |  19 | MiniLM  |
| 20       | False     | full_text      | 0.3544 | 0.2105 | 0.3158 |  19 | MiniLM  |
| 20       | False     | title          | 0.3409 | 0.2105 | 0.3158 |  19 | MiniLM  |
| 20       | False     | title_abstract | 0.3567 | 0.2105 | 0.3684 |  19 | MiniLM  |
| 20       | True      | full_text      | 0.3019 | 0.1579 | 0.3158 |  19 | MiniLM  |
| 20       | True      | title          | 0.2658 | 0.1053 | 0.3158 |  19 | MiniLM  |
| 20       | True      | title_abstract | 0.3312 | 0.2105 | 0.3158 |  19 | MiniLM  |
| 50       | False     | full_text      | 0.4352 | 0.2632 | 0.4737 |  19 | MiniLM  |
| 50       | False     | title          | 0.5148 | 0.3684 | 0.5263 |  19 | MiniLM  |
| 50       | False     | title_abstract | 0.4175 | 0.2632 | 0.4737 |  19 | MiniLM  |
| 50       | True      | full_text      | 0.4074 | 0.2105 | 0.4737 |  19 | MiniLM  |
| 50       | True      | title          | 0.4171 | 0.2632 | 0.4737 |  19 | MiniLM  |
| 50       | True      | title_abstract | 0.4179 | 0.2632 | 0.5263 |  19 | MiniLM  |
| All      | False     | full_text      | 0.4233 | 0.2632 | 0.4211 |  19 | MiniLM  |
| All      | False     | title          | 0.5148 | 0.3684 | 0.5263 |  19 | MiniLM  |
| All      | False     | title_abstract | 0.406  | 0.2632 | 0.4211 |  19 | MiniLM  |
| All      | True      | full_text      | 0.3995 | 0.2105 | 0.4211 |  19 | MiniLM  |
| All      | True      | title          | 0.3943 | 0.2632 | 0.4211 |  19 | MiniLM  |
| All      | True      | title_abstract | 0.4101 | 0.2632 | 0.4737 |  19 | MiniLM  |
| 5        | False     | full_text      | 0.2395 | 0.1053 | 0.2105 |  19 | TF-IDF  |
| 5        | False     | title          | 0.2186 | 0.125  | 0.125  |  16 | TF-IDF  |
| 5        | False     | title_abstract | 0.2264 | 0.1053 | 0.1579 |  19 | TF-IDF  |
| 5        | True      | full_text      | 0.3094 | 0.1579 | 0.3158 |  19 | TF-IDF  |
| 5        | True      | title          | 0.3878 | 0.2    | 0.5    |  10 | TF-IDF  |
| 5        | True      | title_abstract | 0.2802 | 0.1667 | 0.2778 |  18 | TF-IDF  |
| 10       | False     | full_text      | 0.337  | 0.2632 | 0.2632 |  19 | TF-IDF  |
| 10       | False     | title          | 0.2551 | 0.1579 | 0.2105 |  19 | TF-IDF  |
| 10       | False     | title_abstract | 0.2475 | 0.1053 | 0.2632 |  19 | TF-IDF  |
| 10       | True      | full_text      | 0.3304 | 0.2105 | 0.3158 |  19 | TF-IDF  |
| 10       | True      | title          | 0.2699 | 0.0667 | 0.3333 |  15 | TF-IDF  |
| 10       | True      | title_abstract | 0.2755 | 0.1579 | 0.2632 |  19 | TF-IDF  |
| 20       | False     | full_text      | 0.382  | 0.2632 | 0.3158 |  19 | TF-IDF  |
| 20       | False     | title          | 0.4031 | 0.3158 | 0.4211 |  19 | TF-IDF  |
| 20       | False     | title_abstract | 0.3686 | 0.2105 | 0.4737 |  19 | TF-IDF  |
| 20       | True      | full_text      | 0.4044 | 0.2632 | 0.4737 |  19 | TF-IDF  |
| 20       | True      | title          | 0.342  | 0.2105 | 0.3684 |  19 | TF-IDF  |
| 20       | True      | title_abstract | 0.3625 | 0.2105 | 0.4211 |  19 | TF-IDF  |
| 50       | False     | full_text      | 0.4008 | 0.2632 | 0.4737 |  19 | TF-IDF  |
| 50       | False     | title          | 0.4449 | 0.2632 | 0.5789 |  19 | TF-IDF  |
| 50       | False     | title_abstract | 0.44   | 0.2632 | 0.4737 |  19 | TF-IDF  |
| 50       | True      | full_text      | 0.4884 | 0.3158 | 0.5789 |  19 | TF-IDF  |
| 50       | True      | title          | 0.4621 | 0.3158 | 0.5263 |  19 | TF-IDF  |
| 50       | True      | title_abstract | 0.392  | 0.1579 | 0.5263 |  19 | TF-IDF  |
| All      | False     | full_text      | 0.3952 | 0.2632 | 0.4211 |  19 | TF-IDF  |
| All      | False     | title          | 0.4361 | 0.2632 | 0.5789 |  19 | TF-IDF  |
| All      | False     | title_abstract | 0.4323 | 0.2632 | 0.4737 |  19 | TF-IDF  |
| All      | True      | full_text      | 0.4854 | 0.3158 | 0.5789 |  19 | TF-IDF  |
| All      | True      | title          | 0.4621 | 0.3158 | 0.5263 |  19 | TF-IDF  |
| All      | True      | title_abstract | 0.3864 | 0.1579 | 0.5263 |  19 | TF-IDF  |
