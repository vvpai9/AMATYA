"""
core/jarvis_guardian.py — Autonomous JARVIS Guardian & Executive State Engine
=============================================================================
Gives AMATYA continuous, human-like situational awareness without being intrusive:
  - Tracks operational posture: alert_level (NORMAL | ELEVATED | LOCKDOWN),
    focus_mode (deep work gatekeeper), and quiet_mode (Lullaby / night watch).
  - Persists executive commitments & follow-ups in memory/executive_commitments.json.
  - Evaluates proactive companion checks (due follow-ups, paused/failed background
    tasks, critical hardware/security warnings, and long continuous work sessions)
    with strict cooldowns so AMATYA behaves like a thoughtful human Chief of Staff.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from memory.config_manager import BASE_DIR

COMMITMENTS_PATH = BASE_DIR / "memory" / "executive_commitments.json"
_LOCK = threading.RLock()


class JarvisGuardian:
    """Persistent operational state and proactive companion evaluator."""

    def __init__(self, commitments_path: Path | None = None) -> None:
        self.commitments_path = commitments_path or COMMITMENTS_PATH
        self.alert_level: str = "NORMAL"       # NORMAL | ELEVATED | LOCKDOWN
        self.quiet_mode: bool = False
        self.focus_until: float = 0.0
        self.focus_topic: str = ""
        self.session_start_ts: float = time.time()
        self._last_wellness_nudge: float = 0.0
        self._notified_commitments: dict[str, float] = {}
        self._proactive_engine = None

    # ── Posture Controls ──────────────────────────────────────────────────────

    def set_alert_level(self, level: str) -> str:
        lvl = (level or "NORMAL").strip().upper()
        if lvl not in ("NORMAL", "ELEVATED", "LOCKDOWN"):
            lvl = "NORMAL"
        with _LOCK:
            self.alert_level = lvl
        return self.alert_level

    def set_quiet_mode(self, enabled: bool) -> bool:
        with _LOCK:
            self.quiet_mode = bool(enabled)
        return self.quiet_mode

    def start_focus_mode(self, minutes: int = 60, topic: str = "") -> dict[str, Any]:
        mins = max(5, min(480, int(minutes or 60)))
        with _LOCK:
            self.focus_until = time.time() + mins * 60
            self.focus_topic = (topic or "").strip()
        return {
            "active": True,
            "minutes": mins,
            "topic": self.focus_topic,
            "ends_at": datetime.fromtimestamp(self.focus_until).strftime("%I:%M %p"),
        }

    def stop_focus_mode(self) -> None:
        with _LOCK:
            self.focus_until = 0.0
            self.focus_topic = ""

    def is_focus_active(self) -> bool:
        with _LOCK:
            if self.focus_until > time.time():
                return True
            if self.focus_until:
                self.focus_until = 0.0
                self.focus_topic = ""
            return False

    def get_posture(self) -> dict[str, Any]:
        focus_on = self.is_focus_active()
        rem_min = max(0, int((self.focus_until - time.time()) / 60)) if focus_on else 0
        open_items = self.list_commitments(include_done=False)
        return {
            "alert_level": self.alert_level,
            "quiet_mode": self.quiet_mode,
            "focus_active": focus_on,
            "focus_topic": self.focus_topic,
            "focus_remaining_min": rem_min,
            "open_commitments": len(open_items),
            "uptime_minutes": int((time.time() - self.session_start_ts) / 60),
        }

    # ── Executive Commitments / Follow-Ups ────────────────────────────────────

    def _load_commitments(self) -> list[dict[str, Any]]:
        with _LOCK:
            if self.commitments_path.is_file():
                try:
                    data = json.loads(self.commitments_path.read_text(encoding="utf-8"))
                    if isinstance(data, list):
                        return data
                except Exception:
                    pass
            return []

    def _save_commitments(self, items: list[dict[str, Any]]) -> None:
        with _LOCK:
            self.commitments_path.parent.mkdir(parents=True, exist_ok=True)
            self.commitments_path.write_text(json.dumps(items, indent=2), encoding="utf-8")

    def add_commitment(
        self,
        title: str,
        person: str = "",
        due: str = "",
        priority: str = "normal",
        notes: str = "",
    ) -> dict[str, Any]:
        """Record a human-level promise, follow-up, or delegated item."""
        items = self._load_commitments()
        prio = (priority or "normal").strip().lower()
        if prio not in ("low", "normal", "high", "urgent"):
            prio = "normal"
        entry = {
            "id": uuid.uuid4().hex[:8],
            "title": title.strip(),
            "person": (person or "").strip(),
            "due": (due or "").strip(),
            "priority": prio,
            "notes": (notes or "").strip(),
            "status": "open",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "completed_at": "",
        }
        items.append(entry)
        self._save_commitments(items)
        return entry

    def list_commitments(self, include_done: bool = False) -> list[dict[str, Any]]:
        items = self._load_commitments()
        if include_done:
            return items
        return [it for it in items if it.get("status") != "done"]

    def complete_commitment(self, query: str) -> dict[str, Any] | None:
        """Mark a commitment done by exact ID or case-insensitive title/person match."""
        q = (query or "").strip().lower()
        if not q:
            return None
        items = self._load_commitments()
        matched = None
        for it in items:
            if it.get("status") == "done":
                continue
            if it.get("id", "").lower() == q or q in it.get("title", "").lower() or q in it.get("person", "").lower():
                it["status"] = "done"
                it["completed_at"] = datetime.now().isoformat(timespec="seconds")
                matched = it
                break
        if matched:
            self._save_commitments(items)
        return matched

    # ── Proactive Guardian Evaluation ─────────────────────────────────────────

    def evaluate_proactive_checks(self) -> list[str]:
        """Return brief, high-signal JARVIS proactive notices (empty list when nothing urgent)."""
        if self.quiet_mode:
            return []

        notices: list[str] = []
        now = time.time()
        in_focus = self.is_focus_active()

        # 1. Urgent / high-priority open commitments (max once every 45 min per item)
        if not in_focus:
            today_str = datetime.now().strftime("%Y-%m-%d")
            for it in self.list_commitments(include_done=False):
                cid = it.get("id", "")
                last_n = self._notified_commitments.get(cid, 0.0)
                if now - last_n < 2700:
                    continue
                due = (it.get("due") or "").lower()
                is_urgent = it.get("priority") == "urgent" or (due and (today_str in due or "today" in due))
                if is_urgent:
                    self._notified_commitments[cid] = now
                    who = f" with {it['person']}" if it.get("person") else ""
                    due_txt = f" (due {it['due']})" if it.get("due") else ""
                    notices.append(f"Executive follow-up pending: {it['title']}{who}{due_txt}.")
                    break  # at most one commitment nudge per cycle

        # 2. Poll Phase 12 ProactiveIntelligenceEngine for critical/urgent alerts
        try:
            if self._proactive_engine is None:
                from core.proactive_engine import ProactiveIntelligenceEngine
                self._proactive_engine = ProactiveIntelligenceEngine()
            alerts = self._proactive_engine.evaluate_environment()
            min_prio = 4 if in_focus else 3  # Only URGENT/CRITICAL during deep focus
            for al in alerts:
                if al.priority >= min_prio:
                    notices.append(f"{al.title}: {al.message}")
                    break
        except Exception:
            pass

        # 3. Gentle JARVIS wellness check after 3 continuous hours at workstation
        if not in_focus and (now - self.session_start_ts) >= 10800 and (now - self._last_wellness_nudge) >= 10800:
            self._last_wellness_nudge = now
            hrs = int((now - self.session_start_ts) // 3600)
            notices.append(
                f"You have been working continuously for {hrs} hours, sir. "
                "A five-minute break and hydration would keep performance sharp."
            )

        return notices


_GUARDIAN_SINGLETON: JarvisGuardian | None = None


def get_guardian() -> JarvisGuardian:
    global _GUARDIAN_SINGLETON
    with _LOCK:
        if _GUARDIAN_SINGLETON is None:
            _GUARDIAN_SINGLETON = JarvisGuardian()
        return _GUARDIAN_SINGLETON

