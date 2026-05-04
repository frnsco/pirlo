import requests
import pdfplumber
import fitz # PyMuPDF
from pypdf import PdfReader
import re

url = "https://arxiv.org/pdf/1602.02410.pdf"
pdf_path = "test_1602_02410.pdf"

print(f"Downloading {url}...")
r = requests.get(url, stream=True)
with open(pdf_path, 'wb') as f:
    for chunk in r.iter_content(chunk_size=8192):
        f.write(chunk)
print("Download complete.\n")

print("=== PDFPLUMBER ===")
with pdfplumber.open(pdf_path) as pdf:
    # Just read the first page
    text = pdf.pages[0].extract_text()
    # Print the abstract area
    lines = text.split('\n')
    for i, line in enumerate(lines):
        if "Abstract" in line or "Rafal" in line:
            print("\n".join(lines[i:i+5]))
            break

print("\n=== PYMUPDF (fitz) ===")
# Try standard text extraction
doc = fitz.open(pdf_path)
page = doc[0]
text = page.get_text()
lines = text.split('\n')
for i, line in enumerate(lines):
    if "Abstract" in line or "Rafal" in line:
        print("\n".join(lines[i:i+5]))
        break

print("\n=== PYMUPDF (fitz) - LAYOUT MODE ===")
text = page.get_text("text", sort=True)
lines = text.split('\n')
for i, line in enumerate(lines):
    if "Abstract" in line or "Rafal" in line:
        print("\n".join(lines[i:i+10][:10]))
        break

print("\n=== PYPDF ===")
reader = PdfReader(pdf_path)
page = reader.pages[0]
text = page.extract_text(extraction_mode="layout")
lines = text.split('\n')
for i, line in enumerate(lines):
    if "Abstract" in line or "Rafal" in line:
        print("\n".join(lines[i:i+10][:10]))
        break
