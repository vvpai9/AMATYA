"""actions/codebase_packer.py — Repomix codebase packing & AI analysis action for AMATYA."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core.repomix_packer import pack_codebase


def codebase_packer(parameters: dict[str, Any], player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    repo_path = str(params.get("repo_path") or params.get("path") or ".").strip()
    output_path = params.get("output_path")
    style = str(params.get("style") or "markdown").strip().lower()
    question = str(params.get("question") or "").strip()
    use_npx = bool(params.get("use_npx", True))

    res = pack_codebase(
        repo_path=repo_path,
        output_path=output_path,
        style=style,
        include=params.get("include"),
        ignore=params.get("ignore"),
        use_npx=use_npx,
    )
    if not res.get("ok"):
        return f"Codebase packing failed: {res.get('error', 'unknown error')}"

    out_path = res["output_path"]
    summary = (
        f"Packed codebase using {res['engine']} into {out_path} "
        f"({res.get('char_count', 0):,} characters, style={res['style']})."
    )

    if question:
        try:
            from core import gemini
            content = Path(out_path).read_text(encoding="utf-8", errors="replace")[:45_000]
            ans = gemini.text(
                f"Analyze this Repomix-packed codebase and answer: {question}\n\n{content}",
                tier=gemini.SMART,
            )
            if ans:
                if player and hasattr(player, "show_content"):
                    player.show_content("Repomix Codebase Analysis", ans)
                return ans
        except Exception:
            pass

    if player and hasattr(player, "write_log"):
        player.write_log(f"REPOMIX: {summary}")
    return summary


TOOL = {
    "name": "pack_codebase",
    "description": (
        "Packs an entire codebase into a single structured Markdown, XML, or plain-text file "
        "using Repomix (yamadashy/repomix) with automatic secret redaction, and optionally answers "
        "architectural or debugging questions about the packed codebase."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "repo_path": {"type": "STRING", "description": "Path to the repository or directory to pack."},
            "output_path": {"type": "STRING", "description": "Optional output file path."},
            "style": {"type": "STRING", "enum": ["markdown", "xml", "plain"], "description": "Output format (default markdown)."},
            "question": {"type": "STRING", "description": "Optional analysis question to answer from the packed codebase."},
            "include": {"type": "STRING", "description": "Optional glob patterns to include."},
            "ignore": {"type": "STRING", "description": "Optional glob patterns to ignore."},
        },
        "required": ["repo_path"],
    },
    "handler": codebase_packer,
}

run = codebase_packer

