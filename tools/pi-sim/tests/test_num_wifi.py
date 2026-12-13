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


class FakeNetworkManager:
    """nmcli et iw imités : profils (chargés depuis les fichiers écrits par
    num-wifi), réseaux visibles, pays. passwords : mot de passe attendu par
    réseau (un profil ne monte que s'il a le bon)."""

    def __init__(self, tmp_path):
        self.dir = tmp_path / "connections"
        self.dir.mkdir()
        self.profiles = {}          # uuid -> dict(id, ssid, mode, psk, path, device)
        self.visible = {}           # ssid -> sécurité ("" : ouvert)
        self.passwords = {}
        self.country = "00"
        self.commands = []

    def add(self, ident, ssid, psk="", mode="infrastructure", uuid_=None, active=False):
        uuid_ = uuid_ or f"uuid-{len(self.profiles)}"
        self.profiles[uuid_] = {"id": ident, "ssid": ssid, "mode": mode, "psk": psk, "path": None,
                                "device": "wlan0" if active else ""}
        return uuid_

    @staticmethod
    def _escape(text):
        return text.replace("\\", "\\\\").replace(":", "\\:")

    def _load(self, path):
        values, section = {}, ""
        for line in open(path, encoding="utf-8").read().splitlines():
            if line.startswith("["):
                section = line.strip("[]")
            elif "=" in line:
                key, value = line.split("=", 1)
                values[f"{section}.{key}"] = value
        ssid = bytes(int(b) for b in values["wifi.ssid"].split(";") if b).decode()
        uuid_ = values["connection.uuid"]
        old = self.profiles.get(uuid_, {})
        self.profiles[uuid_] = {"id": values["connection.id"], "ssid": ssid, "mode": values["wifi.mode"],
                                "psk": values.get("wifi-security.psk", ""), "path": path,
                                "device": old.get("device", ""), "values": values}

    def run(self, argv, timeout=40):
        self.commands.append(argv)
        ok = subprocess.CompletedProcess(argv, 0, "", "")

        def fail(message):
            return subprocess.CompletedProcess(argv, 1, "", f"Error: {message}\n")
        if argv[:3] == ["iw", "reg", "get"]:
            return subprocess.CompletedProcess(argv, 0, f"global\ncountry {self.country}: DFS-ETSI\n", "")
        if argv[:3] == ["iw", "reg", "set"]:
            self.country = argv[3]
            return ok
        if argv[0] != "nmcli":
            return fail("inconnu")
        args = argv[1:]
        if args[:2] == ["--wait", args[1]] and args[0] == "--wait":
            args = args[2:]
        if args == ["-t", "-f", "DEVICE,TYPE", "device"]:
            return subprocess.CompletedProcess(argv, 0, "wlan0:wifi\nlo:loopback\n", "")
        if args == ["-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show"]:
            out = "".join(f"{self._escape(p['id'])}:{u}:802-11-wireless:{p['device']}\n"
                          for u, p in self.profiles.items())
            return subprocess.CompletedProcess(argv, 0, out + "Wired:w1:802-3-ethernet:\n", "")
        if args[:2] == ["-t", "-f"] and args[3:5] == ["connection", "show"] and args[5] == "uuid":
            profile = self.profiles.get(args[6])
            if profile is None:
                return fail("no such connection")
            out = (f"802-11-wireless.ssid:{self._escape(profile['ssid'])}\n"
                   f"802-11-wireless.mode:{profile['mode']}\n")
            return subprocess.CompletedProcess(argv, 0, out, "")
        if args[:2] == ["connection", "load"]:
            self._load(args[2])
            return ok
        if args[:3] == ["connection", "up", "uuid"]:
            profile = self.profiles.get(args[3])
            if profile is None:
                return fail("unknown connection")
            if profile["mode"] != "ap":
                if profile["ssid"] not in self.visible:
                    return fail("No network with SSID found")
                if self.visible[profile["ssid"]] and profile["psk"] != self.passwords.get(profile["ssid"]):
                    return fail("Secrets were required, but not provided")
            for other in self.profiles.values():
                other["device"] = ""
            profile["device"] = "wlan0"
            return ok
        if args[:3] == ["connection", "delete", "uuid"]:
            profile = self.profiles.pop(args[3], None)
            if profile and profile["path"] and os.path.exists(profile["path"]):
                os.unlink(profile["path"])
            return ok if profile else fail("unknown")
        if args[:3] == ["device", "wifi", "rescan"]:
            return ok
        if args[:2] == ["-t", "-f"] and args[3:6] == ["device", "wifi", "list"]:
            active = {p["ssid"] for p in self.profiles.values() if p["device"]}
            out = "".join(f"{'*' if s in active else ' '}:{self._escape(s)}:70:{sec}\n"
                          for s, sec in self.visible.items())
            return subprocess.CompletedProcess(argv, 0, out, "")
        if args[:2] == ["-t", "-f"] and args[3:5] == ["device", "show"]:
            return subprocess.CompletedProcess(argv, 0, "IP4.ADDRESS[1]:192.168.1.50/24\n", "")
        return fail(f"non imité : {args}")


@pytest.fixture
def nm(tmp_path, monkeypatch):
    fake = FakeNetworkManager(tmp_path)
    monkeypatch.setattr(num_wifi, "_run", fake.run)
    monkeypatch.setattr(num_wifi, "CONNECTIONS_DIR", str(fake.dir))
    monkeypatch.setattr(num_wifi, "SECRET_FILE", str(tmp_path / "point-acces"))
    monkeypatch.setattr(num_wifi, "COUNTRY_FILE", str(tmp_path / "pays"))
    monkeypatch.setattr(num_wifi, "CHANNEL_FILE", str(tmp_path / "canal"))
    monkeypatch.setattr(num_wifi, "unique_name", lambda root="/": "NUM-5B12")
    monkeypatch.setattr(num_wifi.time, "sleep", lambda s: None)
    monkeypatch.setattr(num_wifi, "keyfile_path",
                        lambda ident, directory=None: str(fake.dir / ("num-" + "".join(
                            c if c.isalnum() else "_" for c in ident) + ".nmconnection")))
    return fake


def test_access_point_fixed_settings_kept_uuid_and_country(nm):
    first = num_wifi.create()
    assert nm.country == "FR" and first["pays"] == "FR" and first["canal"] == 6
    # Le pays est réglé avant de démarrer le point d'accès
    order = [c[:3] for c in nm.commands]
    assert order.index(["iw", "reg", "set"]) < next(i for i, c in enumerate(nm.commands) if "up" in c)
    (ident, profile), = nm.profiles.items()
    values = profile["values"]
    assert values["wifi.mode"] == "ap" and values["wifi.channel"] == "6" and values["wifi.band"] == "bg"
    assert values["wifi-security.key-mgmt"] == "wpa-psk" and values["wifi-security.proto"] == "rsn"
    assert values["wifi-security.pairwise"] == "ccmp" and values["wifi-security.group"] == "ccmp"
    assert values["wifi-security.pmf"] == "1"
    assert profile["psk"] == first["mot_de_passe"] and profile["device"] == "wlan0"
    # Recréé : même UUID, réglages réécrits (une modification à la main ne survit pas)
    profile["values"]["wifi.channel"] = "0"
    second = num_wifi.create(keep=True)
    assert list(nm.profiles) == [ident] and nm.profiles[ident]["values"]["wifi.channel"] == "6"
    assert second["mot_de_passe"] == first["mot_de_passe"]
    third = num_wifi.create()
    assert third["mot_de_passe"] != first["mot_de_passe"] and list(nm.profiles) == [ident]


def test_access_point_channel_and_country_files(nm, tmp_path):
    (tmp_path / "canal").write_text("11\n")
    (tmp_path / "pays").write_text("BE\n")
    result = num_wifi.create()
    assert result["canal"] == 11 and nm.country == "BE"
    assert next(iter(nm.profiles.values()))["values"]["wifi.channel"] == "11"
    (tmp_path / "canal").write_text("13\n")                 # refusé : on garde 6
    assert num_wifi.ap_channel() == 6
    with pytest.raises(num_wifi.WifiError):
        num_wifi.ap_keyfile("NUM-1", "abcdefghjkmn", "wlan0", channel=13)


def test_access_point_diagnostic_lists_problems(nm, monkeypatch):
    def fake_profile(*args, timeout=40):
        out = ("802-11-wireless.mode:ap\n802-11-wireless.band:bg\n802-11-wireless.channel:0\n"
               "802-11-wireless-security.key-mgmt:wpa-psk\n802-11-wireless-security.proto:rsn\n"
               "802-11-wireless-security.pairwise:ccmp\n802-11-wireless-security.group:ccmp\n"
               "802-11-wireless-security.pmf:0\n")
        if "802-11-wireless.mode,802-11-wireless.band" in ",".join(args):
            return subprocess.CompletedProcess(args, 0, out, "")
        return num_wifi.nmcli_result.__wrapped__(*args, timeout=timeout)
    real = num_wifi.nmcli_result
    fake_profile.__wrapped__ = real
    monkeypatch.setattr(num_wifi, "nmcli_result", fake_profile)
    report = num_wifi.diagnostic()
    text = "\n".join(report["problemes"])
    assert "pays 00" in text and "canal 0" in text and "PMF 0" in text


def test_known_network_uses_saved_profile_without_password(nm):
    """Réseau enregistré par Raspberry Pi Imager (profil « preconfigured ») :
    vu comme connu, rejoint sans mot de passe, et son profil reste."""
    nm.visible = {"Box-maison": "WPA2", "Voisin": "WPA2", "Café": ""}
    nm.passwords = {"Box-maison": "secret-box", "Voisin": "secret-voisin"}
    saved = nm.add("preconfigured", "Box-maison", psk="secret-box")
    networks = {n["ssid"]: n for n in num_wifi.scan()}
    assert networks["Box-maison"]["connu"] and not networks["Voisin"]["connu"]
    assert num_wifi.known() == [{"ssid": "Box-maison", "actif": False}]
    result = num_wifi.connect("Box-maison", "")
    assert result["mode"] == "client" and result["reseau"] == "Box-maison" and result["profil"] == "enregistré"
    assert list(nm.profiles) == [saved]                       # rien de recréé, rien d'effacé
    assert num_wifi.status()["reseau"] == "Box-maison"       # le SSID, pas « preconfigured »
    # Réseau protégé inconnu : le mot de passe est demandé, rien n'est écrit
    with pytest.raises(num_wifi.PasswordNeeded):
        num_wifi.connect("Voisin", "")
    assert list(nm.profiles) == [saved]
    # Réseau ouvert : sans mot de passe
    assert num_wifi.connect("Café", "")["reseau"] == "Café"


def test_changed_password_asked_again_and_old_profile_replaced_only_on_success(nm):
    nm.visible = {"Box-maison": "WPA2"}
    nm.passwords = {"Box-maison": "nouveau-secret"}
    old = nm.add("preconfigured", "Box-maison", psk="ancien-secret")
    with pytest.raises(num_wifi.PasswordNeeded, match="ne marche plus"):
        num_wifi.connect("Box-maison", "")
    with pytest.raises(num_wifi.WifiError, match="connexion impossible"):
        num_wifi.connect("Box-maison", "mauvais-secret")
    assert list(nm.profiles) == [old]                         # l'ancien reste si le nouveau échoue
    result = num_wifi.connect("Box-maison", "nouveau-secret")
    assert result["profil"] == "nouveau"
    (profile,) = nm.profiles.values()
    assert profile["psk"] == "nouveau-secret" and old not in nm.profiles
    num_wifi.forget("Box-maison")
    assert not nm.profiles


def test_json_error_flags_password_needed(nm, monkeypatch, capsys):
    nm.visible = {"Voisin": "WPA2"}
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("\n"))
    assert num_wifi.main(["--json", "connecter", "Voisin"]) == 1
    import json
    answer = json.loads(capsys.readouterr().out)
    assert answer["mot_de_passe_requis"] is True
