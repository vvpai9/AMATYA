"""
AMATYA action — open an application (or a specific document/file in an app),
and actually verify that it opened.

WHAT IT DOES
    * No shell, anywhere. Executables are resolved to a path and started as an
      argument vector (splitting flags like `libreoffice --impress` safely via
      shlex); URI schemes go through the OS handler.
    * Supports opening specific files directly (e.g. `.doc`, `.docx`, `.ppt`,
      `.pptx`, `.xls`, `.xlsx`, `.odt`, `.odp`, `.pdf`) — including passing
      `--norestore` and the proper LibreOffice component flag (`--writer`,
      `--impress`, `--calc`) + absolute file path so LibreOffice opens the
      exact file instead of getting stuck on the Start Center / New page.
    * Verifies launch against KWin/Wayland windows, the process table
      (including runtime binary aliases like `soffice.bin` for LibreOffice and
      cmdline inspection when reusing a single-instance app), and the spawned
      process tree, waiting up to 6 s synchronously (returning immediately as
      soon as confirmed) with background confirmation fallback.
"""
import os
import platform
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from core import appidentity, outcome
from core.lazyimport import LazyModule, installed

_PYAUTOGUI = installed("pyautogui")
pyautogui = LazyModule("pyautogui")
_PSUTIL = installed("psutil")
psutil = LazyModule("psutil")

_SYSTEM = platform.system()          # "Windows" | "Darwin" | "Linux"

# Fast synchronous verification budget (polls every 0.25 s and returns the
# moment the window/process appears; 6 s covers LibreOffice/VS Code cold starts
# without making the user wait unnecessarily for fast apps).
_SYNC_VERIFY_TIMEOUT = 6.0
# Total background verification timeout for unusually slow apps (e.g. game launchers).
_LAUNCH_TIMEOUT = 15.0
_RECENT_LAUNCHES: dict[str, float] = {}
_LAUNCH_COOLDOWN_SEC = 8.0
_SEARCH_SETTLE = 0.8

_LIBREOFFICE_EXT_FLAGS: dict[str, str] = {
    ".doc":  "--writer",
    ".docx": "--writer",
    ".odt":  "--writer",
    ".rtf":  "--writer",
    ".ott":  "--writer",
    ".wps":  "--writer",
    ".ppt":  "--impress",
    ".pptx": "--impress",
    ".odp":  "--impress",
    ".pps":  "--impress",
    ".ppsx": "--impress",
    ".otp":  "--impress",
    ".xls":  "--calc",
    ".xlsx": "--calc",
    ".ods":  "--calc",
    ".ots":  "--calc",
    ".csv":  "--calc",
    ".tsv":  "--calc",
    ".odg":  "--draw",
    ".odf":  "--draw",
}

_LIBREOFFICE_APP_NAMES = {
    "libreoffice", "soffice", "word", "writer", "libreoffice writer",
    "powerpoint", "impress", "libreoffice impress",
    "excel", "calc", "libreoffice calc", "draw", "libreoffice draw",
}


# ─────────────────────────────────────────────────────────────────────────────
#  File path resolution & LibreOffice command builder
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_file_path(file_path: str) -> Optional[str]:
    """Resolve a user-supplied file path or spoken filename to an absolute path.

    Checks exact/expanded paths first, then common user directories
    (Documents, Desktop, Downloads, Home) with case-insensitive filename/stem
    matching so spoken requests like "open quarterly_report.pptx" work even
    when the user did not dictate the full directory path.
    """
    raw = (file_path or "").strip().strip('"').strip("'")
    if not raw:
        return None

    expanded = os.path.expanduser(os.path.expandvars(raw))
    if os.path.exists(expanded):
        return os.path.abspath(expanded)

    home = Path.home()
    search_roots = [
        Path.cwd(),
        home / "Documents",
        home / "Desktop",
        home / "Downloads",
        home,
    ]

    # 1. Exact relative match under common roots
    for root in search_roots:
        candidate = root / expanded
        if candidate.exists():
            return str(candidate.resolve())

    # 2. Case-insensitive filename or stem match (up to depth 2 under common roots)
    target_lower = Path(expanded).name.lower()
    target_stem = Path(expanded).stem.lower()
    best_partial: Optional[Path] = None

    for root in search_roots:
        if not root.is_dir():
            continue
        try:
            for dirpath, dirnames, filenames in os.walk(root):
                depth = len(Path(dirpath).relative_to(root).parts)
                # Skip hidden/venv/node_modules dirs and bound depth
                dirnames[:] = [
                    d for d in dirnames
                    if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", ".venv")
                ]
                if depth > 2:
                    dirnames[:] = []
                    continue
                for fname in filenames:
                    fl = fname.lower()
                    if fl == target_lower:
                        return str((Path(dirpath) / fname).resolve())
                    if best_partial is None and target_stem and len(target_stem) >= 3:
                        if Path(fname).stem.lower() == target_stem:
                            best_partial = Path(dirpath) / fname
        except Exception:
            continue

    return str(best_partial.resolve()) if best_partial else None


def _is_libreoffice_request(spoken: str, launcher_name: str, resolved_file: Optional[str]) -> bool:
    sp = (spoken or "").lower().strip()
    ln = (launcher_name or "").lower().strip()
    if sp in _LIBREOFFICE_APP_NAMES or ln.startswith("libreoffice") or ln.startswith("soffice"):
        return True
    if resolved_file and (not sp or sp in ("default", "file", "document", "presentation")):
        ext = Path(resolved_file).suffix.lower()
        if ext in _LIBREOFFICE_EXT_FLAGS:
            return True
    return False


def _build_libreoffice_cmd(launcher_name: str, resolved_file: Optional[str]) -> Optional[list[str]]:
    """Build a direct LibreOffice argv list that skips Start Center & recovery."""
    binary = shutil.which("libreoffice") or shutil.which("soffice")
    if not binary:
        return None

    cmd = [binary, "--norestore"]

    # Determine component flag: file extension takes precedence over generic app alias
    flag: Optional[str] = None
    if resolved_file:
        ext = Path(resolved_file).suffix.lower()
        flag = _LIBREOFFICE_EXT_FLAGS.get(ext)
    if not flag and launcher_name:
        for tok in shlex.split(launcher_name):
            if tok in ("--writer", "--impress", "--calc", "--draw", "--math", "--base"):
                flag = tok
                break
    if flag:
        cmd.append(flag)

    if resolved_file:
        cmd.append(resolved_file)

    return cmd


# ─────────────────────────────────────────────────────────────────────────────
#  Per-OS launching — no shell on any path; returns (requested, spawned_pid)
# ─────────────────────────────────────────────────────────────────────────────
def _desktop_search(app_name: str) -> bool:
    """Type the name into the desktop's own search and press Enter."""
    if not _PYAUTOGUI:
        return False
    try:
        if _SYSTEM == "Darwin":
            pyautogui.hotkey("command", "space")
        else:
            pyautogui.press("win")
        time.sleep(_SEARCH_SETTLE)
        pyautogui.write(app_name, interval=0.05)
        time.sleep(_SEARCH_SETTLE)
        pyautogui.press("enter")
        return True
    except Exception as exc:
        print(f"[open_app] desktop search failed: {exc}")
        return False


def _launch_windows(app_name: str, file_path: Optional[str] = None) -> tuple[bool, Optional[int]]:
    """-> (was_requested, spawned_pid). Never 'did it open'."""
    if file_path and not app_name:
        try:
            os.startfile(file_path)              # noqa: S606
            return True, None
        except Exception as exc:
            print(f"[open_app] startfile failed for {file_path!r}: {exc}")
            return False, None

    tokens = shlex.split(app_name) if app_name else []
    exe = tokens[0] if tokens else app_name
    extra_args = tokens[1:] if len(tokens) > 1 else []

    resolved = shutil.which(exe) if exe else None
    if resolved:
        try:
            argv = [resolved, *extra_args]
            if file_path:
                argv.append(file_path)
            proc = subprocess.Popen(
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True, proc.pid
        except Exception as exc:
            print(f"[open_app] Popen failed for {resolved!r}: {exc}")

    if file_path:
        try:
            os.startfile(file_path)              # noqa: S606
            return True, None
        except Exception as exc:
            print(f"[open_app] startfile failed for {file_path!r}: {exc}")

    # URI scheme such as "ms-settings:", "spotify:", "steam://run/..."
    scheme, _, rest = app_name.partition(":")
    if rest and scheme and scheme.isalnum() and len(scheme) > 1:
        try:
            os.startfile(app_name)               # noqa: S606
            return True, None
        except Exception as exc:
            print(f"[open_app] startfile failed for {app_name!r}: {exc}")

    return _desktop_search(app_name), None


def _launch_macos(app_name: str, file_path: Optional[str] = None) -> tuple[bool, Optional[int]]:
    if file_path and not app_name:
        try:
            result = subprocess.run(["open", file_path], capture_output=True, timeout=8)
            if result.returncode == 0:
                return True, None
        except Exception:
            pass
        return False, None

    for candidate in (app_name, f"{app_name}.app"):
        try:
            argv = ["open", "-a", candidate]
            if file_path:
                argv.append(file_path)
            result = subprocess.run(argv, capture_output=True, timeout=8)
            if result.returncode == 0:
                return True, None
        except Exception:
            pass

    tokens = shlex.split(app_name) if app_name else []
    exe = tokens[0] if tokens else app_name
    extra_args = tokens[1:] if len(tokens) > 1 else []
    binary = shutil.which(exe) or shutil.which(exe.lower()) if exe else None
    if binary:
        try:
            argv = [binary, *extra_args]
            if file_path:
                argv.append(file_path)
            proc = subprocess.Popen(
                argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return True, proc.pid
        except Exception:
            pass

    if file_path:
        try:
            result = subprocess.run(["open", file_path], capture_output=True, timeout=8)
            if result.returncode == 0:
                return True, None
        except Exception:
            pass

    return _desktop_search(app_name), None


_LINUX_TERMINALS = [
    "konsole", "gnome-terminal", "xfce4-terminal", "x-terminal-emulator",
    "xterm", "lxterminal", "mate-terminal", "tilix", "alacritty", "kitty",
]


def _launch_linux(app_name: str, file_path: Optional[str] = None) -> tuple[bool, Optional[int]]:
    # 0. Direct LibreOffice launch (handles --writer/--impress/--calc + --norestore + file_path)
    if _is_libreoffice_request(app_name, app_name, file_path):
        lo_cmd = _build_libreoffice_cmd(app_name, file_path)
        if lo_cmd:
            try:
                proc = subprocess.Popen(
                    lo_cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True, proc.pid
            except Exception as exc:
                print(f"[open_app] LibreOffice Popen failed for {lo_cmd!r}: {exc}")

    # 1. File-only launch with system default handler
    if file_path and not app_name:
        try:
            proc = subprocess.Popen(
                ["xdg-open", file_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True, proc.pid
        except Exception as exc:
            print(f"[open_app] xdg-open failed for {file_path!r}: {exc}")
            return False, None

    # 2. "terminal" means whichever one this distribution actually ships.
    if app_name in ("x-terminal-emulator", "gnome-terminal", "konsole", "terminal"):
        for term in _LINUX_TERMINALS:
            path = shutil.which(term)
            if not path:
                continue
            try:
                proc = subprocess.Popen(
                    [path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True, proc.pid
            except Exception:
                continue

    # 3. Parse multi-token commands safely (e.g. "libreoffice --writer") without shell=True
    try:
        tokens = shlex.split(app_name)
    except ValueError:
        tokens = [app_name]
    exe = tokens[0] if tokens else app_name
    extra_args = tokens[1:] if len(tokens) > 1 else []

    binary = (
        shutil.which(exe)
        or shutil.which(exe.lower())
        or shutil.which(app_name.lower().replace(" ", "-"))
        or shutil.which(app_name.lower().replace(" ", "_"))
    )
    if binary:
        try:
            argv = [binary, *extra_args]
            if file_path:
                argv.append(file_path)
            proc = subprocess.Popen(
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True, proc.pid
        except Exception as exc:
            print(f"[open_app] Popen failed for {binary!r}: {exc}")

    # 4. Desktop file launch via gtk-launch (supports passing a file argument)
    for name in (
        app_name.lower(),
        app_name.lower().replace(" ", "-"),
        app_name.lower().replace(" ", ""),
    ):
        try:
            argv = ["gtk-launch", name]
            if file_path:
                argv.append(file_path)
            result = subprocess.run(argv, capture_output=True, timeout=5)
            if result.returncode == 0:
                return True, None
        except FileNotFoundError:
            break
        except Exception:
            pass

    # 5. xdg-open fallback
    target = file_path or app_name
    try:
        result = subprocess.run(["xdg-open", target], capture_output=True, timeout=5)
        if result.returncode == 0:
            return True, None
    except Exception:
        pass

    return _desktop_search(app_name), None


_LAUNCHERS = {
    "Windows": _launch_windows,
    "Darwin": _launch_macos,
    "Linux": _launch_linux,
}


# ─────────────────────────────────────────────────────────────────────────────
#  HUD helpers — no-ops without a player
# ─────────────────────────────────────────────────────────────────────────────
def _log(player, message: str) -> None:
    if player:
        try:
            player.write_log(message)
        except Exception:
            pass


def _say(player, instruction: str) -> None:
    if player and hasattr(player, "request_say"):
        try:
            player.request_say(instruction)
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
#  Real Launch Verification (KWin windows + process table + spawned PID tree)
# ─────────────────────────────────────────────────────────────────────────────
def _check_verified(
    spoken: str,
    launcher_name: str,
    before: set[int],
    spawned_pid: Optional[int] = None,
    resolved_file: Optional[str] = None,
    elapsed: float = 0.0,
) -> Optional[dict]:
    """Check whether the requested app (and optional file) is confirmed open.

    Returns a dict with verification evidence (window / matched / pid) when
    confirmed, or None if not yet observable.
    """
    variants = set(appidentity.spelling_variants(spoken))
    if launcher_name and launcher_name != spoken:
        variants.update(appidentity.spelling_variants(launcher_name))

    file_name = Path(resolved_file).name.lower() if resolved_file else ""
    file_stem = Path(resolved_file).stem.lower() if resolved_file else ""
    file_stem_folded = appidentity.fold(file_stem) if file_stem else ""

    # 1. Check KWin Wayland windows (most accurate on KDE Plasma / Wayland)
    try:
        from core.kwin_mcp_client import get_client
        c = get_client()
        if c.ensure_started():
            windows = c.get_kwin_windows()
            for w in windows:
                raw_caption = str(w.get("caption", ""))
                caption_l = raw_caption.lower()
                caption_f = appidentity.fold(raw_caption)
                app_id_f = appidentity.fold(str(w.get("app_id") or w.get("app") or ""))

                # If opening a specific file, match its filename/stem in the window title
                if file_name:
                    if (
                        file_name in caption_l
                        or (len(file_stem) >= 3 and file_stem in caption_l)
                        or (len(file_stem_folded) >= 3 and file_stem_folded in caption_f)
                    ):
                        return {"window": raw_caption, "verified_by": "kwin_file_window"}

                # Otherwise match any spelling/runtime variant against window caption or app_id
                if not file_name:
                    for v in variants:
                        if len(v) >= 3 and (v in app_id_f or v in caption_f):
                            return {"window": raw_caption or spoken, "verified_by": "kwin_window"}
    except Exception:
        pass

    # 2. Check process table via appidentity (handles soffice.bin, firefox-bin, etc.)
    if _PSUTIL:
        # 2a. If a file was opened, check if any matching process has the file in its cmdline
        if resolved_file:
            try:
                for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                    cmdline = proc.info.get("cmdline") or []
                    if not cmdline:
                        continue
                    joined = " ".join(str(a) for a in cmdline).lower()
                    if resolved_file.lower() in joined or (file_name and file_name in joined):
                        pid = proc.info.get("pid")
                        if pid != os.getpid():
                            return {
                                "matched": proc.info.get("name") or spoken,
                                "pid": pid,
                                "verified_by": "process_cmdline",
                            }
            except Exception:
                pass

        # 2b. Check for a NEW process matching spoken / launcher_name
        for query in (spoken, launcher_name):
            if not query:
                continue
            for match in appidentity.running(query, include_self=True):
                if match.pid not in before:
                    return {
                        "matched": match.label,
                        "pid": match.pid,
                        "verified_by": "process_table",
                    }

        # 2c. Check the direct Popen process & its children (e.g. libreoffice -> oosplash -> soffice.bin)
        if spawned_pid and elapsed >= 0.5:
            try:
                p = psutil.Process(spawned_pid)
                if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                    children = [
                        ch for ch in p.children(recursive=True)
                        if ch.is_running() and ch.status() != psutil.STATUS_ZOMBIE
                    ]
                    if children:
                        return {
                            "matched": children[0].name(),
                            "pid": children[0].pid,
                            "verified_by": "spawned_child_process",
                        }
                    # Direct GUI binary stayed alive past initial startup (no immediate crash)
                    if elapsed >= 0.8 and p.name().lower() not in ("xdg-open", "gtk-launch", "sh", "bash"):
                        return {
                            "matched": p.name(),
                            "pid": p.pid,
                            "verified_by": "spawned_process",
                        }
            except Exception:
                pass

    return None


def _launch_and_verify(
    player,
    spoken: str,
    launcher_name: str,
    before: set[int],
    spawned_pid: Optional[int] = None,
    resolved_file: Optional[str] = None,
) -> None:
    """Background launch verifier for apps that take longer than _SYNC_VERIFY_TIMEOUT."""
    try:
        start = time.monotonic()
        deadline = start + _LAUNCH_TIMEOUT
        while time.monotonic() < deadline:
            evidence = _check_verified(
                spoken, launcher_name, before,
                spawned_pid=spawned_pid,
                resolved_file=resolved_file,
                elapsed=_SYNC_VERIFY_TIMEOUT + (time.monotonic() - start),
            )
            if evidence:
                label = evidence.get("window") or evidence.get("matched") or spoken
                target = Path(resolved_file).name if resolved_file else label
                _log(player, f"AMATYA: Verified {target} is open.")
                _say(player, f"Confirm briefly that {target} is now open.")
                return
            time.sleep(0.35)

        target = Path(resolved_file).name if resolved_file else spoken
        trouble = (
            f"{target} was asked to start but no matching window or process "
            f"appeared within {int(_SYNC_VERIFY_TIMEOUT + _LAUNCH_TIMEOUT)} seconds."
        )
        _log(player, f"AMATYA: {trouble}")
        _say(player, f"Tell the user plainly: {trouble}")
    except Exception as exc:
        print(f"[open_app] {type(exc).__name__}: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────
def open_app(parameters=None, response=None, player=None,
             session_memory=None) -> str:
    params = parameters or {}
    spoken = (params.get("app_name") or "").strip()
    raw_file = (params.get("file_path") or params.get("path") or "").strip()

    if not spoken and not raw_file:
        return outcome.failed("open_app", "no application name or file path was given")

    if _SYSTEM not in _LAUNCHERS:
        return outcome.failed(
            "open_app", f"this operating system ({_SYSTEM}) is not supported",
            app=spoken or raw_file,
        )

    # Resolve optional file path before launching
    resolved_file: Optional[str] = None
    if raw_file:
        resolved_file = _resolve_file_path(raw_file)
        if not resolved_file:
            return outcome.failed(
                "open_app",
                f"could not find file '{raw_file}' on disk (checked path, Documents, Desktop, Downloads, and Home)",
                app=spoken or "file",
                file_path=raw_file,
            )

    # Infer display name when only file_path is provided
    if not spoken and resolved_file:
        ext = Path(resolved_file).suffix.lower()
        if ext in _LIBREOFFICE_EXT_FLAGS:
            spoken = {
                "--writer": "LibreOffice Writer",
                "--impress": "LibreOffice Impress",
                "--calc": "LibreOffice Calc",
                "--draw": "LibreOffice Draw",
            }.get(_LIBREOFFICE_EXT_FLAGS[ext], "LibreOffice")
        else:
            spoken = Path(resolved_file).name

    # Cooldown & Debounce Guard (only when NOT opening a specific file — opening two
    # different files in LibreOffice back-to-back must always be allowed)
    now = time.monotonic()
    app_key = f"{spoken.lower()}|{resolved_file or ''}"
    if not resolved_file and (now - _RECENT_LAUNCHES.get(app_key, 0.0)) < _LAUNCH_COOLDOWN_SEC:
        existing = appidentity.running(spoken, include_self=True)
        if existing:
            for candidate in existing[:8]:
                if appidentity.focus(candidate):
                    _log(player, f"AMATYA: {candidate.label} brought to the front.")
                    return outcome.done(
                        "open_app", app=spoken, matched=candidate.label,
                        already_running=True, focused=True, verified=True,
                    )
        return outcome.done("open_app", app=spoken, already_launching=True, verified=True)

    # If NO specific file was requested and the app is already running, raise its window.
    # When a specific file IS requested, NEVER short-circuit — pass the file to the app
    # so it opens that document directly instead of focusing a blank Start Center window.
    if not resolved_file:
        existing = appidentity.running(spoken, include_self=True)
        if existing:
            best = existing[0]
            for candidate in existing[:8]:
                if appidentity.focus(candidate):
                    _log(player, f"AMATYA: {candidate.label} brought to the front.")
                    return outcome.done(
                        "open_app", app=spoken, matched=candidate.label,
                        already_running=True, focused=True, verified=True,
                    )
            print(f"[open_app] {best.label} is running but no window could be "
                  f"raised — launching it instead.")

    launcher_name = appidentity.launcher_name(spoken) if spoken else ""
    before = appidentity.snapshot()
    target_desc = f"{Path(resolved_file).name} in {spoken}" if resolved_file else spoken
    _log(player, f"AMATYA: Opening {target_desc}…")

    _RECENT_LAUNCHES[app_key] = time.monotonic()
    launcher = _LAUNCHERS[_SYSTEM]
    requested, spawned_pid = launcher(launcher_name, file_path=resolved_file)
    if not requested and launcher_name.lower() != spoken.lower():
        requested, spawned_pid = launcher(spoken, file_path=resolved_file)

    if not requested:
        return outcome.failed(
            "open_app", f"could not launch {target_desc}",
            app=spoken, file_path=resolved_file,
        )

    # Synchronous verification: poll every 0.25 s up to _SYNC_VERIFY_TIMEOUT (6 s),
    # returning immediately as soon as the window or process is confirmed.
    start = time.monotonic()
    deadline = start + _SYNC_VERIFY_TIMEOUT
    while time.monotonic() < deadline:
        time.sleep(0.25)
        elapsed = time.monotonic() - start
        evidence = _check_verified(
            spoken, launcher_name, before,
            spawned_pid=spawned_pid,
            resolved_file=resolved_file,
            elapsed=elapsed,
        )
        if evidence:
            label = evidence.get("window") or evidence.get("matched") or spoken
            _log(player, f"AMATYA: Verified {target_desc} is open ({label}).")
            extra = {k: v for k, v in evidence.items()}
            if resolved_file:
                extra["file_path"] = resolved_file
            return outcome.done("open_app", app=spoken, verified=True, **extra)

    # Still starting (e.g. heavy game launcher): keep verifying in background & announce
    threading.Thread(
        target=_launch_and_verify,
        args=(player, spoken, launcher_name, before, spawned_pid, resolved_file),
        daemon=True, name=f"open-app-{spoken[:20]}",
    ).start()

    return outcome.started("open_app", app=spoken, file_path=resolved_file)


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "open_app",
    "description": (
        "Opens an application OR opens a specific file/document directly in an "
        "application (such as a .doc/.docx/.odt document or .ppt/.pptx/.odp "
        "presentation in LibreOffice), and verifies that the window or process "
        "actually opened. "
        "When the user asks to open a specific document, presentation, "
        "spreadsheet, or PDF (e.g. 'open report.docx in LibreOffice' or 'open "
        "slides.pptx'), ALWAYS pass the filename or full path in 'file_path' so "
        "it opens the exact file directly instead of opening a blank Start Center "
        "or New page. "
        "On status=done with verified=true, confirm plainly that it is open. "
        "On status=started, say it is still launching and wait for confirmation. "
        "To CLOSE an application use computer_control with action='close_app', "
        "not this tool. "
        "DO NOT use this tool to reach a WEB PAGE — use browser_control alone."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "app_name": {
                "type": "STRING",
                "description": (
                    "The application's REAL name, not the user's shorthand "
                    "(e.g. 'LibreOffice', 'LibreOffice Writer', 'LibreOffice Impress', "
                    "'Visual Studio Code', 'Firefox'). Optional if 'file_path' is "
                    "provided — the right app (e.g. LibreOffice Writer for .docx, "
                    "LibreOffice Impress for .pptx) is chosen automatically."
                ),
            },
            "file_path": {
                "type": "STRING",
                "description": (
                    "Optional path or filename to open directly inside the app "
                    "(e.g. '/home/user/Documents/deck.pptx', '~/report.docx', or "
                    "'resume.docx'). Automatically resolved across Documents, "
                    "Desktop, Downloads, and Home if only a filename is given."
                ),
            },
        },
        "required": [],
    },
    "handler": open_app,
}
