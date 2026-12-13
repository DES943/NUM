#!/usr/bin/env python3
"""num-wifi : le Wi-Fi du Pi NUM, en ligne de commande et pour la calculatrice.

    num-wifi scan                      réseaux visibles
    num-wifi connecter "RÉSEAU"        profil enregistré s'il y en a un, sinon mot de passe demandé (jamais en argument)
    num-wifi oublier "RÉSEAU"          retire un réseau mémorisé
    num-wifi creer [--garder]          le Pi crée son réseau NUM-xxxx (mot de passe tiré au hasard)
    num-wifi arreter                   coupe ce réseau, revient aux réseaux connus
    num-wifi etat                      mode (client, point d'accès, aucun), réseau, adresse
    num-wifi connus                    réseaux mémorisés
    num-wifi nom                       nom unique du Pi (NUM-xxxx, d'après le numéro de série)
    num-wifi auto [--attente S]        au démarrage : point d'accès si aucun réseau connu en S s
    num-wifi diagnostic                point d'accès : pays, canal, sécurité, journal (Mac ou iPhone refusé)

    --json        réponses en JSON (service num-link : onglet Sans-fil du Labo)
    --stdin       connecter : mot de passe lu sur l'entrée standard (une ligne)

Installé appartenant à root dans /usr/local/lib/num/ (install-pi.sh), lancé
par /usr/local/sbin/num-wifi ; le compte du service num-link a le droit de le
lancer avec sudo, et seulement lui (/etc/sudoers.d/num-wifi). Les mots de
passe vont dans les fichiers de connexion de NetworkManager
(/etc/NetworkManager/system-connections, mode 600) : jamais sur une ligne
de commande (visible dans ps), jamais dans l'historique du shell, jamais
dans git. Bibliothèque standard seulement (lancé par le python3 du système,
avec -I).
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import uuid

AP_CONNECTION = "NUM-secours"           # nom de la connexion du point d'accès (inchangé)
AP_ADDRESS = "10.42.0.1"                # mode « shared » de NetworkManager
SECRET_FILE = "/etc/num-link/point-acces"
NAME_FILE = "/etc/num-link/nom"
CONNECTIONS_DIR = "/etc/NetworkManager/system-connections"
PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # sans l, i, o, 0, 1 : se lit sur l'écran
PASSWORD_LENGTH = 12
UP_TIMEOUT = 30
# Point d'accès compatible macOS et iOS (docs/sans-fil.md §6) : canal fixe
# 1, 6 ou 11 (le canal « auto » de NetworkManager tombait parfois sur 12 ou
# 13, en écoute seule pour le pays WORLD), WPA2-PSK CCMP seulement, PMF
# coupée (le micrologiciel brcmfmac du Pi Zero 2 W annonçait la PMF
# « facultative » sans la gérer : Mac et iPhone voyaient le réseau mais
# n'arrivaient pas à s'y associer), pays réglé avant de démarrer
AP_CHANNELS = (1, 6, 11)
AP_CHANNEL = 6
COUNTRY = "FR"
COUNTRY_FILE = "/etc/num-link/pays"     # autre pays : deux lettres (ex. BE, CH)
CHANNEL_FILE = "/etc/num-link/canal"    # autre canal : 1 ou 11
PMF_DISABLE = 1                         # 802-11-wireless-security.pmf : 0 défaut, 1 coupée, 2 facultative, 3 exigée


class WifiError(Exception):
    pass


class PasswordNeeded(WifiError):
    """Réseau protégé sans profil utilisable : la calculatrice demande le
    mot de passe (et seulement alors)."""


# --- Nom unique ---

def serial_number(root="/"):
    """Numéro de série du Pi (device-tree, sinon /proc/cpuinfo), ou None."""
    try:
        with open(os.path.join(root, "proc/device-tree/serial-number"), "rb") as f:
            serial = f.read().strip(b"\0 \n").decode("ascii", "ignore")
            if serial:
                return serial
    except OSError:
        pass
    try:
        with open(os.path.join(root, "proc/cpuinfo"), encoding="ascii", errors="ignore") as f:
            for line in f:
                if line.lower().startswith("serial"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def mac_address(root="/"):
    for interface in ("wlan0", "eth0"):
        try:
            with open(os.path.join(root, f"sys/class/net/{interface}/address")) as f:
                return f.read().strip()
        except OSError:
            continue
    return None


def unique_name(root="/"):
    """NUM-xxxx : 4 derniers chiffres hexadécimaux du numéro de série (deux
    Pi n'ont jamais le même), sinon de l'adresse MAC du Wi-Fi."""
    try:
        with open(os.path.join(root, NAME_FILE.lstrip("/")), encoding="utf-8") as f:
            name = f.read().strip()
            if re.fullmatch(r"NUM-[0-9A-F]{4}", name):
                return name
    except OSError:
        pass
    for source in (serial_number(root), mac_address(root)):
        digits = re.sub(r"[^0-9a-fA-F]", "", source or "")
        if len(digits) >= 4 and digits.strip("0"):
            return "NUM-" + digits[-4:].upper()
    return "NUM-0000"


def hostname_for(name):
    """Nom d'hôte (et nom .local) : num-xxxx, en minuscules."""
    return name.lower()


# --- nmcli ---

def split_terse(line):
    """Une ligne de nmcli -t : champs séparés par « : », « \\: » et « \\\\ »
    échappés."""
    fields, current, escaped = [], [], False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    fields.append("".join(current))
    return fields


def _run(argv, timeout=40):
    """Commande du système (remplacée dans les tests)."""
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def nmcli_result(*args, timeout=40):
    try:
        return _run(["nmcli"] + list(args), timeout=timeout)
    except FileNotFoundError:
        raise WifiError("NetworkManager (nmcli) absent")
    except subprocess.TimeoutExpired:
        raise WifiError("nmcli ne répond pas")


def nmcli(*args, check=True, timeout=40):
    result = nmcli_result(*args, timeout=timeout)
    if check and result.returncode != 0:
        raise WifiError((result.stderr or result.stdout).strip().splitlines()[-1] if (result.stderr or result.stdout)
                        else f"nmcli {args[0]} : erreur {result.returncode}")
    return result.stdout


def parse_scan(text):
    """nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list -> réseaux
    triés par signal, un par nom (le meilleur point d'accès)."""
    networks = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = split_terse(line)
        if len(fields) < 4:
            continue
        in_use, ssid, signal, security = fields[0], fields[1], fields[2], ":".join(fields[3:])
        if not ssid:
            continue                    # réseau caché
        try:
            strength = int(signal)
        except ValueError:
            strength = 0
        entry = networks.get(ssid)
        if entry is None or strength > entry["signal"]:
            networks[ssid] = {"ssid": ssid, "signal": strength,
                              "securite": security.strip() if security.strip() not in ("", "--") else "",
                              "actif": in_use.strip() == "*" or (entry or {}).get("actif", False)}
        elif in_use.strip() == "*":
            entry["actif"] = True
    return sorted(networks.values(), key=lambda n: (-n["signal"], n["ssid"].lower()))


def parse_connections(text):
    """nmcli -t -f NAME,UUID,TYPE,DEVICE connection show -> [(nom, uuid, type, interface)]"""
    rows = []
    for line in text.splitlines():
        fields = split_terse(line)
        if len(fields) >= 4:
            rows.append((fields[0], fields[1], fields[2], fields[3]))
    return rows


def wifi_interface():
    for line in nmcli("-t", "-f", "DEVICE,TYPE", "device").splitlines():
        fields = split_terse(line)
        if len(fields) >= 2 and fields[1] == "wifi":
            return fields[0]
    raise WifiError("pas d'interface Wi-Fi")


# --- Fichiers de connexion (le mot de passe ne passe jamais en argument) ---

def _keyfile_escape(value):
    """Valeur d'un fichier .nmconnection (GKeyFile) : \\ échappé, espaces de
    tête et de fin gardés."""
    value = value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    if value.startswith(" "):
        value = "\\s" + value[1:]
    return value


def ssid_bytes(ssid):
    """Le SSID en liste d'octets (« 78;85;77; ») : aucun caractère ne pose
    de problème dans le fichier."""
    return "".join(f"{b};" for b in ssid.encode("utf-8"))


def check_password(password, open_network=False):
    if open_network and password == "":
        return
    if not 8 <= len(password) <= 63 or not password.isascii() or any(ord(c) < 32 for c in password):
        raise WifiError("mot de passe WPA : 8 à 63 caractères imprimables (ASCII)")


def client_keyfile(ssid, password, ident=None):
    ident = ident or str(uuid.uuid4())
    lines = ["[connection]", f"id={_keyfile_escape(ssid)}", f"uuid={ident}", "type=wifi", "autoconnect=true",
             "autoconnect-priority=10", "", "[wifi]", "mode=infrastructure", f"ssid={ssid_bytes(ssid)}",
             "powersave=2", ""]
    if password:
        lines += ["[wifi-security]", "key-mgmt=wpa-psk", f"psk={_keyfile_escape(password)}", ""]
    lines += ["[ipv4]", "method=auto", "", "[ipv6]", "method=ignore", ""]
    return "\n".join(lines)


def ap_keyfile(name, password, interface, ident=None, channel=AP_CHANNEL):
    """Profil du point d'accès, réécrit en entier à chaque création : les
    réglages viennent toujours d'ici (canal fixe, PMF coupée, WPA2 CCMP)."""
    if channel not in AP_CHANNELS:
        raise WifiError(f"canal {channel} : 1, 6 ou 11")
    ident = ident or str(uuid.uuid4())
    return "\n".join([
        "[connection]", f"id={AP_CONNECTION}", f"uuid={ident}", "type=wifi", f"interface-name={interface}",
        "autoconnect=false", "", "[wifi]", "mode=ap", "band=bg", f"channel={channel}", "hidden=false",
        f"ssid={ssid_bytes(name)}", "powersave=2", "",
        "[wifi-security]", "key-mgmt=wpa-psk", "proto=rsn", "pairwise=ccmp", "group=ccmp", f"pmf={PMF_DISABLE}",
        f"psk={_keyfile_escape(password)}", "",
        "[ipv4]", "method=shared", f"address1={AP_ADDRESS}/24", "", "[ipv6]", "method=ignore", ""])


def _setting_file(path, valid, default):
    try:
        with open(path, encoding="utf-8") as f:
            value = f.read().strip()
    except OSError:
        return default
    return value if valid(value) else default


def country():
    """Pays du Wi-Fi : FR, sinon celui de /etc/num-link/pays."""
    return _setting_file(COUNTRY_FILE, lambda v: re.fullmatch(r"[A-Z]{2}", v) is not None, COUNTRY)


def ap_channel():
    return int(_setting_file(CHANNEL_FILE, lambda v: v in ("1", "6", "11"), str(AP_CHANNEL)))


def regulatory_country():
    """Pays appliqué par le noyau (« iw reg get ») : FR, 00 (WORLD)… ou None."""
    try:
        out = _run(["iw", "reg", "get"], timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"country ([0-9A-Z]{2})", out)
    return match.group(1) if match else None


def set_country(code=None):
    """Pays réglé avant de démarrer le point d'accès (sinon WORLD : canaux 12
    et 13 en écoute seule, puissance réduite). Rend le pays obtenu."""
    code = code or country()
    if regulatory_country() == code:
        return code
    try:
        _run(["iw", "reg", "set", code], timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return regulatory_country()
    for _ in range(10):
        if regulatory_country() == code:
            return code
        time.sleep(0.2)
    return regulatory_country()


def keyfile_path(connection_id, directory=CONNECTIONS_DIR):
    digest = hashlib.sha1(connection_id.encode("utf-8")).hexdigest()[:8]
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", connection_id)[:24] or "wifi"
    return os.path.join(directory, f"num-{safe}-{digest}.nmconnection")


def write_secret_file(path, content):
    """Fichier lisible par root seulement, écrit puis renommé."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(content)
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def random_password(length=PASSWORD_LENGTH):
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


# --- Commandes ---

def wifi_connections():
    return [(name, ident, device) for name, ident, kind, device in
            parse_connections(nmcli("-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show"))
            if kind == "802-11-wireless"]


def wifi_profiles():
    """Profils Wi-Fi client enregistrés (mode infrastructure), avec leur
    SSID : le nom d'un profil n'est pas toujours celui du réseau (Raspberry
    Pi Imager crée « preconfigured »). [{nom, uuid, interface, ssid}]"""
    profiles = []
    for name, ident, device in wifi_connections():
        if name == AP_CONNECTION:
            continue
        details = nmcli_result("-t", "-f", "802-11-wireless.ssid,802-11-wireless.mode", "connection", "show",
                               "uuid", ident, timeout=10)
        values = {}
        for line in details.stdout.splitlines():
            fields = split_terse(line)
            if len(fields) >= 2:
                values[fields[0]] = ":".join(fields[1:])
        if values.get("802-11-wireless.mode", "infrastructure") in ("ap", "mesh"):
            continue
        profiles.append({"nom": name, "uuid": ident, "interface": device,
                         "ssid": values.get("802-11-wireless.ssid") or name})
    return profiles


def visible_security(ssid):
    """Sécurité annoncée par le réseau ssid au dernier scan ("" : ouvert),
    ou None s'il n'est pas visible."""
    for network in parse_scan(nmcli("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                                    "--rescan", "no", check=False)):
        if network["ssid"] == ssid:
            return network["securite"]
    return None


def scan():
    try:
        nmcli("device", "wifi", "rescan", check=False, timeout=15)
        time.sleep(2)
    except WifiError:
        pass
    networks = parse_scan(nmcli("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"))
    known_ssids = {profile["ssid"] for profile in wifi_profiles()}
    for network in networks:
        network["connu"] = network["ssid"] in known_ssids
    return networks


def _up(ident):
    """Active un profil ; (réussi, détail de l'erreur)."""
    result = nmcli_result("--wait", str(UP_TIMEOUT), "connection", "up", "uuid", ident, timeout=UP_TIMEOUT + 10)
    detail = (result.stderr or result.stdout).strip().splitlines()
    return result.returncode == 0, (detail[-1] if detail else "")


def connect(ssid, password):
    """Rejoint ssid. Sans mot de passe : profil enregistré s'il y en a un
    (aucune question), réseau ouvert sinon ; PasswordNeeded si le réseau est
    protégé et qu'aucun profil enregistré ne marche. Avec un mot de passe :
    nouveau profil, qui remplace les anciens seulement s'il marche."""
    if not ssid or len(ssid.encode("utf-8")) > 32:
        raise WifiError("nom de réseau : 1 à 32 octets")
    check_password(password, open_network=True)
    saved = [profile for profile in wifi_profiles() if profile["ssid"] == ssid]
    if not password and saved:
        details = []
        for profile in saved:
            ok, detail = _up(profile["uuid"])
            if ok:
                result = status()
                result["profil"] = "enregistré"
                return result
            details.append(detail)
        raise PasswordNeeded(f"« {ssid} » : le mot de passe enregistré sur le Pi ne marche plus"
                             + (f" ({details[-1]})" if details[-1] else "") + ", le retaper")
    if not password:
        security = visible_security(ssid)
        if security:
            raise PasswordNeeded(f"« {ssid} » : mot de passe demandé")
        if security is None:
            raise WifiError(f"« {ssid} » n'est pas visible (hors de portée ?)")
    ident = str(uuid.uuid4())
    path = keyfile_path(f"{ssid}-{ident[:8]}")
    write_secret_file(path, client_keyfile(ssid, password, ident=ident))
    nmcli("connection", "load", path)
    ok, detail = _up(ident)
    if not ok:
        # Mot de passe refusé, réseau hors de portée : ce profil n'est pas
        # gardé, les anciens restent
        nmcli("connection", "delete", "uuid", ident, check=False)
        try:
            os.unlink(path)
        except OSError:
            pass
        raise WifiError("connexion impossible" + (f" ({detail})" if detail else "")
                        + " : mot de passe, ou réseau hors de portée")
    for profile in saved:                   # remplacés par celui qui vient de marcher
        nmcli("connection", "delete", "uuid", profile["uuid"], check=False)
    result = status()
    result["profil"] = "nouveau"
    return result


def known():
    found = {}
    for profile in wifi_profiles():
        entry = found.setdefault(profile["ssid"], {"ssid": profile["ssid"], "actif": False})
        entry["actif"] = entry["actif"] or bool(profile["interface"])
    return list(found.values())


def forget(ssid):
    gone = 0
    for profile in wifi_profiles():
        if profile["ssid"] == ssid or profile["nom"] == ssid:
            nmcli("connection", "delete", "uuid", profile["uuid"])
            gone += 1
    if not gone:
        raise WifiError(f"« {ssid} » n'est pas mémorisé")
    return {"oublie": ssid, "nombre": gone}


def ap_password(keep=True):
    if keep:
        try:
            with open(SECRET_FILE, encoding="utf-8") as f:
                password = f.read().strip()
                if 8 <= len(password) <= 63:
                    return password
        except OSError:
            pass
    password = random_password()
    write_secret_file(SECRET_FILE, password)
    return password


def create(keep=False):
    """Point d'accès NUM-xxxx (WPA2-PSK CCMP, PMF coupée, canal fixe),
    adresse 10.42.0.1 ; NetworkManager donne les adresses aux clients. mDNS
    (avahi) y répond : le Mac (pisim pair) et un autre Pi trouvent le Pi
    sans réglage. Le profil garde son UUID d'une création à l'autre et ses
    réglages sont toujours réécrits ici."""
    interface = wifi_interface()
    name = unique_name()
    password = ap_password(keep=keep)
    applied = set_country()
    existing = [ident for connection, ident, _ in wifi_connections() if connection == AP_CONNECTION]
    ident = existing[0] if existing else str(uuid.uuid4())
    for other in existing[1:]:
        nmcli("connection", "delete", "uuid", other, check=False)
    path = keyfile_path(AP_CONNECTION)
    channel = ap_channel()
    write_secret_file(path, ap_keyfile(name, password, interface, ident=ident, channel=channel))
    nmcli("connection", "load", path)
    nmcli("--wait", str(UP_TIMEOUT), "connection", "up", "uuid", ident)
    result = {"mode": "point d'accès", "reseau": name, "mot_de_passe": password, "adresse": AP_ADDRESS,
              "canal": channel, "pays": applied or "?"}
    if applied != country():
        result["attention"] = (f"pays {applied or '?'} au lieu de {country()} : "
                               f"sudo iw reg set {country()} (voir num-wifi diagnostic)")
    return result


def diagnostic():
    """Ce qu'il faut regarder quand un Mac ou un iPhone voit le réseau du Pi
    sans pouvoir s'y connecter (docs/sans-fil.md §6)."""
    report = {"pays_voulu": country(), "pays": regulatory_country(), "canal_voulu": ap_channel()}
    fields = ("802-11-wireless.mode,802-11-wireless.band,802-11-wireless.channel,"
              "802-11-wireless-security.key-mgmt,802-11-wireless-security.proto,"
              "802-11-wireless-security.pairwise,802-11-wireless-security.group,802-11-wireless-security.pmf")
    profile = nmcli_result("-t", "-f", fields, "connection", "show", "id", AP_CONNECTION, timeout=10)
    report["profil"] = {key.split(".", 1)[1]: value for key, value in
                        (line.split(":", 1) for line in profile.stdout.splitlines() if ":" in line)} \
        if profile.returncode == 0 else None
    try:
        interface = wifi_interface()
        info = _run(["iw", "dev", interface, "info"], timeout=5).stdout
        report["interface"] = {"nom": interface,
                               "type": (re.search(r"type (\w+)", info) or [None, None])[1],
                               "canal": (re.search(r"channel (\d+)", info) or [None, None])[1],
                               "puissance": (re.search(r"txpower ([\d.]+ dBm)", info) or [None, None])[1]}
        report["clients"] = ap_clients(interface)
    except (WifiError, OSError, subprocess.TimeoutExpired) as error:
        report["interface"] = {"erreur": str(error)}
    try:
        journal = _run(["journalctl", "-u", "NetworkManager", "-u", "wpa_supplicant", "-b", "-n", "400",
                        "--no-pager", "-o", "short"], timeout=10).stdout.splitlines()
        wanted = re.compile(r"assoc|auth|AP-|deauth|handshake|4-Way|STA|country|regdom|NUM-secours", re.I)
        report["journal"] = [line for line in journal if wanted.search(line)][-25:]
    except (OSError, subprocess.TimeoutExpired):
        report["journal"] = []
    problems = []
    if report["pays"] != report["pays_voulu"]:
        problems.append(f"pays {report['pays'] or '?'} (voulu {report['pays_voulu']}) : sudo iw reg set "
                        f"{report['pays_voulu']}, puis sudo num-wifi creer --garder")
    settings = report["profil"] or {}
    if report["profil"] is None:
        problems.append("pas de profil NUM-secours : sudo num-wifi creer")
    else:
        if settings.get("channel") not in ("1", "6", "11"):
            problems.append(f"canal {settings.get('channel')} : recréer (sudo num-wifi creer --garder)")
        if settings.get("pmf") not in ("1", "disable"):
            problems.append(f"PMF {settings.get('pmf')} : recréer (sudo num-wifi creer --garder)")
        if settings.get("key-mgmt") != "wpa-psk" or settings.get("pairwise") != "ccmp":
            problems.append("sécurité différente de WPA2-PSK CCMP : recréer (sudo num-wifi creer --garder)")
    interface = report.get("interface") or {}
    if report["profil"] is not None and interface.get("type") not in (None, "AP"):
        problems.append(f"interface en mode {interface.get('type')}, pas AP : point d'accès arrêté ?")
    report["problemes"] = problems
    return report


def stop():
    active = [name for name, _, device in wifi_connections() if name == AP_CONNECTION and device]
    if active:
        nmcli("connection", "down", "id", AP_CONNECTION, check=False)
    nmcli("device", "wifi", "rescan", check=False, timeout=15)
    return {"arrete": bool(active)}


def addresses(interface):
    text = nmcli("-t", "-f", "IP4.ADDRESS", "device", "show", interface, check=False)
    found = []
    for line in text.splitlines():
        value = line.split(":", 1)[1] if ":" in line else ""
        if value:
            found.append(value.split("/")[0])
    return found


def ap_clients(interface):
    try:
        out = subprocess.run(["iw", "dev", interface, "station", "dump"], capture_output=True, text=True,
                             timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.count("Station ")


def status():
    name = unique_name()
    try:
        interface = wifi_interface()
    except WifiError as error:
        return {"mode": "aucun", "nom": name, "erreur": str(error)}
    active = [(n, device) for n, _, device in wifi_connections() if device == interface]
    if not active:
        return {"mode": "aucun", "nom": name, "interface": interface}
    connection = active[0][0]
    ips = addresses(interface)
    if connection != AP_CONNECTION:
        # Le nom du réseau (SSID), pas celui du profil (« preconfigured »…)
        for profile in wifi_profiles():
            if profile["interface"] == interface:
                connection = profile["ssid"]
                break
    if connection == AP_CONNECTION:
        return {"mode": "point d'accès", "nom": name, "reseau": name, "adresse": ips[0] if ips else AP_ADDRESS,
                "clients": ap_clients(interface), "interface": interface}
    signal = None
    for network in parse_scan(nmcli("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                                    "--rescan", "no", check=False)):
        if network["actif"]:
            signal = network["signal"]
    return {"mode": "client", "nom": name, "reseau": connection, "adresse": ips[0] if ips else None,
            "signal": signal, "interface": interface}


def auto(wait_s=45):
    """Au démarrage (service num-wifi-secours) : point d'accès si aucun
    réseau connu n'est joint en wait_s secondes."""
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        state = status()
        if state["mode"] == "client":
            return {"mode": "client", "reseau": state["reseau"], "secours": False}
        time.sleep(3)
    result = create(keep=True)
    result["secours"] = True
    return result


# --- Affichage ---

def show(command, result):
    if command == "scan":
        if not result:
            print("aucun réseau visible")
        for n in result:
            marks = ("  (connecté)" if n["actif"] else "") + ("  (mémorisé)" if n.get("connu") else "")
            print(f"{n['signal']:3d} %  {n['ssid']}  [{n['securite'] or 'ouvert'}]{marks}")
    elif command in ("etat", "connecter"):
        if result.get("profil") == "enregistré":
            print("profil enregistré utilisé (aucun mot de passe demandé)")
        if result["mode"] == "client":
            print(f"client du réseau « {result['reseau']} », adresse {result.get('adresse') or '?'}"
                  + (f", signal {result['signal']} %" if result.get("signal") is not None else ""))
        elif result["mode"] == "point d'accès":
            clients = result.get("clients")
            print(f"point d'accès « {result['reseau']} », adresse {result['adresse']}"
                  + (f", {clients} appareil(s) connecté(s)" if clients is not None else ""))
            print("mot de passe : sudo cat " + SECRET_FILE)
        else:
            print("aucun réseau Wi-Fi" + (f" ({result['erreur']})" if result.get("erreur") else ""))
        print(f"nom du Pi : {result['nom']} ({hostname_for(result['nom'])}.local)")
    elif command in ("creer", "auto") and result.get("mode") == "point d'accès":
        print(f"réseau « {result['reseau']} » créé ; mot de passe : {result['mot_de_passe']}")
        print(f"adresse du Pi sur ce réseau : {result['adresse']} ({hostname_for(result['reseau'])}.local)")
        if result.get("canal"):
            print(f"canal {result['canal']}, pays {result.get('pays', '?')}, WPA2-PSK (CCMP), PMF coupée")
        if result.get("attention"):
            print("attention : " + result["attention"])
    elif command == "auto":
        print(f"réseau connu joint : « {result['reseau']} »")
    elif command == "arreter":
        print("point d'accès coupé ; retour aux réseaux mémorisés" if result["arrete"] else "pas de point d'accès actif")
    elif command == "connus":
        if not result:
            print("aucun réseau mémorisé")
        for n in result:
            print(n["ssid"] + ("  (connecté)" if n["actif"] else ""))
    elif command == "oublier":
        print(f"« {result['oublie']} » oublié")
    elif command == "nom":
        print(result["nom"])
    elif command == "diagnostic":
        print(f"pays : {result['pays'] or '?'} (voulu {result['pays_voulu']})")
        profile = result["profil"]
        if profile is None:
            print("profil NUM-secours : absent")
        else:
            print("profil NUM-secours : " + ", ".join(f"{k}={v}" for k, v in profile.items()))
        interface = result.get("interface") or {}
        print("interface : " + ", ".join(f"{k} {v}" for k, v in interface.items() if v is not None)
              + (f", {result['clients']} appareil(s) associé(s)" if result.get("clients") is not None else ""))
        print("journal (NetworkManager, wpa_supplicant) :")
        for line in result["journal"] or ["  (rien d'utile)"]:
            print("  " + line)
        if result["problemes"]:
            print("à corriger :")
            for problem in result["problemes"]:
                print("  - " + problem)
        else:
            print("réglages du point d'accès : OK (si le Mac refuse encore : docs/sans-fil.md §6)")


def read_password(from_stdin):
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    import getpass
    return getpass.getpass("mot de passe du réseau (vide : réseau ouvert) : ")


def build_parser():
    parser = argparse.ArgumentParser(prog="num-wifi", description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true", help="réponse en JSON")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", help="réseaux visibles")
    connecting = sub.add_parser("connecter", help="rejoindre un réseau (mot de passe demandé)")
    connecting.add_argument("ssid")
    connecting.add_argument("--stdin", action="store_true", help="mot de passe sur l'entrée standard")
    forgetting = sub.add_parser("oublier", help="retirer un réseau mémorisé")
    forgetting.add_argument("ssid")
    creating = sub.add_parser("creer", help="réseau NUM-xxxx du Pi")
    creating.add_argument("--garder", action="store_true", help="garder le mot de passe actuel")
    sub.add_parser("arreter", help="couper le réseau du Pi")
    sub.add_parser("etat", help="mode, réseau, adresse")
    sub.add_parser("connus", help="réseaux mémorisés")
    sub.add_parser("nom", help="nom unique du Pi")
    sub.add_parser("diagnostic", help="point d'accès : pays, canal, sécurité, journal")
    starting = sub.add_parser("auto", help="au démarrage : point d'accès si aucun réseau connu")
    starting.add_argument("--attente", type=float, default=float(os.environ.get("ATTENTE", "45")))
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command not in ("nom", "etat", "scan", "connus") and os.geteuid() != 0:
            raise WifiError("à lancer avec sudo (sudo num-wifi " + args.command + " …)")
        if args.command == "scan":
            result = scan()
        elif args.command == "connecter":
            if args.stdin or args.json:
                result = connect(args.ssid, read_password(True))
            else:
                # Réseau déjà enregistré (ou ouvert) : aucune question ; sinon
                # le mot de passe est demandé
                try:
                    result = connect(args.ssid, "")
                except PasswordNeeded as needed:
                    print(f"num-wifi : {needed}", file=sys.stderr)
                    result = connect(args.ssid, read_password(False))
        elif args.command == "oublier":
            result = forget(args.ssid)
        elif args.command == "creer":
            result = create(keep=args.garder)
        elif args.command == "arreter":
            result = stop()
        elif args.command == "etat":
            result = status()
        elif args.command == "nom":
            result = {"nom": unique_name()}
        elif args.command == "connus":
            result = known()
        elif args.command == "diagnostic":
            result = diagnostic()
        else:
            result = auto(args.attente)
    except WifiError as error:
        if args.json:
            answer = {"erreur": str(error)}
            if isinstance(error, PasswordNeeded):
                answer["mot_de_passe_requis"] = True
            print(json.dumps(answer, ensure_ascii=False))
        else:
            print(f"num-wifi : {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        show(args.command, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
