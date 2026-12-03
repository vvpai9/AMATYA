"""Tests for app launch verification and LibreOffice direct file opening."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core import appidentity
from actions import open_app as open_app_mod
from actions.file_controller import file_controller


class TestAppIdentityLibreOffice:
    def test_spelling_variants_include_soffice_for_office_apps(self):
        for spoken in ("libreoffice", "word", "powerpoint", "excel", "LibreOffice Writer", "LibreOffice Impress"):
            variants = appidentity.spelling_variants(spoken)
            assert "soffice" in variants, f"{spoken!r} missing 'soffice' in {variants}"
            assert "libreoffice" in variants, f"{spoken!r} missing 'libreoffice' in {variants}"

    def test_launcher_name_variants_split_flags(self):
        variants = appidentity.spelling_variants("powerpoint")
        assert "impress" in variants
        assert "libreoffice" in variants


class TestLibreOfficeCommandBuilder:
    def test_docx_uses_writer_and_norestore(self, tmp_path):
        doc = tmp_path / "report.docx"
        doc.write_bytes(b"PK")
        with patch("shutil.which", return_value="/usr/bin/libreoffice"):
            cmd = open_app_mod._build_libreoffice_cmd("libreoffice", str(doc))
        assert cmd == ["/usr/bin/libreoffice", "--norestore", "--writer", str(doc)]

    def test_pptx_uses_impress_and_norestore(self, tmp_path):
        ppt = tmp_path / "slides.pptx"
        ppt.write_bytes(b"PK")
        with patch("shutil.which", return_value="/usr/bin/libreoffice"):
            cmd = open_app_mod._build_libreoffice_cmd("libreoffice", str(ppt))
        assert cmd == ["/usr/bin/libreoffice", "--norestore", "--impress", str(ppt)]

    def test_xlsx_uses_calc_and_norestore(self, tmp_path):
        xls = tmp_path / "budget.xlsx"
        xls.write_bytes(b"PK")
        with patch("shutil.which", return_value="/usr/bin/libreoffice"):
            cmd = open_app_mod._build_libreoffice_cmd("libreoffice", str(xls))
        assert cmd == ["/usr/bin/libreoffice", "--norestore", "--calc", str(xls)]

    def test_resolve_file_path_finds_exact_and_case_insensitive(self, tmp_path, monkeypatch):
        docs = tmp_path / "Documents"
        docs.mkdir()
        target = docs / "Quarterly_Deck.pptx"
        target.write_bytes(b"PK")
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        assert open_app_mod._resolve_file_path(str(target)) == str(target.resolve())
        assert open_app_mod._resolve_file_path("quarterly_deck.pptx") == str(target.resolve())
        assert open_app_mod._resolve_file_path("quarterly_deck") == str(target.resolve())


class TestOpenAppVerification:
    def test_missing_file_returns_failed(self):
        res = open_app_mod.open_app({"app_name": "LibreOffice", "file_path": "/nonexistent/does_not_exist_12345.pptx"})
        assert "failed" in res.lower() or "could not find" in res.lower()

    def test_open_app_verifies_via_check_verified_synchronously(self, tmp_path):
        ppt = tmp_path / "demo.pptx"
        ppt.write_bytes(b"PK")

        mock_proc = MagicMock()
        mock_proc.pid = 999999

        with (
            patch.object(open_app_mod, "_SYSTEM", "Linux"),
            patch("shutil.which", return_value="/usr/bin/libreoffice"),
            patch("subprocess.Popen", return_value=mock_proc) as mock_popen,
            patch.object(
                open_app_mod,
                "_check_verified",
                return_value={"window": "demo.pptx — LibreOffice Impress", "verified_by": "kwin_file_window"},
            ),
        ):
            res = open_app_mod.open_app({"app_name": "LibreOffice", "file_path": str(ppt)})

        # Must invoke LibreOffice directly with --norestore --impress <abs_path>
        called_argv = mock_popen.call_args[0][0]
        assert called_argv == ["/usr/bin/libreoffice", "--norestore", "--impress", str(ppt)]
        assert "done" in res
        assert "verified" in res
        assert "demo.pptx" in res

    def test_open_file_does_not_short_circuit_to_already_running_window(self, tmp_path):
        doc = tmp_path / "notes.docx"
        doc.write_bytes(b"PK")

        mock_proc = MagicMock()
        mock_proc.pid = 888888
        fake_existing = [appidentity.Match(pid=1234, name="soffice.bin", score=100, is_self=False, titles=["LibreOffice"])]

        with (
            patch.object(open_app_mod, "_SYSTEM", "Linux"),
            patch("core.appidentity.running", return_value=fake_existing),
            patch("core.appidentity.focus", return_value=True) as mock_focus,
            patch("shutil.which", return_value="/usr/bin/libreoffice"),
            patch("subprocess.Popen", return_value=mock_proc) as mock_popen,
            patch.object(
                open_app_mod,
                "_check_verified",
                return_value={"matched": "soffice.bin", "pid": 888888, "verified_by": "process_cmdline"},
            ),
        ):
            res = open_app_mod.open_app({"app_name": "LibreOffice", "file_path": str(doc)})

        # Must NOT have just focused the blank existing window
        mock_focus.assert_not_called()
        assert mock_popen.call_args[0][0] == ["/usr/bin/libreoffice", "--norestore", "--writer", str(doc)]
        assert "done" in res
        assert "verified" in res

    def test_file_controller_open_action_delegates_to_open_app(self, tmp_path):
        doc = tmp_path / "spec.docx"
        doc.write_bytes(b"PK")

        with patch("actions.open_app.open_app", return_value='{"status":"done","verified":true}') as mock_open:
            res = file_controller({"action": "open", "path": str(doc)})

        mock_open.assert_called_once()
        passed_params = mock_open.call_args.kwargs["parameters"]
        assert passed_params["file_path"] == str(doc)
        assert "done" in res

