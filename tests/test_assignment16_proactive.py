"""Tests for Assignment 16: AMATYA Proactive Intelligence."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from core.proactive_engine import (
    ContextualReminder,
    EngineeringTelemetry,
    NotificationPriority,
    ProactiveIntelligenceEngine,
    ProactiveReasoning,
    ProjectState,
    SystemResourceSnapshot,
)


class TestAssignment16ProactiveIntelligence(unittest.TestCase):
    def test_6_factor_reasoning_and_no_repeated_alerts(self):
        # Low confidence or already known -> do not interrupt
        self.assertFalse(ProactiveReasoning(0.9, 0.9, confidence=0.2, potential_impact=0.9).should_interrupt())
        self.assertFalse(ProactiveReasoning(0.9, 0.9, confidence=0.9, potential_impact=0.9, already_known=True).should_interrupt())
        self.assertFalse(ProactiveReasoning(0.1, 0.1, confidence=0.9, potential_impact=0.1).should_interrupt())
        self.assertTrue(ProactiveReasoning(0.8, 0.7, confidence=0.9, potential_impact=0.8).should_interrupt())

        with tempfile.TemporaryDirectory() as tmp:
            eng = ProactiveIntelligenceEngine(storage_path=Path(tmp) / "proactive.json")
            eng.register_project(ProjectState(
                project_id="proj_web",
                name="AMATYA Dashboard",
                domain="software",
                goals=["Ship v2.0"],
                status="active",
                unresolved_issues=["Websocket reconnect flaky"],
                pending_dependencies=["TLS cert renewal"],
            ))
            first = eng.evaluate_environment(ignore_quiet_hours=True)
            self.assertGreaterEqual(len(first), 2)
            # Immediate second evaluation must NOT repeat the same alerts (cooldown/dedup)
            second = eng.evaluate_environment(ignore_quiet_hours=True)
            self.assertEqual(second, [])

    def test_multi_project_continuity_persistence_and_authorization_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            spath = Path(tmp) / "proactive_state.json"
            eng = ProactiveIntelligenceEngine(storage_path=spath)

            # Project 1: Authorized auto-continuation
            eng.register_project(ProjectState(
                project_id="proj_auto",
                name="Nightly Docs",
                status="active",
                next_actions=["refresh_index"],
                authorized_actions=["refresh_index"],
                resource_policy={"allow_auto_continuation": True, "max_sim_jobs": 8, "max_cpu_pct": 85.0, "max_ram_pct": 85.0},
            ))
            # Project 2: Paused, NOT authorized for auto-continuation -> must request human approval
            eng.register_project(ProjectState(
                project_id="proj_manual",
                name="Production Deploy",
                status="paused",
                next_actions=["deploy_release"],
                authorized_actions=[],
                resource_policy={"allow_auto_continuation": False},
            ))
            # Project 3: Verified locked design -> must NEVER be mutated proactively
            eng.register_project(ProjectState(
                project_id="proj_verified",
                name="Signed-Off LDO",
                domain="engineering",
                status="active",
                last_verified_state="rev_verified_99",
                verified_locked=True,
                authorized_actions=["modify_sizing"],
                resource_policy={"allow_auto_continuation": True},
            ))

            ok_auto, _ = eng.can_auto_execute("proj_auto", "refresh_index")
            self.assertTrue(ok_auto)
            ok_man, _ = eng.can_auto_execute("proj_manual", "deploy_release")
            self.assertFalse(ok_man)
            ok_ver, why_ver = eng.can_auto_execute("proj_verified", "modify_sizing")
            self.assertFalse(ok_ver)
            self.assertIn("locked verified design", why_ver)

            # Contextual reminder: 1 due now, 1 future
            eng.add_reminder(ContextualReminder("rem_due", "proj_auto", "Review weekly changelog", due_at=time.time() - 10))
            eng.add_reminder(ContextualReminder("rem_future", "proj_auto", "Next month audit", due_at=time.time() + 3600))

            alerts = eng.evaluate_environment(ignore_quiet_hours=True)
            ids = {a.alert_id for a in alerts}
            self.assertIn("reminder_rem_due", ids)
            self.assertNotIn("reminder_rem_future", ids)
            self.assertTrue(any(a.kind == "awaiting_approval" and a.project_id == "proj_manual" for a in alerts))

            # Progress report summarizes all 3 projects
            report = eng.generate_progress_report()
            self.assertEqual(report["active_project_count"], 3)

            # Restart engine from disk -> projects persisted
            reloaded = ProactiveIntelligenceEngine(storage_path=spath)
            self.assertEqual(len(reloaded.list_projects()), 3)
            self.assertTrue(reloaded.get_project("proj_verified").verified_locked)

    def test_engineering_awareness_resource_throttling_and_emergency_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = ProactiveIntelligenceEngine(storage_path=Path(tmp) / "proactive.json")
            eng.register_project(ProjectState(
                project_id="ldo_130",
                name="130nm LDO",
                domain="engineering",
                status="active",
                last_verified_state="rev_ldo_v1",
                verified_locked=True,
                resource_policy={"max_sim_jobs": 16, "max_cpu_pct": 85.0, "max_ram_pct": 85.0, "allow_auto_continuation": True},
                authorized_actions=["run_sim"],
            ))

            # High workstation load defers auto-execution and raises predictive alert
            eng.set_resource_probe(lambda: SystemResourceSnapshot(cpu_pct=95.0, ram_pct=91.0, disk_free_gb=40.0))
            allowed, reason = eng.can_auto_execute("ldo_130", "run_sim", estimated_jobs=4)
            self.assertFalse(allowed)
            self.assertIn("high workstation load", reason.lower())

            # Engineering monitor reports failed corners, stagnated opt, oversized campaign, and verified mutation attempt
            eng.register_engineering_monitor(
                "eng_subsystem",
                lambda: [
                    EngineeringTelemetry(
                        project_id="ldo_130",
                        queued_simulations=12,
                        failed_corners=["SS_-40C_1p62V"],
                        optimisation_stagnated=True,
                        incomplete_verification=True,
                        pending_migration_stages=["post_layout_dspf"],
                        verified_design_locked=True,
                        proposed_campaign_jobs=64,
                        proposed_mutation_on_verified=True,
                    )
                ],
            )
            alerts = eng.evaluate_environment(ignore_quiet_hours=True)
            cats = {a.alert_id for a in alerts}
            self.assertIn("resource_exhaustion_risk", cats)
            self.assertIn("eng_verified_lock_ldo_130", cats)
            self.assertIn("eng_failed_corners_ldo_130_1", cats)
            self.assertIn("eng_opt_stagnated_ldo_130", cats)
            self.assertIn("eng_incomplete_ver_ldo_130", cats)
            self.assertIn("eng_migration_pending_ldo_130_1", cats)
            self.assertIn("eng_campaign_approval_ldo_130_64", cats)

            # Emergency stop halts all proactive execution immediately
            eng.trigger_emergency_stop("Thermal limit reached")
            ok_es, why_es = eng.can_auto_execute("ldo_130", "run_sim", estimated_jobs=1)
            self.assertFalse(ok_es)
            self.assertIn("emergency stop", why_es.lower())
            es_alerts = eng.evaluate_environment(ignore_quiet_hours=True)
            self.assertEqual(len(es_alerts), 1)
            self.assertEqual(es_alerts[0].priority, int(NotificationPriority.CRITICAL))


if __name__ == "__main__":
    unittest.main()

