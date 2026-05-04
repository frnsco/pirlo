import os
import json
import time
import requests
from datasets import load_dataset
from tqdm import tqdm

DATA_FILE = "dataset.json"
CACHE_FILE = "s2_cache.json"

# Load cache if exists to save API calls
if os.path.exists(CACHE_FILE):
    with open(CACHE_FILE, "r") as f:
        s2_cache = json.load(f)
else:
    s2_cache = {}

def save_cache():
    with open(CACHE_FILE, "w") as f:
        json.dump(s2_cache, f)

def get_paper_references(paper_id):
    if paper_id in s2_cache:
        return s2_cache[paper_id]
    
    url = f"https://api.semanticscholar.org/graph/v1/paper/{paper_id}?fields=year,references.title,references.abstract,references.paperId"
    # To respect rate limit (1 req/sec without API key)
    time.sleep(1.1)
    
    try:
        r = requests.get(url, timeout=10)
        if r.status_code == 200:
            data = r.json()
            if "references" in data and data["references"]:
                tabs = []
                for ref in data["references"]:
                    # Ensure it has basic info
                    if ref.get("paperId") and ref.get("title"):
                        tabs.append({
                            "id": ref["paperId"],
                            "title": ref["title"],
                            "abstract": ref.get("abstract", "") or ""
                        })
                s2_cache[paper_id] = tabs
                save_cache()
                return tabs
    except Exception as e:
        print(f"Error fetching {paper_id}: {e}")
    
    s2_cache[paper_id] = None
    save_cache()
    return None

import tarfile
import urllib.request

def main():
    print("Downloading scicite dataset directly...")
    url = "https://s3-us-west-2.amazonaws.com/ai2-s2-research/scicite/scicite.tar.gz"
    if not os.path.exists("scicite.tar.gz"):
        urllib.request.urlretrieve(url, "scicite.tar.gz")
    
    if not os.path.exists("scicite/train.jsonl"):
        print("Extracting...")
        with tarfile.open("scicite.tar.gz") as tar:
            tar.extractall()
            
    print("Loading valid examples...")
    dataset = []
    with open("scicite/train.jsonl", "r") as f:
        for line in f:
            dataset.append(json.loads(line))
    
    # We want to collect ~50 high-quality valid examples for feasibility testing.
    target_examples = 50
    
    collected_data = []
    
    print(f"Starting pipeline to collect {target_examples} test cases...")
    try:
        for row in tqdm(dataset):
            citing_id = row.get("citingPaperId")
            cited_id = row.get("citedPaperId")
            context_string = row.get("string")
            cite_start = row.get("citeStart", -1)
            
            # ... process row ...
            if not citing_id or len(citing_id) != 40: continue
            if not cited_id or len(cited_id) != 40: continue
            if not context_string or cite_start < 0: continue
            
            refs = get_paper_references(citing_id)
            if not refs: continue
            
            ref_ids = [r["id"] for r in refs]
            if cited_id not in ref_ids: continue
            if len(refs) < 5: continue
            
            typed_context = context_string[:cite_start].strip()
            if len(typed_context.split()) < 3: continue

            test_case = {
                "citing_paper_id": citing_id,
                "true_cited_id": cited_id,
                "full_sentence": context_string,
                "typed_context": typed_context,
                "open_tabs": refs
            }
            collected_data.append(test_case)
            
            if len(collected_data) >= target_examples:
                break
    except KeyboardInterrupt:
        print("Interrupted by user! Saving collected data...")

    print(f"\nSuccessfully collected {len(collected_data)} test cases.")
    with open(DATA_FILE, "w") as f:
        json.dump(collected_data, f, indent=2)
    print(f"Dataset saved to {DATA_FILE}")

if __name__ == "__main__":
    main()
