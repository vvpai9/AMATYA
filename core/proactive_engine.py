"""
AMATYA Proactive Intelligence & Notification Policy Engine (core/proactive_engine.py)
====================================================================================
Context-aware proactive personal intelligence system:
  - Project Continuity: tracks active projects (goals, status, next actions,
    unresolved issues, pending dependencies, last verified state, policies).
  - 6-Factor Proactive Reasoning Gate: evaluates importance, urgency, confidence,
    potential impact, authorization state, and already-known deduplication before
    interrupting the user.
  - 5-Tier Notification Priority Matrix (INFORMATIONAL..CRITICAL) with quiet hours,
    cooldowns, deduplication, and explicit kind disambiguation (observation,
    recommendation, awaiting_approval, executed).
  - Generic Engineering Awareness Hook: monitors simulation queues, failed corners,
    optimisation progress, resource exhaustion, missing results, incomplete
    verification, and pending migration stages without ever altering verified
    designs or launching expensive campaigns outside policy.
  - Security & Emergency Stop: respects authorisation, privacy, and emergency-stop
    rules; proactive operation NEVER implies unrestricted execution.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import IntEnum
from pathlib import Path
from typing import Any, Callable

from core.security import get_session_auth_status
from memory.config_manager import BASE_DIR

PROACTIVE_STATE_PATH = BASE_DIR / "memory" / "proactive_state.json"
_LOCK = threading.RLock()


class NotificationPriority(IntEnum):
    INFORMATIONAL = 1
    USEFUL_SUGGESTION = 2
    WARNING = 3
    URGENT = 4
    CRITICAL = 5


@dataclass
class ProactiveReasoning:
    """6-factor evaluation performed before interrupting the user."""
    importance: float          # 0.0..1.0
    urgency: float             # 0.0..1.0
    confidence: float          # 0.0..1.0
    potential_impact: float    # 0.0..1.0
    already_authorized: bool = False
    already_known: bool = False

    @property
    def score(self) -> float:
        return (
            0.30 * max(0.0, min(1.0, self.importance))
            + 0.30 * max(0.0, min(1.0, self.urgency))
            + 0.20 * max(0.0, min(1.0, self.confidence))
            + 0.20 * max(0.0, min(1.0, self.potential_impact))
        )

    def should_interrupt(self, min_score: float = 0.35, min_confidence: float = 0.45) -> bool:
        if self.already_known:
            return False
        if self.confidence < min_confidence:
            return False
        return self.score >= min_score


@dataclass
class ProactiveAlert:
    alert_id: str
    priority: int  # 1 to 5 (NotificationPriority)
    category: str  # task | device | resource | workflow | security | reminder | project | engineering
    kind: str      # observation | recommendation | awaiting_approval | executed
    title: str
    message: str
    project_id: str = ""
    recommended_action: dict[str, Any] | None = None
    reasoning: dict[str, Any] | None = None
    timestamp: float = field(default_factory=time.time)
    acknowledged: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProjectState:
    """Internal continuity representation for an active project."""
    project_id: str
    name: str
    domain: str = "general"  # general | software | engineering | research
    goals: list[str] = field(default_factory=list)
    status: str = "active"   # active | paused | blocked | degraded | completed
    next_actions: list[str] = field(default_factory=list)
    pending_dependencies: list[str] = field(default_factory=list)
    unresolved_issues: list[str] = field(default_factory=list)
    last_verified_state: str = ""
    verified_locked: bool = False
    authorized_actions: list[str] = field(default_factory=list)
    resource_policy: dict[str, Any] = field(default_factory=lambda: {
        "max_sim_jobs": 16,
        "max_cpu_pct": 85.0,
        "max_ram_pct": 85.0,
        "allow_auto_continuation": False,
    })
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectState:
        return cls(**data)


@dataclass
class ContextualReminder:
    reminder_id: str
    project_id: str
    message: str
    due_at: float
    importance: float = 0.65
    triggered: bool = False
    acknowledged: bool = False


@dataclass
class EngineeringTelemetry:
    """Generic, PDK-free engineering monitor snapshot (e.g. fed by private AIDA)."""
    project_id: str
    queued_simulations: int = 0
    failed_corners: list[str] = field(default_factory=list)
    optimisation_stagnated: bool = False
    resource_exhausted: bool = False
    missing_results: list[str] = field(default_factory=list)
    incomplete_verification: bool = False
    pending_migration_stages: list[str] = field(default_factory=list)
    verified_design_locked: bool = False
    proposed_campaign_jobs: int = 0
    proposed_mutation_on_verified: bool = False


@dataclass
class SystemResourceSnapshot:
    cpu_pct: float = 20.0
    ram_pct: float = 35.0
    disk_free_gb: float = 50.0
    active_jobs: int = 0


EngineeringMonitorFn = Callable[[], list[EngineeringTelemetry]]
ResourceProbeFn = Callable[[], SystemResourceSnapshot]


class ProactiveIntelligenceEngine:
    """Evaluates projects, tasks, resources, and engineering monitors with strict policy gates."""

    def __init__(self, state_path: Path | None = None, storage_path: Path | None = None) -> None:
        self.state_path = Path(storage_path or state_path or PROACTIVE_STATE_PATH)
        self.quiet_hours_start = 23  # 11:00 PM
        self.quiet_hours_end = 7     # 7:00 AM
        self.cooldown_sec = 600      # 10 minutes between repeated non-urgent notifications
        self._last_notified_times: dict[str, float] = {}
        self._known_alert_fingerprints: set[str] = set()
        self._active_alerts: list[ProactiveAlert] = []
        self._projects: dict[str, ProjectState] = {}
        self._reminders: dict[str, ContextualReminder] = {}
        self._approved_actions: dict[str, dict[str, Any]] = {}
        self._rejected_actions: set[str] = set()
        self._engineering_monitors: dict[str, EngineeringMonitorFn] = {}
        self._resource_probe: ResourceProbeFn | None = None
        self._enabled = True
        self._emergency_stop = False
        self._emergency_reason = ""
        self._load_state()

    # ── Persistence ───────────────────────────────────────────────────────────

    def _load_state(self) -> None:
        if not self.state_path.is_file():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            for pid, pdict in data.get("projects", {}).items():
                self._projects[pid] = ProjectState.from_dict(pdict)
            for rid, rdict in data.get("reminders", {}).items():
                self._reminders[rid] = ContextualReminder(**rdict)
            self._known_alert_fingerprints = set(data.get("known_fingerprints", []))
        except Exception:
            pass

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".json.tmp")
            payload = {
                "projects": {pid: p.to_dict() for pid, p in self._projects.items()},
                "reminders": {rid: asdict(r) for rid, r in self._reminders.items()},
                "known_fingerprints": sorted(self._known_alert_fingerprints),
            }
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, indent=2, sort_keys=True))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.state_path)
        except Exception:
            pass

    # ── Controls & Security / Emergency Stop ──────────────────────────────────

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def trigger_emergency_stop(self, reason: str = "User requested emergency stop") -> None:
        with _LOCK:
            self._emergency_stop = True
            self._emergency_reason = reason

    def clear_emergency_stop(self) -> None:
        with _LOCK:
            self._emergency_stop = False
            self._emergency_reason = ""

    @property
    def is_emergency_stopped(self) -> bool:
        return self._emergency_stop

    def is_quiet_hours(self) -> bool:
        hour = datetime.now().hour
        if self.quiet_hours_start > self.quiet_hours_end:
            return hour >= self.quiet_hours_start or hour < self.quiet_hours_end
        return self.quiet_hours_start <= hour < self.quiet_hours_end

    # ── Project Continuity & Reminders ────────────────────────────────────────

    def register_project(self, project: ProjectState) -> None:
        with _LOCK:
            project.updated_at = time.time()
            self._projects[project.project_id] = project
            self._save_state()

    def get_project(self, project_id: str) -> ProjectState | None:
        return self._projects.get(project_id)

    def list_projects(self) -> list[ProjectState]:
        return list(self._projects.values())

    def add_reminder(self, reminder: ContextualReminder) -> None:
        with _LOCK:
            self._reminders[reminder.reminder_id] = reminder
            self._save_state()

    def register_engineering_monitor(self, name: str, probe_fn: EngineeringMonitorFn) -> None:
        with _LOCK:
            self._engineering_monitors[name] = probe_fn

    def set_resource_probe(self, probe_fn: ResourceProbeFn | None) -> None:
        with _LOCK:
            self._resource_probe = probe_fn

    def mark_known(self, alert_id: str) -> None:
        with _LOCK:
            self._known_alert_fingerprints.add(alert_id)
            self._save_state()

    def approve_action(self, alert_id: str) -> bool:
        with _LOCK:
            for a in self._active_alerts:
                if a.alert_id == alert_id and a.recommended_action:
                    self._approved_actions[alert_id] = dict(a.recommended_action)
                    a.acknowledged = True
                    self._known_alert_fingerprints.add(alert_id)
                    self._save_state()
                    return True
            return False

    def reject_action(self, alert_id: str) -> bool:
        with _LOCK:
            self._rejected_actions.add(alert_id)
            self._known_alert_fingerprints.add(alert_id)
            self._save_state()
            return self.dismiss_alert(alert_id)

    def can_auto_execute(self, project_id: str, action_name: str, estimated_jobs: int = 0) -> tuple[bool, str]:
        """Strict authorization & policy gate before any proactive action may execute."""
        if self._emergency_stop:
            return False, f"Blocked by active emergency stop: {self._emergency_reason}"
        proj = self._projects.get(project_id)
        if proj is None:
            return False, f"Unknown project '{project_id}'; proactive execution requires explicit authorization."
        if proj.verified_locked and any(k in action_name.lower() for k in ("modify", "alter", "overwrite", "resize", "mutate")):
            return False, f"Blocked: project '{project_id}' has a locked verified design ({proj.last_verified_state})."
        policy = proj.resource_policy or {}
        if not policy.get("allow_auto_continuation", False):
            return False, f"Project '{project_id}' policy requires human approval for continuation."
        if action_name not in proj.authorized_actions:
            return False, f"Action '{action_name}' is not in authorized_actions for project '{project_id}'."
        max_jobs = int(policy.get("max_sim_jobs", 16))
        if estimated_jobs > max_jobs:
            return False, f"Estimated campaign ({estimated_jobs} jobs) exceeds policy max_sim_jobs ({max_jobs}); approval required."
        if self._resource_probe is not None:
            snap = self._resource_probe()
            if snap.cpu_pct > float(policy.get("max_cpu_pct", 85.0)) or snap.ram_pct > float(policy.get("max_ram_pct", 85.0)):
                return False, f"Deferred due to high workstation load (CPU={snap.cpu_pct:.0f}%, RAM={snap.ram_pct:.0f}%)."
        return True, "Authorized under project policy."

    # ── Core Proactive Reasoning & Multi-Domain Evaluation ────────────────────

    def _consider_candidate(
        self,
        alert: ProactiveAlert,
        reasoning: ProactiveReasoning,
        now: float,
        in_quiet: bool,
        deliverable: list[ProactiveAlert],
    ) -> None:
        # Mark already_known if previously acknowledged/dismissed
        if alert.alert_id in self._known_alert_fingerprints:
            reasoning.already_known = True

        if not reasoning.should_interrupt():
            return
        if in_quiet and alert.priority < int(NotificationPriority.URGENT):
            return

        last_time = self._last_notified_times.get(alert.alert_id, 0.0)
        if (now - last_time) < self.cooldown_sec and alert.priority < int(NotificationPriority.CRITICAL):
            return

        alert.reasoning = {
            "importance": round(reasoning.importance, 2),
            "urgency": round(reasoning.urgency, 2),
            "confidence": round(reasoning.confidence, 2),
            "potential_impact": round(reasoning.potential_impact, 2),
            "score": round(reasoning.score, 3),
            "already_authorized": reasoning.already_authorized,
        }
        deliverable.append(alert)
        self._last_notified_times[alert.alert_id] = now

    def evaluate_environment(self, ignore_quiet_hours: bool = False) -> list[ProactiveAlert]:
        """Evaluate tasks, projects, reminders, resources, and engineering monitors."""
        if not self._enabled:
            return []

        now = time.time()
        in_quiet = False if ignore_quiet_hours else self.is_quiet_hours()
        deliverable: list[ProactiveAlert] = []

        # 0. Emergency stop overrides all proactive execution
        if self._emergency_stop:
            alert = ProactiveAlert(
                alert_id="emergency_stop_active",
                priority=int(NotificationPriority.CRITICAL),
                category="security",
                kind="observation",
                title="Emergency Stop Active",
                message=f"All proactive automation is halted: {self._emergency_reason}",
            )
            self._consider_candidate(
                alert, ProactiveReasoning(1.0, 1.0, 1.0, 1.0, False, False), now, in_quiet, deliverable
            )
            self._active_alerts = deliverable
            return deliverable

        # 1. Resource-aware workload & predictive problem identification
        if self._resource_probe is not None:
            try:
                res = self._resource_probe()
                if res.ram_pct >= 88.0 or res.cpu_pct >= 92.0 or res.disk_free_gb <= 5.0:
                    alert = ProactiveAlert(
                        alert_id="resource_exhaustion_risk",
                        priority=int(NotificationPriority.URGENT),
                        category="resource",
                        kind="observation",
                        title="Workstation Resource Strain",
                        message=(
                            f"Predictive alert: CPU={res.cpu_pct:.0f}%, RAM={res.ram_pct:.0f}%, "
                            f"Disk free={res.disk_free_gb:.1f} GB. Deferring non-critical background jobs."
                        ),
                    )
                    self._consider_candidate(
                        alert, ProactiveReasoning(0.9, 0.9, 0.95, 0.9), now, in_quiet, deliverable
                    )
            except Exception:
                pass

        # 2. Project continuity: health, unresolved issues, pending dependencies, scheduled continuation
        for proj in self._projects.values():
            if proj.status == "completed":
                continue
            if proj.unresolved_issues:
                alert = ProactiveAlert(
                    alert_id=f"proj_issues_{proj.project_id}_{len(proj.unresolved_issues)}",
                    priority=int(NotificationPriority.WARNING),
                    category="project",
                    kind="observation",
                    title=f"Unresolved Issues: {proj.name}",
                    message=f"Project '{proj.name}' has {len(proj.unresolved_issues)} unresolved issue(s): {proj.unresolved_issues[0]}",
                    project_id=proj.project_id,
                )
                self._consider_candidate(
                    alert, ProactiveReasoning(0.75, 0.65, 0.9, 0.7), now, in_quiet, deliverable
                )

            if proj.pending_dependencies:
                alert = ProactiveAlert(
                    alert_id=f"proj_deps_{proj.project_id}_{len(proj.pending_dependencies)}",
                    priority=int(NotificationPriority.USEFUL_SUGGESTION),
                    category="project",
                    kind="recommendation",
                    title=f"Pending Dependencies: {proj.name}",
                    message=f"Project '{proj.name}' is waiting on: {', '.join(proj.pending_dependencies)}.",
                    project_id=proj.project_id,
                )
                self._consider_candidate(
                    alert, ProactiveReasoning(0.6, 0.5, 0.9, 0.6), now, in_quiet, deliverable
                )

            if proj.next_actions and proj.status in ("active", "paused"):
                next_act = proj.next_actions[0]
                allowed, why = self.can_auto_execute(proj.project_id, next_act)
                if allowed:
                    alert = ProactiveAlert(
                        alert_id=f"proj_continue_{proj.project_id}_{next_act}",
                        priority=int(NotificationPriority.USEFUL_SUGGESTION),
                        category="workflow",
                        kind="executed",
                        title=f"Authorized Continuation Ready: {proj.name}",
                        message=f"Authorized next action '{next_act}' for '{proj.name}' is cleared by policy.",
                        project_id=proj.project_id,
                        recommended_action={"project_id": proj.project_id, "action": next_act},
                    )
                    self._consider_candidate(
                        alert, ProactiveReasoning(0.6, 0.55, 0.9, 0.6, already_authorized=True), now, in_quiet, deliverable
                    )
                elif proj.status == "paused":
                    alert = ProactiveAlert(
                        alert_id=f"proj_approval_{proj.project_id}_{next_act}",
                        priority=int(NotificationPriority.USEFUL_SUGGESTION),
                        category="workflow",
                        kind="awaiting_approval",
                        title=f"Approval Requested: {proj.name}",
                        message=f"Ready to continue '{proj.name}' with '{next_act}' ({why}). Approve?",
                        project_id=proj.project_id,
                        recommended_action={"project_id": proj.project_id, "action": next_act},
                    )
                    self._consider_candidate(
                        alert, ProactiveReasoning(0.6, 0.45, 0.85, 0.6, already_authorized=False), now, in_quiet, deliverable
                    )

        # 3. Contextual reminders
        for rem in self._reminders.values():
            if not rem.acknowledged and now >= rem.due_at:
                alert = ProactiveAlert(
                    alert_id=f"reminder_{rem.reminder_id}",
                    priority=int(NotificationPriority.USEFUL_SUGGESTION),
                    category="reminder",
                    kind="observation",
                    title="Contextual Reminder",
                    message=rem.message,
                    project_id=rem.project_id,
                )
                self._consider_candidate(
                    alert, ProactiveReasoning(rem.importance, 0.7, 0.95, 0.5), now, in_quiet, deliverable
                )

        # 4. Engineering Awareness Monitors (e.g. private AIDA adapter)
        for mon_name, probe_fn in list(self._engineering_monitors.items()):
            try:
                snapshots = probe_fn()
            except Exception:
                continue
            for eng in snapshots:
                pid = eng.project_id
                if eng.proposed_mutation_on_verified and eng.verified_design_locked:
                    alert = ProactiveAlert(
                        alert_id=f"eng_verified_lock_{pid}",
                        priority=int(NotificationPriority.URGENT),
                        category="engineering",
                        kind="awaiting_approval",
                        title=f"Verified Design Protected: {pid}",
                        message=f"Blocked automatic modification of verified design '{pid}'. Explicit approval required to branch a new child revision.",
                        project_id=pid,
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.95, 0.85, 1.0, 0.95), now, in_quiet, deliverable)

                if eng.failed_corners:
                    alert = ProactiveAlert(
                        alert_id=f"eng_failed_corners_{pid}_{len(eng.failed_corners)}",
                        priority=int(NotificationPriority.WARNING),
                        category="engineering",
                        kind="observation",
                        title=f"PVT Corner Failures: {pid}",
                        message=f"Project '{pid}' failed {len(eng.failed_corners)} corner(s): {', '.join(eng.failed_corners[:4])}.",
                        project_id=pid,
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.85, 0.75, 0.95, 0.85), now, in_quiet, deliverable)

                if eng.optimisation_stagnated:
                    alert = ProactiveAlert(
                        alert_id=f"eng_opt_stagnated_{pid}",
                        priority=int(NotificationPriority.USEFUL_SUGGESTION),
                        category="engineering",
                        kind="recommendation",
                        title=f"Optimisation Stagnated: {pid}",
                        message=f"Closed-loop optimisation on '{pid}' stagnated; consider relaxing bounds or reviewing topology.",
                        project_id=pid,
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.65, 0.55, 0.9, 0.65), now, in_quiet, deliverable)

                if eng.missing_results or eng.incomplete_verification:
                    alert = ProactiveAlert(
                        alert_id=f"eng_incomplete_ver_{pid}",
                        priority=int(NotificationPriority.WARNING),
                        category="engineering",
                        kind="observation",
                        title=f"Incomplete Verification: {pid}",
                        message=f"Project '{pid}' has incomplete verification or missing results ({', '.join(eng.missing_results[:3]) or 'corner coverage incomplete'}).",
                        project_id=pid,
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.75, 0.6, 0.9, 0.75), now, in_quiet, deliverable)

                if eng.pending_migration_stages:
                    alert = ProactiveAlert(
                        alert_id=f"eng_migration_pending_{pid}_{len(eng.pending_migration_stages)}",
                        priority=int(NotificationPriority.USEFUL_SUGGESTION),
                        category="engineering",
                        kind="recommendation",
                        title=f"Pending Migration Stages: {pid}",
                        message=f"Migration for '{pid}' has pending stage(s): {', '.join(eng.pending_migration_stages)}.",
                        project_id=pid,
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.65, 0.5, 0.9, 0.6), now, in_quiet, deliverable)

                if eng.proposed_campaign_jobs > 0:
                    proj = self._projects.get(pid)
                    max_jobs = int((proj.resource_policy or {}).get("max_sim_jobs", 16)) if proj else 16
                    if eng.proposed_campaign_jobs > max_jobs:
                        alert = ProactiveAlert(
                            alert_id=f"eng_campaign_approval_{pid}_{eng.proposed_campaign_jobs}",
                            priority=int(NotificationPriority.WARNING),
                            category="engineering",
                            kind="awaiting_approval",
                            title=f"Simulation Campaign Approval: {pid}",
                            message=f"Campaign of {eng.proposed_campaign_jobs} jobs exceeds policy cap ({max_jobs}) for '{pid}'. Authorize?",
                            project_id=pid,
                            recommended_action={"project_id": pid, "action": "launch_campaign", "jobs": eng.proposed_campaign_jobs},
                        )
                        self._consider_candidate(alert, ProactiveReasoning(0.8, 0.7, 0.95, 0.8), now, in_quiet, deliverable)

                if eng.resource_exhausted:
                    alert = ProactiveAlert(
                        alert_id=f"eng_res_exhausted_{pid}",
                        priority=int(NotificationPriority.URGENT),
                        category="engineering",
                        kind="observation",
                        title=f"Simulation Resources Exhausted: {pid}",
                        message=f"Simulation budget/resources exhausted for '{pid}' ({eng.queued_simulations} queued).",
                        project_id=pid,
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.9, 0.85, 0.95, 0.85), now, in_quiet, deliverable)

        # 5. Legacy AMATYA orchestrator & device checks (backward compatible)
        try:
            from core.orchestrator import get_orchestrator
            for t in get_orchestrator().list_tasks():
                if t.get("status") == "paused":
                    alert = ProactiveAlert(
                        alert_id=f"paused_task_{t['task_id']}",
                        priority=int(NotificationPriority.USEFUL_SUGGESTION),
                        category="task",
                        kind="recommendation",
                        title="Paused Task Available",
                        message=f"Task '{t.get('goal')}' is paused at step {t.get('current_step_index', 0) + 1}. Would you like to resume it?",
                        recommended_action={"tool": "orchestrator", "parameters": {"action": "resume_last_task"}},
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.6, 0.5, 0.9, 0.5), now, in_quiet, deliverable)
                elif t.get("status") == "failed":
                    alert = ProactiveAlert(
                        alert_id=f"failed_task_{t['task_id']}",
                        priority=int(NotificationPriority.WARNING),
                        category="task",
                        kind="observation",
                        title="Task Execution Failure",
                        message=f"Task '{t.get('goal')}' failed: {str(t.get('result_summary', ''))[:100]}",
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.8, 0.75, 0.95, 0.75), now, in_quiet, deliverable)
        except Exception:
            pass

        try:
            from core.device_manager import get_device_manager
            for d in get_device_manager().list_registered_devices():
                batt = d.get("status", {}).get("battery_pct")
                if batt is not None and int(batt) <= 15:
                    alert = ProactiveAlert(
                        alert_id=f"low_battery_{d.get('device_id')}",
                        priority=int(NotificationPriority.WARNING),
                        category="device",
                        kind="observation",
                        title=f"Low Battery: {d.get('name')}",
                        message=f"{d.get('name')} battery is critically low at {batt}%.",
                    )
                    self._consider_candidate(alert, ProactiveReasoning(0.7, 0.8, 0.95, 0.6), now, in_quiet, deliverable)
        except Exception:
            pass

        # Sort highest priority first
        deliverable.sort(key=lambda a: a.priority, reverse=True)
        self._active_alerts = deliverable
        return deliverable

    def generate_progress_report(self) -> dict[str, Any]:
        """Produce a structured progress report across all active projects and pending approvals."""
        projects = [p.to_dict() for p in self._projects.values()]
        pending_approvals = [a.to_dict() for a in self._active_alerts if a.kind == "awaiting_approval"]
        return {
            "emergency_stop_active": self._emergency_stop,
            "active_project_count": sum(1 for p in self._projects.values() if p.status != "completed"),
            "projects": projects,
            "active_alert_count": len(self._active_alerts),
            "pending_approvals": pending_approvals,
        }

    def dismiss_alert(self, alert_id: str) -> bool:
        with _LOCK:
            initial = len(self._active_alerts)
            self._active_alerts = [a for a in self._active_alerts if a.alert_id != alert_id]
            self._known_alert_fingerprints.add(alert_id)
            return len(self._active_alerts) < initial

    def get_active_alerts(self) -> list[ProactiveAlert]:
        with _LOCK:
            return list(self._active_alerts)

    def evaluate_proactive_opportunities(self) -> list[ProactiveAlert]:
        return self.evaluate_environment()

    def format_proactive_speech(self, alert: ProactiveAlert) -> str:
        if alert.kind == "observation":
            return f"Sir, an observation: {alert.message}"
        if alert.kind == "recommendation":
            return f"Sir, I have a recommendation: {alert.message}"
        if alert.kind == "awaiting_approval":
            return f"Sir, your authorization is requested: {alert.message}"
        if alert.kind == "executed":
            return f"Sir, completed autonomous routine: {alert.message}"
        return alert.message


_PROACTIVE_ENGINE: ProactiveIntelligenceEngine | None = None
_PE_LOCK = threading.Lock()


def get_proactive_intelligence() -> ProactiveIntelligenceEngine:
    global _PROACTIVE_ENGINE
    with _PE_LOCK:
        if _PROACTIVE_ENGINE is None:
            _PROACTIVE_ENGINE = ProactiveIntelligenceEngine()
        return _PROACTIVE_ENGINE


get_proactive_engine = get_proactive_intelligence
