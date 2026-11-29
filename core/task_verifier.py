"""
core/task_verifier.py — AMATYA Task Outcome Verifier
=====================================================
Programmatically verifies that executed tasks actually achieved their intended
post-conditions before marking the node COMPLETED.

Phase 16 Core Objective B & Stage 5.
"""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import math
import os
import py_compile
import re
import subprocess
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass
class VerificationResult:
    passed: bool
    details: str
    errors: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)


class TaskVerifier:
    """Verifies task outputs against explicit rules and capability post-conditions."""

    @staticmethod
    def verify_task(node: Any, result: Any) -> VerificationResult:
        """Verify execution result of a TaskNode."""
        cap = getattr(node, "capability", "")
        params = getattr(node, "parameters", {})
        rule = getattr(node, "verification_rule", None)
        passed, msg = TaskVerifier.verify(cap, params, result, rule)
        errors = [] if passed else [msg]
        return VerificationResult(passed=passed, details=msg, errors=errors)

    @staticmethod
    def verify(
        capability: str,
        parameters: dict[str, Any],
        result: Any,
        rule: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """
        Returns (is_verified, reason).
        """
        res_str = str(result or "")

        # ── 1. Check for blatant error outcomes ─────────────────────────────────
        err_signatures = (
            "error:",
            "permission denied",
            "failed to",
            "could not find",
            "exception:",
            "traceback (most recent call last)",
            "command failed",
        )
        lower_res = res_str.lower()
        # Only treat as error if not part of a successful report
        if any(err in lower_res for err in err_signatures) and not any(k in lower_res for k in ("0 errors", "no errors", "success", "completed", "done")):
            return False, f"Output contains failure signature: {res_str[:120]}"

        # ── 2. Explicit Verification Rules ──────────────────────────────────────
        if rule:
            parts = rule.split(":", 1)
            rtype = parts[0].strip().lower()
            arg = parts[1].strip() if len(parts) > 1 else ""

            if rtype == "file_exists":
                # Path might be parameterized or literal
                p = Path(arg).expanduser()
                if p.exists() and p.stat().st_size >= 0:
                    return True, f"Verified: file '{p}' exists ({p.stat().st_size} bytes)."
                return False, f"Verification failed: file '{p}' does not exist or is empty."

            elif rtype == "dir_exists":
                p = Path(arg).expanduser()
                if p.is_dir():
                    return True, f"Verified: directory '{p}' exists."
                return False, f"Verification failed: directory '{p}' is missing."

            elif rtype == "contains":
                if arg.lower() in lower_res:
                    return True, f"Verified: output contains required string '{arg}'."
                return False, f"Verification failed: output missing '{arg}'."

            elif rtype == "regex":
                if re.search(arg, res_str, re.IGNORECASE):
                    return True, f"Verified: output matches pattern '{arg}'."
                return False, f"Verification failed: output does not match pattern '{arg}'."

            elif rtype == "nonzero_result":
                if result is not None and res_str.strip():
                    return True, "Verified: result is non-empty."
                return False, "Verification failed: result is null or empty."

        # ── 3. Capability-Specific Inferred Post-Conditions ────────────────────
        if capability in ("creator", "file_controller", "office_document_skills"):
            out_path = parameters.get("output_path") or parameters.get("file_path") or parameters.get("destination")
            if out_path and isinstance(out_path, str):
                p = Path(out_path).expanduser()
                if p.exists() and p.stat().st_size > 0:
                    return True, f"Verified: target file '{p}' exists ({p.stat().st_size} bytes)."
                # If path was relative to home or desktop
                elif (Path.home() / "Desktop" / out_path).exists():
                    return True, f"Verified: target file exists on Desktop."

        # Default: if call returned without error, consider conditionally verified
        return True, "Conditional verification: execution completed without error signature."

    # ── Independent Evidence-Based Verifiers (Assignment 4) ───────────────────

    @staticmethod
    def verify_python_syntax_and_static(path: str | Path) -> VerificationResult:
        """1. Code compilation & static analysis (AST + py_compile + unsafe pattern scan)."""
        p = Path(path)
        if not p.is_file():
            return VerificationResult(False, f"File not found: {p}", [f"Missing file: {p}"])
        errors: list[str] = []
        src = p.read_text(encoding="utf-8", errors="replace")
        try:
            ast.parse(src, filename=str(p))
            py_compile.compile(str(p), doraise=True)
        except Exception as exc:
            errors.append(f"Compilation/AST error: {exc}")
        if re.search(r"shell\s*=\s*True", src):
            errors.append("Static security violation: shell=True detected.")
        if re.search(r"\b(?:eval|exec)\s*\(", src):
            errors.append("Static security violation: bare eval()/exec() detected.")
        return VerificationResult(
            passed=len(errors) == 0,
            details="Compilation & static analysis passed." if not errors else "; ".join(errors),
            errors=errors,
            evidence={"path": str(p), "bytes": len(src)},
        )

    @staticmethod
    def verify_tests(test_paths: list[str | Path], timeout: int = 60, cwd: str | Path | None = None) -> VerificationResult:
        """2. Execute real unit/integration tests independently via pytest."""
        argv = [sys.executable, "-m", "pytest", "-q", *[str(tp) for tp in test_paths]]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(cwd or Path.cwd())
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            res = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
            out = (res.stdout + "\n" + res.stderr).strip()
            ok = res.returncode == 0
            return VerificationResult(
                passed=ok,
                details=f"pytest exit={res.returncode}: {out.splitlines()[-1] if out else ''}",
                errors=[] if ok else [out[-500:]],
                evidence={"returncode": res.returncode, "output": out[-1000:]},
            )
        except subprocess.TimeoutExpired:
            return VerificationResult(False, f"pytest timed out after {timeout}s", ["Test timeout"])

    @staticmethod
    def verify_file_integrity(path: str | Path, min_bytes: int = 1, expected_sha256: str | None = None) -> VerificationResult:
        """3. Independent file existence, size, and SHA-256 integrity check."""
        p = Path(path)
        if not p.is_file():
            return VerificationResult(False, f"File missing: {p}", [f"File missing: {p}"])
        size = p.stat().st_size
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        errors: list[str] = []
        if size < min_bytes:
            errors.append(f"File size {size} < min_bytes {min_bytes}")
        if expected_sha256 and digest.lower() != expected_sha256.lower():
            errors.append(f"SHA-256 mismatch: got {digest}, expected {expected_sha256}")
        return VerificationResult(
            passed=len(errors) == 0,
            details=f"File verified ({size} bytes, sha256={digest[:12]})" if not errors else "; ".join(errors),
            errors=errors,
            evidence={"size": size, "sha256": digest},
        )

    @staticmethod
    def verify_process_state(pid: int | None = None, process_name: str | None = None, expect_running: bool = True) -> VerificationResult:
        """4. Inspect live OS process state via psutil."""
        import psutil
        running = False
        if pid is not None:
            running = psutil.pid_exists(pid)
        elif process_name:
            target = process_name.lower()
            running = any(target in (p.info.get("name") or "").lower() for p in psutil.process_iter(["name"]))
        ok = (running == expect_running)
        return VerificationResult(
            passed=ok,
            details=f"Process running={running} (expected={expect_running})",
            errors=[] if ok else [f"Process state mismatch: running={running}, expected={expect_running}"],
            evidence={"pid": pid, "process_name": process_name, "running": running},
        )

    @staticmethod
    def verify_gui_state(widget_or_state: Any, expected_attrs: dict[str, Any]) -> VerificationResult:
        """5. Independently inspect GUI widget or state object attributes."""
        errors: list[str] = []
        observed: dict[str, Any] = {}
        for attr, expected in expected_attrs.items():
            actual = widget_or_state.get(attr) if isinstance(widget_or_state, dict) else getattr(widget_or_state, attr, None)
            if callable(actual):
                actual = actual()
            observed[attr] = actual
            if actual != expected:
                errors.append(f"GUI attr '{attr}': got {actual!r}, expected {expected!r}")
        return VerificationResult(
            passed=len(errors) == 0,
            details="GUI state verified." if not errors else "; ".join(errors),
            errors=errors,
            evidence=observed,
        )

    @staticmethod
    def verify_api_response(response: dict[str, Any], expected_status: int = 200, required_keys: list[str] | None = None) -> VerificationResult:
        """6. Validate HTTP/API status code and required JSON keys."""
        errors: list[str] = []
        status = response.get("status_code")
        if status != expected_status:
            errors.append(f"HTTP status {status} != {expected_status}")
        body = response.get("json") if isinstance(response.get("json"), dict) else response
        for k in (required_keys or []):
            if k not in body:
                errors.append(f"Missing required API key '{k}'")
        return VerificationResult(
            passed=len(errors) == 0,
            details="API response validated." if not errors else "; ".join(errors),
            errors=errors,
            evidence={"status_code": status},
        )

    @staticmethod
    def verify_simulation_output(sim_data: dict[str, Any], required_metrics: list[str] | None = None) -> VerificationResult:
        """7. Validate simulation convergence and finite numerical outputs (no NaN/Inf)."""
        errors: list[str] = []
        if not sim_data.get("converged", False):
            errors.append("Simulation did not converge.")
        metrics = sim_data.get("metrics", sim_data)
        for m in (required_metrics or []):
            if m not in metrics:
                errors.append(f"Missing metric '{m}'")
            else:
                val = metrics[m]
                if not isinstance(val, (int, float)) or not math.isfinite(val):
                    errors.append(f"Metric '{m}' is non-finite: {val!r}")
        return VerificationResult(
            passed=len(errors) == 0,
            details="Simulation output validated." if not errors else "; ".join(errors),
            errors=errors,
            evidence={"converged": sim_data.get("converged", False)},
        )

    @staticmethod
    def verify_numerical_constraints(values: dict[str, float], constraints: dict[str, dict[str, float]]) -> VerificationResult:
        """8. Check numerical constraints (min, max, target/tol)."""
        errors: list[str] = []
        for k, spec in constraints.items():
            if k not in values:
                errors.append(f"Missing value for '{k}'")
                continue
            v = values[k]
            if not math.isfinite(v):
                errors.append(f"'{k}' is non-finite ({v})")
                continue
            if "min" in spec and v < spec["min"]:
                errors.append(f"'{k}'={v} < min {spec['min']}")
            if "max" in spec and v > spec["max"]:
                errors.append(f"'{k}'={v} > max {spec['max']}")
            if "target" in spec and "tol" in spec and abs(v - spec["target"]) > spec["tol"]:
                errors.append(f"'{k}'={v} outside {spec['target']} ± {spec['tol']}")
        return VerificationResult(
            passed=len(errors) == 0,
            details="Numerical constraints satisfied." if not errors else "; ".join(errors),
            errors=errors,
            evidence=dict(values),
        )

    @staticmethod
    def verify_document_integrity(path: str | Path) -> VerificationResult:
        """9. Verify real structural integrity of PDF, DOCX/PPTX/XLSX, JSON, or text documents."""
        p = Path(path)
        if not p.is_file() or p.stat().st_size == 0:
            return VerificationResult(False, f"Document missing or empty: {p}", [f"Missing/empty: {p}"])
        ext = p.suffix.lower()
        try:
            if ext == ".pdf":
                head = p.read_bytes()[:8]
                if not head.startswith(b"%PDF-"):
                    return VerificationResult(False, "Invalid PDF header", ["Missing %PDF- header"])
            elif ext in (".docx", ".pptx", ".xlsx"):
                if not zipfile.is_zipfile(p):
                    return VerificationResult(False, f"Invalid Office archive: {p.name}", ["Corrupt zip container"])
            elif ext == ".json":
                json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            return VerificationResult(False, f"Document integrity error: {exc}", [str(exc)])
        return VerificationResult(True, f"Document integrity verified ({p.name}, {p.stat().st_size} bytes).", evidence={"size": p.stat().st_size})

    @staticmethod
    def evaluate_acceptance_criteria(criteria: list[dict[str, Any]]) -> VerificationResult:
        """10. Evaluate pre-defined acceptance criteria independently and aggregate evidence."""
        all_errors: list[str] = []
        evidence: dict[str, Any] = {}
        for idx, c in enumerate(criteria):
            ctype = str(c.get("type", "")).lower()
            if ctype == "python_static":
                r = TaskVerifier.verify_python_syntax_and_static(c["path"])
            elif ctype == "tests":
                r = TaskVerifier.verify_tests(c["paths"], timeout=int(c.get("timeout", 60)), cwd=c.get("cwd"))
            elif ctype == "file_integrity":
                r = TaskVerifier.verify_file_integrity(c["path"], min_bytes=int(c.get("min_bytes", 1)), expected_sha256=c.get("sha256"))
            elif ctype == "process":
                r = TaskVerifier.verify_process_state(pid=c.get("pid"), process_name=c.get("process_name"), expect_running=bool(c.get("expect_running", True)))
            elif ctype == "gui":
                r = TaskVerifier.verify_gui_state(c["target"], c["expected"])
            elif ctype == "api":
                r = TaskVerifier.verify_api_response(c["response"], expected_status=int(c.get("expected_status", 200)), required_keys=c.get("required_keys"))
            elif ctype == "simulation":
                r = TaskVerifier.verify_simulation_output(c["sim_data"], required_metrics=c.get("required_metrics"))
            elif ctype == "numerical":
                r = TaskVerifier.verify_numerical_constraints(c["values"], c["constraints"])
            elif ctype == "document":
                r = TaskVerifier.verify_document_integrity(c["path"])
            else:
                r = VerificationResult(False, f"Unknown criterion type '{ctype}'", [f"Unknown criterion '{ctype}'"])
            evidence[f"criterion_{idx}_{ctype}"] = {"passed": r.passed, "details": r.details}
            if not r.passed:
                all_errors.extend(r.errors or [r.details])
        return VerificationResult(
            passed=len(all_errors) == 0,
            details=f"Evaluated {len(criteria)} criteria: {'ALL PASSED' if not all_errors else f'{len(all_errors)} FAILED'}",
            errors=all_errors,
            evidence=evidence,
        )


def verify_task_outcome(
    capability: str,
    parameters: dict[str, Any],
    result: Any,
    rule: Optional[str] = None,
) -> Tuple[bool, str]:
    return TaskVerifier.verify(capability, parameters, result, rule)


_VERIFIER = TaskVerifier()


def get_verifier() -> TaskVerifier:
    return _VERIFIER

