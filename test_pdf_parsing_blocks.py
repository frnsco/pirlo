import fitz # PyMuPDF
import re

pdf_path = "test_1602_02410.pdf"

print("=== PYMUPDF (fitz) - BLOCK EXTRACTION ===")
doc = fitz.open(pdf_path)
page = doc[0]

# get_text("blocks") returns a list of text blocks.
# Block format: (x0, y0, x1, y1, "text", block_no, block_type)
blocks = page.get_text("blocks")
# Sort blocks primarily by y0 (vertical), then by x0 (horizontal).
# Wait, for a 2-column paper, we want to sort by x0 first, then y0?
# Usually PyMuPDF extracts them in natural reading order by default!
# Let's just print the first 10 text blocks.

for b in blocks[:15]:
    text = b[4].strip()
    # Filter out empty blocks
    if not text:
        continue
    # Replace multiple spaces/newlines with single space
    text = re.sub(r'\s+', ' ', text)
    print(f"BLOCK: {text[:150]}")
