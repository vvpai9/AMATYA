"""actions/browser_use_control.py — High-level AI browser automation action powered by browser-use."""
from __future__ import annotations

from typing import Any

from core.browser_use_agent import is_browser_use_available, run_browser_use_task


def browser_use_control(parameters: dict[str, Any], player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    task = str(params.get("task") or params.get("instruction") or "").strip()
    headless = bool(params.get("headless", False))
    max_steps = int(params.get("max_steps", 15) or 15)

    if not task:
        return "Please describe the browser task to perform."
    if not is_browser_use_available():
        return "Browser Use is not installed. Install with: pip install browser-use."

    if player and hasattr(player, "write_log"):
        player.write_log(f"BROWSER-USE: Starting autonomous browser task: {task[:100]}")

    res = run_browser_use_task(task=task, headless=headless, max_steps=max_steps)
    if not res.get("ok"):
        return f"Browser Use failed: {res.get('error', 'unknown error')}"

    out = res.get("result", "Browser task completed.")
    if player and hasattr(player, "show_content"):
        player.show_content("Browser Use Result", out)
    return out


TOOL = {
    "name": "browser_use_agent",
    "description": (
        "Autonomous AI browser controller powered by browser-use (browser-use/browser-use). "
        "Give a high-level natural-language web task (e.g. navigating multi-step sites, filling forms, "
        "extracting structured info) and it drives Chromium automatically."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "Natural-language description of the web task to complete."},
            "headless": {"type": "BOOLEAN", "description": "Run headless (default false so user can see browser)."},
            "max_steps": {"type": "INTEGER", "description": "Maximum agent steps (default 15)."},
        },
        "required": ["task"],
    },
    "handler": browser_use_control,
}

run = browser_use_control

