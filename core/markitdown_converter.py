"""core/markitdown_converter.py — Microsoft MarkItDown integration for docs, PDFs, and sheets.

Converts PDFs (.pdf), Word documents (.docx), PowerPoint (.pptx), Excel spreadsheets
(.xlsx, .xls), CSV, HTML, and other files into clean Markdown for AI processing.
"""
from __future__ import annotations

import csv
import importlib.util
from pathlib import Path
from typing import Any


def is_markitdown_available() -> bool:
    return importlib.util.find_spec("markitdown") is not None


def convert_to_markdown(
    file_path: str | Path,
    output_md_path: str | Path | None = None,
) -> dict[str, Any]:
    """Convert a document, PDF, presentation, or spreadsheet to clean Markdown via MarkItDown."""
    src = Path(file_path).expanduser().resolve()
    if not src.is_file():
        return {"ok": False, "error": f"File not found: {src}"}

    markdown_text = ""
    engine = "markitdown"

    if is_markitdown_available():
        try:
            from markitdown import MarkItDown

            md = MarkItDown()
            result = md.convert(str(src))
            markdown_text = (getattr(result, "text_content", "") or "").strip()
        except Exception as exc:
            # Fallback for simple text/csv if MarkItDown hits an optional dependency error
            if src.suffix.lower() in (".txt", ".md", ".csv"):
                engine = "fallback_reader"
                markdown_text = _simple_fallback(src)
            else:
                return {"ok": False, "error": f"MarkItDown conversion failed for '{src.name}': {exc}"}
    else:
        engine = "fallback_reader"
        if src.suffix.lower() in (".txt", ".md", ".csv"):
            markdown_text = _simple_fallback(src)
        else:
            return {
                "ok": False,
                "error": "markitdown package is not installed. Run: pip install 'markitdown[all]'",
            }

    saved_path: str | None = None
    if output_md_path is not None:
        out_p = Path(output_md_path).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(markdown_text, encoding="utf-8")
        saved_path = str(out_p)

    return {
        "ok": True,
        "engine": engine,
        "source_path": str(src),
        "output_path": saved_path,
        "char_count": len(markdown_text),
        "markdown": markdown_text,
    }


def _simple_fallback(src: Path) -> str:
    if src.suffix.lower() == ".csv":
        with open(src, "r", encoding="utf-8", errors="replace", newline="") as fh:
            rows = list(csv.reader(fh))
        if not rows:
            return ""
        hdr = rows[0]
        lines = [
            "| " + " | ".join(hdr) + " |",
            "| " + " | ".join(["---"] * len(hdr)) + " |",
        ]
        for r in rows[1:]:
            lines.append("| " + " | ".join(r) + " |")
        return "\n".join(lines)
    return src.read_text(encoding="utf-8", errors="replace")

