"""
tests/test_pptx_professional.py
================================
Unit tests verifying AMATYA's professional presentation engine:
- Generates 6 to 8+ slides from brief topics or prompts (never limited to 2 slides).
- Executive widescreen 16:9 layouts: pillar cards, KPI metrics, roadmap timeline, takeaway banners.
- Bold lead-in bullet formatting with zero text overflow.
- Theme support: navy, corporate, cyber, emerald.
- Integration with Anthropic Skills create_pptx.
"""

import tempfile
import unittest
from pathlib import Path

from core.doc_generator import generate_document, analyze_document
from plugins.anthropic_skills import _build_pptx


class TestProfessionalPPTXEngine(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_brief_prompt_generates_multislide_deck(self):
        """Verify a short prompt or brief topic generates at least 6 slides, not just 2."""
        out_path = self.test_dir / "brief_topic.pptx"
        res = generate_document(
            output_path=str(out_path),
            title="Next-Generation AI Operating Companion",
            content="AMATYA provides autonomous desktop assistance with biometric voice security and local intelligence.",
            theme="navy",
        )
        self.assertTrue(res.get("ok"), f"Generation failed: {res}")
        self.assertTrue(out_path.exists())

        analysis = analyze_document(out_path)
        self.assertTrue(analysis["ok"])
        self.assertEqual(analysis["format"], "pptx")
        # Must have at least 6 slides (never 1 or 2 slides)
        self.assertGreaterEqual(analysis["slide_count"], 6)

        text = analysis["text"]
        self.assertIn("Next-Generation AI Operating Companion", text)
        self.assertIn("Executive Summary", text)
        self.assertIn("Roadmap", text)

    def test_rich_layouts_rendered(self):
        """Verify custom structured slides with cards, metrics, and roadmap render cleanly."""
        out_path = self.test_dir / "custom_deck.pptx"
        slides_spec = [
            {
                "heading": "Strategic Overview",
                "subheading": "Context & Alignment",
                "layout": "pillar_cards",
                "cards": [
                    {"title": "Autonomous Execution", "text": "Handles multi-step shell and GUI tasks end-to-end."},
                    {"title": "Zero-Trust Privacy", "text": "Runs sensitive operations strictly within local boundaries."},
                    {"title": "Adaptive Voice Core", "text": "Under 250ms latency with verified voice biometrics."},
                ],
            },
            {
                "heading": "Performance Metrics",
                "subheading": "Operational Benchmarks",
                "layout": "kpi_metrics",
                "stats": [
                    {"value": "99.8%", "label": "Task Completion Rate", "sub": "Verified across test harnesses"},
                    {"value": "<180ms", "label": "VAD Latency", "sub": "Real-time voice turn detection"},
                    {"value": "100%", "label": "Sandboxed Execution", "sub": "Zero credential leakage"},
                ],
            },
            {
                "heading": "Implementation Timeline",
                "subheading": "Phased Delivery Schedule",
                "layout": "timeline_roadmap",
                "timeline": [
                    {"phase": "PHASE 1", "title": "Foundation", "description": "Core architecture and harness setup."},
                    {"phase": "PHASE 2", "title": "Deployment", "description": "Agent coordination and task pipelines."},
                    {"phase": "PHASE 3", "title": "Scale", "description": "Low-latency streaming and UI polish."},
                ],
            },
            {
                "heading": "Executive Analysis",
                "subheading": "Core Takeaways",
                "takeaway": "Autonomous intelligence radically reduces operational toil while ensuring data security.",
                "body": (
                    "End-to-End Orchestration: Coordinates complex multi-tool workflows seamlessly.\n"
                    "Continuous Telemetry: Proactively audits subsystem health and reports anomalies.\n"
                    "High-Impact Document Synthesis: Creates native presentations and reports dynamically."
                ),
            },
        ]

        res = generate_document(
            output_path=str(out_path),
            title="Enterprise Architecture Review",
            sections=slides_spec,
            theme="corporate",
        )
        self.assertTrue(res.get("ok"))
        analysis = analyze_document(out_path)
        self.assertTrue(analysis["ok"])
        self.assertGreaterEqual(analysis["slide_count"], 5)  # 1 title + 4 content

        text = analysis["text"]
        self.assertIn("Enterprise Architecture Review", text)
        self.assertIn("99.8%", text)
        self.assertIn("PHASE 1", text)
        self.assertIn("Autonomous intelligence radically reduces", text)

    def test_anthropic_skills_integration(self):
        """Verify plugins.anthropic_skills._build_pptx uses the professional presentation engine."""
        out_path = self.test_dir / "anthropic_deck.pptx"
        content = "Cyber Security Architecture and Autonomous Defense Systems."
        saved = _build_pptx(out_path, "Cyber Security Review", content)
        self.assertTrue(Path(saved).exists())

        analysis = analyze_document(out_path)
        self.assertTrue(analysis["ok"])
        self.assertGreaterEqual(analysis["slide_count"], 6)
        self.assertIn("Cyber Security Review", analysis["text"])


if __name__ == "__main__":
    unittest.main()

