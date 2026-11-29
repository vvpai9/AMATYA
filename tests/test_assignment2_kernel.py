"""tests/test_assignment2_kernel.py — Assignment 2: 5 Complex End-to-End Autonomous Kernel Workflows."""
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from core.security import PermissionTier
from core.task_graph import TaskGraph, TaskNode, TaskState
from core.task_orchestrator import TaskOrchestrator


class TestAutonomousIntelligenceKernel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.orch = TaskOrchestrator(tasks_file=self.tmp_dir / "orch_checkpoint.json", max_workers=4)

    def tearDown(self):
        self._tmp.cleanup()

    # ── Workflow 1: Multi-Specialist Concurrent DAG + Real File Creation + Verification ──
    def test_workflow_1_multi_specialist_concurrent_pipeline_and_verification(self):
        research_file = self.tmp_dir / "research_notes.txt"
        metrics_file = self.tmp_dir / "metrics_snapshot.txt"
        final_report = self.tmp_dir / "final_executive_brief.md"
        exec_order: list[str] = []

        def plan_fn(_obs):
            g = TaskGraph(goal="Compile multi-specialist executive brief")
            g.add_node(TaskNode(
                node_id="n_research",
                objective="Gather technical facts",
                capability="web_search",
                agent_role="researcher",
                priority=1,
                parameters={"out": str(research_file)},
                verification_rule=f"file_exists:{research_file}",
            ))
            g.add_node(TaskNode(
                node_id="n_metrics",
                objective="Collect system telemetry",
                capability="armor_diagnostics",
                agent_role="analyst",
                priority=2,
                parameters={"out": str(metrics_file)},
                verification_rule=f"file_exists:{metrics_file}",
            ))
            g.add_node(TaskNode(
                node_id="n_synthesize",
                objective="Synthesize final report from both upstream specialists",
                capability="writing_assistant",
                agent_role="engineer",
                priority=3,
                dependencies=["n_research", "n_metrics"],
                parameters={"r": "$n_research.path", "m": "$n_metrics.path", "out": str(final_report)},
                verification_rule=f"file_exists:{final_report}",
            ))
            return g

        def runner(node: TaskNode, params: dict, _cancel: threading.Event):
            exec_order.append(f"{node.agent_role}:{node.node_id}")
            if node.node_id == "n_research":
                research_file.write_text("Quantum-safe cryptography findings.", encoding="utf-8")
                return {"ok": True, "path": str(research_file)}
            if node.node_id == "n_metrics":
                metrics_file.write_text("CPU=14%, RAM=42%, NOMINAL", encoding="utf-8")
                return {"ok": True, "path": str(metrics_file)}
            if node.node_id == "n_synthesize":
                r_txt = Path(params["r"]).read_text(encoding="utf-8")
                m_txt = Path(params["m"]).read_text(encoding="utf-8")
                final_report.write_text(f"# Brief\n- {r_txt}\n- {m_txt}\n", encoding="utf-8")
                return {"ok": True, "path": str(final_report)}
            return {"ok": False}

        report = self.orch.run_autonomous_objective(
            goal="Compile multi-specialist executive brief",
            plan_fn=plan_fn,
            custom_runner=runner,
        )
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["status"], "COMPLETED")
        self.assertEqual(set(report["verified_nodes"]), {"n_research", "n_metrics", "n_synthesize"})
        self.assertTrue(final_report.is_file())
        self.assertIn("Quantum-safe", final_report.read_text(encoding="utf-8"))
        # Upstream specialists ran before dependent engineer
        self.assertEqual(exec_order[-1], "engineer:n_synthesize")

    # ── Workflow 2: Transient Retry + Iterative OPAV Replan + Endless Loop Guard ──
    def test_workflow_2_transient_recovery_replan_and_loop_guard(self):
        attempts = {"flaky": 0}
        replan_out = self.tmp_dir / "replan_success.txt"

        def plan_fn(_obs):
            g = TaskGraph(goal="Recover from flaky fetch and adapt on permanent fault")
            g.add_node(TaskNode(
                node_id="n_flaky",
                capability="web_search",
                agent_role="researcher",
                max_retries=2,
            ))
            g.add_node(TaskNode(
                node_id="n_primary",
                capability="document_studio",
                agent_role="engineer",
                dependencies=["n_flaky"],
                max_retries=0,
            ))
            return g

        def replan_fn(prev_graph: TaskGraph, obs: dict):
            # Replace failed n_primary with fallback n_fallback
            g2 = TaskGraph(goal=prev_graph.goal)
            g2.add_node(TaskNode(
                node_id="n_fallback",
                capability="writing_assistant",
                agent_role="engineer",
                verification_rule=f"file_exists:{replan_out}",
            ))
            return g2

        def runner(node: TaskNode, _params: dict, _cancel: threading.Event):
            if node.node_id == "n_flaky":
                attempts["flaky"] += 1
                if attempts["flaky"] == 1:
                    raise TimeoutError("Temporary network timeout")
                return {"ok": True, "data": "fetched"}
            if node.node_id == "n_primary":
                raise ValueError("Unsupported proprietary format")
            if node.node_id == "n_fallback":
                replan_out.write_text("Fallback output verified.", encoding="utf-8")
                return {"ok": True, "path": str(replan_out)}
            return {"ok": False}

        rep = self.orch.run_autonomous_objective(
            goal="Recover and replan",
            plan_fn=plan_fn,
            replan_fn=replan_fn,
            max_iterations=3,
            custom_runner=runner,
        )
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["iterations"], 2)
        self.assertEqual(attempts["flaky"], 2)
        self.assertTrue(replan_out.is_file())

        # Verify endless identical replan loop is halted as BLOCKED
        def stuck_plan(_obs):
            g = TaskGraph(goal="Stuck loop")
            g.add_node(TaskNode(node_id="n1", capability="web_search", max_retries=0))
            return g

        def stuck_runner(_n, _p, _c):
            raise RuntimeError("Permanent failure")

        loop_rep = self.orch.run_autonomous_objective(
            goal="Stuck loop",
            plan_fn=stuck_plan,
            replan_fn=lambda g, o: stuck_plan(o),
            max_iterations=4,
            custom_runner=stuck_runner,
        )
        self.assertFalse(loop_rep["ok"])
        self.assertEqual(loop_rep["status"], "BLOCKED")
        self.assertIn("loop", loop_rep["reason"].lower())

    # ── Workflow 3: Cancellation Token & Real Child-Process Termination ──
    def test_workflow_3_cancellation_terminates_child_process(self):
        spawned: dict[str, subprocess.Popen] = {}
        gid_holder: dict[str, str] = {}

        def plan_fn(_obs):
            g = TaskGraph(goal="Long running child process")
            gid_holder["id"] = g.graph_id
            g.add_node(TaskNode(node_id="n_proc", capability="web_search", agent_role="engineer"))
            return g

        def runner(node: TaskNode, _params: dict, cancel_tok: threading.Event):
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
            spawned["proc"] = proc
            self.orch.register_child_process(gid_holder["id"], proc)
            # Trigger cancellation from another thread
            threading.Timer(0.15, lambda: self.orch.cancel_graph(gid_holder["id"], "User aborted")).start()
            cancel_tok.wait(timeout=5.0)
            return {"ok": True}

        rep = self.orch.run_autonomous_objective(
            goal="Long running child process",
            plan_fn=plan_fn,
            custom_runner=runner,
        )
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["status"], "CANCELLED")
        self.assertIsNotNone(spawned["proc"].poll(), "Child process was NOT terminated on cancellation!")

    # ── Workflow 4: Process Restart Checkpoint Recovery & Idempotency ──
    def test_workflow_4_checkpoint_recovery_after_restart_and_idempotency(self):
        # Simulate an interrupted graph persisted to disk before process crash
        g = TaskGraph(graph_id="tg_crash_sim", goal="Interrupted overnight build")
        n1 = TaskNode(node_id="s1", capability="web_search", state=TaskState.COMPLETED)
        n2 = TaskNode(node_id="s2", capability="writing_assistant", dependencies=["s1"], state=TaskState.RUNNING)
        g.add_node(n1)
        g.add_node(n2)
        g.status = TaskState.RUNNING
        self.orch.submit_graph(g)
        self.orch.checkpoint()

        # Spin up a fresh TaskOrchestrator instance (simulates full app restart)
        restarted = TaskOrchestrator(tasks_file=self.tmp_dir / "orch_checkpoint.json")
        recovered = restarted.get_graph("tg_crash_sim")
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered.status, TaskState.PAUSED)
        self.assertEqual(recovered.nodes["s2"].state, TaskState.PAUSED)

        # Verify idempotency prevents duplicate side-effect execution
        side_effects = {"writes": 0}

        def idem_plan(_obs):
            ig = TaskGraph(goal="Idempotent delivery")
            ig.add_node(TaskNode(node_id="a1", capability="writing_assistant", idempotency_key="unique_op_42"))
            ig.add_node(TaskNode(node_id="a2", capability="writing_assistant", dependencies=["a1"], idempotency_key="unique_op_42"))
            return ig

        def idem_runner(_n, _p, _c):
            side_effects["writes"] += 1
            return {"ok": True, "written": side_effects["writes"]}

        rep = restarted.run_autonomous_objective(goal="Idempotent delivery", plan_fn=idem_plan, custom_runner=idem_runner)
        self.assertTrue(rep["ok"])
        self.assertEqual(side_effects["writes"], 1, "Idempotent key executed twice!")

    # ── Workflow 5: Policy Enforcement, Trusted Workflows & Truthful Verification Failure ──
    def test_workflow_5_policy_enforcement_and_truthful_verification_failure(self):
        # 5a. Sensitive/critical task MUST be BLOCKED even if a trusted workflow is named
        self.orch.register_trusted_workflow("daily_ops", ["web_search", "writing_assistant"])

        def sensitive_plan(_obs):
            g = TaskGraph(goal="Attempt sensitive op under trusted workflow")
            g.add_node(TaskNode(
                node_id="n_sens",
                capability="cyber_security",
                agent_role="security",
                risk_level="high",
                permission_tier=int(PermissionTier.SENSITIVE_SYSTEM),
            ))
            return g

        rep_blocked = self.orch.run_autonomous_objective(
            goal="Sensitive op",
            plan_fn=sensitive_plan,
            trusted_workflow="daily_ops",
            custom_runner=lambda n, p, c: {"ok": True},
        )
        self.assertFalse(rep_blocked["ok"])
        self.assertEqual(rep_blocked["status"], "BLOCKED")
        self.assertIn("n_sens", rep_blocked["blocked_nodes"])

        # 5b. Tool returns "ok: True", BUT independent file_exists verification fails -> MUST report FAILED truthfully!
        missing_file = self.tmp_dir / "never_created.pdf"

        def liar_tool_plan(_obs):
            g = TaskGraph(goal="Generate missing PDF")
            g.add_node(TaskNode(
                node_id="n_liar",
                capability="document_studio",
                agent_role="engineer",
                max_retries=0,
                verification_rule=f"file_exists:{missing_file}",
            ))
            return g

        rep_truth = self.orch.run_autonomous_objective(
            goal="Generate missing PDF",
            plan_fn=liar_tool_plan,
            custom_runner=lambda n, p, c: {"ok": True, "message": "Claimed success without creating file"},
        )
        self.assertFalse(rep_truth["ok"])
        self.assertEqual(rep_truth["status"], "FAILED")
        self.assertIn("n_liar", rep_truth["failed_nodes"])


if __name__ == "__main__":
    unittest.main()
