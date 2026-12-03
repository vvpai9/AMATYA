"""
actions/personal_assistant.py — End-to-End Personal Assistant Task Runner for AMATYA.
=====================================================================================
Give AMATYA any real-world objective ("compare the top 3 mechanical keyboards under
Rs 10k and recommend one", "audit my Downloads folder and tell me what's eating space",
"research solar inverter options for a 3BHK and save a report", "check all devices on
my network and tell me which ones I can control") and AMATYA will:

  1. Dynamically plan concrete steps using its real tools (with rationale for each choice).
  2. Execute every step and collect verifiable evidence.
  3. Synthesize a full Executive Task Report explaining its verdict, decisions & trade-offs,
     rejected alternatives, findings, and recommended next steps.
  4. Display the full report on the HUD, save it to ~/Documents/AMATYA_Reports/, and speak
     a concise executive summary.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from core import outcome
from core.personal_assistant_engine import get_personal_assistant_engine, _say, _log, _show_content


def personal_assistant(
    parameters: dict[str, Any] | None = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    action = str(params.get("action") or "execute_task").strip().lower()
    engine = get_personal_assistant_engine()

    if action in ("list_reports", "list", "history"):
        items = engine.list_reports(limit=int(params.get("limit", 10) or 10))
        if not items:
            return outcome.done("personal_assistant", result="No completed task reports yet.", reports=[])
        lines = [
            f"- [{it['created_at']}] ({it['status'].upper()}) {it['objective']} → {it['report_path']}"
            for it in items
        ]
        md = "# Completed AMATYA Task Reports\n\n" + "\n".join(lines)
        _show_content(player, "Completed Task Reports", md)
        return outcome.done("personal_assistant", result=f"Found {len(items)} completed report(s).", reports=items)

    if action in ("last_report", "show_last", "latest_report"):
        items = engine.list_reports(limit=1)
        if not items:
            return outcome.done("personal_assistant", result="No completed task reports exist yet.")
        latest = items[0]
        p = Path(latest["report_path"])
        if p.is_file():
            content = p.read_text(encoding="utf-8", errors="replace")
            _show_content(player, f"Report — {latest['objective'][:50]}", content)
        return outcome.done(
            "personal_assistant",
            result=f"Showing last report for '{latest['objective']}': {latest['verdict']}",
            report_path=latest["report_path"],
            verdict=latest["verdict"],
        )

    # Default: execute_task
    objective = str(params.get("objective") or params.get("task") or params.get("goal") or "").strip()
    if not objective:
        return outcome.failed("personal_assistant", "Please specify an 'objective' for the task.")

    context = str(params.get("context") or params.get("notes") or "").strip()
    run_bg = bool(params.get("background", False))

    if run_bg:
        def _bg():
            try:
                rep = engine.run_task(objective, context=context, player=player, session_memory=session_memory)
                _say(
                    player,
                    f"Announce clearly that the task '{objective}' is complete. "
                    f"Executive verdict: {rep.verdict}. Mention that the full detailed report "
                    f"with reasoning is on screen and saved to {Path(rep.report_path).name}.",
                )
            except Exception as exc:
                _log(player, f"AMATYA: Background task failed: {exc}")
                _say(player, f"Tell the user the background task '{objective}' failed: {exc}")

        threading.Thread(target=_bg, daemon=True, name="amatya-pa-task").start()
        return outcome.started(
            "personal_assistant",
            objective=objective,
            message=f"Started executing '{objective}' in the background. I will display the full report and brief you as soon as it is done.",
        )

    try:
        report = engine.run_task(objective, context=context, player=player, session_memory=session_memory)
        return outcome.done(
            "personal_assistant",
            task_id=report.task_id,
            status=report.status,
            verdict=report.verdict,
            report_path=report.report_path,
            steps_completed=sum(1 for s in report.steps if s["status"] == "done"),
            steps_total=len(report.steps),
            decisions=report.decisions,
            deliverables=report.deliverables,
            summary=(
                f"{report.verdict} "
                f"(Full report with rationale and {len(report.steps)}-step audit log displayed on screen "
                f"and saved to {report.report_path}.)"
            ),
        )
    except Exception as exc:
        return outcome.failed("personal_assistant", f"Task execution failed: {exc}", objective=objective)


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "personal_assistant",
    "description": (
        "End-to-end Personal Assistant & Autonomous Task Executor. Use this WHENEVER "
        "the user gives a real task, research-and-recommend request, multi-step workflow, "
        "audit, comparison, planning job, or asks you to figure something out and deliver "
        "a thorough result — instead of giving a shallow one-liner or bare web_search. "
        "It dynamically plans the best steps across AMATYA's tools, executes every step, "
        "explains WHY each choice/recommendation was made (including rejected alternatives), "
        "displays a structured Executive Task Report on screen, saves it to "
        "~/Documents/AMATYA_Reports/, and returns a concise spoken verdict. "
        "Actions: 'execute_task' (default), 'last_report', 'list_reports'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "One of: 'execute_task' (default), 'last_report', 'list_reports'.",
            },
            "objective": {
                "type": "STRING",
                "description": "The full task or goal the user wants completed end-to-end.",
            },
            "context": {
                "type": "STRING",
                "description": "Optional constraints, budget, preferences, or extra context.",
            },
            "background": {
                "type": "BOOLEAN",
                "description": "Set true for long multi-step tasks so AMATYA works in the background and announces when the report is ready.",
            },
        },
        "required": ["action"],
    },
    "handler": personal_assistant,
}

