"""tests/test_forensic_security_and_integration.py — Forensic security, concurrency & module tests."""
import concurrent.futures
import sys
import tempfile
import unittest
from pathlib import Path

from actions.autonomous_code_agent import autonomous_code_agent
from actions.coding_pipeline import run_cmd
from core.orchestrator import CentralOrchestrator, TaskRecord


class TestAutonomousCodeAgentSecurity(unittest.TestCase):
    def test_blocks_path_outside_allowed_workspaces(self):
        res = autonomous_code_agent({"action": "read", "path": "/etc/passwd"})
        self.assertIn("Permission Denied", res)

    def test_blocks_secret_file_read(self):
        res = autonomous_code_agent({"action": "read", "path": "config/api_keys.json"})
        self.assertIn("Permission Denied", res)

    def test_blocks_self_modification_of_security_core(self):
        res = autonomous_code_agent({
            "action": "edit",
            "path": "core/security.py",
            "target": "PermissionTier",
            "replacement": "BypassedTier",
        })
        self.assertIn("Permission Denied", res)

    def test_blocks_shell_metacharacter_injection_and_destructive_binaries(self):
        r1 = autonomous_code_agent({"action": "command", "path": ".", "command": "echo hi; id"})
        self.assertIn("Permission Denied", r1)

        r2 = autonomous_code_agent({"action": "command", "path": ".", "command": "rm -rf /tmp/nonexistent_xyz"})
        self.assertIn("Permission Denied", r2)

    def test_blocks_scaffold_path_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            res = autonomous_code_agent({
                "action": "create_project",
                "path": td,
                "project_name": "demo_proj",
                "files": {"../../evil_escape.txt": "pwned"},
            })
            self.assertIn("Permission Denied", res)
            self.assertFalse((Path(td).parent / "evil_escape.txt").exists())

    def test_allows_safe_project_read_and_safe_command(self):
        r_read = autonomous_code_agent({"action": "read", "path": "pytest.ini"})
        self.assertIn("Read lines", r_read)

        r_cmd = autonomous_code_agent({
            "action": "command",
            "path": ".",
            "command": f"{sys.executable} --version",
        })
        self.assertIn("exit code 0", r_cmd)


class TestCodingPipelineSecurity(unittest.TestCase):
    def test_blocks_shell_chaining_and_destructive_cmd(self):
        r1 = run_cmd("git status && id")
        self.assertEqual(r1["returncode"], -1)
        self.assertIn("Permission Denied", r1["stderr"])

        r2 = run_cmd("rm -rf /tmp/nonexistent_xyz")
        self.assertEqual(r2["returncode"], -1)
        self.assertIn("Permission Denied", r2["stderr"])

    def test_allows_safe_argv_git_status(self):
        r = run_cmd(["git", "status", "--short"])
        self.assertEqual(r["returncode"], 0)


class TestConcurrencyAndEpisodicLearning(unittest.TestCase):
    def test_concurrent_orchestrator_tasks_and_episodic_persistence(self):
        orch = CentralOrchestrator()

        def _run_one(idx: int) -> str:
            t = TaskRecord(
                task_id=f"conc_task_{idx}",
                goal=f"Concurrent diagnostic {idx}",
                resolved_goal=f"Concurrent diagnostic {idx}",
                domain="system",
                steps=[{"tool": "jarvis_protocols", "parameters": {"protocol": "status_report"}}],
            )
            done = orch.execute_task(t)
            return done.status

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(_run_one, range(4)))

        self.assertEqual(statuses, ["completed", "completed", "completed", "completed"])

        from core.memory_engine import get_memory_engine
        episodes = get_memory_engine().get_recent_episodes(limit=10)
        self.assertTrue(
            any("Concurrent diagnostic" in str(e.get("summary", "")) for e in episodes),
            "Completed orchestrator task was not recorded in episodic memory",
        )


class TestSpecialistMapsAndCrashGuard(unittest.TestCase):
    def test_specialist_orchestrator_routing(self):
        from core.specialist_orchestrator import get_specialist_orchestrator
        orch = get_specialist_orchestrator()
        self.assertIsNotNone(orch)
        domains = orch.classify_intent("Explain the Stoic principle of dichotomy of control")
        self.assertIsInstance(domains, list)
        res = orch.route_query("Explain the Stoic principle of dichotomy of control")
        self.assertIsInstance(res, dict)

    def test_google_maps_engine_initializes(self):
        from core.google_maps_engine import get_maps_engine
        eng = get_maps_engine()
        self.assertIsNotNone(eng)

    def test_crash_guard_singleton(self):
        from core.crash_guard import get_crash_guard
        cg = get_crash_guard()
        self.assertIsNotNone(cg)
        self.assertTrue(callable(cg.install_global_hooks))


if __name__ == "__main__":
    unittest.main()
