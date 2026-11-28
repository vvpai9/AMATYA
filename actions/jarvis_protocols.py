"""
actions/jarvis_protocols.py — Iconic MCU JARVIS Operational Protocols for AMATYA
================================================================================
Single-command autonomous multi-subsystem orchestration modeled directly after
Iron Man's J.A.R.V.I.S.:
  - house_party      : Parallel full-system activation (diagnostics + cyber audit + outage check + hologram studio)
  - clean_slate      : Safe workstation hygiene (temp/cache cleanup, focus/alert reset — non-destructive)
  - lullaby          : Night / standby protocol (quiet mode, audio/display wind-down, open-item summary)
  - red_alert        : Security Lockdown / Ultron Defense (LOCKDOWN posture + immediate cyber sentry audit)
  - workshop         : Malibu Workshop / Stark Lab mode (thermal/GPU/battery telemetry + Hologram Studio)
  - morning_routine  : Malibu Morning briefing (weather + news + outages + executive commitments)
  - deep_work        : Deep Focus gatekeeper (buffers non-critical alerts for N minutes)
  - status_report    : Full Suit & Estate Diagnostic ("All systems nominal, sir.")
"""
from __future__ import annotations

import concurrent.futures
import platform
import time
from datetime import datetime
from typing import Any

import psutil

from core.jarvis_guardian import get_guardian

TOOL = {
    "name": "jarvis_protocols",
    "description": (
        "Execute autonomous Iron Man J.A.R.V.I.S. multi-system operational protocols. "
        "Supports: 'house_party' (full parallel systems activation), 'clean_slate' (safe cache/workspace reset), "
        "'lullaby' (night/quiet standby mode), 'red_alert' (security lockdown & threat scan), "
        "'workshop' (Stark Lab + Spatial Hologram Studio), 'morning_routine' (full morning briefing), "
        "'deep_work' (timed focus gatekeeper), and 'status_report' (complete hardware, security, and task diagnostic)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "protocol": {
                "type": "STRING",
                "description": (
                    "Protocol name: 'house_party', 'clean_slate', 'lullaby', 'red_alert', "
                    "'workshop', 'morning_routine', 'deep_work', or 'status_report'."
                ),
            },
            "duration_minutes": {
                "type": "INTEGER",
                "description": "Duration in minutes for 'deep_work' focus mode (default 60).",
            },
            "topic": {
                "type": "STRING",
                "description": "Optional focus topic for 'deep_work' or view for 'workshop'.",
            },
            "launch_holo": {
                "type": "BOOLEAN",
                "description": "Whether to open the Spatial Hologram Studio in 'house_party' or 'workshop' (default True for workshop, False for house_party unless requested).",
            },
        },
        "required": ["protocol"],
    },
    "tier": "core",
    "brief": "Run autonomous JARVIS protocols (House Party, Clean Slate, Lullaby, Red Alert, Workshop, Morning Routine, Deep Work, Status Report).",
}

_ALIASES = {
    "house party": "house_party",
    "house_party_protocol": "house_party",
    "clean slate": "clean_slate",
    "clean_slate_protocol": "clean_slate",
    "sleep": "lullaby",
    "sleep_mode": "lullaby",
    "night": "lullaby",
    "night_mode": "lullaby",
    "goodnight": "lullaby",
    "lockdown": "red_alert",
    "ultron": "red_alert",
    "security_lockdown": "red_alert",
    "stark_lab": "workshop",
    "lab": "workshop",
    "lab_mode": "workshop",
    "morning": "morning_routine",
    "wake_up": "morning_routine",
    "focus": "deep_work",
    "focus_mode": "deep_work",
    "status": "status_report",
    "diagnostics": "status_report",
    "full_diagnostics": "status_report",
    "suit_check": "status_report",
}


def _collect_hardware_snapshot() -> dict[str, Any]:
    cpu = psutil.cpu_percent(interval=0.2)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    batt = psutil.sensors_battery()
    batt_str = f"{round(batt.percent)}% ({'AC' if batt.power_plugged else 'Battery'})" if batt else "AC / Desktop"
    max_temp = None
    try:
        from actions.armor_diagnostics import read_thermal_zones
        zones = read_thermal_zones()
        if zones:
            max_temp = max(z["temp_c"] for z in zones)
    except Exception:
        pass
    return {
        "cpu_pct": round(cpu, 1),
        "ram_pct": round(mem.percent, 1),
        "ram_used_gb": round(mem.used / (1024 ** 3), 1),
        "ram_total_gb": round(mem.total / (1024 ** 3), 1),
        "disk_pct": round(disk.percent, 1),
        "disk_free_gb": round(disk.free / (1024 ** 3), 1),
        "battery": batt_str,
        "max_temp_c": max_temp,
        "os": f"{platform.system()} {platform.release()}",
    }


def _run_status_report(player) -> str:
    guardian = get_guardian()
    hw = _collect_hardware_snapshot()
    posture = guardian.get_posture()
    temp_str = f"{hw['max_temp_c']}°C" if hw["max_temp_c"] is not None else "N/A"

    nominal = hw["cpu_pct"] < 85 and hw["ram_pct"] < 88 and hw["disk_pct"] < 92
    verdict = "ALL SYSTEMS NOMINAL" if nominal else "ELEVATED LOAD DETECTED"

    md = (
        f"# ⚛ AMATYA — Full Suit & Workstation Diagnostics\n"
        f"**Status:** `{verdict}` | **Alert Posture:** `{posture['alert_level']}` | **Time:** `{datetime.now().strftime('%I:%M %p')}`\n\n"
        f"| Subsystem | Telemetry |\n"
        f"| :--- | :--- |\n"
        f"| **CPU Utilization** | `{hw['cpu_pct']}%` |\n"
        f"| **Memory** | `{hw['ram_used_gb']} / {hw['ram_total_gb']} GB ({hw['ram_pct']}%)` |\n"
        f"| **Storage Free** | `{hw['disk_free_gb']} GB ({100 - hw['disk_pct']:.1f}% free)` |\n"
        f"| **Peak Thermal** | `{temp_str}` |\n"
        f"| **Power** | `{hw['battery']}` |\n"
        f"| **Focus Mode** | `{'ACTIVE (' + str(posture['focus_remaining_min']) + 'm left)' if posture['focus_active'] else 'OFF'}` |\n"
        f"| **Quiet Mode** | `{'ON' if posture['quiet_mode'] else 'OFF'}` |\n"
        f"| **Open Commitments** | `{posture['open_commitments']}` |\n"
    )
    if player:
        player.show_content("AMATYA — System Diagnostics", md)
        player.write_log(f"PROTOCOL: Status Report — {verdict} (CPU {hw['cpu_pct']}%, RAM {hw['ram_pct']}%)")

    return (
        f"{'All systems nominal, sir.' if nominal else 'Elevated system load detected, sir.'} "
        f"CPU at {hw['cpu_pct']} percent, memory at {hw['ram_pct']} percent, "
        f"{hw['disk_free_gb']} gigabytes free, power {hw['battery']}, "
        f"with {posture['open_commitments']} open executive commitments."
    )


def _run_house_party(parameters: dict, player) -> str:
    guardian = get_guardian()
    guardian.set_quiet_mode(False)
    guardian.stop_focus_mode()
    guardian.set_alert_level("ELEVATED")

    results: dict[str, str] = {}

    def _hw():
        hw = _collect_hardware_snapshot()
        return f"CPU {hw['cpu_pct']}%, RAM {hw['ram_pct']}%, Disk {hw['disk_free_gb']} GB free, Power {hw['battery']}"

    def _outages():
        try:
            from core.news_service import check_all_outages
            scan = check_all_outages()
            down = scan.get("active_outages_count", 0)
            deg = len(scan.get("degraded_services", []))
            return f"{scan.get('total_monitored', 0)} services monitored ({down} outages, {deg} degraded)"
        except Exception as exc:
            return f"Telemetry skipped ({exc})"

    def _cyber():
        try:
            from actions.cyber_security import cyber_security
            res = cyber_security({"action": "deep_system_scan"}, player=None)
            return str(res)[:240]
        except Exception as exc:
            return f"Security scan skipped ({exc})"

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_hw = pool.submit(_hw)
        f_out = pool.submit(_outages)
        f_cyb = pool.submit(_cyber)
        for key, fut in (("hardware", f_hw), ("outages", f_out), ("security", f_cyb)):
            try:
                results[key] = fut.result(timeout=8.0)
            except Exception as exc:
                results[key] = f"Pending ({exc})"

    holo_note = ""
    if parameters.get("launch_holo"):
        try:
            from actions.holo_assistant import holo_assistant
            holo_note = "\n- **Spatial Hologram Studio:** " + holo_assistant({"view": "assembly"}, player=player)
        except Exception:
            pass

    md = (
        f"# ⚡ HOUSE PARTY PROTOCOL — ACTIVE\n"
        f"**Timestamp:** `{datetime.now().strftime('%I:%M:%S %p')}` | **Posture:** `ELEVATED`\n\n"
        f"- **Hardware Telemetry:** {results['hardware']}\n"
        f"- **Global Service Grid:** {results['outages']}\n"
        f"- **Cyber Posture:** {results['security']}{holo_note}\n"
    )
    if player:
        player.show_content("HOUSE PARTY PROTOCOL", md)
        player.write_log("PROTOCOL: House Party Protocol executed across all subsystems.")

    return (
        f"House Party Protocol engaged, sir. {results['hardware']}. "
        f"Global telemetry reports {results['outages']}. All subsystems are online and standing by."
    )


def _run_clean_slate(player) -> str:
    guardian = get_guardian()
    guardian.set_alert_level("NORMAL")
    guardian.set_quiet_mode(False)
    guardian.stop_focus_mode()

    cleanup_summary = "System caches checked."
    try:
        from actions.cyber_security import cyber_security
        cleanup_summary = str(cyber_security({"action": "clean_temp_files"}, player=None))
    except Exception as exc:
        cleanup_summary = f"Temp cleanup unavailable ({exc})"

    md = (
        f"# 🧹 CLEAN SLATE PROTOCOL — COMPLETE\n"
        f"**Posture:** `NORMAL` | **Focus/Quiet Mode:** `RESET`\n\n"
        f"- **Workspace Hygiene:** {cleanup_summary}\n"
        f"- **Personal Files:** 100% untouched (safe non-destructive reset).\n"
    )
    if player:
        player.show_content("CLEAN SLATE PROTOCOL", md)
        player.write_log("PROTOCOL: Clean Slate Protocol completed safely.")

    return f"Clean Slate Protocol complete, sir. Operational posture reset to normal. {cleanup_summary[:180]}"


def _run_lullaby(player) -> str:
    guardian = get_guardian()
    guardian.set_quiet_mode(True)
    guardian.stop_focus_mode()
    guardian.set_alert_level("NORMAL")

    open_items = guardian.list_commitments(include_done=False)
    items_md = "\n".join(f"- [{it['priority'].upper()}] {it['title']}" for it in open_items[:6]) or "- None pending."

    md = (
        f"# 🌙 LULLABY PROTOCOL — STANDBY WATCH\n"
        f"**Quiet Mode:** `ENABLED` | **Proactive Interruptions:** `SUPPRESSED`\n\n"
        f"### Carried Over for Tomorrow ({len(open_items)} open)\n{items_md}\n"
    )
    if player:
        player.show_content("LULLABY PROTOCOL", md)
        player.write_log("PROTOCOL: Lullaby Protocol engaged — quiet standby active.")

    return (
        f"Lullaby Protocol engaged, sir. Quiet mode is active and non-critical alerts are suppressed. "
        f"You have {len(open_items)} item{'s' if len(open_items) != 1 else ''} safely logged for tomorrow. Goodnight."
    )


def _run_red_alert(player) -> str:
    guardian = get_guardian()
    guardian.set_alert_level("LOCKDOWN")
    guardian.set_quiet_mode(False)

    sec_report = "Active network & socket inspection completed."
    try:
        from actions.cyber_security import cyber_security
        sec_report = str(cyber_security({"action": "deep_system_scan"}, player=None))
    except Exception as exc:
        sec_report = f"Security scan error: {exc}"

    md = (
        f"# 🛡️ RED ALERT — ULTRON DEFENSE LOCKDOWN\n"
        f"**Posture:** `LOCKDOWN` | **Timestamp:** `{datetime.now().strftime('%I:%M:%S %p')}`\n\n"
        f"### Live Security Audit\n{sec_report}\n"
    )
    if player:
        player.show_content("RED ALERT — SECURITY LOCKDOWN", md)
        player.write_log("PROTOCOL: RED ALERT Lockdown engaged.")

    return f"Red Alert Lockdown engaged, sir. Alert posture set to maximum. {sec_report[:200]}"


def _run_workshop(parameters: dict, player) -> str:
    guardian = get_guardian()
    guardian.set_quiet_mode(False)
    hw = _collect_hardware_snapshot()

    view = (parameters.get("topic") or "assembly").strip().lower()
    if view not in ("assembly", "body", "rocket"):
        view = "assembly"

    holo_msg = "Spatial Hologram Studio ready."
    if parameters.get("launch_holo", True):
        try:
            from actions.holo_assistant import holo_assistant
            holo_msg = holo_assistant({"view": view}, player=player)
        except Exception as exc:
            holo_msg = f"Hologram launch skipped ({exc})"

    md = (
        f"# 🔧 MALIBU WORKSHOP — ENGINEERING MODE\n"
        f"**Hardware:** CPU `{hw['cpu_pct']}%` | RAM `{hw['ram_pct']}%` | Peak Temp `{hw['max_temp_c'] or 'N/A'}°C`\n\n"
        f"- **Spatial Interface:** {holo_msg}\n"
        f"- **Available Labs:** `stark_lab`, `code_interpreter`, `autonomous_code_agent`, `rea_tool`\n"
    )
    if player:
        player.show_content("MALIBU WORKSHOP — READY", md)
        player.write_log("PROTOCOL: Malibu Workshop engineering mode active.")

    return f"Workshop mode online, sir. {holo_msg} Hardware is at {hw['cpu_pct']} percent CPU and ready for engineering."


def _run_morning_routine(player) -> str:
    guardian = get_guardian()
    guardian.set_quiet_mode(False)
    guardian.set_alert_level("NORMAL")

    open_items = guardian.list_commitments(include_done=False)
    brief_spoken = ""
    try:
        from core.news_service import generate_news_briefing
        res = generate_news_briefing(period="morning", player=player)
        brief_spoken = res.get("spoken_summary", "")
    except Exception:
        pass

    items_summary = (
        f" You also have {len(open_items)} open executive commitment{'s' if len(open_items) != 1 else ''}: "
        + ", ".join(it["title"] for it in open_items[:3]) + "."
        if open_items else " Your executive commitment queue is clear."
    )
    if brief_spoken:
        return f"Good morning, sir. {brief_spoken}{items_summary}"
    return f"Good morning, sir. All systems are online.{items_summary}"


def _run_deep_work(parameters: dict, player) -> str:
    guardian = get_guardian()
    mins = int(parameters.get("duration_minutes") or 60)
    topic = (parameters.get("topic") or "Deep Work").strip()
    info = guardian.start_focus_mode(minutes=mins, topic=topic)

    md = (
        f"# 🎯 DEEP WORK PROTOCOL — ACTIVE\n"
        f"**Objective:** `{info['topic']}`\n"
        f"**Duration:** `{info['minutes']} minutes` (until `{info['ends_at']}`)\n\n"
        f"Non-critical notifications are buffered. Only critical hardware or security alerts will break through.\n"
    )
    if player:
        player.show_content("DEEP WORK PROTOCOL", md)
        player.write_log(f"PROTOCOL: Deep Work engaged for {info['minutes']}m ({info['topic']}).")

    return (
        f"Deep Work Protocol engaged for {info['minutes']} minutes on {info['topic']}, sir. "
        f"I will hold non-critical interruptions until {info['ends_at']}."
    )


def jarvis_protocols(parameters: dict, player=None, session_memory=None) -> str:
    """Execute a named JARVIS operational protocol."""
    raw = (parameters.get("protocol") or "status_report").strip().lower()
    proto = _ALIASES.get(raw, raw)

    try:
        if proto == "house_party":
            return _run_house_party(parameters, player)
        if proto == "clean_slate":
            return _run_clean_slate(player)
        if proto == "lullaby":
            return _run_lullaby(player)
        if proto == "red_alert":
            return _run_red_alert(player)
        if proto == "workshop":
            return _run_workshop(parameters, player)
        if proto == "morning_routine":
            return _run_morning_routine(player)
        if proto == "deep_work":
            return _run_deep_work(parameters, player)
        if proto == "status_report":
            return _run_status_report(player)
        return (
            f"Unknown protocol '{raw}', sir. Available protocols are: "
            "house_party, clean_slate, lullaby, red_alert, workshop, morning_routine, deep_work, and status_report."
        )
    except Exception as exc:
        return f"Protocol '{proto}' encountered an error, sir: {exc}"


TOOL["handler"] = jarvis_protocols
run = jarvis_protocols

