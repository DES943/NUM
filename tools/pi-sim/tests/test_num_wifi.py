"""pi/num_wifi.py (commande num-wifi du Pi) et nom unique NUM-xxxx."""

import importlib.util
import os
import subprocess
import sys

import pytest

from pisim import wireless

PI = os.path.join(os.path.dirname(__file__), "..", "pi")
spec = importlib.util.spec_from_file_location("num_wifi", os.path.join(PI, "num_wifi.py"))
num_wifi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(num_wifi)


def _root(tmp_path, serial=None, cpuinfo=None, mac=None, name=None):
    if serial is not None:
        (tmp_path / "proc/device-tree").mkdir(parents=True)
        (tmp_path / "proc/device-tree/serial-number").write_bytes(serial.encode() + b"\0")
    if cpuinfo is not None:
        (tmp_path / "proc").mkdir(parents=True, exist_ok=True)
        (tmp_path / "proc/cpuinfo").write_text(cpuinfo)
    if mac is not None:
        (tmp_path / "sys/class/net/wlan0").mkdir(parents=True)
        (tmp_path / "sys/class/net/wlan0/address").write_text(mac + "\n")
    if name is not None:
        (tmp_path / "etc/num-link").mkdir(parents=True)
        (tmp_path / "etc/num-link/nom").write_text(name + "\n")
    return str(tmp_path)


def test_unique_name_from_serial_then_mac(tmp_path):
    root = _root(tmp_path, serial="00000000a1b2c3d4", mac="b8:27:eb:12:34:56")
    assert num_wifi.unique_name(root) == "NUM-C3D4"
    assert wireless.pi_name(root) == "NUM-C3D4"


def test_unique_name_from_cpuinfo_and_mac(tmp_path):
    root = _root(tmp_path / "a", cpuinfo="processor\t: 0\nSerial\t\t: 10000000deadbeef\n")
    assert num_wifi.unique_name(root) == wireless.pi_name(root) == "NUM-BEEF"
    root = _root(tmp_path / "b", serial="0000000000000000", mac="b8:27:eb:12:3a:bc")
    assert num_wifi.unique_name(root) == wireless.pi_name(root) == "NUM-3ABC"


def test_unique_name_kept_once_chosen(tmp_path):
    root = _root(tmp_path, serial="00000000a1b2c3d4", name="NUM-0F0F")
    assert num_wifi.unique_name(root) == wireless.pi_name(root) == "NUM-0F0F"
    assert num_wifi.hostname_for("NUM-0F0F") == "num-0f0f"


def test_store_follows_the_pi_name(tmp_path, monkeypatch):
    monkeypatch.setenv("PISIM_SANS_FIL_DIR", str(tmp_path))
    store = wireless.open_store(wireless.PI_APP, "NUM-aaaa")
    ident = store.ident
    store = wireless.open_store(wireless.PI_APP, "NUM-C3D4")
    assert store.name == "NUM-C3D4" and store.ident == ident


def test_parse_scan_keeps_best_signal_and_escapes():
    text = "\n".join([
        " :Box\\:5G:70:WPA2",
        "*:Box\\:5G:40:WPA2",
        " :Café:90:WPA1 WPA2",
        " ::80:WPA2",               # réseau caché
        " :Libre:20:",
    ])
    networks = num_wifi.parse_scan(text)
    assert [n["ssid"] for n in networks] == ["Café", "Box:5G", "Libre"]
    box = networks[1]
    assert box["signal"] == 70 and box["actif"] and box["securite"] == "WPA2"
    assert networks[2]["securite"] == ""


def test_keyfiles_keep_secrets_out_of_arguments(tmp_path):
    text = num_wifi.client_keyfile("Box \"maison\";\\", "mot de passe#1", ident="u")
    assert "psk=mot de passe#1" in text and "key-mgmt=wpa-psk" in text
    assert "ssid=" + num_wifi.ssid_bytes("Box \"maison\";\\") in text
    assert "[ipv6]\nmethod=ignore" in text
    assert "wifi-security" not in num_wifi.client_keyfile("Libre", "", ident="u")
    ap = num_wifi.ap_keyfile("NUM-C3D4", "abcdefghjkmn", "wlan0", ident="u")
    assert "mode=ap" in ap and f"address1={num_wifi.AP_ADDRESS}/24" in ap and "method=shared" in ap
    path = tmp_path / "x.nmconnection"
    num_wifi.write_secret_file(str(path), text)
    assert (os.stat(path).st_mode & 0o777) == 0o600
    assert num_wifi.keyfile_path("Box/../x", str(tmp_path)).startswith(str(tmp_path) + os.sep + "num-Box____x-")


def test_password_rules_and_random_password():
    num_wifi.check_password("12345678")
    num_wifi.check_password("", open_network=True)
    for bad in ("court", "x" * 64, "mötdepasse", "abc\ndefgh"):
        with pytest.raises(num_wifi.WifiError):
            num_wifi.check_password(bad)
    password = num_wifi.random_password()
    assert len(password) == 12 and set(password) <= set(num_wifi.PASSWORD_ALPHABET)
    assert num_wifi.random_password() != password


def test_cli_never_takes_a_password_argument():
    parser = num_wifi.build_parser()
    args = parser.parse_args(["connecter", "Box maison"])
    assert args.ssid == "Box maison" and not hasattr(args, "password") and not hasattr(args, "mot_de_passe")
    with pytest.raises(SystemExit):
        parser.parse_args(["connecter", "Box", "secret"])
    for command in ("scan", "etat", "creer", "arreter", "nom"):
        parser.parse_args([command])
    assert parser.parse_args(["auto", "--attente", "5"]).attente == 5


def test_password_read_from_stdin(monkeypatch):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO("mon secret\r\nautre\n"))
    assert num_wifi.read_password(True) == "mon secret"


def test_nom_command_runs_without_root():
    out = subprocess.run([sys.executable, "-I", os.path.join(PI, "num_wifi.py"), "--json", "nom"],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0 and '"nom": "NUM-' in out.stdout


def test_changes_need_root(capsys, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    assert num_wifi.main(["--json", "creer"]) == 1
    assert "sudo" in capsys.readouterr().out
