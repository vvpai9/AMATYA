"""tests/test_jarvis_capabilities.py — Verification for JARVIS Guardian, Protocols & Executive Assistant."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.jarvis_guardian import JarvisGuardian


class TestJarvisGuardian(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.guardian = JarvisGuardian(commitments_path=Path(self._tmp.name) / "commitments.json")

    def tearDown(self):
        self._tmp.cleanup()

    def test_posture_and_focus_mode(self):
        self.assertEqual(self.guardian.set_alert_level("lockdown"), "LOCKDOWN")
        self.assertEqual(self.guardian.set_alert_level("invalid"), "NORMAL")
        info = self.guardian.start_focus_mode(minutes=45, topic="Kernel Architecture")
        self.assertTrue(info["active"])
        self.assertTrue(self.guardian.is_focus_active())
        posture = self.guardian.get_posture()
        self.assertTrue(posture["focus_active"])
        self.assertEqual(posture["focus_topic"], "Kernel Architecture")
        self.guardian.stop_focus_mode()
        self.assertFalse(self.guardian.is_focus_active())

    def test_commitment_lifecycle_and_proactive_notice(self):
        entry = self.guardian.add_commitment(
            title="Send architecture brief",
            person="Varun",
            due="today 5pm",
            priority="urgent",
        )
        self.assertEqual(len(self.guardian.list_commitments()), 1)

        notices = self.guardian.evaluate_proactive_checks()
        self.assertTrue(any("Send architecture brief" in n for n in notices))

        # Cooldown prevents duplicate spam immediately
        notices_repeat = self.guardian.evaluate_proactive_checks()
        self.assertFalse(any("Send architecture brief" in n for n in notices_repeat))

        done = self.guardian.complete_commitment(entry["id"])
        self.assertIsNotNone(done)
        self.assertEqual(len(self.guardian.list_commitments()), 0)

    def test_quiet_mode_suppresses_proactive_notices(self):
        self.guardian.add_commitment(title="Urgent ping", priority="urgent")
        self.guardian.set_quiet_mode(True)
        self.assertEqual(self.guardian.evaluate_proactive_checks(), [])


class TestJarvisProtocolsAndExecutive(unittest.TestCase):
    def test_protocols_status_deep_work_and_lullaby(self):
        from actions.jarvis_protocols import jarvis_protocols

        res_status = jarvis_protocols({"protocol": "status_report"})
        self.assertIn("CPU", res_status)

        res_focus = jarvis_protocols({"protocol": "deep_work", "duration_minutes": 30, "topic": "Research"})
        self.assertIn("30 minutes", res_focus)

        res_lullaby = jarvis_protocols({"protocol": "lullaby"})
        self.assertIn("Lullaby Protocol", res_lullaby)

    def test_executive_assistant_workflow(self):
        from actions import executive_assistant as ea

        with tempfile.TemporaryDirectory() as td:
            g = JarvisGuardian(commitments_path=Path(td) / "c.json")
            with patch("actions.executive_assistant.get_guardian", return_value=g), \
                 patch("actions.executive_assistant._ask_model", side_effect=lambda p, fb, smart=True: fb):
                r1 = ea.executive_assistant({
                    "action": "track_followup",
                    "title": "Review quarterly roadmap",
                    "person": "Design Team",
                    "due": "Friday",
                    "priority": "high",
                })
                self.assertIn("Logged", r1)

                r2 = ea.executive_assistant({"action": "check_followups"})
                self.assertIn("Review quarterly roadmap", r2)

                r3 = ea.executive_assistant({"action": "plan_day"})
                self.assertIn("daily plan", r3.lower())

                r4 = ea.executive_assistant({"action": "prep_meeting", "person": "Design Team", "title": "Roadmap"})
                self.assertIn("briefing dossier", r4.lower())

                r5 = ea.executive_assistant({"action": "advise_decision", "title": "Rust vs Go for daemon"})
                self.assertIn("Decision analysis", r5)

                r6 = ea.executive_assistant({"action": "complete_followup", "title": "quarterly roadmap"})
                self.assertIn("complete", r6.lower())

                r7 = ea.executive_assistant({"action": "end_of_day_review"})
                self.assertIn("End-of-day debrief", r7)

    def test_actions_discovered_by_loader(self):
        from core.action_loader import discover_actions

        reg = discover_actions(Path("actions"))
        self.assertTrue(reg.has("jarvis_protocols"))
        self.assertTrue(reg.has("executive_assistant"))
        self.assertTrue(reg.has("holo_assistant"))


if __name__ == "__main__":
    unittest.main()

