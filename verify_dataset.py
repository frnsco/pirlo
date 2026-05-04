import json
import numpy as np

def main():
    try:
        with open("dataset.json") as f:
            dataset = json.load(f)
    except FileNotFoundError:
        print("dataset.json not found.")
        return

    print("=== DATASET VERIFICATION ===")
    num_tests = len(dataset)
    print(f"Total test cases: {num_tests}")

    abstract_lengths = []
    full_text_lengths = []
    titles_missing = 0
    abstracts_missing = 0
    full_texts_missing = 0
    total_tabs = 0
    
    true_id_found_issues = 0

    for i, item in enumerate(dataset):
        paper = item.get("paper", "Unknown")
        true_id = item.get("true_cited_id")
        tabs = item.get("open_tabs", [])
        total_tabs += len(tabs)
        
        found_true_id = False
        for tab in tabs:
            if tab.get("id") == true_id:
                found_true_id = True
            
            title = tab.get("title")
            if not title:
                titles_missing += 1
                
            abstract = tab.get("abstract")
            if not abstract:
                abstracts_missing += 1
            else:
                abstract_lengths.append(len(abstract.split()))
                
            full_text = tab.get("full_text")
            if not full_text:
                full_texts_missing += 1
            else:
                full_text_lengths.append(len(full_text.split()))

        if not found_true_id:
            print(f"WARNING: True cited ID {true_id} not found in open tabs for test case {i} (Paper: {paper})")
            true_id_found_issues += 1

    print("\n--- Integrity Checks ---")
    print(f"Tabs missing titles: {titles_missing}/{total_tabs}")
    print(f"Tabs missing abstracts: {abstracts_missing}/{total_tabs}")
    print(f"Tabs missing full text: {full_texts_missing}/{total_tabs}")
    print(f"Test cases missing true_id in tabs: {true_id_found_issues}/{num_tests}")

    print("\n--- Content Lengths (in words) ---")
    if abstract_lengths:
        print(f"Abstracts: Mean {np.mean(abstract_lengths):.1f}, Median {np.median(abstract_lengths):.1f}, Min {np.min(abstract_lengths)}, Max {np.max(abstract_lengths)}")
    if full_text_lengths:
        print(f"Full Texts: Mean {np.mean(full_text_lengths):.1f}, Median {np.median(full_text_lengths):.1f}, Min {np.min(full_text_lengths)}, Max {np.max(full_text_lengths)}")

    print("\n--- Sample Full Text Inspection ---")
    # Print the first 200 characters of the first available full text to check for garbage
    sample_found = False
    for item in dataset:
        for tab in item.get("open_tabs", []):
            if tab.get("full_text"):
                ft = tab["full_text"]
                print(f"Title: {tab.get('title')}")
                print(f"Sample: {ft[:500]}...\n")
                print(f"End Sample: ...{ft[-500:]}\n")
                sample_found = True
                break
        if sample_found:
            break

if __name__ == "__main__":
    main()
