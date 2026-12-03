"""
actions/device_control.py — Connected Devices, Android Phone, Redmi TV & SSH Control for AMATYA.
"""
from __future__ import annotations

from typing import Any

from core import outcome
from core.device_manager import get_device_manager

SKILL_METADATA = {
    "name": "device_control",
    "version": "1.0.0",
    "description": "Discover and control connected devices (Android phone via KDE Connect/ADB, Redmi Android TV via ADB over LAN, and remote Linux computers via SSH/SCP).",
    "capabilities": [
        "network_discovery",
        "android_phone_integration",
        "android_tv_control",
        "remote_ssh_execution",
        "file_transfer",
    ],
    "permissions": ["network", "device_control", "file_read"],
    "dependencies": [],
    "supported_actions": [
        "discover",
        "register",
        "send_file",
        "ring_phone",
        "share_clipboard",
        "phone_status",
        "phone_launch_app",
        "tv_key",
        "tv_power",
        "tv_volume",
        "tv_launch_app",
        "tv_cast_url",
        "tv_status",
        "setup_tv",
        "pair_tv",
        "ssh_exec",
        "ssh_transfer",
        "ssh_status",
        "probe_device",
        "wake_device",
        "pair_kdeconnect",
        "connect_adb",
        "ssh_terminal",
        "setup_ssh_key",
        "remote_update",
        "remote_reboot",
        "remote_shutdown",
    ],
    "security_level": "high",
}

TOOL = {
    "name": "device_control",
    "description": (
        "AMATYA Connected Devices & Multi-Device LAN Control subsystem. Discover "
        "and probe ANY device on the local network ('discover', 'probe_device'); "
        "pair additional phones/tablets/PCs via KDE Connect ('pair_kdeconnect') or "
        "Wi-Fi ADB ('connect_adb'); wake sleeping LAN PCs via Wake-on-LAN ('wake_device'); "
        "open interactive SSH terminals ('ssh_terminal'), set up SSH keys ('setup_ssh_key'), "
        "or remotely update/reboot/shutdown other LAN computers ('remote_update', "
        "'remote_reboot', 'remote_shutdown'); transfer files/ring/check status on Android "
        "phones; and control Android TVs."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "Action: 'discover', 'probe_device', 'register', 'wake_device', "
                    "'pair_kdeconnect', 'connect_adb', 'send_file', 'ring_phone', "
                    "'share_clipboard', 'phone_status', 'phone_launch_app', "
                    "'tv_key', 'tv_power', 'tv_volume', 'tv_launch_app', 'tv_cast_url', "
                    "'tv_status', 'setup_tv', 'pair_tv', 'ssh_exec', 'ssh_transfer', "
                    "'ssh_status', 'ssh_terminal', 'setup_ssh_key', 'remote_update', "
                    "'remote_reboot', 'remote_shutdown'."
                ),
            },
            "device": {
                "type": "STRING",
                "description": "Target device ID or name ('phone', 'redmi_tv', 'home_server').",
            },
            "file_path": {
                "type": "STRING",
                "description": "Local file path for 'send_file' or 'ssh_transfer'.",
            },
            "remote_path": {
                "type": "STRING",
                "description": "Remote destination path for 'ssh_transfer'.",
            },
            "text": {
                "type": "STRING",
                "description": "Text content for 'share_clipboard'.",
            },
            "app_name": {
                "type": "STRING",
                "description": "App name to launch on phone or TV (e.g. 'youtube', 'netflix', 'vlc').",
            },
            "key_command": {
                "type": "STRING",
                "description": "TV remote key ('power', 'home', 'back', 'up', 'down', 'left', 'right', 'select', 'mute', 'play_pause', 'tv_input').",
            },
            "volume_pct": {
                "type": "INTEGER",
                "description": "Volume percentage (0-100) for 'tv_volume'.",
            },
            "media_url": {
                "type": "STRING",
                "description": "Media URL to cast or open on the TV.",
            },
            "remote_command": {
                "type": "STRING",
                "description": "Shell command to run on remote SSH host.",
            },
            "code": {
                "type": "STRING",
                "description": "Pairing code (PIN) displayed on TV screen for 'pair_tv'.",
            },
            "ip_address": {"type": "STRING"},
            "mac_address": {"type": "STRING", "description": "MAC address for Wake-on-LAN or device registration."},
            "ssh_user": {"type": "STRING", "description": "SSH username for remote LAN computers."},
            "ssh_port": {"type": "INTEGER", "description": "SSH or ADB port (default 22 for SSH, 5555 for ADB)."},
            "device_type": {"type": "STRING"},
            "authorized": {"type": "BOOLEAN"},
        },
        "required": ["action"],
    },
}


def execute(
    parameters: dict[str, Any],
    response=None,
    player=None,
    session_memory=None,
) -> Any:
    action = str(parameters.get("action", "discover") or "discover").strip().lower()
    mgr = get_device_manager()
    dev_target = str(parameters.get("device", "") or "").strip()

    if action in ("discover", "scan", "list_network", "scan_network"):
        res = mgr.discover_devices()
        dev_table = res.get("device_table", [])
        if dev_table:
            table_str = "\n".join(dev_table)
        else:
            table_str = "No dynamic devices discovered."
        return outcome.done("device_control", result=table_str, data=res)

    if action == "register":
        did = dev_target or str(parameters.get("device_id", "") or "").strip()
        extra: dict[str, Any] = {}
        for k in ("mac_address", "ssh_user", "ssh_port", "transport"):
            if parameters.get(k):
                extra[k] = parameters[k]
        ok, msg = mgr.register_or_authorize(
            device_id=did,
            name=parameters.get("name"),
            device_type=str(parameters.get("device_type", "android_phone")),
            ip_address=str(parameters.get("ip_address", "")),
            authorized=bool(parameters.get("authorized", True)),
            extra=extra or None,
        )
        return outcome.done("device_control", result=msg) if ok else outcome.failed("device_control", msg)

    if action in ("probe_device", "ping_device", "probe", "lan_probe"):
        target = dev_target or str(parameters.get("ip_address", "") or "").strip()
        res = mgr.probe_lan_device(target)
        if not res.get("ok"):
            return outcome.failed("device_control", res.get("error", "Probe failed."), data=res)
        svcs = ", ".join(res.get("open_services") or []) or "none detected"
        recs = "; ".join(res.get("recommendations") or []) or "no automated control port open"
        msg = (
            f"{res['target']} ({res['ip_address']}, MAC={res.get('mac_address') or 'unknown'}): "
            f"reachable={res['reachable']}, services=[{svcs}]. {recs}"
        )
        return outcome.done("device_control", result=msg, data=res)

    if action in ("wake_device", "wol", "wake_on_lan"):
        res = mgr.send_wol(
            device_query=dev_target or str(parameters.get("ip_address", "") or ""),
            mac_address=str(parameters.get("mac_address", "") or ""),
        )
        if not res.get("ok"):
            return outcome.failed("device_control", res.get("error", "Wake-on-LAN failed."), data=res)
        return outcome.done("device_control", result=res["message"], data=res)

    if action in ("pair_kdeconnect", "pair_phone", "kdeconnect_pair"):
        res = mgr.pair_kdeconnect_device(query=dev_target or str(parameters.get("ip_address", "") or ""))
        if not res.get("ok"):
            return outcome.failed("device_control", res.get("error", "KDE Connect pairing failed."), data=res)
        return outcome.done("device_control", result=res["message"], data=res)

    if action in ("connect_adb", "adb_connect", "pair_adb"):
        ip = str(parameters.get("ip_address", "") or dev_target).strip()
        port = int(parameters.get("ssh_port") or parameters.get("port") or 5555)
        res = mgr.connect_adb_device(ip_address=ip, port=port, alias=str(parameters.get("name", "") or ""))
        if not res.get("ok"):
            return outcome.failed("device_control", res.get("error", "ADB connect failed."), data=res)
        return outcome.done("device_control", result=res["message"], data=res)

    if action in ("ssh_terminal", "setup_ssh_key", "remote_update", "remote_reboot", "remote_shutdown"):
        res = mgr.remote_terminal_action(
            sub_action=action,
            device_query=dev_target,
            ip_address=str(parameters.get("ip_address", "") or ""),
            ssh_user=str(parameters.get("ssh_user", "") or ""),
            ssh_port=int(parameters.get("ssh_port") or 22),
            remote_command=str(parameters.get("remote_command", "") or ""),
        )
        if not res.get("ok"):
            return outcome.failed("device_control", res.get("error", f"{action} failed."), data=res)
        return outcome.done("device_control", result=res["message"], data=res)

    # Phone actions
    if action in ("send_file", "ring_phone", "share_clipboard", "phone_status", "phone_launch_app"):
        sub_map = {
            "send_file": "send_file",
            "ring_phone": "ring",
            "share_clipboard": "share_clipboard",
            "phone_status": "status",
            "phone_launch_app": "launch_app",
        }
        res = mgr.phone_action(
            sub_action=sub_map[action],
            device_query=dev_target or "phone",
            file_path=parameters.get("file_path"),
            text=parameters.get("text"),
            app_name=parameters.get("app_name"),
        )
        if not res.get("ok"):
            return outcome.failed("device_control", res.get("error", "Phone action failed."), data=res)
        msg = res.get("message") or (
            f"{res['mode_label']} {res['device']}: battery={res['status'].get('battery_pct')}%"
        )
        return outcome.done("device_control", result=msg, data=res)

    # TV actions
    if action in (
        "tv_key", "tv_power", "tv_volume", "tv_launch_app", "tv_cast_url",
        "tv_status", "setup_tv", "pair_tv"
    ):
        sub_map = {
            "tv_key": "key",
            "tv_power": "key",
            "tv_volume": "set_volume",
            "tv_launch_app": "launch_app",
            "tv_cast_url": "cast_url",
            "tv_status": "status",
            "setup_tv": "setup_tv",
            "pair_tv": "pair_tv",
        }
        k_cmd = "power" if action == "tv_power" else parameters.get("key_command")
        res = mgr.tv_action(
            sub_action=sub_map[action],
            device_query=dev_target or "redmi_tv",
            key_command=k_cmd,
            app_name=parameters.get("app_name"),
            media_url=parameters.get("media_url"),
            volume_pct=parameters.get("volume_pct"),
            code=parameters.get("code") or parameters.get("pin"),
            ip_address=parameters.get("ip_address"),
            require_configured=(action not in ("setup_tv", "pair_tv")),
        )
        if not res.get("ok"):
            if res.get("not_configured"):
                return outcome.done("device_control", result=res.get("error", "No TV configured."), data=res)
            return outcome.failed("device_control", res.get("error", "TV action failed."), data=res)

        if action in ("setup_tv", "pair_tv"):
            return outcome.done("device_control", result=res.get("message", "TV configuration updated."), data=res)

        st = res.get("status", {})
        msg = res.get("message") or (
            f"{res.get('mode_label', '[TV]')} {res.get('device', 'TV')}: power={st.get('power')}, "
            f"app={st.get('current_app')}, volume={st.get('volume_pct')}%."
        )
        return outcome.done("device_control", result=msg, data=res)

    # SSH actions
    if action in ("ssh_exec", "ssh_transfer", "ssh_status"):
        sub_map = {
            "ssh_exec": "exec",
            "ssh_transfer": "transfer_file",
            "ssh_status": "status",
        }
        res = mgr.ssh_action(
            sub_action=sub_map[action],
            device_query=dev_target or "home_server",
            remote_command=parameters.get("remote_command"),
            local_path=parameters.get("file_path"),
            remote_path=parameters.get("remote_path"),
        )
        if not res.get("ok"):
            return outcome.failed("device_control", res.get("error", "SSH action failed."), data=res)
        msg = res.get("message") or res.get("stdout") or f"{res['mode_label']} {res.get('host')}: {res.get('status')}"
        return outcome.done("device_control", result=msg, data=res)

    return outcome.failed("device_control", f"Unknown device_control action '{action}'.")

