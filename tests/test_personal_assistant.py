"""Tests for AMATYA's end-to-end Personal Assistant engine and action."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from core import personal_assistant_engine as pae
from actions.personal_assistant import personal_assistant


class TestPersonalAssistantEngine:
    def test_end_to_end_plan_execute_synthesize_and_save(self, tmp_path, monkeypatch):
        monkeypatch.setattr(pae, "REPORTS_DIR", tmp_path / "reports")
        monkeypatch.setattr(pae, "HISTORY_PATH", tmp_path / "history.json")

        fake_plan = {
            "strategy": "Inspect Downloads first, then summarize largest files.",
            "decisions": [
                {
                    "choice": "Inspect live Downloads folder before recommending deletions",
                    "why": "Avoids guessing which files are actually taking space.",
                    "alternative_rejected": "Blindly running cleanup commands",
                }
            ],
            "steps": [
                {
                    "step": 1,
                    "title": "List largest files in Downloads",
                    "tool": "file_controller",
                    "parameters": {"action": "largest", "path": "downloads"},
                    "why": "Identify top disk consumers.",
                },
                {
                    "step": 2,
                    "title": "Save cleanup summary note",
                    "tool": "quick_notes",
                    "parameters": {"action": "add", "text": "$prev.result"},
                    "why": "Keep a record of findings for later review.",
                },
            ],
        }

        calls = []

        def fake_runner(tool_name, params):
            calls.append((tool_name, params))
            if tool_name == "file_controller":
                return "1. installer.iso (4.2 GB) at /home/user/Downloads/installer.iso"
            return f"Saved note: {params.get('text', '')[:40]}"

        fake_report_body = (
            "## Executive Verdict\n"
            "Your Downloads folder is dominated by installer.iso (4.2 GB), which can be safely archived or deleted.\n\n"
            "## Decisions Made & Why\n"
            "- Audited live file sizes first instead of deleting blindly.\n\n"
            "## Detailed Findings & Execution Breakdown\n"
            "- Top consumer: /home/user/Downloads/installer.iso (4.2 GB).\n\n"
            "## Recommended Next Steps\n"
            "- Delete installer.iso if you no longer need it."
        )

        mock_player = MagicMock()
        engine = pae.PersonalAssistantEngine(action_runner=fake_runner)

        with (
            patch("core.gemini.as_json", return_value=fake_plan),
            patch("core.gemini.text", return_value=fake_report_body),
        ):
            report = engine.run_task("Audit my Downloads folder", player=mock_player)

        assert report.status == "completed"
        assert len(calls) == 2
        # Verify $prev.result bridging passed Step 1's output into Step 2
        assert "installer.iso" in calls[1][1]["text"]
        assert "installer.iso" in report.verdict
        assert Path(report.report_path).is_file()
        saved_md = Path(report.report_path).read_text(encoding="utf-8")
        assert "## Executive Verdict" in saved_md
        assert "## Decisions Made & Why" in saved_md
        assert "## Execution Audit Log" in saved_md
        assert "`file_controller`" in saved_md
        mock_player.show_content.assert_called_once()

    def test_fallback_when_llm_unavailable(self, tmp_path, monkeypatch):
        monkeypatch.setattr(pae, "REPORTS_DIR", tmp_path / "reports")
        monkeypatch.setattr(pae, "HISTORY_PATH", tmp_path / "history.json")

        engine = pae.PersonalAssistantEngine(
            action_runner=lambda tool, params: f"Mock output from {tool}"
        )
        with (
            patch("core.gemini.as_json", return_value=None),
            patch("core.gemini.text", return_value=None),
        ):
            report = engine.run_task("Check devices on my network")

        assert report.status == "completed"
        assert report.steps[0]["tool"] == "device_control"
        assert "## Decisions Made & Why" in report.report_markdown
        assert Path(report.report_path).is_file()

    def test_action_execute_list_and_last_report(self, tmp_path, monkeypatch):
        monkeypatch.setattr(pae, "REPORTS_DIR", tmp_path / "reports")
        monkeypatch.setattr(pae, "HISTORY_PATH", tmp_path / "history.json")

        engine = pae.PersonalAssistantEngine(action_runner=lambda t, p: "ok result")
        with (
            patch("actions.personal_assistant.get_personal_assistant_engine", return_value=engine),
            patch("core.gemini.as_json", return_value=None),
            patch("core.gemini.text", return_value=None),
        ):
            r1 = personal_assistant({"action": "execute_task", "objective": "Compare mechanical keyboards"})
            assert "done" in r1

            r2 = personal_assistant({"action": "list_reports"})
            assert "Compare mechanical keyboards" in r2

            r3 = personal_assistant({"action": "last_report"})
            assert "Compare mechanical keyboards" in r3
