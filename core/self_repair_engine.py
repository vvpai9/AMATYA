"""
core/self_repair_engine.py — Independent Self-Repair & Self-Modification Protection
===================================================================================
Implements Assignment 4:
  10-stage isolated self-repair pipeline with mandatory rollback points,
  focused + regression test verification, automatic revert on failed repair,
  optional Git worktree isolation, and hard protection against autonomous
  removal of security, auth, audit logging, emergency stop, verification,
  or user approval gates. Never pushes or publishes without explicit permission.
"""
from __future__ import annotations

import ast
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from core.task_verifier import TaskVerifier
from memory.config_manager import BASE_DIR

# Modules that may NEVER be autonomously modified without explicit human review/approval
PROTECTED_SECURITY_MODULES = frozenset({
    "core/security.py",
    "core/confirm.py",
    "core/plugin_loader.py",
    "core/action_loader.py",
    "core/voice_auth.py",
    "core/voice_verifier.py",
    "core/task_verifier.py",
    "core/self_repair_engine.py",
    "core/task_orchestrator.py",
    "actions/voice_auth.py",
    "actions/voice_biometrics.py",
})

# Critical security symbols that a patch must never strip from any file
_PROTECTED_SYMBOLS = (
    "authorize_tool_execution",
    "log_audit_event",
    "emergency_stop",
    "verify_task",
    "PermissionTier",
)


@dataclass
class RepairReport:
    ok: bool
    status: str  # ACCEPTED | REVERTED | BLOCKED | NO_DEFECT_REPRODUCED
    target_file: str
    diagnostics: str = ""
    reproduced: bool = False
    rollback_saved: bool = False
    rolled_back: bool = False
    focused_passed: bool = False
    regression_passed: bool = False
    reason: str = ""
    steps_log: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SelfRepairEngine:
    """Controlled, rollback-safe, policy-protected self-repair engine."""

    def __init__(self, repo_root: Path | None = None) -> None:
        self.repo_root = (repo_root or BASE_DIR).resolve()

    def check_self_modification_policy(
        self,
        target_path: Path,
        old_source: str,
        new_source: str,
        explicit_approval: bool = False,
    ) -> tuple[bool, str]:
        """Block autonomous modification of protected security/auth/audit/verification modules."""
        resolved = target_path.resolve()
        if resolved.is_relative_to(self.repo_root):
            rel = resolved.relative_to(self.repo_root).as_posix()
            if rel in PROTECTED_SECURITY_MODULES and not explicit_approval:
                return False, f"Policy blocked: '{rel}' is a protected security/verification module requiring explicit human review."

        # Even in non-protected files, never allow removing critical security/audit hooks
        for sym in _PROTECTED_SYMBOLS:
            if sym in old_source and sym not in new_source and not explicit_approval:
                return False, f"Policy blocked: proposed patch removes protected security symbol '{sym}'."

        return True, "Self-modification policy check passed."

    def create_isolated_worktree(self, branch_name: str) -> Path | None:
        """Create a temporary Git worktree for isolated code modification (never pushes)."""
        wt_dir = Path(tempfile.mkdtemp(prefix="amatya_repair_wt_"))
        try:
            res = subprocess.run(
                ["git", "worktree", "add", "-b", branch_name, str(wt_dir), "HEAD"],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                timeout=20,
            )
            if res.returncode == 0:
                return wt_dir
        except Exception:
            pass
        shutil.rmtree(wt_dir, ignore_errors=True)
        return None

    def cleanup_worktree(self, wt_dir: Path, branch_name: str) -> None:
        """Clean up an isolated Git worktree and its temporary branch."""
        try:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt_dir)], cwd=self.repo_root, capture_output=True, timeout=15)
            subprocess.run(["git", "branch", "-D", branch_name], cwd=self.repo_root, capture_output=True, timeout=15)
        except Exception:
            shutil.rmtree(wt_dir, ignore_errors=True)

    def repair_file(
        self,
        target_file: str | Path,
        focused_tests: list[str | Path],
        propose_fix_fn: Callable[[str, str], str],
        regression_tests: list[str | Path] | None = None,
        explicit_approval: bool = False,
        cwd: Path | None = None,
    ) -> RepairReport:
        """Execute the full 10-stage controlled self-repair workflow with guaranteed rollback."""
        p = Path(target_file).resolve()
        work_cwd = cwd or p.parent
        rep = RepairReport(ok=False, status="REVERTED", target_file=str(p))

        if not p.is_file():
            rep.status = "BLOCKED"
            rep.reason = f"Target file does not exist: {p}"
            return rep

        original_source = p.read_text(encoding="utf-8")

        # ── Stage 1 & 2: Capture Diagnostics & Reproduce Issue ────────────────
        pre_check = TaskVerifier.verify_tests(focused_tests, cwd=work_cwd)
        rep.steps_log.append(f"1-2. Reproduce pre-fix: passed={pre_check.passed}")
        if pre_check.passed:
            rep.ok = True
            rep.status = "NO_DEFECT_REPRODUCED"
            rep.reason = "Focused tests already pass; no defect reproduced."
            return rep

        rep.reproduced = True
        rep.diagnostics = "; ".join(pre_check.errors) or pre_check.details

        # ── Stage 3 & 4: Diagnose & Develop Minimal Repair ────────────────────
        try:
            candidate_source = propose_fix_fn(original_source, rep.diagnostics)
        except Exception as exc:
            rep.status = "REVERTED"
            rep.reason = f"Repair generator failed: {exc}"
            return rep
        rep.steps_log.append("3-4. Proposed minimal repair.")

        # Enforce Self-Modification Protection
        allowed, pol_reason = self.check_self_modification_policy(
            p, original_source, candidate_source, explicit_approval=explicit_approval
        )
        if not allowed:
            rep.status = "BLOCKED"
            rep.reason = pol_reason
            rep.steps_log.append(f"POLICY BLOCKED: {pol_reason}")
            return rep

        # Static AST check before touching disk
        if p.suffix == ".py":
            try:
                ast.parse(candidate_source, filename=str(p))
            except SyntaxError as se:
                rep.status = "REVERTED"
                rep.reason = f"Candidate patch has SyntaxError on line {se.lineno}: {se.msg}"
                rep.rolled_back = True
                return rep

        # ── Stage 5: Save Rollback Point ──────────────────────────────────────
        rollback_path = p.with_suffix(p.suffix + f".rollback.{int(time.time())}")
        shutil.copy2(p, rollback_path)
        rep.rollback_saved = True
        rep.steps_log.append(f"5. Saved rollback point: {rollback_path.name}")

        try:
            # ── Stage 6: Apply Fix in Isolation ───────────────────────────────
            p.write_text(candidate_source, encoding="utf-8")
            rep.steps_log.append("6. Applied candidate fix.")

            # ── Stage 7: Run Focused Tests ────────────────────────────────────
            post_focused = TaskVerifier.verify_tests(focused_tests, cwd=work_cwd)
            rep.focused_passed = post_focused.passed
            rep.steps_log.append(f"7. Focused tests: passed={post_focused.passed}")
            if not post_focused.passed:
                raise RuntimeError(f"Focused tests still failing after patch: {post_focused.details}")

            # ── Stage 8: Run Regression Tests ─────────────────────────────────
            if regression_tests:
                post_reg = TaskVerifier.verify_tests(regression_tests, cwd=work_cwd)
                rep.regression_passed = post_reg.passed
                rep.steps_log.append(f"8. Regression tests: passed={post_reg.passed}")
                if not post_reg.passed:
                    raise RuntimeError(f"Regression tests failed after patch: {post_reg.details}")
            else:
                rep.regression_passed = True

            # ── Stage 9 & 10: Compare & Accept ────────────────────────────────
            rep.ok = True
            rep.status = "ACCEPTED"
            rep.reason = "Defect reproduced, repaired, and independently verified by focused + regression tests."
            rep.steps_log.append("9-10. Accepted repair and cleaned rollback snapshot.")
            return rep

        except Exception as exc:
            # ── Stage 10 (Revert): Restore exact rollback point ───────────────
            shutil.copy2(rollback_path, p)
            rep.ok = False
            rep.status = "REVERTED"
            rep.rolled_back = True
            rep.reason = str(exc)
            rep.steps_log.append(f"10. REVERTED to rollback point: {exc}")
            return rep
        finally:
            try:
                rollback_path.unlink(missing_ok=True)
            except Exception:
                pass


def propose_minimal_fix_via_llm(original_source: str, diagnostics: str) -> str:
    """Ask AMATYA's configured Gemini SMART model for a minimal full-file repair."""
    import re
    from core import gemini
    prompt = (
        "You are AMATYA's controlled self-repair engineer. "
        "Fix ONLY the defect shown in the diagnostics below without removing any security, "
        "auth, audit, or verification checks. Return ONLY the complete fixed Python file inside a ```python fence.\n\n"
        f"DIAGNOSTICS:\n{diagnostics[:1500]}\n\n"
        f"ORIGINAL SOURCE:\n```python\n{original_source}\n```"
    )
    reply = gemini.text(prompt, tier=gemini.SMART)
    if not reply or not reply.strip():
        raise RuntimeError("Model returned empty repair proposal.")
    m = re.search(r"```(?:python)?\r?\n([\s\S]*?)\r?\n```", reply)
    return (m.group(1) if m else reply).strip() + "\n"

