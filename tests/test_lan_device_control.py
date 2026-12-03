"""Tests for multi-device LAN control (WoL, probe, KDE Connect pair, ADB, SSH remote maintenance)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from core.device_manager import ConnectedDeviceManager
from actions import device_control


class TestWakeOnLan:
    def test_send_wol_builds_102_byte_magic_packet(self):
        mgr = ConnectedDeviceManager()
        mock_sock = MagicMock()
        mock_sock.__enter__.return_value = mock_sock

        with patch("socket.socket", return_value=mock_sock):
            res = mgr.send_wol(mac_address="aa:bb:cc:dd:ee:ff")

        assert res["ok"] is True
        assert res["mac_address"] == "aa:bb:cc:dd:ee:ff"
        sent_packet, addr = mock_sock.sendto.call_args[0]
        assert len(sent_packet) == 102
        assert sent_packet[:6] == b"\xff" * 6
        assert sent_packet[6:] == bytes.fromhex("aabbccddeeff") * 16
        assert addr == ("255.255.255.255", 9)

    def test_send_wol_rejects_invalid_mac(self):
        mgr = ConnectedDeviceManager()
        res = mgr.send_wol(mac_address="not-a-mac")
        assert res["ok"] is False


class TestLanProbeAndPairing:
    def test_probe_lan_device_detects_services_and_recommends(self):
        mgr = ConnectedDeviceManager()
        fake_ping = MagicMock(returncode=0, stdout="64 bytes from 192.168.1.50: icmp_seq=1 ttl=64 time=2.4 ms")

        def fake_conn(addr, timeout=0.45):
            if addr[1] in (22, 1716):
                cm = MagicMock()
                cm.__enter__.return_value = cm
                return cm
            raise OSError("refused")

        with (
            patch("subprocess.run", return_value=fake_ping),
            patch("socket.create_connection", side_effect=fake_conn),
            patch.object(mgr, "_lookup_mac_from_arp", return_value="11:22:33:44:55:66"),
        ):
            res = mgr.probe_lan_device("192.168.1.50")

        assert res["ok"] is True
        assert res["reachable"] is True
        assert res["mac_address"] == "11:22:33:44:55:66"
        assert "ssh:22" in res["open_services"]
        assert "kdeconnect:1716" in res["open_services"]
        assert any("SSH" in r for r in res["recommendations"])
        assert any("Wake-on-LAN" in r for r in res["recommendations"])

    def test_pair_kdeconnect_device_pairs_unpaired_device(self):
        mgr = ConnectedDeviceManager()
        list_out = MagicMock(
            returncode=0,
            stdout="- Nokia G42 5G: abc123 on 192.168.1.11 via LAN (paired and reachable)\n"
                   "- Pixel Tablet: def456 on 192.168.1.25 via LAN (reachable)\n",
        )
        pair_out = MagicMock(returncode=0, stdout="", stderr="")

        with (
            patch("shutil.which", return_value="/usr/bin/kdeconnect-cli"),
            patch("subprocess.run", side_effect=[list_out, pair_out]),
            patch.object(mgr, "register_or_authorize", return_value=(True, "ok")) as mock_reg,
        ):
            res = mgr.pair_kdeconnect_device()

        assert res["ok"] is True
        assert res["device_id"] == "pixel_tablet"
        mock_reg.assert_called_once()

    def test_connect_adb_device_connects_and_registers(self):
        mgr = ConnectedDeviceManager()
        conn_out = MagicMock(returncode=0, stdout="connected to 192.168.1.30:5555", stderr="")
        model_out = MagicMock(returncode=0, stdout="Galaxy Tab S9\n", stderr="")

        with (
            patch("shutil.which", return_value="/usr/bin/adb"),
            patch("subprocess.run", side_effect=[conn_out, model_out]),
            patch.object(mgr, "register_or_authorize", return_value=(True, "ok")) as mock_reg,
        ):
            res = mgr.connect_adb_device("192.168.1.30")

        assert res["ok"] is True
        assert res["device_id"] == "galaxy_tab_s9"
        mock_reg.assert_called_once()


class TestRemoteSshTerminalActions:
    @pytest.mark.parametrize("action", ["ssh_terminal", "setup_ssh_key", "remote_update", "remote_reboot", "remote_shutdown"])
    def test_remote_terminal_actions_launch_verified_terminal(self, action):
        mgr = ConnectedDeviceManager()
        with (
            patch("shutil.which", return_value="/usr/bin/ssh"),
            patch("actions.system_maintenance.launch_in_terminal", return_value=(True, "konsole", 7777)) as mock_term,
        ):
            res = mgr.remote_terminal_action(
                sub_action=action,
                ip_address="192.168.1.40",
                ssh_user="varun",
            )

        assert res["ok"] is True
        assert res["verified"] is True
        assert res["terminal"] == "konsole"
        mock_term.assert_called_once()

    def test_device_control_execute_routes_wake_device(self):
        with patch.object(
            device_control,
            "get_device_manager",
        ) as mock_get:
            mock_mgr = MagicMock()
            mock_mgr.send_wol.return_value = {"ok": True, "message": "Sent Wake-on-LAN magic packet."}
            mock_get.return_value = mock_mgr

            res = device_control.execute({"action": "wake_device", "mac_address": "aa:bb:cc:dd:ee:ff"})

        assert "done" in res
        mock_mgr.send_wol.assert_called_once()

