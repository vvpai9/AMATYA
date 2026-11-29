"""core/repomix_packer.py — Repomix (yamadashy/repomix) codebase packing & analysis integration.

Packs an entire codebase into a single structured XML, Markdown, or plain-text
file for AI analysis using `npx repomix` when available, with a deterministic
pure-Python fallback that enforces secret redaction and binary/vendor exclusions.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from core.security import redact_secrets

_DEFAULT_IGNORE_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".venv", "venv", "AMATYA", "dist", "build", ".next",
    ".idea", ".vscode", "coverage",
})
_DEFAULT_IGNORE_FILES = frozenset({
    "api_keys.json", ".env", ".env.local", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
})
_TEXT_EXTS = frozenset({
    ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".toml",
    ".md", ".txt", ".sh", ".bash", ".html", ".css", ".scss", ".sql", ".c",
    ".h", ".cpp", ".hpp", ".rs", ".go", ".java", ".kt", ".rb", ".ini", ".cfg",
})


def is_repomix_npx_available() -> bool:
    return bool(shutil.which("npx"))


def _python_pack_codebase(
    repo_dir: Path,
    output_file: Path,
    style: str = "markdown",
    max_file_bytes: int = 200_000,
    max_files: int = 500,
) -> dict[str, Any]:
    """Deterministic pure-Python fallback packer compatible with Repomix structure."""
    files_packed: list[str] = []
    chunks: list[str] = []

    if style == "xml":
        chunks.append("<repository>\n  <directory_structure>")
    else:
        chunks.append(f"# Packed Codebase: `{repo_dir.name}`\n\n## Directory Structure\n```")

    collected: list[tuple[Path, str]] = []
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = sorted(d for d in dirs if d not in _DEFAULT_IGNORE_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if fname in _DEFAULT_IGNORE_FILES or fname.endswith((".pyc", ".pyo", ".so", ".dll", ".exe", ".png", ".jpg", ".pdf", ".zip")):
                continue
            fpath = Path(root) / fname
            if fpath.suffix.lower() not in _TEXT_EXTS and fname not in ("Makefile", "Dockerfile", "README"):
                continue
            try:
                if fpath.stat().st_size > max_file_bytes:
                    continue
            except OSError:
                continue
            rel = str(fpath.relative_to(repo_dir))
            collected.append((fpath, rel))
            if len(collected) >= max_files:
                break
        if len(collected) >= max_files:
            break

    for _, rel in collected:
        chunks.append(f"  {rel}" if style == "xml" else rel)

    if style == "xml":
        chunks.append("  </directory_structure>\n  <files>")
    else:
        chunks.append("```\n\n## Files\n")

    for fpath, rel in collected:
        try:
            content = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        content = redact_secrets(content)
        files_packed.append(rel)
        if style == "xml":
            chunks.append(f'    <file path="{rel}"><![CDATA[\n{content}\n]]></file>')
        else:
            lang = fpath.suffix.lstrip(".") or "text"
            chunks.append(f"### `{rel}`\n```{lang}\n{content}\n```\n")

    if style == "xml":
        chunks.append("  </files>\n</repository>\n")

    packed_text = "\n".join(chunks)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(packed_text, encoding="utf-8")
    return {
        "ok": True,
        "engine": "python_fallback",
        "output_path": str(output_file),
        "style": style,
        "file_count": len(files_packed),
        "char_count": len(packed_text),
        "files": files_packed[:50],
    }


def pack_codebase(
    repo_path: str | Path,
    output_path: str | Path | None = None,
    style: str = "markdown",
    include: str | None = None,
    ignore: str | None = None,
    use_npx: bool = True,
    timeout_seconds: float = 90.0,
) -> dict[str, Any]:
    """Pack a codebase into a single structured file using Repomix (`npx repomix`) with Python fallback."""
    repo_dir = Path(repo_path).expanduser().resolve()
    if not repo_dir.is_dir():
        return {"ok": False, "error": f"Directory not found: {repo_dir}"}

    style_norm = style.strip().lower()
    if style_norm not in ("xml", "markdown", "plain"):
        style_norm = "markdown"

    ext = {"xml": ".xml", "markdown": ".md", "plain": ".txt"}[style_norm]
    out_file = Path(output_path).expanduser().resolve() if output_path else (repo_dir / f"repomix-output{ext}")

    if use_npx and is_repomix_npx_available():
        cmd = [
            shutil.which("npx") or "npx",
            "--yes",
            "repomix",
            str(repo_dir),
            "--output",
            str(out_file),
            "--style",
            style_norm,
            "--no-security-check",
        ]
        if include:
            cmd.extend(["--include", include])
        ignore_patterns = ignore or "config/api_keys.json,.env,AMATYA/**,**/__pycache__/**"
        cmd.extend(["--ignore", ignore_patterns])
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(repo_dir),
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
            )
            if proc.returncode == 0 and out_file.is_file():
                # Apply AMATYA secret redaction pass on generated file
                raw = out_file.read_text(encoding="utf-8", errors="replace")
                redacted = redact_secrets(raw)
                if redacted != raw:
                    out_file.write_text(redacted, encoding="utf-8")
                return {
                    "ok": True,
                    "engine": "npx_repomix",
                    "output_path": str(out_file),
                    "style": style_norm,
                    "char_count": len(redacted),
                    "stdout": (proc.stdout or "")[-600:],
                }
        except Exception:
            pass  # Fall back cleanly to deterministic Python packer

    return _python_pack_codebase(repo_dir, out_file, style=style_norm)

