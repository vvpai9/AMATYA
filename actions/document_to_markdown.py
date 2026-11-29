"""actions/document_to_markdown.py — MarkItDown action for converting PDFs, docs, and sheets to Markdown."""
from __future__ import annotations

from typing import Any

from core.markitdown_converter import convert_to_markdown


def document_to_markdown(parameters: dict[str, Any], player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    file_path = str(params.get("file_path") or params.get("path") or "").strip()
    if not file_path:
        return "Please provide the file_path of the PDF, document, or spreadsheet to convert."

    out_path = params.get("output_path")
    res = convert_to_markdown(file_path, output_md_path=out_path)
    if not res.get("ok"):
        return f"Document conversion failed: {res.get('error', 'unknown error')}"

    md = res["markdown"]
    if player and hasattr(player, "show_content"):
        player.show_content(f"Markdown — {file_path}", md[:20_000])
    if player and hasattr(player, "write_log"):
        player.write_log(f"MARKITDOWN: Converted {file_path} ({res['char_count']:,} chars via {res['engine']}).")

    if params.get("question"):
        try:
            from core import gemini
            ans = gemini.text(
                f"Answer this question based on the converted document:\nQuestion: {params['question']}\n\n{md[:30_000]}",
                tier=gemini.SMART,
            )
            if ans:
                return ans
        except Exception:
            pass

    saved_note = f" Saved to {res['output_path']}." if res.get("output_path") else ""
    return f"Converted {file_path} to clean Markdown ({res['char_count']:,} characters via {res['engine']}).{saved_note}"


TOOL = {
    "name": "convert_document_to_markdown",
    "description": (
        "Converts PDFs (.pdf), Word docs (.docx), PowerPoint (.pptx), Excel spreadsheets (.xlsx/.xls), "
        "and CSV/HTML files into clean Markdown using Microsoft MarkItDown for accurate AI analysis."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {"type": "STRING", "description": "Path to the PDF, DOCX, PPTX, XLSX, or CSV file."},
            "output_path": {"type": "STRING", "description": "Optional path to save the resulting .md file."},
            "question": {"type": "STRING", "description": "Optional question to answer from the converted document."},
        },
        "required": ["file_path"],
    },
    "handler": document_to_markdown,
}

run = document_to_markdown

