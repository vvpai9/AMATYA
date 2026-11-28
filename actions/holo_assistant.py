"""
actions/holo_assistant.py — Launch the AMATYA Spatial Hologram Assistant (PR #189)
=================================================================================
Opens the interactive Gesture Hologram Interface (synthetic anatomy model,
exploded actuator assembly, 3D orbital rocket prop, MediaPipe hand tracking
with adaptive low-pass filter smoothing, paper print setup, news, and map)
served via AMATYA's local dashboard server or standalone fallback.
"""
from __future__ import annotations

import socket
import webbrowser
from pathlib import Path

TOOL = {
    "name": "holo_assistant",
    "description": (
        "Launch the interactive AMATYA Spatial Hologram Assistant in the browser. "
        "Supports camera-based hand tracking (point, pinch-drag, two-hand explode), "
        "exploded 3D assembly view, human anatomy hologram, 3D orbital prop, "
        "live news, interactive map, and print layout setup."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "view": {
                "type": "STRING",
                "description": (
                    "Initial hologram view to open: 'assembly' (exploded actuator), "
                    "'body' (human anatomy model), or 'rocket' (3D orbital prop). "
                    "Defaults to 'assembly'."
                ),
            },
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Open the interactive Spatial Hologram Assistant (hand tracking, 3D assembly, anatomy, rocket prop).",
}

_STATIC_HOLO = Path(__file__).resolve().parent.parent / "dashboard" / "static" / "holo_assistant.html"


def _dashboard_reachable(host: str = "127.0.0.1", port: int = 8000) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def get_holo_url(view: str = "") -> str:
    """Return the best URL for the Spatial Hologram Assistant."""
    clean_view = (view or "").strip().lower()
    if clean_view not in ("assembly", "body", "rocket"):
        clean_view = ""
    query = f"?view={clean_view}" if clean_view else ""
    if _dashboard_reachable("127.0.0.1", 8000):
        return f"http://127.0.0.1:8000/holo{query}"
    if _STATIC_HOLO.is_file():
        return _STATIC_HOLO.as_uri() + query
    return ""


def holo_assistant(parameters: dict, player=None, session_memory=None) -> str:
    """Open the AMATYA Spatial Hologram Assistant in the default browser."""
    view = (parameters.get("view") or "").strip().lower()
    url = get_holo_url(view)
    if not url:
        return "Spatial Hologram interface file is missing from dashboard/static/holo_assistant.html."
    try:
        webbrowser.open(url)
        if player:
            player.write_log(f"SYS: Launched Spatial Hologram Assistant ({url})")
        view_desc = f" in {view} view" if view in ("assembly", "body", "rocket") else ""
        return f"Opening the AMATYA Spatial Hologram Assistant{view_desc}, sir."
    except Exception as exc:
        return f"Could not open the Spatial Hologram Assistant: {exc}"


TOOL["handler"] = holo_assistant
run = holo_assistant
