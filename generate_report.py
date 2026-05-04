import pandas as pd

def generate_markdown():
    df = pd.read_csv("results.csv")
    
    # Sort for readability: Window Size, Preprocess, Use Abstract
    df.fillna("All", inplace=True)
    df.sort_values(by=["Window", "Preprocess", "Use Abstract"], inplace=True)
    
    md_content = "# Citation Recommendation Feasibility Results\n\n"
    md_content += "Using TF-IDF cosine similarity, we tested various combinations of text preprocessing and context window sizes.\n\n"
    
    md_content += "## Model Performance Matrix\n\n"
    
    # Formatting floats
    for col in ["MRR", "P@1", "P@3"]:
        df[col] = df[col].apply(lambda x: f"{x:.3f}")
        
    md_content += df.to_markdown(index=False)
    
    md_content += "\n\n## Key Takeaways\n"
    md_content += "- **Context Window**: How does providing 5 words compare to providing 50 words?\n"
    md_content += "- **Text Preprocessing**: Does stripping stopwords improve the pure keyword matching?\n"
    md_content += "- **Abstracts**: Is matching against just the title better, or does including the full abstract dilute the tf-idf signal?\n"
    
    with open("results.md", "w") as f:
        f.write(md_content)
        
if __name__ == "__main__":
    generate_markdown()
