"""Supplemental page/table extraction and OCR evidence, not legal-text certification."""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium

from legalize.fetcher.mx.formats import table


def pdf_tables(data, max_pages=50):
    result = []
    with pdfplumber.open(io.BytesIO(data)) as document:
        for index, page in enumerate(document.pages[:max_pages], 1):
            for number, rows in enumerate(page.extract_tables(), 1):
                if rows and len(rows) > 1:
                    result.append(
                        f"## Page {index}, table {number}\n\n"
                        + table([[c or "" for c in row] for row in rows])
                    )
        return "\n\n".join(result), len(document.pages) > max_pages


def ocr_image(path, language="spa"):
    """Return per-word positions and confidence for review; never infer handwriting."""
    if not shutil.which("tesseract"):
        raise ValueError("Tesseract is not installed")
    result = subprocess.run(
        ["tesseract", str(path), "stdout", "-l", language, "--psm", "6", "tsv"],
        check=True,
        timeout=90,
        capture_output=True,
        text=True,
    )
    words = []
    for row in csv.DictReader(io.StringIO(result.stdout), delimiter="\t"):
        if row.get("text", "").strip() and float(row["conf"]) >= 0:
            words.append(
                {
                    "text": row["text"],
                    "confidence": float(row["conf"]),
                    **{
                        k: int(row[k])
                        for k in ("left", "top", "width", "height", "line_num", "block_num")
                    },
                }
            )
    return words


def page_ocr(data, directory, max_pages=25):
    """Resume OCR per page, preserving evidence even across interruption."""
    directory.mkdir(parents=True, exist_ok=True)
    attempted = 0
    with tempfile.TemporaryDirectory() as tmp, pdfium.PdfDocument(data) as doc:
        for index in range(len(doc)):
            output = directory / f"{index + 1:06d}.json"
            if output.exists():
                continue
            if attempted >= max_pages:
                break
            page = doc[index]
            bitmap = page.render(scale=3)
            image = Path(tmp) / "page.png"
            bitmap.to_pil().save(image)
            bitmap.close()
            page.close()
            words = ocr_image(image)
            output.write_text(
                json.dumps(
                    {"page": index + 1, "words": words, "validated": False}, ensure_ascii=False
                )
            )
            attempted += 1
        return {
            "total_pages": len(doc),
            "pages_with_ocr_evidence": len(list(directory.glob("*.json"))),
            "manually_validated": False,
        }


def main():
    import argparse
    import hashlib

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pdf", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--ocr", action="store_true")
    p.add_argument("--max-pages", type=int, default=25)
    a = p.parse_args()
    if a.max_pages < 1:
        p.error("max-pages must be positive")
    raw = a.pdf.read_bytes()
    target = a.out / hashlib.sha256(raw).hexdigest()
    target.mkdir(parents=True, exist_ok=True)
    text, truncated = pdf_tables(raw, a.max_pages)
    (target / "tables.md").write_text(text)
    result = {"sha256": target.name, "table_page_budget_reached": truncated}
    if a.ocr:
        result.update(page_ocr(raw, target / "ocr", a.max_pages))
    (target / "quality.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
