"""
Antigravity-Style Autonomous Code Engineering Agent for JARVIS.
Contributed by Aman Kumar (@iamTechieAman).

Gives JARVIS the full coding, refactoring, code search, and surgical editing
capabilities of an expert AI software engineer like Antigravity.

Supported operations:
  - 'read': Read specific lines or whole files across any workspace.
  - 'edit': Exact surgical find-and-replace edit with AST validation.
  - 'write': Create or overwrite files.
  - 'search': Search for symbols, text, or regex across a directory.
  - 'command': Execute build, test, or package commands and capture outputs.
"""
from __future__ import annotations

import ast
import os
import re
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

from core.paths import get_amatya_generated_dir
from memory.config_manager import BASE_DIR

MAX_READ_BYTES = 50_000

_SENSITIVE_FILE_PATTERNS = (
    re.compile(r"(?i)(?:^|[/\\])\.env(?:\..+)?$"),
    re.compile(r"(?i)api_keys.*\.json$"),
    re.compile(r"(?i)\.storage_key$"),
    re.compile(r"(?i)(?:token|client_secret|credentials).*\.json$"),
    re.compile(r"(?i)\.(?:pem|key|crt|pfx|p12)$"),
    re.compile(r"(?i)memory[/\\]long_term\.json$"),
    re.compile(r"(?i)(?:^|[/\\])\.(?:ssh|aws|gnupg)(?:[/\\]|$)"),
)

_PROTECTED_CORE_FILES = frozenset({
    "core/security.py",
    "core/confirm.py",
    "core/plugin_loader.py",
    "core/action_loader.py",
})

_BLOCKED_BINARIES = frozenset({
    "rm", "rmdir", "mkfs", "dd", "fdisk", "parted", "shutdown", "reboot",
    "halt", "poweroff", "sudo", "su", "doas", "chmod", "chown", "chattr",
    "curl", "wget", "nc", "ncat", "netcat", "ssh", "scp", "bash", "sh",
    "zsh", "fish", "dash", "cmd", "cmd.exe", "powershell", "pwsh",
})

_SHELL_META_RE = re.compile(r"[;&|`$><\n\r]")


def _allowed_roots() -> tuple[Path, ...]:
    return (
        BASE_DIR.resolve(),
        get_amatya_generated_dir().resolve(),
        Path(tempfile.gettempdir()).resolve(),
    )


def _safe_path(raw_path: str, *, allow_write: bool = False) -> Path:
    """Resolve path and enforce strict workspace sandbox, secret-file, and core-protection rules."""
    p = Path(raw_path).expanduser().resolve()
    roots = _allowed_roots()
    if not any(p == r or p.is_relative_to(r) for r in roots):
        raise PermissionError(
            f"Access denied: '{p}' is outside allowed workspaces ({', '.join(str(r) for r in roots)})."
        )
    p_str = str(p)
    for pat in _SENSITIVE_FILE_PATTERNS:
        if pat.search(p_str):
            raise PermissionError(f"Access denied: '{p.name}' is a protected secret/credential file.")
    if allow_write and p.is_relative_to(BASE_DIR.resolve()):
        rel = p.relative_to(BASE_DIR.resolve()).as_posix()
        if rel in _PROTECTED_CORE_FILES:
            raise PermissionError(
                f"Access denied: autonomous self-modification of security-critical module '{rel}' is blocked."
            )
    return p


def _parse_safe_command(command: str) -> list[str]:
    """Validate and tokenize a command for shell=False execution without injection."""
    cmd = (command or "").strip()
    if not cmd:
        raise ValueError("Command string is empty.")
    if _SHELL_META_RE.search(cmd):
        raise PermissionError(
            "Command blocked: shell metacharacters/chaining (;, &, |, `, $, >, <) are not permitted."
        )
    argv = shlex.split(cmd)
    if not argv:
        raise ValueError("Command string could not be parsed.")
    exe = Path(argv[0]).name.lower()
    if exe in _BLOCKED_BINARIES:
        raise PermissionError(f"Command blocked: executable '{exe}' is restricted by security policy.")
    return argv


def autonomous_code_agent(parameters: dict, player=None) -> str:
    """
    Antigravity-style autonomous code agent.
    parameters:
      action: 'read' | 'edit' | 'write' | 'search' | 'command'
      path: absolute or relative file/directory path
      target: string to replace (for 'edit')
      replacement: replacement string (for 'edit')
      content: full file content (for 'write')
      start_line: integer line offset (optional, for 'read')
      end_line: integer line offset (optional, for 'read')
      query: search pattern or keyword (for 'search')
      command: shell command string (for 'command')
    """
    action = (parameters.get("action") or "read").lower().strip()
    raw_path = parameters.get("path") or "."
    target = parameters.get("target") or ""
    replacement = parameters.get("replacement") or ""
    content = parameters.get("content") or ""
    query = parameters.get("query") or ""
    command = parameters.get("command") or ""

    try:
        is_write_op = action in ("edit", "write", "create_project", "scaffold")
        p = _safe_path(raw_path, allow_write=is_write_op)
    except PermissionError as pe:
        return f"Permission Denied: {pe}"
    except Exception as e:
        return f"Invalid path provided: {e}"

    if action == "read":
        if not p.is_file():
            return f"Error: File '{p}' does not exist."
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            start = int(parameters.get("start_line") or 1) - 1
            end = int(parameters.get("end_line") or len(lines))
            start = max(0, start)
            end = min(len(lines), end)
            selected = "".join(lines[start:end])
            if len(selected) > MAX_READ_BYTES:
                selected = selected[:MAX_READ_BYTES] + "\n...[truncated]"
            
            if player and hasattr(player, "show_content"):
                player.show_content(f"Code Viewer: {p.name}", f"```\n{selected}\n```")
            return f"Read lines {start+1} to {end} of {p.name} ({len(selected)} characters)."
        except Exception as e:
            return f"Failed to read file: {e}"

    elif action == "edit":
        if not p.is_file():
            return f"Error: Target file '{p}' does not exist."
        if not target:
            return "Error: Edit requires a non-empty 'target' string."
        try:
            original = p.read_text(encoding="utf-8", errors="replace")
            if target not in original:
                return f"Error: Target snippet not found in {p.name}."
            count = original.count(target)
            updated = original.replace(target, replacement)
            
            # If python file, validate AST before writing
            if p.suffix == ".py":
                try:
                    ast.parse(updated, filename=str(p))
                except SyntaxError as se:
                    return f"Edit aborted: Syntax validation failed on line {se.lineno}: {se.msg}"
            
            p.write_text(updated, encoding="utf-8")
            diff_summary = f"Replaced {count} occurrence(s) in {p.name}."
            if player and hasattr(player, "show_content"):
                player.show_content(f"Code Edit: {p.name}", f"### Modified {p.name}\n- {diff_summary}")
            if player and hasattr(player, "write_log"):
                player.write_log(f"CODE: Surgically edited {p.name} ({diff_summary})")
            return f"Successfully edited {p.name}. {diff_summary}"
        except Exception as e:
            return f"Failed to edit file: {e}"

    elif action == "write":
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            if p.suffix == ".py":
                try:
                    ast.parse(content, filename=str(p))
                except SyntaxError as se:
                    return f"Write aborted: Syntax error on line {se.lineno}: {se.msg}"
            p.write_text(content, encoding="utf-8")
            if player and hasattr(player, "show_content"):
                player.show_content(f"Created File: {p.name}", f"```\n{content[:2000]}\n```")
            if player and hasattr(player, "write_log"):
                player.write_log(f"CODE: Wrote file {p.name} ({len(content)} bytes)")
            return f"Successfully created {p.name} ({len(content)} bytes)."
        except Exception as e:
            return f"Failed to write file: {e}"

    elif action == "search":
        if not query:
            return "Error: Search action requires a 'query' string."
        if not p.is_dir():
            p = p.parent
        matches = []
        try:
            pattern = re.compile(re.escape(query), re.IGNORECASE)
            for f in p.rglob("*"):
                if f.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in f.parts):
                    try:
                        text = f.read_text(encoding="utf-8", errors="ignore")
                        for idx, line in enumerate(text.splitlines(), 1):
                            if pattern.search(line):
                                matches.append(f"{f.relative_to(p)}:{idx}: {line.strip()[:100]}")
                                if len(matches) >= 25:
                                    break
                    except Exception:
                        continue
                if len(matches) >= 25:
                    break
            
            result_text = "\n".join(matches) if matches else f"No matches found for '{query}' in {p}."
            if player and hasattr(player, "show_content"):
                player.show_content(f"Code Search: '{query}'", f"```\n{result_text}\n```")
            return f"Found {len(matches)} matching line(s) for '{query}'."
        except Exception as e:
            return f"Search failed: {e}"

    elif action == "command":
        if not command:
            return "Error: Command action requires a 'command' string."
        cwd = p if p.is_dir() else p.parent
        try:
            argv = _parse_safe_command(command)
            r = subprocess.run(argv, shell=False, cwd=cwd, capture_output=True, text=True, timeout=60)
            out = (r.stdout + "\n" + r.stderr).strip()
            if len(out) > 2000:
                out = out[:2000] + "\n...[output truncated]"
            if player and hasattr(player, "show_content"):
                player.show_content(f"Terminal Output: {command[:30]}", f"Exit Code: {r.returncode}\n```\n{out}\n```")
            return f"Command executed with exit code {r.returncode}. Output: {out[:200]}"
        except PermissionError as pe:
            return f"Permission Denied: {pe}"
        except subprocess.TimeoutExpired:
            return "Command timed out after 60 seconds."
        except Exception as e:
            return f"Command execution failed: {e}"

    elif action in ("create_project", "scaffold"):
        project_name = parameters.get("project_name") or p.name or "new_project"
        project_dir = p if p.is_dir() and p.name == project_name else (p / project_name if p.is_dir() else p.parent / project_name)
        project_type = (parameters.get("project_type") or "python").lower()
        files = parameters.get("files") or {}

        try:
            project_dir.mkdir(parents=True, exist_ok=True)
            created_files = []

            # If user or model provided custom files dictionary
            if isinstance(files, dict) and files:
                proj_resolved = project_dir.resolve()
                for rel_path, file_content in files.items():
                    fpath = (proj_resolved / rel_path).resolve()
                    if not fpath.is_relative_to(proj_resolved):
                        return f"Permission Denied: Path traversal blocked in scaffold file '{rel_path}'."
                    fpath.parent.mkdir(parents=True, exist_ok=True)
                    fpath.write_text(str(file_content), encoding="utf-8")
                    created_files.append(rel_path)
            else:
                # Built-in templates based on project_type
                if "python" in project_type:
                    (project_dir / "main.py").write_text(
                        f'"""\n{project_name} - Built by JARVIS Autonomous Engineering\n"""\n\ndef main():\n    print("Hello from {project_name}!")\n\nif __name__ == "__main__":\n    main()\n',
                        encoding="utf-8"
                    )
                    (project_dir / "requirements.txt").write_text("# Project dependencies\nrequests\n", encoding="utf-8")
                    (project_dir / "README.md").write_text(f"# {project_name}\n\nAutomated project scaffolded by JARVIS for Aman Kumar.\n\n## Getting Started\n```bash\npython main.py\n```\n", encoding="utf-8")
                    created_files.extend(["main.py", "requirements.txt", "README.md"])
                elif "react" in project_type or "web" in project_type or "html" in project_type:
                    (project_dir / "index.html").write_text(
                        f'<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="UTF-8">\n  <title>{project_name}</title>\n  <style>body {{ font-family: sans-serif; background: #0f172a; color: #f8fafc; text-align: center; padding: 4rem; }}</style>\n</head>\n<body>\n  <h1>⚡ {project_name}</h1>\n  <p>Engineered autonomously by JARVIS.</p>\n  <script src="app.js"></script>\n</body>\n</html>',
                        encoding="utf-8"
                    )
                    (project_dir / "app.js").write_text(f'console.log("{project_name} initialized by JARVIS.");\n', encoding="utf-8")
                    (project_dir / "README.md").write_text(f"# {project_name}\nWeb application scaffolded by JARVIS.\n", encoding="utf-8")
                    created_files.extend(["index.html", "app.js", "README.md"])
                else:
                    (project_dir / "README.md").write_text(f"# {project_name}\n\nCreated by JARVIS.\n", encoding="utf-8")
                    created_files.append("README.md")

            # Try git init
            try:
                subprocess.run(["git", "init"], cwd=project_dir, capture_output=True, timeout=10)
            except Exception:
                pass

            summary = f"Created new {project_type} project at {project_dir} with {len(created_files)} files: {', '.join(created_files)}."
            if player and hasattr(player, "show_content"):
                player.show_content(f"Project Created: {project_name}", f"### Location: `{project_dir}`\n\n**Files generated:**\n" + "\n".join(f"- `{f}`" for f in created_files))
            if player and hasattr(player, "write_log"):
                player.write_log(f"CODE: Scaffolded project '{project_name}' ({len(created_files)} files)")

            return summary
        except Exception as e:
            return f"Failed to create project: {e}"

    return f"Unknown action '{action}'. Supported actions: read, edit, write, search, command, create_project."


TOOL = {
    "name": "autonomous_code_agent",
    "description": (
        "Antigravity-grade autonomous software engineering tool for JARVIS. "
        "Allows reading file contents, performing surgical code edits with AST syntax verification, "
        "writing new code files, searching codebases across directories, executing terminal commands, "
        "and creating brand new project structures/scaffolds from scratch."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Operation: read | edit | write | search | command | create_project",
            },
            "path": {
                "type": "STRING",
                "description": "Target file or directory path (absolute or relative)",
            },
            "target": {
                "type": "STRING",
                "description": "Exact text or code snippet to replace (for action='edit')",
            },
            "replacement": {
                "type": "STRING",
                "description": "New replacement code snippet (for action='edit')",
            },
            "content": {
                "type": "STRING",
                "description": "Full file content to create or write (for action='write')",
            },
            "start_line": {
                "type": "INTEGER",
                "description": "Starting line number for reading (for action='read')",
            },
            "end_line": {
                "type": "INTEGER",
                "description": "Ending line number for reading (for action='read')",
            },
            "query": {
                "type": "STRING",
                "description": "Search keyword or regex pattern (for action='search')",
            },
            "command": {
                "type": "STRING",
                "description": "Shell/terminal command to execute (for action='command')",
            },
        },
        "required": ["action"],
    },
    "handler": autonomous_code_agent,
}

