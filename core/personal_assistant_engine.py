"""
core/personal_assistant_engine.py — Autonomous Personal Assistant Engine for AMATYA.
====================================================================================
Transforms AMATYA from a single-turn Q&A voice bot into a true end-to-end
Personal Assistant / Chief of Staff that:

  1. PLANS dynamically using `core.gemini.as_json` over AMATYA's real tool
     catalog (no rigid hardcoded if/elif trees), recording WHY each step and
     tool was chosen.
  2. EXECUTES each step sequentially through AMATYA's real action registry
     (`core.action_loader`), bridging outputs (`$prev.result`, `$prev.file_path`,
     `$step_N.result`) across steps, logging live progress to the HUD, and
     adapting/reporting transparently if any step fails.
  3. SYNTHESIZES a structured Executive Task Report with:
       - Executive Verdict / Bottom-Line Outcome
       - Decisions Made & Rationale (why X was chosen over alternatives)
       - Step-by-Step Execution Log (tool, status, concrete evidence)
       - Deliverables & Artifacts Created
       - Recommended Next Steps
  4. PERSISTS the full Markdown report to `~/Documents/AMATYA_Reports/`,
     displays it on the HUD via `player.show_content(...)`, and returns a
     crisp spoken executive briefing.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from memory.config_manager import BASE_DIR

REPORTS_DIR = Path.home() / "Documents" / "AMATYA_Reports"
HISTORY_PATH = BASE_DIR / "memory" / "personal_assistant_tasks.json"
_LOCK = threading.RLock()

# Curated catalog of high-value AMATYA tools exposed to the dynamic planner
# (kept compact so the planner LLM picks accurate tool names & parameters).
_PLANNER_TOOL_CATALOG = """
- web_search: Search the live internet for up-to-date facts, prices, reviews, documentation, comparisons. Params: {"query": str}
- file_controller: Manage local files/folders. Params: {"action": "list|find|read|write|create_file|create_folder|move|copy|rename|open|latest|largest|disk_usage|info", "path": str, "name": str, "content": str}
- open_app: Open an application or open a specific file (.docx/.pptx/.xlsx/.pdf) directly in LibreOffice or default app. Params: {"app_name": str, "file_path": str}
- document_studio: Create/convert/analyze PDFs, Word docs, or solve documents. Params: {"action": "generate_pdf|pdf_to_word|word_to_pdf|solve|analyze", "title": str, "content": str, "output_filename": str, "file_path": str}
- code_interpreter: Run Python scripts for calculations, data analysis, statistics, charts, or simulations. Params: {"action": "execute|math|data_analysis", "code": str}
- system_maintenance: Run OS maintenance/diagnostics in terminal. Params: {"task": "update_system|cleanup_system|repair_packages|check_disk_health|network_diagnostics|flush_dns|check_ports|top_processes|system_info|check_services|restart_audio|restart_network"}
- device_control: Discover/probe/control LAN devices, phones, TVs, and remote SSH computers. Params: {"action": "discover|probe_device|wake_device|pair_kdeconnect|connect_adb|send_file|ring_phone|phone_status|ssh_exec|ssh_terminal|remote_update", "device": str, "ip_address": str, "file_path": str}
- weather_report: Check current weather and forecast for a location. Params: {"city": str}
- news_service: Fetch latest headlines or topic news. Params: {"action": "headlines|search", "query": str}
- reminder: Add or list reminders. Params: {"action": "add|list", "message": str, "time": str}
- quick_notes: Save or search quick notes. Params: {"action": "add|list|search", "text": str}
- executive_assistant: Track follow-ups, prep meetings, or advise decisions. Params: {"action": "plan_day|prep_meeting|track_followup|check_followups|advise_decision", "title": str, "person": str, "due": str}
- send_message: Send a WhatsApp/Telegram/Email message. Params: {"platform": "whatsapp|telegram|email", "receiver": str, "message": str}
- youtube_video: Search or play YouTube videos/music. Params: {"action": "search|play", "query": str}
- browser_control: Open a URL or inspect a live web page. Params: {"action": "go_to|get_text|search", "url": str, "query": str}
- creator: Run git_status, run_tests, analyze_doc, or generate_doc (pdf/pptx/docx). Params: {"action": "git_status|run_tests|analyze_doc|generate_doc", "project_path": str, "file_path": str, "output_path": str, "title": str, "content": str}
""".strip()

# Tools the autonomous planner must NEVER call recursively or destructively without consent
_BLOCKED_PLANNER_TOOLS = {"personal_assistant", "orchestrator"}


@dataclass
class PlannedStep:
    step: int
    title: str
    tool: str
    parameters: dict[str, Any] = field(default_factory=dict)
    why: str = ""
    status: str = "pending"   # pending | done | failed | skipped
    output: str = ""
    duration_ms: int = 0


@dataclass
class AssistantTaskReport:
    task_id: str
    objective: str
    status: str  # completed | partial | failed
    verdict: str
    report_markdown: str
    report_path: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, str]] = field(default_factory=list)
    deliverables: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (text or "task").lower()).strip("_")
    return slug[:48] or "task"


def _log(player, msg: str) -> None:
    if player:
        try:
            player.write_log(msg)
        except Exception:
            pass


def _show_content(player, title: str, content: str) -> None:
    if player:
        try:
            player.show_content(title, content)
        except Exception:
            pass


def _say(player, instruction: str) -> None:
    if player and hasattr(player, "request_say"):
        try:
            player.request_say(instruction)
        except Exception:
            pass


def _extract_file_paths(text: str) -> list[str]:
    if not text:
        return []
    matches = re.findall(
        r"(/[\w.\-/]+\.(?:pdf|pptx|docx|xlsx|md|txt|csv|json|png|jpg|py|html))",
        text,
        re.IGNORECASE,
    )
    out: list[str] = []
    for m in matches:
        if m not in out:
            out.append(m)
    return out


def _resolve_placeholders(
    params: dict[str, Any],
    completed_steps: list[PlannedStep],
) -> dict[str, Any]:
    """Resolve $prev.result, $prev.file_path, and $step_N.result placeholders."""
    resolved = dict(params or {})
    prev = completed_steps[-1] if completed_steps else None

    for k, v in list(resolved.items()):
        if not isinstance(v, str):
            continue
        s = v.strip()
        if s in ("$prev.result", "$prev.output", "$prev"):
            resolved[k] = prev.output if prev else ""
        elif s in ("$prev.file_path", "$prev.path", "$prev.output_path"):
            paths = _extract_file_paths(prev.output) if prev else []
            resolved[k] = paths[-1] if paths else ""
        elif s.startswith("$step_"):
            m = re.match(r"^\$step_(\d+)(?:\.(result|output|file_path))?$", s)
            if m:
                idx = int(m.group(1)) - 1
                prop = m.group(2) or "result"
                if 0 <= idx < len(completed_steps):
                    st = completed_steps[idx]
                    if prop == "file_path":
                        paths = _extract_file_paths(st.output)
                        resolved[k] = paths[-1] if paths else ""
                    else:
                        resolved[k] = st.output
    return resolved


class PersonalAssistantEngine:
    """Plans, executes, verifies, and reports on end-to-end user tasks."""

    def __init__(self, action_runner: Optional[Callable[[str, dict[str, Any]], str]] = None) -> None:
        self._custom_runner = action_runner
        self._registry = None

    def _get_registry(self):
        if self._registry is None:
            from core.action_loader import discover_actions
            self._registry = discover_actions(BASE_DIR / "actions")
        return self._registry

    def _run_tool(self, tool_name: str, parameters: dict[str, Any], player=None, session_memory=None) -> str:
        if tool_name in _BLOCKED_PLANNER_TOOLS:
            return f"Skipped blocked recursive tool '{tool_name}'."
        if self._custom_runner is not None:
            return str(self._custom_runner(tool_name, parameters))
        reg = self._get_registry()
        if not reg.has(tool_name):
            return f"Tool '{tool_name}' is not available on this system."
        return str(reg.run(tool_name, parameters, ctx={"player": player, "session_memory": session_memory}))

    # ── 1. Dynamic LLM Planner ───────────────────────────────────────────────
    def plan_task(self, objective: str, context: str = "") -> tuple[list[PlannedStep], list[dict[str, str]]]:
        """Decompose an objective into 1-6 concrete tool steps + planning rationale."""
        prompt = (
            "You are AMATYA, an executive personal assistant planning how to complete a real user task end-to-end.\n"
            f"USER OBJECTIVE: {objective}\n"
            + (f"EXTRA CONTEXT: {context}\n" if context else "")
            + "\nAVAILABLE TOOLS:\n"
            f"{_PLANNER_TOOL_CATALOG}\n\n"
            "Return STRICT JSON with this exact schema:\n"
            "{\n"
            '  "strategy": "1-2 sentence explanation of your overall approach and why you chose it",\n'
            '  "decisions": [{"choice": "...", "why": "...", "alternative_rejected": "..."}],\n'
            '  "steps": [\n'
            '    {"step": 1, "title": "short title", "tool": "exact_tool_name", "parameters": {...}, "why": "why this step is needed"}\n'
            "  ]\n"
            "}\n"
            "Rules:\n"
            "- Use 1 to 6 concrete steps using ONLY tools from AVAILABLE TOOLS.\n"
            "- Do NOT just do a single shallow web_search if the task asks to compare, analyze, organize, calculate, audit, or produce a deliverable — combine research/inspection + analysis/code_interpreter + file/document creation as appropriate.\n"
            "- Use '$prev.result' or '$prev.file_path' when a step needs the previous step's output.\n"
            "- Never invent fake file paths; inspect first with file_controller if needed.\n"
        )

        data = None
        try:
            from core import gemini
            data = gemini.as_json(prompt, tier=gemini.SMART)
        except Exception:
            data = None

        steps: list[PlannedStep] = []
        decisions: list[dict[str, str]] = []

        if isinstance(data, dict) and isinstance(data.get("steps"), list) and data["steps"]:
            for idx, raw in enumerate(data["steps"][:6], start=1):
                if not isinstance(raw, dict):
                    continue
                tname = str(raw.get("tool") or "").strip()
                if not tname or tname in _BLOCKED_PLANNER_TOOLS:
                    continue
                steps.append(
                    PlannedStep(
                        step=idx,
                        title=str(raw.get("title") or f"Step {idx}: {tname}"),
                        tool=tname,
                        parameters=dict(raw.get("parameters") or {}),
                        why=str(raw.get("why") or "Required to fulfill the objective."),
                    )
                )
            for d in data.get("decisions") or []:
                if isinstance(d, dict) and d.get("choice"):
                    decisions.append({
                        "choice": str(d.get("choice", "")),
                        "why": str(d.get("why", "")),
                        "alternative_rejected": str(d.get("alternative_rejected", "")),
                    })

        # Clean deterministic fallback if LLM planner failed or returned no usable steps
        if not steps:
            steps, decisions = self._fallback_plan(objective)

        return steps, decisions

    def _fallback_plan(self, objective: str) -> tuple[list[PlannedStep], list[dict[str, str]]]:
        low = objective.lower()
        if any(k in low for k in ("file", "folder", "download", "desktop", "disk", "storage")):
            return (
                [
                    PlannedStep(
                        step=1,
                        title="Inspect local directory & disk usage",
                        tool="file_controller",
                        parameters={"action": "list", "path": "downloads" if "download" in low else "desktop"},
                        why="Gather live filesystem evidence before recommending or taking action.",
                    )
                ],
                [{"choice": "Inspect local filesystem first", "why": "Avoid guessing file names or sizes.", "alternative_rejected": "Blindly running commands without inspection"}],
            )
        if any(k in low for k in ("network", "lan", "device", "wifi", "phone", "tv", "server")):
            return (
                [
                    PlannedStep(
                        step=1,
                        title="Discover devices on local network",
                        tool="device_control",
                        parameters={"action": "discover"},
                        why="Identify live reachable devices and services on the LAN.",
                    )
                ],
                [{"choice": "Run live LAN discovery", "why": "Provides verified IPs and reachability.", "alternative_rejected": "Assuming stale cached IPs"}],
            )
        return (
            [
                PlannedStep(
                    step=1,
                    title="Research live information",
                    tool="web_search",
                    parameters={"query": objective},
                    why="Gather current, verifiable information before synthesizing a decision report.",
                )
            ],
            [{"choice": "Start with targeted live search", "why": "Ensures recommendations are grounded in current data.", "alternative_rejected": "Answering purely from stale memory"}],
        )

    # ── 2. Step-by-Step Executor ─────────────────────────────────────────────
    def execute_plan(
        self,
        steps: list[PlannedStep],
        player=None,
        session_memory=None,
    ) -> list[PlannedStep]:
        completed: list[PlannedStep] = []
        total = len(steps)

        for st in steps:
            _log(player, f"AMATYA [Task {st.step}/{total}]: {st.title} ({st.tool})…")
            resolved_params = _resolve_placeholders(st.parameters, completed)
            t0 = time.monotonic()
            try:
                raw_out = self._run_tool(st.tool, resolved_params, player=player, session_memory=session_memory)
                st.duration_ms = int((time.monotonic() - t0) * 1000)
                st.output = (raw_out or "").strip()[:4000]
                low = st.output.lower()
                if (
                    '"status": "failed"' in low
                    or '"status":"failed"' in low
                    or low.startswith("tool '") and "not available" in low
                ):
                    st.status = "failed"
                else:
                    st.status = "done"
            except Exception as exc:
                st.duration_ms = int((time.monotonic() - t0) * 1000)
                st.status = "failed"
                st.output = f"Error executing {st.tool}: {exc}"

            completed.append(st)
        return completed

    # ── 3. Structured Decision & Report Synthesizer ──────────────────────────
    def synthesize_report(
        self,
        objective: str,
        steps: list[PlannedStep],
        decisions: list[dict[str, str]],
    ) -> tuple[str, str]:
        """Generate (spoken_verdict, full_markdown_report) explaining all outcomes & choices."""
        evidence_blocks = []
        deliverables: list[str] = []
        for st in steps:
            evidence_blocks.append(
                f"Step {st.step}: {st.title}\n"
                f"  Tool: {st.tool}\n"
                f"  Why chosen: {st.why}\n"
                f"  Status: {st.status.upper()} ({st.duration_ms} ms)\n"
                f"  Output:\n{st.output[:1500]}"
            )
            deliverables.extend(_extract_file_paths(st.output))

        decisions_txt = "\n".join(
            f"- Choice: {d['choice']} | Why: {d['why']} | Rejected: {d.get('alternative_rejected', 'N/A')}"
            for d in decisions
        ) or "- Chosen based on direct tool evidence."

        synth_prompt = (
            "You are AMATYA, an elite personal assistant delivering a completed task report.\n"
            f"OBJECTIVE: {objective}\n\n"
            f"PLANNING DECISIONS:\n{decisions_txt}\n\n"
            f"EXECUTION EVIDENCE:\n" + "\n\n".join(evidence_blocks) + "\n\n"
            "Write a thorough, crystal-clear Markdown report with these exact sections:\n"
            "## Executive Verdict\n"
            "(Clear bottom-line answer / recommendation / outcome in 2-4 crisp sentences.)\n\n"
            "## Decisions Made & Why\n"
            "(Bullet list explaining EVERY key choice you made, the criteria/trade-offs used, and why alternatives were rejected.)\n\n"
            "## Detailed Findings & Execution Breakdown\n"
            "(Concrete facts, numbers, comparisons, or verified results from each executed step. Never fabricate facts not in the evidence.)\n\n"
            "## Recommended Next Steps\n"
            "(2-3 concrete, actionable follow-ups the user can trigger next.)\n"
        )

        body = ""
        try:
            from core import gemini
            body = (gemini.text(synth_prompt, tier=gemini.SMART) or "").strip()
        except Exception:
            body = ""

        if not body:
            body = self._fallback_report_body(objective, steps, decisions)

        # Append deterministic execution audit table so the user ALWAYS sees exact tool proof
        audit_rows = [
            "| # | Step | Tool | Status | Rationale |",
            "|---|---|---|---|---|",
        ]
        for st in steps:
            safe_why = st.why.replace("|", "/")[:100]
            audit_rows.append(
                f"| {st.step} | {st.title.replace('|', '/')} | `{st.tool}` | **{st.status.upper()}** ({st.duration_ms}ms) | {safe_why} |"
            )

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        full_md = (
            f"# AMATYA Executive Task Report\n"
            f"**Objective:** {objective}  \n"
            f"**Completed:** {now_str}\n\n"
            f"{body}\n\n"
            f"---\n"
            f"## Execution Audit Log\n"
            + "\n".join(audit_rows)
            + "\n"
        )
        if deliverables:
            full_md += "\n## Deliverables & Files\n" + "\n".join(f"- `{p}`" for p in dict.fromkeys(deliverables)) + "\n"

        # Extract a concise spoken verdict (first paragraph under Executive Verdict)
        verdict = self._extract_spoken_verdict(body, objective, steps)
        return verdict, full_md

    @staticmethod
    def _fallback_report_body(
        objective: str,
        steps: list[PlannedStep],
        decisions: list[dict[str, str]],
    ) -> str:
        done_cnt = sum(1 for s in steps if s.status == "done")
        dec_lines = [
            f"- **{d['choice']}**: {d['why']}"
            + (f" *(Alternative rejected: {d['alternative_rejected']})*" if d.get("alternative_rejected") else "")
            for d in decisions
        ] or ["- Selected the most direct verified tools available on the local machine."]
        step_lines = [
            f"### Step {s.step}: {s.title} (`{s.tool}` — {s.status.upper()})\n"
            f"- **Why:** {s.why}\n"
            f"- **Result:** {s.output[:600] or 'No output returned.'}"
            for s in steps
        ]
        return (
            f"## Executive Verdict\n"
            f"Completed {done_cnt}/{len(steps)} steps for: **{objective}**.\n\n"
            f"## Decisions Made & Why\n" + "\n".join(dec_lines) + "\n\n"
            f"## Detailed Findings & Execution Breakdown\n" + "\n\n".join(step_lines) + "\n\n"
            f"## Recommended Next Steps\n"
            f"- Review the findings above and tell AMATYA which follow-up action to execute next."
        )

    @staticmethod
    def _extract_spoken_verdict(body: str, objective: str, steps: list[PlannedStep]) -> str:
        m = re.search(r"##\s*Executive Verdict\s*\n+([^\n#]+(?:\n[^\n#]+)*)", body, re.IGNORECASE)
        if m:
            clean = re.sub(r"[*`#]+", "", m.group(1)).strip()
            clean = re.sub(r"\s+", " ", clean)
            if clean:
                return clean[:360]
        done_cnt = sum(1 for s in steps if s.status == "done")
        return f"Task completed ({done_cnt}/{len(steps)} steps succeeded) for: {objective}."

    # ── 4. Persistence & Full End-to-End Runner ──────────────────────────────
    def _save_report(self, objective: str, report_md: str) -> str:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = REPORTS_DIR / f"{_slugify(objective)}_{ts}.md"
        path.write_text(report_md, encoding="utf-8")
        return str(path)

    def _record_history(self, report: AssistantTaskReport) -> None:
        with _LOCK:
            HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
            items: list[dict[str, Any]] = []
            if HISTORY_PATH.exists():
                try:
                    items = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
                except Exception:
                    items = []
            items.insert(0, {
                "task_id": report.task_id,
                "objective": report.objective,
                "status": report.status,
                "verdict": report.verdict,
                "report_path": report.report_path,
                "created_at": report.created_at,
                "steps_count": len(report.steps),
            })
            HISTORY_PATH.write_text(json.dumps(items[:50], indent=2), encoding="utf-8")

    def list_reports(self, limit: int = 10) -> list[dict[str, Any]]:
        if not HISTORY_PATH.exists():
            return []
        try:
            items = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
            return items[:limit]
        except Exception:
            return []

    def run_task(
        self,
        objective: str,
        context: str = "",
        player=None,
        session_memory=None,
    ) -> AssistantTaskReport:
        task_id = uuid.uuid4().hex[:8]
        _log(player, f"AMATYA: Planning task — {objective}")

        steps, decisions = self.plan_task(objective, context=context)
        executed = self.execute_plan(steps, player=player, session_memory=session_memory)
        verdict, full_md = self.synthesize_report(objective, executed, decisions)
        report_path = self._save_report(objective, full_md)

        done_cnt = sum(1 for s in executed if s.status == "done")
        if done_cnt == len(executed) and executed:
            status = "completed"
        elif done_cnt > 0:
            status = "partial"
        else:
            status = "failed"

        deliverables = [report_path]
        for s in executed:
            for fp in _extract_file_paths(s.output):
                if fp not in deliverables:
                    deliverables.append(fp)

        report = AssistantTaskReport(
            task_id=task_id,
            objective=objective,
            status=status,
            verdict=verdict,
            report_markdown=full_md,
            report_path=report_path,
            steps=[asdict(s) for s in executed],
            decisions=decisions,
            deliverables=deliverables,
        )
        self._record_history(report)
        _show_content(player, f"Task Report — {objective[:50]}", full_md)
        _log(player, f"AMATYA: Task report saved to {report_path}")
        return report


_ENGINE: Optional[PersonalAssistantEngine] = None


def get_personal_assistant_engine() -> PersonalAssistantEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = PersonalAssistantEngine()
    return _ENGINE

