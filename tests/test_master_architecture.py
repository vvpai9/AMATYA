"""tests/test_master_architecture.py — End-to-end invariant tests for AMATYA's core pillars."""
import unittest
from pathlib import Path

from core import security
from core.action_loader import discover_actions
from core.orchestrator import CentralOrchestrator, TaskRecord


class TestSecurityClassificationInvariant(unittest.TestCase):
    def test_all_discovered_actions_are_classified_and_unknown_still_fails_closed(self):
        """Every active action in actions/ must be explicitly classified in TOOL_PERMISSION_MATRIX,
        while any unknown/untrusted tool must still fail closed to CRITICAL_SECURITY."""
        reg = discover_actions(Path("actions"))
        unclassified = [
            name for name in sorted(reg._actions.keys())
            if name not in security.TOOL_PERMISSION_MATRIX
        ]
        self.assertEqual(unclassified, [], f"Unclassified actions will fail closed at runtime: {unclassified}")

        # Verify fail-closed security invariant is NOT weakened
        unknown_auth = security.authorize_tool_execution("unknown_untrusted_tool_xyz", {})
        self.assertFalse(unknown_auth["allowed"])
        self.assertEqual(unknown_auth["tier"], int(security.PermissionTier.CRITICAL_SECURITY))

    def test_jarvis_protocols_action_tier_separation(self):
        """Read-only protocols allow Tier 0; sensitive protocols (clean_slate, red_alert) stay Tier 4."""
        t_status, _ = security.classify_tool_permission("jarvis_protocols", parameters={"protocol": "status_report"})
        t_red, _ = security.classify_tool_permission("jarvis_protocols", parameters={"protocol": "red_alert"})
        t_clean, _ = security.classify_tool_permission("jarvis_protocols", parameters={"protocol": "clean_slate"})
        self.assertEqual(t_status, security.PermissionTier.GENERAL_CONVERSATION)
        self.assertEqual(t_red, security.PermissionTier.SENSITIVE_SYSTEM)
        self.assertEqual(t_clean, security.PermissionTier.SENSITIVE_SYSTEM)


class TestOrchestratorRealExecutionAndRecovery(unittest.TestCase):
    def test_direct_action_dispatch_executes_real_tool(self):
        """Orchestrator must dispatch real AMATYA actions via TOOL['handler']/run without AttributeError."""
        orch = CentralOrchestrator()
        task = TaskRecord(
            task_id="test_real_dispatch",
            goal="Run suit diagnostics",
            resolved_goal="Run suit diagnostics",
            domain="system",
            steps=[{"tool": "jarvis_protocols", "parameters": {"protocol": "status_report"}}],
        )
        done = orch.execute_task(task)
        self.assertEqual(done.status, "completed", f"Expected completed, got: {done.result_summary}")
        self.assertTrue(done.steps[0].get("verified"))
        self.assertIn("CPU", done.steps[0]["result"])

    def test_transient_failure_recovers_via_failure_recovery_engine(self):
        """Transient timeout errors should retry and succeed via FailureRecoveryEngine."""
        orch = CentralOrchestrator()
        attempts = {"count": 0}

        def flaky_runner(tool, params):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise TimeoutError("Connection timed out")
            return {"ok": True, "summary": "Recovered on retry"}

        task = TaskRecord(
            task_id="test_transient_recovery",
            goal="Flaky network query",
            resolved_goal="Flaky network query",
            domain="web",
            steps=[{"tool": "web_search", "parameters": {"query": "test"}, "max_retries": 2}],
        )
        done = orch.execute_task(task, action_runner=flaky_runner)
        self.assertEqual(done.status, "completed")
        self.assertEqual(attempts["count"], 2)
        self.assertEqual(done.retry_counts.get("0"), 1)

    def test_silent_error_payload_is_caught_by_verifier_and_auth_denial_never_retries(self):
        """A tool returning ok=False or Permission Denied must NOT be marked completed or retried."""
        orch = CentralOrchestrator()
        calls = {"count": 0}

        def denied_runner(tool, params):
            calls["count"] += 1
            return "Permission Denied: Security gateway denied execution."

        task = TaskRecord(
            task_id="test_auth_no_retry",
            goal="Blocked action",
            resolved_goal="Blocked action",
            domain="security",
            steps=[{"tool": "cyber_security", "parameters": {"action": "deep_system_scan"}}],
        )
        done = orch.execute_task(task, action_runner=denied_runner)
        self.assertEqual(done.status, "failed")
        self.assertEqual(calls["count"], 1)  # Must NEVER retry authorization denials
        self.assertEqual(done.steps[0]["recovery_diagnosis"]["category"], "AUTHORIZATION_DENIED")


if __name__ == "__main__":
    unittest.main()

