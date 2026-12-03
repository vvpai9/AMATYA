"""
actions/executive_assistant.py — Human-Grade Executive Assistant & Chief of Staff
=================================================================================
Gives AMATYA the day-to-day autonomy and judgment of a real human personal
assistant (without a body), modeled after Iron Man's J.A.R.V.I.S.:
  - plan_day           : Synthesizes priorities, commitments & time blocks into a daily plan
  - prep_meeting       : Researches a person/company/topic and builds a meeting dossier
  - track_followup     : Persists promises, waiting-on items & deadlines in Guardian memory
  - check_followups    : Reviews open and urgent executive commitments
  - complete_followup  : Marks a commitment done
  - advise_decision    : Calm, first-principles trade-off analysis & decisive recommendation
  - end_of_day_review  : Daily wrap-up, wins, carry-overs & tomorrow prep
  - delegate_goal      : Hands a complex multi-step objective to AMATYA's autonomous orchestrator
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from core.jarvis_guardian import get_guardian

TOOL = {
    "name": "executive_assistant",
    "description": (
        "Act as a human-grade personal executive assistant and Chief of Staff. "
        "Actions: 'plan_day' (build prioritized time-blocked daily schedule), "
        "'prep_meeting' (research & compile a meeting/call brief), "
        "'track_followup' (remember a commitment, promise, or person to follow up with), "
        "'check_followups' (list open commitments & deadlines), "
        "'complete_followup' (mark a commitment complete), "
        "'advise_decision' (structured first-principles decision analysis with clear recommendation), "
        "'end_of_day_review' (daily debrief & tomorrow prep), and "
        "'delegate_goal' (autonomously execute a complex multi-step objective)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "One of: 'plan_day', 'prep_meeting', 'track_followup', 'check_followups', "
                    "'complete_followup', 'advise_decision', 'end_of_day_review', 'delegate_goal'."
                ),
            },
            "title": {
                "type": "STRING",
                "description": "Commitment title, meeting topic, decision question, or goal description.",
            },
            "person": {
                "type": "STRING",
                "description": "Person or organization involved (for track_followup or prep_meeting).",
            },
            "due": {
                "type": "STRING",
                "description": "Due date or deadline (e.g., 'today 5pm', '2026-11-30', 'Friday').",
            },
            "priority": {
                "type": "STRING",
                "description": "Priority level: 'low', 'normal', 'high', or 'urgent'.",
            },
            "notes": {
                "type": "STRING",
                "description": "Extra context, constraints, or options for the task.",
            },
        },
        "required": ["action"],
    },
    "tier": "core",
    "brief": "Human-like executive assistant: plan day, prep meetings, track follow-ups, advise decisions, end-of-day debrief, delegate goals.",
}


def _ask_model(prompt: str, fallback: str, smart: bool = True) -> str:
    try:
        from core import gemini
        tier = gemini.SMART if smart else gemini.FAST
        ans = gemini.text(prompt, tier=tier)
        if ans and ans.strip():
            return ans.strip()
    except Exception:
        pass
    return fallback


def _plan_day(parameters: dict, player) -> str:
    guardian = get_guardian()
    open_items = guardian.list_commitments(include_done=False)
    extra = (parameters.get("notes") or parameters.get("title") or "").strip()
    now_str = datetime.now().strftime("%A, %B %d, %Y — %I:%M %p")

    items_txt = "\n".join(
        f"- [{it['priority'].upper()}] {it['title']}"
        + (f" (with {it['person']})" if it.get("person") else "")
        + (f" — due {it['due']}" if it.get("due") else "")
        for it in open_items
    ) or "- No pre-logged commitments."

    fallback = (
        f"# 📅 Executive Daily Plan — {now_str}\n\n"
        f"### Open Commitments\n{items_txt}\n\n"
        f"### Focus Guidance\n"
        f"- Block 90 minutes for your highest-leverage task first.\n"
        f"- Batch messages and follow-ups into two fixed windows.\n"
    )
    prompt = (
        f"You are AMATYA, a sharp JARVIS-like Chief of Staff. Current time: {now_str}.\n"
        f"Open executive commitments:\n{items_txt}\n"
        f"Additional user notes/goals today: {extra or 'None'}\n\n"
        "Create a crisp, realistic, time-blocked Markdown daily plan starting from the current time, "
        "with Top 3 Priorities, Time Blocks, and 1 Proactive Recommendation. Keep it concise and actionable."
    )
    plan_md = _ask_model(prompt, fallback, smart=True)
    if player:
        player.show_content("AMATYA — Daily Executive Plan", plan_md)
        player.write_log("EXECUTIVE: Generated prioritized daily plan.")
    return (
        f"I have compiled your daily plan on screen, sir, incorporating "
        f"{len(open_items)} open commitment{'s' if len(open_items) != 1 else ''}. "
        "Your top priority block is scheduled first."
    )


def _prep_meeting(parameters: dict, player) -> str:
    topic = (parameters.get("title") or "").strip()
    person = (parameters.get("person") or "").strip()
    notes = (parameters.get("notes") or "").strip()
    subject = " — ".join(x for x in (person, topic) if x) or "Upcoming Meeting"

    # Pull any relevant facts from long-term memory
    mem_ctx = ""
    try:
        from memory.memory_manager import search_memory
        mem_ctx = str(search_memory(subject, limit=5) or "")
    except Exception:
        pass

    fallback = (
        f"# 🗂️ Meeting Briefing: {subject}\n\n"
        f"### Context\n{notes or 'Standard executive sync.'}\n\n"
        f"### Memory Notes\n{mem_ctx or 'No prior records found.'}\n\n"
        f"### Recommended Structure\n"
        f"1. Align on objective in the first 2 minutes.\n"
        f"2. Surface key risks or blockers early.\n"
        f"3. Lock concrete owners and next-step dates before closing.\n"
    )
    prompt = (
        f"You are AMATYA preparing an executive meeting dossier like JARVIS.\n"
        f"Meeting Subject: {subject}\n"
        f"User Notes: {notes or 'None'}\n"
        f"Prior Memory Context: {mem_ctx or 'None'}\n\n"
        "Produce a crisp Markdown briefing with: 1) Objective & Stakes, 2) Key Talking Points, "
        "3) 3 Sharp Questions to Ask, and 4) Ideal Outcome / Next Steps."
    )
    dossier = _ask_model(prompt, fallback, smart=True)
    if player:
        player.show_content(f"Meeting Brief — {subject}", dossier)
        player.write_log(f"EXECUTIVE: Prepared meeting dossier for {subject}.")
    return f"Your briefing dossier for {subject} is ready on screen, sir, complete with talking points and key questions."


def _track_followup(parameters: dict, player) -> str:
    title = (parameters.get("title") or "").strip()
    if not title:
        return "Please tell me what commitment or follow-up you would like me to track, sir."
    guardian = get_guardian()
    entry = guardian.add_commitment(
        title=title,
        person=parameters.get("person", ""),
        due=parameters.get("due", ""),
        priority=parameters.get("priority", "normal"),
        notes=parameters.get("notes", ""),
    )
    if player:
        player.write_log(f"EXECUTIVE: Logged follow-up [{entry['id']}] {entry['title']}")
    who = f" with {entry['person']}" if entry["person"] else ""
    due = f" for {entry['due']}" if entry["due"] else ""
    return f"Logged, sir. I will track '{entry['title']}'{who}{due} and remind you when it is due."


def _check_followups(player) -> str:
    guardian = get_guardian()
    items = guardian.list_commitments(include_done=False)
    if not items:
        return "Your executive commitment queue is completely clear, sir."

    lines = ["# 📋 Open Executive Commitments & Follow-Ups\n"]
    lines.append("| ID | Priority | Commitment | Person | Due |")
    lines.append("| :--- | :---: | :--- | :--- | :--- |")
    for it in items:
        lines.append(
            f"| `{it['id']}` | **{it['priority'].upper()}** | {it['title']} | {it.get('person') or '—'} | {it.get('due') or '—'} |"
        )
    if player:
        player.show_content("AMATYA — Open Commitments", "\n".join(lines))
    top = ", ".join(it["title"] for it in items[:3])
    return f"You have {len(items)} open commitment{'s' if len(items) != 1 else ''}, sir: {top}."


def _complete_followup(parameters: dict, player) -> str:
    query = (parameters.get("title") or parameters.get("person") or "").strip()
    if not query:
        return "Specify the commitment title or ID to mark complete, sir."
    guardian = get_guardian()
    done = guardian.complete_commitment(query)
    if not done:
        return f"I could not find an open commitment matching '{query}', sir."
    if player:
        player.write_log(f"EXECUTIVE: Completed commitment [{done['id']}] {done['title']}")
    return f"Marked '{done['title']}' as complete, sir."


def _advise_decision(parameters: dict, player) -> str:
    question = (parameters.get("title") or parameters.get("notes") or "").strip()
    if not question:
        return "State the decision or trade-off you are weighing, sir, and I will analyze it."
    notes = (parameters.get("notes") or "").strip()

    fallback = (
        f"# ⚖️ Strategic Decision Brief\n**Question:** {question}\n\n"
        f"- **First-Principles Frame:** Identify the irreversible constraint vs. reversible experiments.\n"
        f"- **Recommendation:** Choose the option that preserves maximum optionality while delivering measurable progress within 7 days.\n"
    )
    prompt = (
        "You are AMATYA, advising like Iron Man's J.A.R.V.I.S. — calm, razor-sharp, decisive.\n"
        f"Decision: {question}\nContext: {notes or 'None'}\n\n"
        "Respond in concise Markdown with:\n"
        "1. **Bottom-Line Recommendation** (take a clear stance in 1-2 sentences)\n"
        "2. **Options & Trade-Offs** (compact table)\n"
        "3. **Hidden Risks / Second-Order Effects**\n"
        "4. **Immediate Next Step**"
    )
    advice = _ask_model(prompt, fallback, smart=True)
    if player:
        player.show_content("AMATYA — Decision Analysis", advice)
        player.write_log(f"EXECUTIVE: Decision analysis prepared for: {question[:60]}")
    first_line = next((ln.strip("#* ") for ln in advice.splitlines() if ln.strip() and not ln.startswith("#")), "")
    return f"Decision analysis is on screen, sir. {first_line[:220]}"


def _end_of_day_review(player) -> str:
    guardian = get_guardian()
    all_items = guardian.list_commitments(include_done=True)
    today = datetime.now().strftime("%Y-%m-%d")
    done_today = [it for it in all_items if it.get("status") == "done" and str(it.get("completed_at", "")).startswith(today)]
    still_open = [it for it in all_items if it.get("status") != "done"]

    md = (
        f"# 🌆 End-of-Day Executive Debrief — {datetime.now().strftime('%A, %b %d')}\n\n"
        f"### Completed Today ({len(done_today)})\n"
        + ("\n".join(f"- ✅ {it['title']}" for it in done_today) or "- No commitments closed today.")
        + f"\n\n### Carrying Forward ({len(still_open)})\n"
        + ("\n".join(f"- ⏳ [{it['priority'].upper()}] {it['title']}" for it in still_open[:8]) or "- Slate is clean for tomorrow.")
        + "\n\n*Say 'Initiate Lullaby Protocol' whenever you are ready to wind down.*"
    )
    if player:
        player.show_content("AMATYA — End-of-Day Debrief", md)
        player.write_log(f"EXECUTIVE: End-of-day debrief ({len(done_today)} done, {len(still_open)} open).")
    return (
        f"End-of-day debrief is on screen, sir. You closed {len(done_today)} item{'s' if len(done_today) != 1 else ''} today, "
        f"with {len(still_open)} carried forward. Ready to initiate Lullaby Protocol whenever you wish."
    )


def _delegate_goal(parameters: dict, player) -> str:
    goal = (parameters.get("title") or parameters.get("notes") or "").strip()
    if not goal:
        return "Tell me the objective you would like me to execute autonomously, sir."
    try:
        from actions.personal_assistant import personal_assistant
        return str(personal_assistant(
            {
                "action": "execute_task",
                "objective": goal,
                "context": str(parameters.get("notes") or ""),
                "background": bool(parameters.get("background", False)),
            },
            player=player,
        ))
    except Exception:
        # Clean fallback: log as tracked executive item so nothing is ever lost
        guardian = get_guardian()
        entry = guardian.add_commitment(title=goal, priority="high", notes="Delegated autonomous goal")
        return f"I have queued '{entry['title']}' in your autonomous executive queue, sir."


def executive_assistant(parameters: dict, player=None, session_memory=None) -> str:
    """Human-like personal executive assistant dispatcher."""
    action = (parameters.get("action") or "check_followups").strip().lower()
    try:
        if action in ("plan_day", "daily_agenda", "plan"):
            return _plan_day(parameters, player)
        if action in ("prep_meeting", "meeting_prep", "brief"):
            return _prep_meeting(parameters, player)
        if action in ("track_followup", "add_followup", "track", "remember_commitment"):
            return _track_followup(parameters, player)
        if action in ("check_followups", "list_followups", "commitments"):
            return _check_followups(player)
        if action in ("complete_followup", "done_followup", "complete"):
            return _complete_followup(parameters, player)
        if action in ("advise_decision", "decide", "advise"):
            return _advise_decision(parameters, player)
        if action in ("end_of_day_review", "debrief", "eod"):
            return _end_of_day_review(player)
        if action in ("delegate_goal", "delegate", "autonomous_goal"):
            return _delegate_goal(parameters, player)
        return (
            f"Unknown executive action '{action}', sir. Supported actions: "
            "plan_day, prep_meeting, track_followup, check_followups, complete_followup, "
            "advise_decision, end_of_day_review, delegate_goal."
        )
    except Exception as exc:
        return f"Executive assistant action '{action}' encountered an error, sir: {exc}"


TOOL["handler"] = executive_assistant
run = executive_assistant

