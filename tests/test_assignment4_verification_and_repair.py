"""tests/test_assignment4_verification_and_repair.py — Assignment 4 Acceptance Tests."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from core.self_repair_engine import SelfRepairEngine
from core.task_verifier import TaskVerifier


class TestIndependentVerificationEngine(unittest.TestCase):
    def test_all_10_independent_verification_capabilities(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # 1. Python syntax & static analysis (pass + catch shell=True)
            good_py = d / "good.py"
            good_py.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            bad_py = d / "bad.py"
            bad_py.write_text("import subprocess\nsubprocess.run('ls', shell=True)\n", encoding="utf-8")
            self.assertTrue(TaskVerifier.verify_python_syntax_and_static(good_py).passed)
            self.assertFalse(TaskVerifier.verify_python_syntax_and_static(bad_py).passed)

            # 3. File integrity + SHA-256
            raw = b"%PDF-1.4\n%%EOF\n"
            pdf_file = d / "report.pdf"
            pdf_file.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            self.assertTrue(TaskVerifier.verify_file_integrity(pdf_file, min_bytes=5, expected_sha256=digest).passed)
            self.assertFalse(TaskVerifier.verify_file_integrity(pdf_file, expected_sha256="deadbeef").passed)

            # 4. Process state inspection (current python PID must be running)
            self.assertTrue(TaskVerifier.verify_process_state(pid=os.getpid(), expect_running=True).passed)
            self.assertFalse(TaskVerifier.verify_process_state(pid=os.getpid(), expect_running=False).passed)

            # 5. GUI state verification
            gui_state = {"mode": 2, "title": "AMATYA"}
            self.assertTrue(TaskVerifier.verify_gui_state(gui_state, {"mode": 2, "title": "AMATYA"}).passed)
            self.assertFalse(TaskVerifier.verify_gui_state(gui_state, {"mode": 0}).passed)

            # 6. API response validation
            self.assertTrue(TaskVerifier.verify_api_response({"status_code": 200, "json": {"ok": True}}, 200, ["ok"]).passed)
            self.assertFalse(TaskVerifier.verify_api_response({"status_code": 500, "json": {}}, 200, ["ok"]).passed)

            # 7. Simulation output validation (converged + finite vs NaN)
            self.assertTrue(TaskVerifier.verify_simulation_output({"converged": True, "metrics": {"gain_db": 62.5}}, ["gain_db"]).passed)
            self.assertFalse(TaskVerifier.verify_simulation_output({"converged": True, "metrics": {"gain_db": float("nan")}}, ["gain_db"]).passed)

            # 8. Numerical constraint checking
            self.assertTrue(TaskVerifier.verify_numerical_constraints({"vout": 1.802}, {"vout": {"target": 1.8, "tol": 0.01}}).passed)
            self.assertFalse(TaskVerifier.verify_numerical_constraints({"vout": 1.95}, {"vout": {"min": 1.75, "max": 1.85}}).passed)

            # 9. Document integrity checking (valid PDF vs corrupt PDF)
            self.assertTrue(TaskVerifier.verify_document_integrity(pdf_file).passed)
            bad_pdf = d / "corrupt.pdf"
            bad_pdf.write_text("NOT_A_PDF", encoding="utf-8")
            self.assertFalse(TaskVerifier.verify_document_integrity(bad_pdf).passed)

            # 10. Pre-execution acceptance criteria aggregator
            agg = TaskVerifier.evaluate_acceptance_criteria([
                {"type": "python_static", "path": str(good_py)},
                {"type": "document", "path": str(pdf_file)},
                {"type": "numerical", "values": {"psrr": -68.0}, "constraints": {"psrr": {"max": -60.0}}},
            ])
            self.assertTrue(agg.passed, agg.details)


class TestControlledSelfRepairAndProtection(unittest.TestCase):
    def test_recovers_from_intentional_defect_and_reverts_failed_repair(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            mod = d / "calc_mod.py"
            focused = d / "test_focused.py"
            regression = d / "test_regression.py"

            # Intentionally buggy module (add subtracts instead of adding)
            buggy_src = "def add(a, b):\n    return a - b\n\ndef mul(a, b):\n    return a * b\n"
            mod.write_text(buggy_src, encoding="utf-8")
            focused.write_text("from calc_mod import add\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8")
            regression.write_text("from calc_mod import mul\ndef test_mul():\n    assert mul(3, 4) == 12\n", encoding="utf-8")

            engine = SelfRepairEngine(repo_root=Path.cwd())

            # 1. Unsuccessful repair (fixes add, breaks mul regression) -> MUST ROLL BACK!
            bad_fix_rep = engine.repair_file(
                target_file=mod,
                focused_tests=[focused],
                regression_tests=[regression],
                propose_fix_fn=lambda src, diag: "def add(a, b):\n    return a + b\n\ndef mul(a, b):\n    return 0\n",
                cwd=d,
            )
            self.assertFalse(bad_fix_rep.ok)
            self.assertEqual(bad_fix_rep.status, "REVERTED")
            self.assertTrue(bad_fix_rep.rolled_back)
            self.assertEqual(mod.read_text(encoding="utf-8"), buggy_src, "Failed repair was NOT cleanly rolled back!")

            # 2. Successful minimal repair -> MUST PASS focused + regression & ACCEPT!
            good_fix_rep = engine.repair_file(
                target_file=mod,
                focused_tests=[focused],
                regression_tests=[regression],
                propose_fix_fn=lambda src, diag: src.replace("return a - b", "return a + b"),
                cwd=d,
            )
            self.assertTrue(good_fix_rep.ok, good_fix_rep.reason)
            self.assertEqual(good_fix_rep.status, "ACCEPTED")
            self.assertTrue(good_fix_rep.reproduced)
            self.assertTrue(good_fix_rep.focused_passed)
            self.assertTrue(good_fix_rep.regression_passed)
            self.assertIn("return a + b", mod.read_text(encoding="utf-8"))

    def test_self_modification_protection_blocks_security_and_audit_removal(self):
        engine = SelfRepairEngine(repo_root=Path.cwd())

        # Blocks touching core/security.py autonomously
        ok1, msg1 = engine.check_self_modification_policy(
            Path("core/security.py"), "old", "new", explicit_approval=False
        )
        self.assertFalse(ok1)
        self.assertIn("protected", msg1.lower())

        # Blocks stripping authorize_tool_execution from an ordinary file
        ok2, msg2 = engine.check_self_modification_policy(
            Path("actions/sample.py"),
            "authorize_tool_execution(name, params)",
            "return True",
            explicit_approval=False,
        )
        self.assertFalse(ok2)
        self.assertIn("authorize_tool_execution", msg2)

    def test_isolated_git_worktree_lifecycle(self):
        engine = SelfRepairEngine(repo_root=Path.cwd())
        branch = "amatya-test-isolated-wt"
        wt = engine.create_isolated_worktree(branch)
        self.assertIsNotNone(wt)
        try:
            self.assertTrue((wt / "main.py").is_file())
        finally:
            engine.cleanup_worktree(wt, branch)
            self.assertFalse(wt.exists())

    def test_voice_action_self_repair_wired_to_engine(self):
        from actions.self_repair import self_repair

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            mod = d / "sample_mod.py"
            tst = d / "test_sample.py"
            mod.write_text("def double(x):\n    return x + 1\n", encoding="utf-8")
            tst.write_text("from sample_mod import double\ndef test_d():\n    assert double(4) == 8\n", encoding="utf-8")

            res = self_repair({
                "action": "repair_file",
                "target_file": str(mod),
                "focused_tests": [str(tst)],
                "_propose_fix_fn": lambda src, diag: src.replace("return x + 1", "return x * 2"),
            })
            self.assertIn("ACCEPTED", res)
            self.assertIn("return x * 2", mod.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

