"""Regression tests for integrated FatihMakes/Mark-LVII PR/Issue fixes."""
from __future__ import annotations

from unittest.mock import patch

from providers.base import FunctionCall
from providers.engine_pipeline import _tool_call_message
from providers.llm_openai import _ToolCallBuffer
from actions import video_player


class TestMarkLVIIUpstreamIntegrations:
    def test_pr194_preserves_gemini_thought_signature_roundtrip(self):
        buf = _ToolCallBuffer()
        buf.feed([
            {
                "index": 0,
                "id": "call_abc",
                "extra_content": {"google": {"thought_signature": "sig_xyz_123"}},
                "function": {"name": "open_app", "arguments": '{"app_name":'},
            },
            {
                "index": 0,
                "function": {"arguments": ' "Firefox"}'},
            },
        ])
        calls = buf.drain()
        assert len(calls) == 1
        assert calls[0].thought_signature == "sig_xyz_123"

        msg = _tool_call_message(calls[0])
        assert msg["extra_content"] == {"google": {"thought_signature": "sig_xyz_123"}}
        assert msg["function"]["name"] == "open_app"

    def test_pr194_omits_extra_content_when_no_signature(self):
        call = FunctionCall(id="call_1", name="web_search", args={"query": "test"})
        msg = _tool_call_message(call)
        assert "extra_content" not in msg

    def test_pr136_ydl_opts_enables_available_js_runtime(self):
        def fake_which(name):
            return "/usr/bin/node" if name == "node" else None

        with patch("shutil.which", side_effect=fake_which):
            opts = video_player._ydl_opts()

        assert opts["js_runtimes"] == {"node": {}}
        assert opts["noplaylist"] is True

