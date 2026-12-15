"""pi/num_wifi.py (commande num-wifi du Pi) et nom unique NUM-xxxx."""

import importlib.util
import json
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

    def add(self, ident, ssid, psk="", mode="infrastructure", uuid_=None, active=False, own=False):
        """own : profil écrit par num-wifi (fichier num-*.nmconnection) ;
        sinon créé par l'utilisateur (Imager, nmcli)."""
        uuid_ = uuid_ or f"uuid-{len(self.profiles)}"
        path = None
        if own:
            path = str(self.dir / f"num-{ident}.nmconnection")
            with open(path, "w", encoding="utf-8") as file:
                file.write(f"[connection]\nid={ident}\nuuid={uuid_}\n")
        self.profiles[uuid_] = {"id": ident, "ssid": ssid, "mode": mode, "psk": psk, "path": path,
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
    monkeypatch.setattr(num_wifi, "GUARD_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(num_wifi, "GUARD_STATE", str(tmp_path / "run/garde.json"))
    monkeypatch.setattr(num_wifi, "ACTION_STAMP", str(tmp_path / "run/action"))
    monkeypatch.setattr(num_wifi, "LINK_BUSY_STAMP", str(tmp_path / "run-num-link/occupe"))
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
    # Toujours le même mot de passe (point 11) ; nouveau seulement sur demande
    third = num_wifi.create()
    assert third["mot_de_passe"] == first["mot_de_passe"] and list(nm.profiles) == [ident]
    fourth = num_wifi.create(keep=False)
    assert fourth["mot_de_passe"] != first["mot_de_passe"] and list(nm.profiles) == [ident]


def test_create_command_keeps_password_unless_asked(nm, capsys, monkeypatch):
    monkeypatch.setattr(num_wifi.os, "geteuid", lambda: 0)
    assert num_wifi.main(["--json", "creer"]) == 0
    first = json.loads(capsys.readouterr().out)["mot_de_passe"]
    assert num_wifi.main(["--json", "creer", "--garder"]) == 0       # ancienne option acceptée
    assert json.loads(capsys.readouterr().out)["mot_de_passe"] == first
    assert num_wifi.main(["--json", "creer"]) == 0
    assert json.loads(capsys.readouterr().out)["mot_de_passe"] == first
    assert num_wifi.main(["--json", "creer", "--nouveau-mot-de-passe"]) == 0
    assert json.loads(capsys.readouterr().out)["mot_de_passe"] != first


def test_scan_refused_while_hosting(nm):
    num_wifi.create()
    with pytest.raises(num_wifi.WifiError) as error:
        num_wifi.scan()
    assert error.value.cause == num_wifi.CAUSE_HOSTING
    # Aucune recherche lancée : la puce l'aurait refusée en boucle
    assert not any(c[1:4] == ["device", "wifi", "rescan"] for c in nm.commands)


def test_duplicate_profiles_removed_and_never_created(nm):
    """Journal du 14 décembre : trois profils NUM-061C (un par saisie)."""
    nm.visible["NUM-061C"] = "WPA2"
    nm.passwords["NUM-061C"] = "bon-mot-de-passe"
    nm.add("NUM-061C-065ea68a", "NUM-061C", psk="ancien-1", own=True)
    nm.add("NUM-061C-1864ef4f", "NUM-061C", psk="ancien-2", own=True)
    nm.add("NUM-061C-b629fdcb", "NUM-061C", psk="bon-mot-de-passe", active=True, own=True)
    nm.add("Box", "Box-maison", psk="x")
    # Profils de l'utilisateur, même en double : jamais touchés
    nm.add("preconfigured", "Livebox-1470", psk="a")
    nm.add("Livebox-1470", "Livebox-1470", psk="secret-livebox")
    removed = num_wifi.dedupe_profiles()
    assert len(removed) == 2 and {r["ssid"] for r in removed} == {"NUM-061C"}
    assert sum(p["ssid"] == "Livebox-1470" for p in nm.profiles.values()) == 2
    left = [p for p in nm.profiles.values() if p["ssid"] == "NUM-061C"]
    assert len(left) == 1 and left[0]["psk"] == "bon-mot-de-passe"
    # Nouvelle saisie : un seul profil, mis à jour
    for _ in range(3):
        num_wifi.connect("NUM-061C", "bon-mot-de-passe")
        assert sum(p["ssid"] == "NUM-061C" for p in nm.profiles.values()) == 1
    # Mauvaise saisie : l'ancien reste, aucun profil de plus
    with pytest.raises(num_wifi.WifiError):
        num_wifi.connect("NUM-061C", "mauvais-mot-de-passe")
    assert sum(p["ssid"] == "NUM-061C" for p in nm.profiles.values()) == 1
    # Rejoindre un réseau de l'utilisateur depuis la calculatrice : son profil reste
    nm.visible["Livebox-1470"] = "WPA2"
    nm.passwords["Livebox-1470"] = "secret-livebox"
    num_wifi.connect("Livebox-1470", "secret-livebox")
    assert {p["id"] for p in nm.profiles.values() if p["ssid"] == "Livebox-1470"} >= {"preconfigured", "Livebox-1470"}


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
    with pytest.raises(num_wifi.PasswordNeeded, match="est refusé"):
        num_wifi.connect("Box-maison", "")
    with pytest.raises(num_wifi.WifiError, match="Mot de passe refusé") as refused:
        num_wifi.connect("Box-maison", "mauvais-secret")
    assert refused.value.cause == num_wifi.CAUSE_PASSWORD
    assert "Secrets" not in str(refused.value) and "Secrets" in refused.value.detail
    assert list(nm.profiles) == [old]                         # l'ancien reste si le nouveau échoue
    result = num_wifi.connect("Box-maison", "nouveau-secret")
    assert result["profil"] == "nouveau"
    # Le profil de l'utilisateur (Imager) reste : num-wifi ne supprime que les siens
    assert old in nm.profiles and len(nm.profiles) == 2
    (profile,) = [p for u, p in nm.profiles.items() if u != old]
    assert profile["psk"] == "nouveau-secret" and profile["device"] == "wlan0"
    num_wifi.connect("Box-maison", "nouveau-secret")          # ressaisi : toujours un seul profil num-wifi
    assert len(nm.profiles) == 2
    num_wifi.forget("Box-maison")                              # oublier, demandé exprès : tout part
    assert not nm.profiles


def test_json_error_flags_password_needed(nm, monkeypatch, capsys):
    nm.visible = {"Voisin": "WPA2"}
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("\n"))
    assert num_wifi.main(["--json", "connecter", "Voisin"]) == 1
    import json
    answer = json.loads(capsys.readouterr().out)
    assert answer["mot_de_passe_requis"] is True


def test_failures_never_show_nmcli_text_and_name_the_cause(nm, monkeypatch, capsys):
    """Incident des AirPods : puce bloquée, mot de passe enregistré bon,
    mais la calculatrice affichait « connexion impossible (Hint: use
    journalctl -xe NM_CONNECTION=…) : mot de passe… »."""
    nm.visible = {"Livebox": "WPA2"}
    nm.passwords = {"Livebox": "bon-secret"}
    nm.add("preconfigured", "Livebox", psk="bon-secret")
    real = nm.run

    def stuck(argv, timeout=40):
        if argv[:3] == ["nmcli", "connection", "up"] or argv[1:4] == ["--wait", "30", "connection"]:
            return subprocess.CompletedProcess(argv, 4, "", "Error: Connection activation failed: Secrets were "
                                               "required, but not provided\nHint: use 'journalctl -xe "
                                               "NM_CONNECTION=abc + NM_DEVICE=wlan0' to get more details.\n")
        if argv[:2] == ["journalctl", "-k"]:
            return subprocess.CompletedProcess(argv, 0, "brcmfmac: brcmf_sdio_hostmail: mailbox indicates "
                                               "firmware halted\nbrcmfmac: brcmf_sdio_bus_rxctl: resumed on timeout\n", "")
        return real(argv, timeout)
    monkeypatch.setattr(num_wifi, "_run", stuck)
    with pytest.raises(num_wifi.WifiError) as error:
        num_wifi.connect("Livebox", "")
    assert not isinstance(error.value, num_wifi.PasswordNeeded)     # pas de mot de passe redemandé
    assert error.value.cause == num_wifi.CAUSE_UNAVAILABLE
    assert "Redémarrer le Wi-Fi du Pi" in str(error.value) and "Hint" not in str(error.value)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("\n"))
    assert num_wifi.main(["--json", "connecter", "Livebox"]) == 1
    import json
    answer = json.loads(capsys.readouterr().out)
    assert answer["cause"] == "indisponible" and "Hint" not in answer["erreur"] and "Hint" in answer["detail"]


def test_classify_failure_three_causes():
    healthy = {"interface": "wlan0", "etat": "disconnected", "radio": True, "erreurs": [], "reseaux": 5,
               "connus": 1, "connus_visibles": ["Livebox"]}
    secrets = "Error: Connection activation failed: Secrets were required, but not provided"
    assert num_wifi.classify_failure(secrets, "Livebox", healthy, visible=True)[0] == num_wifi.CAUSE_PASSWORD
    assert num_wifi.classify_failure("Error: No network with SSID 'X' found.", "X", healthy)[0] == \
        num_wifi.CAUSE_NOT_FOUND
    assert num_wifi.classify_failure(secrets, "Livebox", healthy, visible=False)[0] == num_wifi.CAUSE_NOT_FOUND
    for broken in ({"etat": "unavailable"}, {"erreurs": ["brcmfmac: firmware has halted"]},
                   {"reseaux": 0, "etat": "disconnected"}):
        report = dict(healthy, **broken)
        cause, text = num_wifi.classify_failure(secrets, "Livebox", report, visible=True)
        assert cause == num_wifi.CAUSE_UNAVAILABLE and "Wi-Fi du Pi indisponible" in text
    assert num_wifi.KERNEL_ERRORS.search("brcmfmac: brcmf_set_channel: set chanspec 0x100e fail, reason -52") is None


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_guard_escalates_then_advises_reboot_and_resets():
    clock = _Clock()
    guard = num_wifi.WifiGuard(clock)
    stuck = {"etat": "unavailable", "radio": True, "erreurs": [], "reseaux": None, "connus_visibles": None}
    assert guard.decide(stuck, "aucun") is None                     # démarrage : on laisse faire
    clock.now += num_wifi.GUARD_GRACE_S
    assert guard.decide(stuck, "aucun") is None                     # bloqué depuis 0 s
    clock.now += num_wifi.HARDWARE_AFTER_S
    steps = []
    for _ in range(4):
        step = guard.decide(stuck, "aucun")
        steps.append(step)
        assert guard.decide(stuck, "aucun") is None                 # une étape par minute
        clock.now += num_wifi.STEP_WAIT_S
    assert steps == list(num_wifi.RECOVERY_STEPS)
    assert guard.decide(stuck, "aucun") == "module" and guard.state()["conseil"] == "redemarrer-pi"
    clock.now += num_wifi.STEP_WAIT_S
    assert guard.decide(stuck, "aucun") is None                     # ensuite toutes les 10 min
    clock.now += num_wifi.MODULE_RETRY_S
    assert guard.decide(stuck, "aucun") == "module"
    assert guard.decide({}, "client") is None and guard.state() == {"etat": "ok"}


def test_guard_waits_for_known_network_and_user():
    clock = _Clock()
    guard = num_wifi.WifiGuard(clock)
    clock.now += num_wifi.GUARD_GRACE_S
    failing = {"etat": "disconnected", "radio": True, "erreurs": [], "reseaux": 6, "connus_visibles": ["Livebox"]}
    away = dict(failing, connus_visibles=[])
    assert guard.decide(away, "aucun") is None                      # aucun réseau connu ici : normal
    clock.now += 600
    assert guard.decide(away, "aucun") is None
    assert guard.decide(failing, "aucun") is None
    clock.now += num_wifi.KNOWN_FAIL_AFTER_S
    assert guard.decide(failing, "aucun", user_busy=True) is None   # l'utilisateur se connecte
    assert guard.decide(failing, "aucun") == "radio"
    off = dict(failing, radio=False)
    assert guard.decide(off, "aucun") is None and guard.state() == {"etat": "ok"}   # radio coupée exprès
    assert guard.decide(failing, "point d'accès") is None


def test_restart_wifi_steps_until_alive(nm, monkeypatch):
    done = []
    alive_after = {"module"}
    monkeypatch.setattr(num_wifi, "recovery_step", lambda step, interface=None: done.append(step) or step)
    monkeypatch.setattr(num_wifi, "wait_wifi", lambda seconds=25.0: ({"mode": "client", "reseau": "Livebox",
                                                                        "nom": "NUM-5B12"}, done[-1] in alive_after))
    result = num_wifi.restart_wifi()
    assert done == ["radio", "interface", "module"] and result["etape"] == num_wifi.STEP_TEXT["module"]
    done.clear()
    alive_after.clear()
    with pytest.raises(num_wifi.WifiError, match="redémarrez le Pi"):
        num_wifi.restart_wifi()
    assert done == list(num_wifi.RECOVERY_STEPS)
    assert num_wifi.guard_state()["conseil"] == "redemarrer-pi"


def test_sdio_host_found_and_remembered(tmp_path, monkeypatch):
    monkeypatch.setattr(num_wifi, "SDIO_HOST_FILE", "/run/num-wifi/hote-sdio")
    monkeypatch.setattr(num_wifi, "GUARD_DIR", "/run/num-wifi")
    sys_dir = tmp_path / "sys"
    host = sys_dir / "devices/platform/soc/3f300000.mmcnr"
    card = host / "mmc_host/mmc1/mmc1:0001/mmc1:0001:1"
    card.mkdir(parents=True)
    (card / "vendor").write_text("0x02d0\n")
    drivers = sys_dir / "bus/platform/drivers/mmc-bcm2835"
    drivers.mkdir(parents=True)
    (host / "driver").symlink_to(drivers)
    bus = sys_dir / "bus/sdio/devices"
    bus.mkdir(parents=True)
    (bus / "mmc1:0001:1").symlink_to(card)
    found = num_wifi.sdio_host(str(tmp_path))
    assert found == (os.path.realpath(drivers), "3f300000.mmcnr")
    (bus / "mmc1:0001:1").unlink()                                   # la puce a quitté le bus
    assert num_wifi.sdio_host(str(tmp_path)) == found


def test_power_uses_systemd_without_blocking(monkeypatch):
    calls = []
    monkeypatch.setattr(num_wifi, "_run", lambda argv, timeout=40: calls.append(argv) or
                        subprocess.CompletedProcess(argv, 0, "", ""))
    assert num_wifi.power("eteindre") == {"action": "eteindre"}
    assert num_wifi.power("redemarrer-pi") == {"action": "redemarrer-pi"}
    assert calls == [["systemctl", "--no-block", "poweroff"], ["systemctl", "--no-block", "reboot"]]


def test_sound_starts_only_bluealsa_and_stops_both():
    calls = []

    def run(argv, timeout=40):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="active\n", stderr="")

    result = num_wifi.sound("marche", run=run)
    assert ["systemctl", "start", "bluealsa"] in calls
    assert ["systemctl", "start", "bluealsa-aplay"] not in calls
    assert result["son"]["bluealsa"] == "active"
    calls.clear()
    num_wifi.sound("arret", run=run)
    assert ["systemctl", "stop", "bluealsa"] in calls and ["systemctl", "stop", "bluealsa-aplay"] in calls


def test_bluetooth_on_powers_the_adapter_unless_cut(tmp_path):
    """Point 23 : rallumage en root (rfkill, bluetoothctl power on), jamais
    après num bluetooth arret."""
    calls, powered = [], ["no"]

    def run(argv, timeout=40):
        calls.append(argv)
        if argv[:2] == ["bluetoothctl", "power"]:
            powered[0] = "yes"
        out = f"Controller AA\n\tPowered: {powered[0]}\n" if argv[:2] == ["bluetoothctl", "show"] else ""
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")

    cut = tmp_path / "bluetooth-coupe"
    assert num_wifi.bluetooth_on(run=run, cut_file=str(cut)) == {"bluetooth": "allumé"}
    assert ["rfkill", "unblock", "bluetooth"] in calls and ["bluetoothctl", "power", "on"] in calls
    cut.write_text("x")
    calls.clear()
    with pytest.raises(num_wifi.WifiError, match="coupé exprès"):
        num_wifi.bluetooth_on(run=run, cut_file=str(cut))
    assert not calls

    def dead(argv, timeout=40):
        out = "\tPowered: no\n" if argv[:2] == ["bluetoothctl", "show"] else ""
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="Failed to set power on: org.bluez.Error.Failed")
    cut.unlink()
    with pytest.raises(num_wifi.WifiError, match="toujours éteint"):
        num_wifi.bluetooth_on(run=dead, cut_file=str(cut))


def test_choose_role_one_host_only():
    """Point 12 : un réseau de module déjà connu est rejoint plutôt que d'en
    créer un second ; un réseau connu visible (box) est attendu."""
    choose = num_wifi.choose_role
    assert choose("NUM-5B12", [], set()) == ("heberger", None)
    assert choose("NUM-5B12", [{"ssid": "NUM-061C", "signal": 40}], set()) == ("heberger", None)   # inconnu
    assert choose("NUM-5B12", [{"ssid": "NUM-061C", "signal": 40}, {"ssid": "NUM-0F0F", "signal": 80}],
                  {"NUM-061C", "NUM-0F0F"}) == ("rejoindre", "NUM-0F0F")
    assert choose("NUM-5B12", [{"ssid": "NUM-5B12", "signal": 99}], {"NUM-5B12"}) == ("heberger", None)
    assert choose("NUM-5B12", [{"ssid": "Box", "signal": 60}], {"Box"}) == ("attendre", "Box")


def test_auto_joins_a_known_module_network_and_never_hosts_while_busy(nm, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(num_wifi.time, "monotonic", lambda: clock[0])

    def sleep(s):
        clock[0] += s
    # Liaison entre modules en cours (num-wifi occupe) : pas de point d'accès
    num_wifi.touch_action_stamp()
    result = num_wifi.auto(wait_s=6, sleep=sleep, jitter=0)
    assert result["secours"] is False and "en cours" in result["raison"]
    assert not any(p["mode"] == "ap" for p in nm.profiles.values())
    # Plus occupé ; le réseau de l'autre module est connu et visible : rejoint
    os.utime(num_wifi.ACTION_STAMP, (0, 0))
    nm.visible["NUM-061C"] = "WPA2"
    nm.passwords["NUM-061C"] = "mot-de-passe-1"
    nm.add("NUM-061C", "NUM-061C", psk="mot-de-passe-1")
    result = num_wifi.auto(wait_s=6, sleep=sleep, jitter=0)
    assert result["role"] == "invité" and result["mode"] == "client"
    assert not any(p["mode"] == "ap" for p in nm.profiles.values())


def test_auto_hosts_when_nothing_known_is_visible(nm, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(num_wifi.time, "monotonic", lambda: clock[0])
    result = num_wifi.auto(wait_s=6, sleep=lambda s: clock.__setitem__(0, clock[0] + s), jitter=0)
    assert result["secours"] is True and result["role"] == "hôte"


# --- Historique des incidents et point d'accès fixé (points 21 et 23) ---

_LOG = """\
2026-01-05T08:00:00+0100 pi NetworkManager[1]: <info> device (wlan0): Activation: starting connection 'NUM-secours' (u1)
2026-01-05T08:00:01+0100 pi wpa_supplicant[2]: wlan0: AP-ENABLED
2026-01-05T08:00:01+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:aa completed
2026-01-05T08:00:20+0100 pi wpa_supplicant[2]: wlan0: Reject scan trigger since one is already pending
2026-01-05T08:00:21+0100 pi wpa_supplicant[2]: wlan0: Failed to initiate AP scan
2026-01-05T08:00:30+0100 pi kernel: brcmfmac: brcmf_c_process_txcap_blob: no txcap_blob available (err=-2)
2026-01-05T08:00:31+0100 pi kernel: brcmfmac: brcmf_cfg80211_set_power_mgmt: power save enabled
2026-01-05T08:00:32+0100 pi kernel: ieee80211 phy0: brcmf_vif_set_mgmt_ie: vndr ie set error : -52
2026-01-05T08:01:00+0100 pi wpa_supplicant[2]: wlan0: Trying to associate with 02:00:00:00:00:bb (SSID='NUM-0F0F' freq=2437 MHz)
2026-01-05T08:01:02+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="NUM-0F0F" auth_failures=1 duration=10 reason=WRONG_KEY
2026-01-05T08:01:05+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="NUM-0F0F" auth_failures=2 duration=20 reason=WRONG_KEY
2026-01-05T08:02:00+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-ASSOC-REJECT bssid=02:00:00:00:00:bb status_code=16
2026-01-05T18:00:00+0100 pi NetworkManager[1]: <info> device (wlan0): Connected to wireless network "Box"
2026-01-05T18:00:00+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:01 completed
2026-01-05T18:10:00+0100 pi wpa_supplicant[2]: wlan0: WNM: Disassociation Imminent - Disassociation Timer 15
2026-01-05T18:10:02+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:02 completed
2026-01-05T18:10:04+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:01 completed
2026-01-05T19:00:00+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:02 completed
2026-01-05T19:30:00+0100 pi kernel: brcmfmac: brcmf_sdio_bus_rxctl: resumed on timeout
2026-01-05T19:30:40+0100 pi num-wifi[3]: num-wifi garde : redémarrage de la radio…
"""


def test_incident_history_from_journal():
    incidents = num_wifi.summarize_incidents(_LOG.splitlines(), own_name="NUM-1DF3")
    causes = [(i["cause"], i["nombre"]) for i in incidents]
    assert causes == [
        (num_wifi.CAUSE_ROLE, 1),           # NUM-secours (AP-ENABLED dans la même minute)
        (num_wifi.CAUSE_SCAN, 2),           # recherches refusées en point d'accès, fusionnées
        (num_wifi.CAUSE_KEY, 2),
        (num_wifi.CAUSE_REJECT, 1),
        (num_wifi.CAUSE_ROAM, 2),           # aller-retour demandé par la box
        (num_wifi.CAUSE_ROAM, 1),           # bascule spontanée, une heure plus tard
        (num_wifi.CAUSE_CHIP, 1),           # le bruit brcmfmac ordinaire n'est pas une panne
    ]
    assert incidents[2]["detail"] == "« NUM-0F0F »"
    assert incidents[3]["detail"] == "code 16"
    assert incidents[4]["detail"].endswith("(demandé par la box)")
    assert "Box" in incidents[4]["detail"] and "->" in incidents[4]["detail"]
    assert "box" not in incidents[5]["detail"]
    assert incidents[6]["reparation"] == "redémarrage de la radio…"
    assert incidents == sorted(incidents, key=lambda i: i["date"])


def test_own_access_point_is_never_a_switch():
    lines = [
        "2026-01-05T08:00:00+0100 pi wpa_supplicant[2]: wlan0: AP-ENABLED",
        "2026-01-05T08:00:01+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:aa completed",
        "2026-01-05T08:05:00+0100 pi wpa_supplicant[2]: wlan0: AP-ENABLED",
        "2026-01-05T08:05:01+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:ab completed",
    ]
    assert num_wifi.summarize_incidents(lines) == []


def test_historique_command_prints_incidents(capsys):
    num_wifi.show("historique", {"jours": 3, "incidents": []})
    assert "aucun incident Wi-Fi depuis 3 jour(s)" in capsys.readouterr().out
    num_wifi.show("historique", {"jours": 3, "incidents": num_wifi.summarize_incidents(_LOG.splitlines())})
    out = capsys.readouterr().out
    assert "bascule de point d'accès (x2)" in out and "réparation : redémarrage de la radio" in out


def test_parse_bssids_lists_each_access_point():
    text = ("*:02\\:00\\:00\\:00\\:00\\:01:Box:70:6\n"
            " :02\\:00\\:00\\:00\\:00\\:02:Box:82:44\n"
            " :02\\:00\\:00\\:00\\:00\\:03::40:11\n")
    bornes = num_wifi.parse_bssids(text)
    assert list(bornes) == ["Box"]                  # réseau caché ignoré
    assert [b["borne"] for b in bornes["Box"]] == ["02:00:00:00:00:02", "02:00:00:00:00:01"]
    assert bornes["Box"][1]["actif"] and bornes["Box"][0]["canal"] == "44"


def test_pin_bssid_checks_the_address(monkeypatch):
    monkeypatch.setattr(num_wifi, "touch_action_stamp", lambda: None)
    monkeypatch.setattr(num_wifi, "wifi_profiles",
                        lambda: [{"nom": "Box", "uuid": "u1", "interface": "wlan0", "ssid": "Box"}])
    calls = []
    monkeypatch.setattr(num_wifi, "nmcli", lambda *args, **kw: calls.append(args) or "")
    with pytest.raises(num_wifi.WifiError):
        num_wifi.pin_bssid("Box", "pas-une-adresse")
    with pytest.raises(num_wifi.WifiError):
        num_wifi.pin_bssid("Inconnu", "02:00:00:00:00:01")
    assert num_wifi.pin_bssid("Box", "02:00:00:00:00:0A") == {"reseau": "Box", "borne": "02:00:00:00:00:0a"}
    assert calls[-1] == ("connection", "modify", "uuid", "u1", "802-11-wireless.bssid", "02:00:00:00:00:0a")
    assert num_wifi.unpin_bssid("Box") == {"reseau": "Box", "borne": None}
    assert calls[-1][-1] == ""


def test_ap_password_chosen_kept_and_applied_when_hosting(nm, capsys, monkeypatch):
    """Mot de passe du réseau choisi sur la calculatrice : gardé par
    « creer », appliqué tout de suite si le réseau est allumé."""
    monkeypatch.setattr(num_wifi.os, "geteuid", lambda: 0)
    with pytest.raises(num_wifi.WifiError):
        num_wifi.set_ap_password("court")
    result = num_wifi.set_ap_password("monreseau42")
    assert result["enregistre"] and not result["applique"]
    assert num_wifi.create()["mot_de_passe"] == "monreseau42"
    assert num_wifi.create()["mot_de_passe"] == "monreseau42"           # jamais retiré
    monkeypatch.setattr(num_wifi.sys, "stdin", __import__("io").StringIO("autre-secret\n"))
    assert num_wifi.main(["--json", "mot-de-passe-reseau", "--stdin"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["applique"] and out["mot_de_passe"] == "autre-secret"


def test_history_reads_every_boot_and_asks_root_when_needed(monkeypatch):
    """Point 19 : plus de « -k » (qui limitait au démarrage en cours) ;
    noyau et services lus à part puis fusionnés ; journal illisible sans
    droits : num-wifi relancé par sudo."""
    calls = []
    kernel = "2026-12-14T08:00:05+0100 pi kernel: brcmfmac: brcmf_escan_timeout: timer expired\n"
    units = ("2026-12-14T07:59:00+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid=\"Box\" "
             "auth_failures=1 duration=10 reason=WRONG_KEY\n"
             "2026-12-14T08:10:00+0100 pi wpa_supplicant[2]: wlan0: CTRL-EVENT-ASSOC-REJECT bssid=02:00:00:00:00:01 "
             "status_code=16\n")
    denied = {"on": True}

    class Out:
        def __init__(self, stdout, stderr=""):
            self.stdout, self.stderr, self.returncode = stdout, stderr, 0

    def fake_run(argv, timeout=40):
        calls.append(argv)
        if argv[0] == "sudo":
            return Out(json.dumps({"jours": 3, "incidents": [{"cause": "root"}]}))
        hint = "Hint: You are currently not seeing messages from other users and the system." if denied["on"] else ""
        if "_TRANSPORT=kernel" in argv:
            return Out("" if denied["on"] else kernel, hint)
        return Out("" if denied["on"] else units, hint)
    monkeypatch.setattr(num_wifi, "_run", fake_run)
    monkeypatch.setattr(num_wifi, "unique_name", lambda: "NUM-1DF3")
    monkeypatch.setattr(num_wifi.os, "geteuid", lambda: 1000)
    assert num_wifi.history(3)["incidents"] == [{"cause": "root"}]
    assert calls[-1][:3] == ["sudo", "-n", num_wifi.NUM_WIFI_COMMAND] and calls[-1][-2:] == ["--jours", "3"]
    assert all("-k" not in argv and "-b" not in argv for argv in calls)
    denied["on"] = False
    monkeypatch.setattr(num_wifi.os, "geteuid", lambda: 0)
    result = num_wifi.history(3)
    causes = [i["cause"] for i in result["incidents"]]
    assert num_wifi.CAUSE_KEY in causes and num_wifi.CAUSE_REJECT in causes and result["lignes_lues"] == 3


def test_link_busy_stamp_written_without_sudo(nm, tmp_path, monkeypatch):
    """« num-wifi occupe » par sudo toutes les 30 s remplissait le journal :
    pi-sim écrit son propre fichier, que le gardien lit."""
    from pisim import wifi_service
    assert not num_wifi.recent_action()
    calls = []
    wifi = wifi_service.SystemWifi(command="/bin/false")
    monkeypatch.setattr(wifi, "_run", lambda *a, **k: calls.append(a) or {})
    (tmp_path / "run-num-link").mkdir()
    assert wifi.busy(stamp=num_wifi.LINK_BUSY_STAMP) == {"occupe": True} and calls == []
    assert num_wifi.recent_action()
    # Dossier absent (ancienne installation) : repli sur sudo num-wifi occupe
    wifi.busy(stamp=str(tmp_path / "absent/occupe"))
    assert calls == [("occupe",)]
