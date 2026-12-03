"""Tests for cross-platform system_maintenance action."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from actions import system_maintenance as sm


class TestLinuxDistroDetection:
    @pytest.mark.parametrize(
        "os_release,expected",
        [
            ({"id": "neon", "id_like": "ubuntu debian"}, "apt"),
            ({"id": "ubuntu", "id_like": "debian"}, "apt"),
            ({"id": "debian"}, "apt"),
            ({"id": "fedora"}, "dnf"),
            ({"id": "arch"}, "pacman"),
            ({"id": "manjaro", "id_like": "arch"}, "pacman"),
            ({"id": "opensuse-tumbleweed", "id_like": "opensuse suse"}, "zypper"),
            ({"id": "alpine"}, "apk"),
            ({"id": "void"}, "xbps"),
            ({"id": "nixos"}, "nix"),
        ],
    )
    def test_detect_pkg_manager_from_os_release(self, os_release, expected):
        with patch("shutil.which", return_value="/usr/bin/fake"):
            assert sm.detect_linux_pkg_manager(os_release) == expected


class TestCrossPlatformCommands:
    def test_linux_apt_update_system(self):
        with patch("shutil.which", return_value=None):
            title, cmd = sm.build_task_command("update_system", system="Linux", pkg_manager="apt", include_universal=False)
        assert "Update" in title
        assert cmd == "sudo apt update && sudo apt full-upgrade"

    def test_linux_dnf_pacman_zypper_update_system(self):
        _, dnf_cmd = sm.build_task_command("update_system", system="Linux", pkg_manager="dnf", include_universal=False)
        _, pac_cmd = sm.build_task_command("update_system", system="Linux", pkg_manager="pacman", include_universal=False)
        _, zyp_cmd = sm.build_task_command("update_system", system="Linux", pkg_manager="zypper", include_universal=False)
        assert "dnf upgrade" in dnf_cmd
        assert "pacman -Syu" in pac_cmd
        assert "zypper dup" in zyp_cmd

    def test_windows_update_system(self):
        title, cmd = sm.build_task_command("update_system", system="Windows")
        assert "winget upgrade --all" in cmd
        assert "ms-settings:windowsupdate" in cmd

    def test_macos_update_system(self):
        title, cmd = sm.build_task_command("update_system", system="Darwin")
        assert "softwareupdate --install --all" in cmd
        assert "brew upgrade" in cmd

    @pytest.mark.parametrize("os_name", ["Linux", "Windows", "Darwin"])
    def test_all_supported_tasks_build_on_every_os(self, os_name):
        for task in sm.SUPPORTED_TASKS:
            title, cmd = sm.build_task_command(task, system=os_name, pkg_manager="apt", include_universal=False)
            assert title
            assert cmd


class TestTerminalLauncherAndAction:
    def test_konsole_argv_construction(self):
        argv = sm._build_linux_terminal_argv(
            "konsole", "/usr/bin/konsole", "AMATYA — System Update", "sudo apt update && sudo apt full-upgrade"
        )
        assert argv[:5] == ["/usr/bin/konsole", "-p", "tabtitle=AMATYA — System Update", "-e", "bash"]
        assert "sudo apt update && sudo apt full-upgrade" in argv[-1]

    def test_action_launches_and_verifies(self):
        with patch.object(sm, "launch_in_terminal", return_value=(True, "konsole", 4242)) as mock_launch:
            res = sm.system_maintenance({"task": "update", "include_universal": False})
        mock_launch.assert_called_once()
        assert "done" in res
        assert "konsole" in res
        assert "verified" in res

    def test_action_list_tasks(self):
        res = sm.system_maintenance({"task": "list_tasks"})
        assert "done" in res
        assert "update_system" in res

    def test_action_unknown_task_fails(self):
        res = sm.system_maintenance({"task": "make_coffee"})
        assert "failed" in res

