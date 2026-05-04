"""
fetch_full_text.py
------------------
Enriches dataset.json with full_text for each open_tab that has a pdf_url.
Downloads PDFs, extracts text with pdfplumber, and writes back to dataset.json.

PDFs are cached locally in ./pdf_cache/ to avoid re-downloading.
Full-text results are stored in ./text_cache/ as .txt files.

Run AFTER build_dataset.py.
"""

import json, os, re, time, hashlib
import requests
import fitz  # PyMuPDF

PDF_DIR  = "pdf_cache"
TEXT_DIR = "text_cache"
os.makedirs(PDF_DIR,  exist_ok=True)
os.makedirs(TEXT_DIR, exist_ok=True)

HEADERS = {
    "User-Agent": "CitationSkipper-research/1.0; mailto:research@test.com",
}

# ── Helpers ───────────────────────────────────────────────────────────────────

def url_to_key(url: str) -> str:
    """Stable filename key from a URL."""
    return hashlib.md5(url.encode()).hexdigest()

def fetch_pdf_text(pdf_url: str, max_pages: int = 6) -> str:
    """
    Download a PDF (if not cached) and extract its text.
    Limits to first `max_pages` to keep things fast and relevant.
    Returns empty string on failure.
    """
    if not pdf_url:
        return ""

    key      = url_to_key(pdf_url)
    pdf_path = os.path.join(PDF_DIR, key + ".pdf")
    txt_path = os.path.join(TEXT_DIR, key + ".txt")

    # Return cached text if available
    if os.path.exists(txt_path):
        with open(txt_path) as f:
            return f.read()

    # Download PDF
    if not os.path.exists(pdf_path):
        try:
            time.sleep(0.5)   # be polite
            r = requests.get(pdf_url, headers=HEADERS, timeout=20, stream=True)
            if r.status_code != 200:
                print(f"    [PDF WARN] {r.status_code} for {pdf_url[:70]}")
                return ""
            content_type = r.headers.get("Content-Type", "")
            if "pdf" not in content_type.lower() and "octet" not in content_type.lower():
                print(f"    [PDF WARN] Not a PDF ({content_type}) at {pdf_url[:70]}")
                return ""
            with open(pdf_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)
        except Exception as e:
            print(f"    [PDF ERR] {e} for {pdf_url[:70]}")
            return ""

    # Extract text
    try:
        text_parts = []
        doc = fitz.open(pdf_path)
        for page in doc[:max_pages]:
            blocks = page.get_text("blocks")
            for b in blocks:
                text = b[4].strip()
                if not text:
                    continue
                # Clean up: collapse whitespace within blocks
                text = re.sub(r'\s+', ' ', text)
                text_parts.append(text)

        full_text = "\n\n".join(text_parts)

        with open(txt_path, "w") as f:
            f.write(full_text)
        return full_text
    except Exception as e:
        print(f"    [PDF PARSE ERR] {e} for {pdf_path}")
        # Remove corrupt PDF so it can be retried
        if os.path.exists(pdf_path):
            os.remove(pdf_path)
        return ""

# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    with open("dataset.json") as f:
        dataset = json.load(f)

    # Collect all unique (tab_id, pdf_url) pairs across the dataset
    all_tabs = {}
    for item in dataset:
        for tab in item["open_tabs"]:
            tab_id  = tab["id"]
            pdf_url = tab.get("pdf_url", "")
            if tab_id not in all_tabs:
                all_tabs[tab_id] = (tab, pdf_url)

    print(f"Found {len(all_tabs)} unique tabs across the dataset.")
    with_pdf = sum(1 for _, u in all_tabs.values() if u)
    print(f"  {with_pdf} have a pdf_url ({100*with_pdf//len(all_tabs)}% coverage)\n")

    # Build a lookup: tab_id → full_text
    full_text_lookup = {}
    for i, (tab_id, (tab, pdf_url)) in enumerate(all_tabs.items()):
        if not pdf_url:
            full_text_lookup[tab_id] = ""
            continue
        print(f"  [{i+1}/{len(all_tabs)}] Fetching: {tab.get('title','')[:55]}")
        text = fetch_pdf_text(pdf_url)
        full_text_lookup[tab_id] = text
        if text:
            print(f"    → {len(text.split())} words extracted")
        else:
            print(f"    → (no text)")

    # Write full_text back into every tab in the dataset
    for item in dataset:
        for tab in item["open_tabs"]:
            tab["full_text"] = full_text_lookup.get(tab["id"], "")

    with open("dataset.json", "w") as f:
        json.dump(dataset, f, indent=2)

    # Summary
    n_with_text = sum(
        1 for item in dataset
        for tab in item["open_tabs"]
        if tab.get("full_text")
    )
    total_tabs = sum(len(item["open_tabs"]) for item in dataset)
    print(f"\n✓ Added full_text to dataset.json")
    print(f"  Tabs with text: {n_with_text} / {total_tabs} "
          f"({100*n_with_text//total_tabs}%)")

if __name__ == "__main__":
    main()
