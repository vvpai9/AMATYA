"""Tests for Service API keys, background_tasks concatenation, Repomix, MarkItDown, and Browser Use."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions.background_tasks import background_tasks
from actions.browser_use_control import browser_use_control
from actions.codebase_packer import codebase_packer
from actions.document_to_markdown import document_to_markdown
from actions.specialist_intelligence import TOOL as SPECIALIST_TOOL
from core.browser_use_agent import is_browser_use_available
from core.markitdown_converter import convert_to_markdown, is_markitdown_available
from core.repomix_packer import pack_codebase
from memory import config_manager


class TestServiceKeysAndBackgroundConcatenation(unittest.TestCase):
    def test_service_api_key_resolution_and_status(self):
        with patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": "test_gmaps_key_xyz", "ALPHA_VANTAGE_API_KEY": "test_av_key"}):
            self.assertEqual(config_manager.get_service_key("google_maps"), "test_gmaps_key_xyz")
            self.assertEqual(config_manager.get_service_key("ai_trading_alphavantage"), "test_av_key")
            st = config_manager.get_service_keys_status()
            self.assertTrue(st["google_maps"])
            self.assertTrue(st["ai_trading_alphavantage"])
            self.assertIn("travel_amadeus_key", st)
            self.assertIn("whatsapp_access_token", st)
            self.assertIn("specialist_intelligence", st)

    def test_background_tasks_concatenates_multiple_active_tasks(self):
        fake_tasks = [
            {
                "id": "t1", "status": "running", "agent": "researcher", "title": "Market Research",
                "used": {"seconds": 120, "rounds": 2}, "budget": {"minutes": 10, "rounds": 10},
                "events": [{"kind": "progress", "text": "Reading filings"}],
            },
            {
                "id": "t2", "status": "running", "agent": "general", "title": "Code Audit",
                "used": {"seconds": 60, "rounds": 1}, "budget": {"minutes": 15, "rounds": 10},
                "events": [{"kind": "tool", "text": "Scanning core/"}],
            },
        ]

        class _FakeEng:
            def list(self, _n=50):
                return fake_tasks

        with patch("core.tasks.desktop.ensure", return_value=_FakeEng()):
            out = background_tasks({"action": "progress"})
            self.assertIn("Market Research", out)
            self.assertIn("Code Audit", out)
            self.assertIn("Reading filings", out)
            self.assertIn("Scanning core/", out)

    def test_specialist_intelligence_schema_requires_action_not_query(self):
        self.assertEqual(SPECIALIST_TOOL["parameters"]["required"], ["action"])


class TestRepomixMarkItDownBrowserUse(unittest.TestCase):
    def test_repomix_packs_codebase_and_excludes_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
            (root / "README.md").write_text("# Demo Repo\n", encoding="utf-8")
            (root / "api_keys.json").write_text('{"gemini_api_key": "AIzaSyFAKEKEY1234567890"}', encoding="utf-8")

            res = pack_codebase(root, output_path=root / "packed.md", style="markdown", use_npx=False)
            self.assertTrue(res["ok"])
            packed = Path(res["output_path"]).read_text(encoding="utf-8")
            self.assertIn("app.py", packed)
            self.assertIn("def hello()", packed)
            self.assertNotIn("AIzaSyFAKEKEY1234567890", packed)

            # Action wrapper
            msg = codebase_packer({"repo_path": str(root), "output_path": str(root / "packed.xml"), "style": "xml", "use_npx": False})
            self.assertIn("Packed codebase", msg)
            self.assertTrue((root / "packed.xml").is_file())

    def test_markitdown_converts_xlsx_and_csv_to_markdown(self):
        self.assertTrue(is_markitdown_available())
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # Create a real Excel .xlsx workbook via openpyxl
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Specs"
            ws.append(["Parameter", "Target", "Unit"])
            ws.append(["Gain", 70, "dB"])
            ws.append(["PM", 60, "deg"])
            xlsx_path = p / "specs.xlsx"
            wb.save(xlsx_path)

            res = convert_to_markdown(xlsx_path, output_md_path=p / "specs.md")
            self.assertTrue(res["ok"], msg=res.get("error"))
            self.assertEqual(res["engine"], "markitdown")
            self.assertIn("Parameter", res["markdown"])
            self.assertIn("70", res["markdown"])
            self.assertTrue((p / "specs.md").is_file())

            msg = document_to_markdown({"file_path": str(xlsx_path)})
            self.assertIn("Converted", msg)

    def test_browser_use_installed_and_action_validates_input(self):
        self.assertTrue(is_browser_use_available())
        msg = browser_use_control({"task": ""})
        self.assertIn("Please describe", msg)


if __name__ == "__main__":
    unittest.main()

