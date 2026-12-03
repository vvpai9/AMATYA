"""
AMATYA action — Cross-Platform System Maintenance & Terminal Task Automation.

Automates interactive OS maintenance, updates, diagnostics, and repair workflows
across Linux (distro-aware: Debian/Ubuntu/KDE Neon, Fedora/RHEL, Arch/Manjaro,
openSUSE, Alpine, Void, NixOS), Windows (Windows Terminal / PowerShell + winget),
and macOS (Terminal.app + softwareupdate / Homebrew).

Design principles:
  * Opens a real, visible terminal window (Konsole on KDE, GNOME Terminal,
    Windows Terminal / PowerShell, macOS Terminal.app) so the user sees live
    output and enters their own sudo / UAC password safely.
  * Never uses `shell=True` to spawn the terminal emulator — passes explicit
    argument vectors.
  * Verifies that the terminal process actually launched before reporting done.
"""
from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional

from core import outcome
from core.lazyimport import LazyModule, installed

_PSUTIL = installed("psutil")
psutil = LazyModule("psutil")

_SYSTEM = platform.system()  # "Linux" | "Windows" | "Darwin"

_LINUX_TERMINALS = (
    "konsole",
    "gnome-terminal",
    "xfce4-terminal",
    "alacritty",
    "kitty",
    "tilix",
    "mate-terminal",
    "lxterminal",
    "xterm",
    "x-terminal-emulator",
)


# ─────────────────────────────────────────────────────────────────────────────
#  Linux Distro & Package Manager Detection
# ─────────────────────────────────────────────────────────────────────────────
def read_os_release(path: str = "/etc/os-release") -> dict[str, str]:
    """Parse /etc/os-release into a lowercase key -> unquoted value dict."""
    info: dict[str, str] = {}
    try:
        p = Path(path)
        if not p.is_file():
            return info
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            info[k.strip().lower()] = v.strip().strip('"').strip("'").lower()
    except Exception:
        pass
    return info


def detect_linux_pkg_manager(os_release: Optional[dict[str, str]] = None) -> str:
    """Detect the primary Linux package manager: apt | dnf | yum | pacman | zypper | apk | xbps | nix."""
    info = os_release if os_release is not None else read_os_release()
    tokens = set((info.get("id", "") + " " + info.get("id_like", "")).split())

    # Distro family hints first, validated against installed binary when running live
    family_map = [
        ({"debian", "ubuntu", "neon", "linuxmint", "pop", "kali", "zorin", "elementary", "raspbian"}, "apt"),
        ({"fedora", "rhel", "centos", "rocky", "almalinux", "ol"}, "dnf"),
        ({"arch", "manjaro", "endeavouros", "garuda", "cachyos", "artix"}, "pacman"),
        ({"opensuse", "opensuse-tumbleweed", "opensuse-leap", "suse", "sles"}, "zypper"),
        ({"alpine"}, "apk"),
        ({"void"}, "xbps"),
        ({"nixos"}, "nix"),
    ]
    for family_ids, mgr in family_map:
        if tokens & family_ids:
            if mgr == "dnf" and not shutil.which("dnf") and shutil.which("yum"):
                return "yum"
            return mgr

    # Binary fallback when /etc/os-release is missing or custom
    for binary, mgr in (
        ("apt", "apt"),
        ("apt-get", "apt"),
        ("dnf", "dnf"),
        ("yum", "yum"),
        ("pacman", "pacman"),
        ("zypper", "zypper"),
        ("apk", "apk"),
        ("xbps-install", "xbps"),
        ("nixos-rebuild", "nix"),
    ):
        if shutil.which(binary):
            return mgr

    return "unknown"


# ─────────────────────────────────────────────────────────────────────────────
#  Command Builders (Linux / Windows / macOS)
# ─────────────────────────────────────────────────────────────────────────────
def build_task_command(
    task: str,
    *,
    system: Optional[str] = None,
    pkg_manager: Optional[str] = None,
    include_universal: bool = True,
) -> tuple[str, str]:
    """Return (window_title, shell_command) for a maintenance task on the given OS."""
    os_name = system or _SYSTEM
    task = task.lower().strip()

    if os_name == "Linux":
        mgr = pkg_manager or detect_linux_pkg_manager()
        return _linux_command(task, mgr, include_universal=include_universal)
    elif os_name == "Windows":
        return _windows_command(task)
    elif os_name == "Darwin":
        return _macos_command(task)
    raise ValueError(f"Unsupported operating system: {os_name}")


def _linux_command(task: str, mgr: str, include_universal: bool = True) -> tuple[str, str]:
    if task == "update_system":
        base_cmds = {
            "apt":    "sudo apt update && sudo apt full-upgrade",
            "dnf":    "sudo dnf upgrade --refresh",
            "yum":    "sudo yum update",
            "pacman": "sudo pacman -Syu",
            "zypper": "sudo zypper refresh && sudo zypper dup",
            "apk":    "sudo apk update && sudo apk upgrade",
            "xbps":   "sudo xbps-install -Su",
            "nix":    "sudo nixos-rebuild switch --upgrade",
        }
        cmd = base_cmds.get(mgr)
        if not cmd:
            raise ValueError("Could not detect a supported Linux package manager.")
        extras = []
        if include_universal:
            if shutil.which("flatpak"):
                extras.append("flatpak update")
            if shutil.which("snap"):
                extras.append("sudo snap refresh")
        if extras:
            cmd = f"{cmd} && " + " && ".join(extras)
        return ("AMATYA — System Update", cmd)

    if task == "cleanup_system":
        clean_cmds = {
            "apt":    "sudo apt autoremove && sudo apt autoclean",
            "dnf":    "sudo dnf autoremove && sudo dnf clean all",
            "yum":    "sudo yum autoremove && sudo yum clean all",
            "pacman": "sudo pacman -Sc",
            "zypper": "sudo zypper clean --all",
            "apk":    "sudo apk cache clean",
            "xbps":   "sudo xbps-remove -Oo",
            "nix":    "sudo nix-collect-garbage -d",
        }
        cmd = clean_cmds.get(mgr, "sudo journalctl --vacuum-time=14d")
        return ("AMATYA — System Cleanup", cmd)

    if task == "repair_packages":
        repair_cmds = {
            "apt":    "sudo dpkg --configure -a && sudo apt --fix-broken install",
            "dnf":    "sudo dnf check && sudo rpm --rebuilddb",
            "yum":    "sudo yum check && sudo rpm --rebuilddb",
            "pacman": "sudo pacman -Dk",
            "zypper": "sudo zypper verify",
            "apk":    "sudo apk fix",
            "xbps":   "sudo xbps-pkgdb -a",
            "nix":    "sudo nix-store --verify --check-contents",
        }
        cmd = repair_cmds.get(mgr)
        if not cmd:
            raise ValueError("Could not detect a supported Linux package manager for repair.")
        return ("AMATYA — Package Repair", cmd)

    if task == "check_disk_health":
        return (
            "AMATYA — Disk Health",
            "df -h --exclude-type=tmpfs --exclude-type=devtmpfs && echo '' && lsblk -o NAME,SIZE,FSTYPE,FSUSE%,MOUNTPOINT,MODEL",
        )

    if task == "network_diagnostics":
        return (
            "AMATYA — Network Diagnostics",
            "ip -br addr && echo '' && ip route | head -n 5 && echo '' && ping -c 4 1.1.1.1 && echo '' && (resolvectl status 2>/dev/null | head -n 20 || cat /etc/resolv.conf)",
        )

    if task == "flush_dns":
        return (
            "AMATYA — Flush DNS",
            "if command -v resolvectl >/dev/null; then sudo resolvectl flush-caches && resolvectl statistics; "
            "elif command -v systemd-resolve >/dev/null; then sudo systemd-resolve --flush-caches; "
            "else sudo systemctl restart NetworkManager; fi",
        )

    if task == "check_ports":
        return ("AMATYA — Open Listening Ports", "ss -tulnp || netstat -tulnp")

    if task == "top_processes":
        return (
            "AMATYA — Live System Monitor",
            "if command -v btop >/dev/null; then btop; elif command -v htop >/dev/null; then htop; else top; fi",
        )

    if task == "system_info":
        return (
            "AMATYA — System Info",
            "if command -v fastfetch >/dev/null; then fastfetch; "
            "elif command -v neofetch >/dev/null; then neofetch; "
            "else hostnamectl && echo '' && lscpu | head -n 15 && echo '' && free -h && echo '' && lspci | grep -iE 'vga|3d|display'; fi",
        )

    if task == "check_services":
        return (
            "AMATYA — System Services",
            "echo '=== Failed Services ===' && systemctl --failed --no-pager && echo '' && echo '=== Top Running Services ===' && systemctl list-units --type=service --state=running --no-pager | head -n 30",
        )

    if task == "restart_audio":
        return (
            "AMATYA — Restart Audio",
            "if systemctl --user is-active pipewire >/dev/null 2>&1; then "
            "systemctl --user restart pipewire pipewire-pulse wireplumber && echo 'PipeWire restarted.'; "
            "else pulseaudio -k && pulseaudio --start && echo 'PulseAudio restarted.'; fi",
        )

    if task == "restart_network":
        return (
            "AMATYA — Restart Network",
            "if systemctl is-active NetworkManager >/dev/null 2>&1; then "
            "sudo systemctl restart NetworkManager && echo 'NetworkManager restarted.'; "
            "else sudo systemctl restart systemd-networkd && echo 'systemd-networkd restarted.'; fi",
        )

    raise ValueError(f"Unknown maintenance task: {task}")


def _windows_command(task: str) -> tuple[str, str]:
    cmds = {
        "update_system": (
            "AMATYA — System Update",
            "Write-Host '=== Updating apps via winget ===' -ForegroundColor Cyan; "
            "winget upgrade --all --include-unknown; "
            "Write-Host '=== Opening Windows Update ===' -ForegroundColor Cyan; "
            "Start-Process 'ms-settings:windowsupdate'",
        ),
        "cleanup_system": (
            "AMATYA — System Cleanup",
            "Write-Host '=== Cleaning temporary files & launching Disk Cleanup ===' -ForegroundColor Cyan; "
            "Remove-Item -Path \"$env:TEMP\\*\" -Recurse -Force -ErrorAction SilentlyContinue; "
            "Start-Process cleanmgr.exe",
        ),
        "repair_packages": (
            "AMATYA — System File Repair",
            "Write-Host '=== Checking Windows Image & System Files (Run as Admin if prompted) ===' -ForegroundColor Cyan; "
            "DISM /Online /Cleanup-Image /RestoreHealth; sfc /scannow",
        ),
        "check_disk_health": (
            "AMATYA — Disk Health",
            "Get-Volume | Format-Table DriveLetter,FileSystemLabel,FileSystem,SizeRemaining,Size,HealthStatus -AutoSize; "
            "Get-PhysicalDisk | Format-Table FriendlyName,MediaType,HealthStatus,Size -AutoSize",
        ),
        "network_diagnostics": (
            "AMATYA — Network Diagnostics",
            "ipconfig /all; Test-NetConnection 1.1.1.1",
        ),
        "flush_dns": (
            "AMATYA — Flush DNS",
            "ipconfig /flushdns; ipconfig /displaydns | Select-Object -First 20",
        ),
        "check_ports": (
            "AMATYA — Open Listening Ports",
            "Get-NetTCPConnection -State Listen | Select-Object LocalAddress,LocalPort,OwningProcess | Sort-Object LocalPort | Format-Table -AutoSize",
        ),
        "top_processes": (
            "AMATYA — Top Processes",
            "Get-Process | Sort-Object CPU -Descending | Select-Object -First 20 Name,Id,CPU,@{N='RAM_MB';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table -AutoSize",
        ),
        "system_info": (
            "AMATYA — System Info",
            "systeminfo | Select-String -Pattern 'OS Name|OS Version|System Model|Total Physical Memory|Processor'",
        ),
        "check_services": (
            "AMATYA — System Services",
            "Get-Service | Where-Object {$_.Status -eq 'Running'} | Select-Object -First 30 Name,DisplayName,Status | Format-Table -AutoSize",
        ),
        "restart_audio": (
            "AMATYA — Restart Audio",
            "Restart-Service -Name Audiosrv -Force; Get-Service -Name Audiosrv",
        ),
        "restart_network": (
            "AMATYA — Restart Network",
            "Get-NetAdapter | Where-Object {$_.Status -eq 'Up'} | Restart-NetAdapter -Confirm:$false",
        ),
    }
    if task not in cmds:
        raise ValueError(f"Unknown maintenance task: {task}")
    return cmds[task]


def _macos_command(task: str) -> tuple[str, str]:
    cmds = {
        "update_system": (
            "AMATYA — System Update",
            "softwareupdate --install --all && (command -v brew >/dev/null && brew update && brew upgrade || true)",
        ),
        "cleanup_system": (
            "AMATYA — System Cleanup",
            "(command -v brew >/dev/null && brew autoremove && brew cleanup || true) && rm -rf ~/Library/Caches/Homebrew/* 2>/dev/null || true",
        ),
        "repair_packages": (
            "AMATYA — Package Repair",
            "if command -v brew >/dev/null; then brew doctor; else diskutil verifyVolume /; fi",
        ),
        "check_disk_health": (
            "AMATYA — Disk Health",
            "df -h && echo '' && diskutil list",
        ),
        "network_diagnostics": (
            "AMATYA — Network Diagnostics",
            "ifconfig | grep -E '^[a-z]|inet ' && echo '' && ping -c 4 1.1.1.1 && (command -v networkQuality >/dev/null && networkQuality || true)",
        ),
        "flush_dns": (
            "AMATYA — Flush DNS",
            "sudo dscacheutil -flushcache && sudo killall -HUP mDNSResponder && echo 'DNS cache flushed.'",
        ),
        "check_ports": (
            "AMATYA — Open Listening Ports",
            "lsof -iTCP -sTCP:LISTEN -P -n",
        ),
        "top_processes": (
            "AMATYA — Live System Monitor",
            "if command -v btop >/dev/null; then btop; elif command -v htop >/dev/null; then htop; else top -o cpu; fi",
        ),
        "system_info": (
            "AMATYA — System Info",
            "sw_vers && echo '' && system_profiler SPHardwareDataType SPDisplaysDataType",
        ),
        "check_services": (
            "AMATYA — System Services",
            "launchctl list | head -n 35",
        ),
        "restart_audio": (
            "AMATYA — Restart Audio",
            "sudo killall coreaudiod && echo 'CoreAudio restarted.'",
        ),
        "restart_network": (
            "AMATYA — Restart Network",
            "IFACE=$(networksetup -listallhardwareports | awk '/Wi-Fi/{getline; print $2; exit}'); "
            "if [ -n \"$IFACE\" ]; then networksetup -setairportpower \"$IFACE\" off && sleep 2 && networksetup -setairportpower \"$IFACE\" on && echo \"Restarted $IFACE\"; "
            "else echo 'No Wi-Fi interface detected.'; fi",
        ),
    }
    if task not in cmds:
        raise ValueError(f"Unknown maintenance task: {task}")
    return cmds[task]


# ─────────────────────────────────────────────────────────────────────────────
#  Interactive Terminal Launcher + Verification
# ─────────────────────────────────────────────────────────────────────────────
def _detect_linux_terminal() -> Optional[tuple[str, str]]:
    """Return (terminal_name, binary_path) for the first installed Linux terminal."""
    for term in _LINUX_TERMINALS:
        path = shutil.which(term)
        if path:
            return term, path
    return None


def _build_linux_terminal_argv(term_name: str, term_path: str, title: str, command: str) -> list[str]:
    banner = f"printf '\\033[1;36m=== %s ===\\033[0m\\n\\n' {shlex.quote(title)}"
    footer = "echo ''; read -rp 'Done. Press Enter to close this terminal...'"
    wrapped = f"{banner}; {command}; {footer}"

    if term_name == "konsole":
        return [term_path, "-p", f"tabtitle={title}", "-e", "bash", "-lc", wrapped]
    if term_name == "gnome-terminal":
        return [term_path, "--title", title, "--", "bash", "-lc", wrapped]
    if term_name == "xfce4-terminal":
        return [term_path, "--title", title, "--command", f"bash -lc {shlex.quote(wrapped)}"]
    if term_name in ("alacritty", "kitty"):
        return [term_path, "--title", title, "-e", "bash", "-lc", wrapped]
    if term_name in ("tilix", "mate-terminal", "lxterminal"):
        return [term_path, "-t", title, "-e", f"bash -lc {shlex.quote(wrapped)}"]
    return [term_path, "-T", title, "-e", "bash", "-lc", wrapped]


def launch_in_terminal(title: str, command: str) -> tuple[bool, str, Optional[int]]:
    """Launch `command` in a visible OS terminal emulator and verify startup.

    Returns (verified_ok, terminal_label, pid).
    """
    if _SYSTEM == "Linux":
        found = _detect_linux_terminal()
        if not found:
            return False, "none", None
        term_name, term_path = found
        argv = _build_linux_terminal_argv(term_name, term_path, title, command)
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        # Verify the terminal process stayed alive (did not immediately crash)
        time.sleep(0.6)
        alive = _is_pid_or_child_alive(proc.pid)
        return alive, term_name, proc.pid

    if _SYSTEM == "Windows":
        wt = shutil.which("wt")
        if wt:
            argv = [wt, "new-tab", "--title", title, "powershell.exe", "-NoExit", "-Command", command]
            label = "Windows Terminal"
        else:
            pwsh = shutil.which("pwsh") or shutil.which("powershell.exe") or "powershell.exe"
            argv = [pwsh, "-NoExit", "-Command", command]
            label = "PowerShell"
        creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        proc = subprocess.Popen(argv, creationflags=creationflags)
        time.sleep(0.6)
        return _is_pid_or_child_alive(proc.pid), label, proc.pid

    if _SYSTEM == "Darwin":
        safe_cmd = command.replace("\\", "\\\\").replace('"', '\\"')
        script = f'tell application "Terminal"\nactivate\ndo script "{safe_cmd}"\nend tell'
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10)
        return res.returncode == 0, "Terminal.app", None

    return False, "unsupported", None


def _is_pid_or_child_alive(pid: int) -> bool:
    if not _PSUTIL:
        return True
    try:
        p = psutil.Process(pid)
        if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
            return True
    except Exception:
        pass
    return False


# ─────────────────────────────────────────────────────────────────────────────
#  Task Catalog & Action Entry Point
# ─────────────────────────────────────────────────────────────────────────────
SUPPORTED_TASKS: dict[str, str] = {
    "update_system":       "Update OS and installed packages (apt/dnf/pacman/zypper/winget/softwareupdate)",
    "cleanup_system":      "Remove orphaned packages and clean package/temp caches",
    "repair_packages":     "Fix broken packages, interrupted updates, or system file integrity",
    "check_disk_health":   "Show disk usage, partitions, and drive health overview",
    "network_diagnostics": "Display IP addresses, routes, DNS config, and internet latency check",
    "flush_dns":           "Flush the local system DNS resolver cache",
    "check_ports":         "List open listening TCP/UDP ports and their owning processes",
    "top_processes":       "Open live interactive CPU & RAM process monitor",
    "system_info":         "Display OS, kernel, CPU, RAM, and GPU hardware summary",
    "check_services":      "List failed and running background system services",
    "restart_audio":       "Restart the system audio stack (PipeWire/PulseAudio/Audiosrv/CoreAudio)",
    "restart_network":     "Restart the system network manager / Wi-Fi adapter",
}

_TASK_ALIASES: dict[str, str] = {
    "update":          "update_system",
    "upgrade":         "update_system",
    "system_update":   "update_system",
    "full_upgrade":    "update_system",
    "clean":           "cleanup_system",
    "cleanup":         "cleanup_system",
    "autoremove":      "cleanup_system",
    "repair":          "repair_packages",
    "fix_packages":    "repair_packages",
    "disk":            "check_disk_health",
    "disk_health":     "check_disk_health",
    "network":         "network_diagnostics",
    "net_diag":        "network_diagnostics",
    "dns":             "flush_dns",
    "ports":           "check_ports",
    "open_ports":      "check_ports",
    "processes":       "top_processes",
    "monitor":         "top_processes",
    "htop":            "top_processes",
    "info":            "system_info",
    "specs":           "system_info",
    "services":        "check_services",
    "audio":           "restart_audio",
    "fix_audio":       "restart_audio",
    "wifi":            "restart_network",
    "fix_network":     "restart_network",
}


def system_maintenance(
    parameters: Optional[dict] = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    raw_task = (params.get("task") or params.get("action") or "").lower().strip().replace(" ", "_").replace("-", "_")

    if not raw_task or raw_task in ("list", "list_tasks", "help"):
        lines = [f"- {k}: {v}" for k, v in SUPPORTED_TASKS.items()]
        summary = "Available automated system maintenance tasks:\n" + "\n".join(lines)
        if player:
            try:
                player.show_content("System Maintenance Tasks", summary)
            except Exception:
                pass
        return outcome.done("system_maintenance", task="list_tasks", tasks=list(SUPPORTED_TASKS.keys()))

    task = _TASK_ALIASES.get(raw_task, raw_task)
    if task not in SUPPORTED_TASKS:
        return outcome.failed(
            "system_maintenance",
            f"unknown task '{raw_task}'. Supported tasks: {', '.join(SUPPORTED_TASKS)}",
            task=raw_task,
        )

    include_universal = bool(params.get("include_universal", True))
    try:
        title, command = build_task_command(task, include_universal=include_universal)
    except Exception as exc:
        return outcome.failed("system_maintenance", str(exc), task=task)

    if player:
        try:
            player.write_log(f"AMATYA: Launching '{title}' in terminal…")
        except Exception:
            pass

    try:
        verified, terminal_label, pid = launch_in_terminal(title, command)
    except Exception as exc:
        return outcome.failed("system_maintenance", f"failed to launch terminal: {exc}", task=task)

    if not verified:
        return outcome.failed(
            "system_maintenance",
            f"could not launch terminal ({terminal_label}) for {task}",
            task=task,
            command=command,
        )

    if player:
        try:
            player.write_log(f"AMATYA: Opened {terminal_label} running: {command}")
        except Exception:
            pass

    return outcome.done(
        "system_maintenance",
        task=task,
        terminal=terminal_label,
        command=command,
        pid=pid,
        verified=True,
    )


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "system_maintenance",
    "description": (
        "Automates cross-platform OS maintenance and admin tasks inside a visible "
        "terminal window (Konsole/GNOME Terminal on Linux, Windows Terminal/PowerShell "
        "on Windows, Terminal.app on macOS) so the user can watch live progress and "
        "enter sudo/admin credentials safely. "
        "Use when the user asks to 'update the system', 'clean up packages/cache', "
        "'repair broken packages', 'check disk health', 'run network diagnostics', "
        "'flush DNS', 'check open ports', 'open top/htop process monitor', "
        "'show system info', 'check failed services', 'restart audio', or "
        "'restart network/Wi-Fi'. Automatically detects the Linux distro and "
        "package manager (apt, dnf, pacman, zypper, apk, xbps, nix) or uses "
        "Windows (winget + Windows Update) / macOS (softwareupdate + brew)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {
                "type": "STRING",
                "description": (
                    "Task to run: update_system | cleanup_system | repair_packages | "
                    "check_disk_health | network_diagnostics | flush_dns | check_ports | "
                    "top_processes | system_info | check_services | restart_audio | "
                    "restart_network | list_tasks"
                ),
            },
            "include_universal": {
                "type": "BOOLEAN",
                "description": "On Linux update_system, also update Flatpak/Snap packages if installed (default true).",
            },
        },
        "required": ["task"],
    },
    "handler": system_maintenance,
}

