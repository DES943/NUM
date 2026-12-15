#!/usr/bin/env python3
"""num-wifi : le Wi-Fi du Pi NUM, en ligne de commande et pour la calculatrice.

    num-wifi scan                      réseaux visibles
    num-wifi connecter "RÉSEAU"        profil enregistré s'il y en a un, sinon mot de passe demandé (jamais en argument)
    num-wifi oublier "RÉSEAU"          retire un réseau mémorisé
    num-wifi creer [--garder]          le Pi crée son réseau NUM-xxxx (toujours le même mot de passe)
    num-wifi mot-de-passe-reseau --stdin   choisir ce mot de passe (8 à 63 caractères)
    num-wifi arreter                   coupe ce réseau, revient aux réseaux connus
    num-wifi etat                      mode (client, point d'accès, aucun), réseau, adresse
    num-wifi connus                    réseaux mémorisés
    num-wifi nom                       nom unique du Pi (NUM-xxxx, d'après le numéro de série)
    num-wifi auto [--attente S]        au démarrage : point d'accès si aucun réseau connu en S s
    num-wifi diagnostic                point d'accès : pays, canal, sécurité, journal (Mac ou iPhone refusé)
    num-wifi sante                     interface, radio, erreurs du pilote, réseaux vus, gardien
    num-wifi redemarrer-wifi           Wi-Fi bloqué : radio, interface, pilote brcmfmac, puis bus SDIO
    num-wifi surveiller                gardien (service num-wifi-garde) : répare seul un Wi-Fi bloqué
    num-wifi redemarrer-pi | eteindre  redémarre ou éteint le Pi (Labo > Sans-fil, calculatrice en USB)
    num-wifi son marche|arret|etat     bluealsa (son Bluetooth) : lancé par pi-sim quand un casque sert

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
import random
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


# Causes d'échec montrées par la calculatrice (jamais le texte de nmcli,
# gardé dans « detail » pour le journal)
CAUSE_PASSWORD = "mot_de_passe"
CAUSE_NOT_FOUND = "introuvable"
CAUSE_UNAVAILABLE = "indisponible"
CAUSE_HOSTING = "point_d_acces"      # le Pi héberge son réseau : la puce ne peut pas chercher
HOSTING_TEXT = ("Le module partage son réseau : il ne peut pas chercher d'autres Wi-Fi en même temps. "
                "Coupez son réseau pour chercher.")
UNAVAILABLE_TEXT = "Wi-Fi du Pi indisponible : essayez « Redémarrer le Wi-Fi du Pi » (Labo > Sans-fil)"

# Gardien du Wi-Fi (service num-wifi-garde, docs/sans-fil.md §5.1) : la puce
# CYW43436 du Pi Zero 2 W partage sa radio 2,4 GHz entre Wi-Fi et Bluetooth ;
# un casque Bluetooth classique peut bloquer le micrologiciel brcmfmac
GUARD_DIR = "/run/num-wifi"
GUARD_STATE = GUARD_DIR + "/garde.json"
ACTION_STAMP = GUARD_DIR + "/action"    # connexion, création… en cours : le gardien attend
LINK_BUSY_STAMP = "/run/num-link/occupe"  # écrit par pi-sim (liaison entre modules), sans sudo
SDIO_HOST_FILE = GUARD_DIR + "/hote-sdio"
GUARD_PERIOD_S = 20.0
GUARD_GRACE_S = 90.0                    # démarrage : NetworkManager se met en place
GUARD_ACTION_QUIET_S = 120.0            # après une action de l'utilisateur
HARDWARE_AFTER_S = 30.0                 # interface absente ou inutilisable, erreurs du pilote
KNOWN_FAIL_AFTER_S = 120.0              # réseau connu visible, mais jamais rejoint
DEAF_AFTER_S = 120.0                    # plus aucun réseau vu (puce sourde)
STEP_WAIT_S = 60.0                      # entre deux étapes de réparation
MODULE_RETRY_S = 600.0                  # après la dernière étape : pilote rechargé toutes les 10 min
RECOVERY_STEPS = ("radio", "interface", "module", "sdio")
STEP_TEXT = {"radio": "radio Wi-Fi coupée puis rallumée", "interface": "interface relancée",
             "module": "pilote brcmfmac rechargé", "sdio": "puce Wi-Fi réinitialisée (bus SDIO)"}
BROADCOM_SDIO_VENDOR = "0x02d0"
# Erreurs du pilote brcmfmac qui veulent dire « micrologiciel bloqué »
# (les messages bénins comme « set chanspec … fail » n'y sont pas)
KERNEL_ERRORS = re.compile(r"brcmf.*(firmware has halted|bus is down|resumed on timeout|error -110|"
                           r"checkdied|txglom read failed|Failed to get revinfo|fw.?crash)|"
                           r"mmc1: (timeout|card removed|error -110)", re.I)
UNHEALTHY_STATES = ("unavailable", "unmanaged", "absent")


class WifiError(Exception):
    def __init__(self, message="", cause=None, detail=None):
        super().__init__(message)
        self.cause = cause
        self.detail = detail


class PasswordNeeded(WifiError):
    """Réseau protégé sans profil utilisable : la calculatrice demande le
    mot de passe (et seulement alors)."""

    def __init__(self, message="", detail=None):
        super().__init__(message, cause=CAUSE_PASSWORD, detail=detail)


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
        raise WifiError("Wi-Fi du Pi indisponible (NetworkManager absent)", cause=CAUSE_UNAVAILABLE,
                        detail="nmcli absent")
    except subprocess.TimeoutExpired:
        raise WifiError(UNAVAILABLE_TEXT, cause=CAUSE_UNAVAILABLE, detail=f"nmcli {' '.join(args[:3])} : délai dépassé")


def _last_line(result):
    lines = (result.stderr or result.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"erreur {result.returncode}"


def nmcli(*args, check=True, timeout=40):
    result = nmcli_result(*args, timeout=timeout)
    if check and result.returncode != 0:
        # Le texte de nmcli (anglais, « Hint: use journalctl… ») reste dans le journal
        raise WifiError(UNAVAILABLE_TEXT, cause=CAUSE_UNAVAILABLE,
                        detail=f"nmcli {' '.join(args[:3])} : {_last_line(result)}")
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


def parse_bssids(text):
    """nmcli -t -f IN-USE,BSSID,SSID,SIGNAL,CHAN device wifi list ->
    {ssid: [{borne, signal, canal, actif}]}, bornes triées par signal : une
    box (Livebox) a souvent deux points d'accès du même nom."""
    result = {}
    for line in text.splitlines():
        fields = split_terse(line)
        if len(fields) < 5 or not fields[2]:
            continue
        try:
            strength = int(fields[3])
        except ValueError:
            strength = 0
        result.setdefault(fields[2], []).append({
            "borne": fields[1].lower(), "signal": strength, "canal": fields[4],
            "actif": fields[0].strip() == "*"})
    for bornes in result.values():
        bornes.sort(key=lambda b: -b["signal"])
    return result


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


# --- Santé du Wi-Fi (causes d'échec, gardien) ---

def device_state():
    """(interface, état NetworkManager) du Wi-Fi : (« wlan0 », « connected »),
    (None, « absent ») sans interface, (None, None) si nmcli ne répond pas."""
    try:
        result = nmcli_result("-t", "-f", "DEVICE,TYPE,STATE", "device", timeout=10)
    except WifiError:
        return None, None
    if result.returncode != 0:
        return None, None
    for line in result.stdout.splitlines():
        fields = split_terse(line)
        if len(fields) >= 3 and fields[1] == "wifi":
            return fields[0], fields[2].split(" ")[0]
    return None, "absent"


def radio_enabled():
    try:
        result = nmcli_result("radio", "wifi", timeout=10)
    except WifiError:
        return None
    if result.returncode != 0:
        return None
    text = result.stdout.strip().lower()
    return True if text.startswith("enabled") else (False if text.startswith("disabled") else None)


def kernel_errors(seconds=180):
    """Erreurs graves du pilote brcmfmac dans le journal du noyau des
    dernières secondes : [lignes]."""
    try:
        result = _run(["journalctl", "-k", "--since", f"-{int(seconds)}s", "-o", "cat", "--no-pager"], timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if KERNEL_ERRORS.search(line)]


def visible_networks():
    """Réseaux du dernier scan (sans en relancer un) ; None si nmcli refuse."""
    try:
        result = nmcli_result("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                              "--rescan", "no", timeout=15)
    except WifiError:
        return None
    if result.returncode != 0:
        return None
    return parse_scan(result.stdout)


def health():
    """Ce qu'il faut pour dire si le Wi-Fi marche : interface, état,
    radio, erreurs du pilote, réseaux vus, réseaux connus visibles."""
    interface, state = device_state()
    networks = visible_networks()
    try:
        known_ssids = {profile["ssid"] for profile in wifi_profiles()}
    except WifiError:
        known_ssids = set()
    return {"interface": interface, "etat": state, "radio": radio_enabled(), "erreurs": kernel_errors(),
            "reseaux": None if networks is None else len(networks), "connus": len(known_ssids),
            "connus_visibles": None if networks is None else sorted(n["ssid"] for n in networks
                                                                     if n["ssid"] in known_ssids)}


def hardware_problem(report):
    """Le Wi-Fi lui-même est en panne (pas le réseau) : texte, ou ""."""
    if report.get("erreurs"):
        return "erreurs du pilote brcmfmac"
    if report.get("radio") is False:
        return ""                           # coupée exprès (nmcli radio wifi off)
    if report.get("etat") in UNHEALTHY_STATES:
        return f"interface Wi-Fi {report['etat']}"
    if report.get("reseaux") == 0 and report.get("etat") not in (None, "connected"):
        return "aucun réseau vu (puce sourde)"
    return ""


def classify_failure(detail, ssid, report=None, visible=None):
    """Échec de connexion -> (cause, texte pour la calculatrice). detail :
    dernière ligne de nmcli (journal seulement)."""
    report = report if report is not None else health()
    text = (detail or "").lower()
    if hardware_problem(report):
        return CAUSE_UNAVAILABLE, UNAVAILABLE_TEXT
    if visible is None and report.get("connus_visibles") is not None:
        networks = visible_networks() or []
        visible = any(n["ssid"] == ssid for n in networks)
    if visible is False or "no network with ssid" in text or "not found" in text:
        return CAUSE_NOT_FOUND, f"Réseau « {ssid} » introuvable (hors de portée ?)"
    if any(word in text for word in ("secrets", "802-1x", "supplicant", "password", "psk", "auth")):
        return CAUSE_PASSWORD, f"Mot de passe refusé par « {ssid} »"
    if "timeout" in text or "timed out" in text:
        return CAUSE_UNAVAILABLE, UNAVAILABLE_TEXT
    return CAUSE_PASSWORD, f"Mot de passe refusé par « {ssid} » (ou réseau trop loin)"


def touch_action_stamp():
    """L'utilisateur agit sur le Wi-Fi : le gardien ne s'en mêle pas."""
    try:
        os.makedirs(GUARD_DIR, exist_ok=True)
        with open(ACTION_STAMP, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def recent_action(now=None):
    """Action de l'utilisateur (ACTION_STAMP) ou liaison entre modules
    (LINK_BUSY_STAMP, écrit par pi-sim) depuis moins de GUARD_ACTION_QUIET_S."""
    for stamp in (ACTION_STAMP, LINK_BUSY_STAMP):
        try:
            if (now or time.time()) - os.path.getmtime(stamp) < GUARD_ACTION_QUIET_S:
                return True
        except OSError:
            pass
    return False


# --- Réparation ---

def sdio_host(root="/"):
    """(dossier du pilote, nom du périphérique) de l'hôte SDIO de la puce
    Wi-Fi Broadcom (Pi Zero 2 W : 3f300000.mmcnr), ou None. Gardé dans
    /run/num-wifi : après un échec, la puce peut avoir disparu du bus."""
    folder = os.path.join(root, "sys/bus/sdio/devices")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        names = []
    for name in names:
        try:
            with open(os.path.join(folder, name, "vendor")) as f:
                if f.read().strip().lower() != BROADCOM_SDIO_VENDOR:
                    continue
        except OSError:
            continue
        path = os.path.realpath(os.path.join(folder, name))
        while path not in ("/", "") and path.startswith(os.path.realpath(os.path.join(root, "sys"))):
            driver = os.path.join(path, "driver")
            if os.path.islink(driver) and "/bus/platform/drivers/" in os.path.realpath(driver):
                found = (os.path.realpath(driver), os.path.basename(path))
                try:
                    os.makedirs(os.path.join(root, GUARD_DIR.lstrip("/")), exist_ok=True)
                    with open(os.path.join(root, SDIO_HOST_FILE.lstrip("/")), "w") as f:
                        f.write("\n".join(found))
                except OSError:
                    pass
                return found
            path = os.path.dirname(path)
    try:
        with open(os.path.join(root, SDIO_HOST_FILE.lstrip("/"))) as f:
            driver, device = f.read().split("\n")[:2]
            return driver, device
    except (OSError, ValueError):
        return None


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def recovery_step(step, interface=None):
    """Une étape de réparation (root). -> texte de ce qui a été fait."""
    interface = interface or device_state()[0] or "wlan0"
    if step == "radio":
        nmcli("radio", "wifi", "off", check=False, timeout=15)
        time.sleep(2)
        nmcli("radio", "wifi", "on", check=False, timeout=15)
    elif step == "interface":
        _run(["ip", "link", "set", "dev", interface, "down"], timeout=10)
        time.sleep(1)
        _run(["ip", "link", "set", "dev", interface, "up"], timeout=10)
        nmcli("device", "set", interface, "managed", "yes", check=False, timeout=15)
    elif step == "module":
        sdio_host()                         # retenu tant que la puce est encore sur le bus
        _run(["modprobe", "-r", "brcmfmac_wcc"], timeout=20)
        _run(["modprobe", "-r", "brcmfmac"], timeout=20)
        time.sleep(2)
        _run(["modprobe", "brcmfmac"], timeout=20)
    elif step == "sdio":
        host = sdio_host()
        if host is None:
            raise WifiError("hôte SDIO de la puce Wi-Fi introuvable", cause=CAUSE_UNAVAILABLE,
                            detail="aucun périphérique SDIO Broadcom (0x02d0) dans /sys/bus/sdio")
        driver, device = host
        try:
            _write(os.path.join(driver, "unbind"), device)
        except OSError:
            pass                            # déjà détaché
        time.sleep(2)
        _write(os.path.join(driver, "bind"), device)
    else:
        raise WifiError(f"étape inconnue : {step}")
    return STEP_TEXT[step]


def wait_wifi(seconds=25.0):
    """Après une étape : le Wi-Fi revit-il ? -> (état num-wifi, vivant)."""
    end = time.monotonic() + seconds
    state = {}
    while True:
        state = status()
        if state["mode"] in ("client", "point d'accès"):
            return state, True
        if time.monotonic() >= end:
            break
        time.sleep(3)
    report = health()
    return state, not hardware_problem(report) and report.get("etat") is not None


def restart_wifi(steps=RECOVERY_STEPS):
    """Labo > Sans-fil > Redémarrer le Wi-Fi du Pi (et num-wifi
    redemarrer-wifi) : chaque étape jusqu'à ce que le Wi-Fi revive."""
    touch_action_stamp()
    done = []
    for step in steps:
        try:
            done.append(recovery_step(step))
        except (WifiError, OSError, subprocess.TimeoutExpired) as error:
            done.append(f"{STEP_TEXT.get(step, step)} : impossible ({error})")
            continue
        state, alive = wait_wifi()
        if alive:
            write_guard_state({"etat": "ok", "reparation": STEP_TEXT[step], "quand": time.time()})
            result = dict(state)
            result["etape"] = STEP_TEXT[step]
            result["etapes"] = done
            return result
        touch_action_stamp()
    write_guard_state({"etat": "bloque", "conseil": "redemarrer-pi", "quand": time.time()})
    raise WifiError("Wi-Fi du Pi toujours bloqué : redémarrez le Pi (Labo > Sans-fil > Redémarrer le Pi)",
                    cause=CAUSE_UNAVAILABLE, detail=" ; ".join(done))


BLUETOOTH_CUT = "/etc/num-link/bluetooth-coupe"     # num bluetooth arret : éteint exprès


def bluetooth_on(run=None, cut_file=BLUETOOTH_CUT):
    """Rallume l'adaptateur Bluetooth (root ; point 23) : pi-sim n'a pas le
    droit de le faire lui-même (« Authentication Failed » de BlueZ) quand
    l'adaptateur s'est éteint (plantage de la puce, bluetoothd relancé).
    Jamais s'il a été coupé exprès (num bluetooth arret)."""
    run = run or _run
    if os.path.exists(cut_file):
        raise WifiError("Bluetooth coupé exprès (num bluetooth arret) : sudo num bluetooth marche",
                        cause=CAUSE_UNAVAILABLE)
    run(["rfkill", "unblock", "bluetooth"], timeout=10)
    run(["systemctl", "start", "bluetooth"], timeout=20)
    result = run(["bluetoothctl", "power", "on"], timeout=15)
    show = run(["bluetoothctl", "show"], timeout=10)
    powered = "Powered: yes" in (show.stdout or "")
    if not powered:
        raise WifiError("adaptateur Bluetooth toujours éteint", cause=CAUSE_UNAVAILABLE,
                        detail=((result.stdout or "") + (result.stderr or "")).strip()[-300:])
    return {"bluetooth": "allumé"}


SOUND_UNITS = ("bluealsa", "bluealsa-aplay")


def sound(action, run=None):
    """bluealsa : lancé seulement quand un casque sert (il coûte ~1,1 s au
    démarrage et occupe la radio). Le Pi envoie le son (A2DP source) :
    bluealsa-aplay (qui joue le son reçu d'un téléphone) n'est pas lancé,
    seulement arrêté."""
    run = run or _run
    if action == "marche":
        run(["systemctl", "start", "bluealsa"], timeout=20)
    elif action == "arret":
        for unit in SOUND_UNITS:
            run(["systemctl", "stop", unit], timeout=20)
    states = {}
    for unit in SOUND_UNITS:
        result = run(["systemctl", "is-active", unit], timeout=10)
        states[unit] = (result.stdout or "").strip() or "inconnu"
    return {"son": states}


def power(action):
    """redemarrer-pi, eteindre : systemd s'en charge (--no-block : la
    réponse part avant ; num-link envoie son BYE en s'arrêtant)."""
    verb = {"redemarrer-pi": "reboot", "eteindre": "poweroff"}[action]
    result = _run(["systemctl", "--no-block", verb], timeout=15)
    if result.returncode != 0:
        raise WifiError("arrêt refusé par systemd", detail=_last_line(result))
    return {"action": action}


# --- Gardien ---

class WifiGuard:
    """Décide d'une étape de réparation d'après health() (pur, testé).

    decide(santé, mode) -> étape à lancer (RECOVERY_STEPS) ou None.
    mode : celui de status() (client, point d'accès, aucun). Bloqué =
    erreurs du pilote ou interface inutilisable (30 s), ou réseau connu
    visible mais jamais rejoint (2 min), ou plus aucun réseau vu alors que
    des réseaux sont connus (2 min). Une étape par minute, de la plus douce
    à la plus forte ; ensuite redémarrage du Pi conseillé, et le pilote est
    rechargé toutes les 10 min."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.started = clock()
        self.bad_since = None
        self.cause = ""
        self.step = 0
        self.last_action = None
        self.advise_reboot = False

    def reset(self):
        self.bad_since = None
        self.cause = ""
        self.step = 0
        self.last_action = None
        self.advise_reboot = False

    def problem(self, report, mode):
        """(cause, délai avant d'agir) ou None si tout va bien (ou si l'on
        ne peut rien en dire)."""
        if mode in ("client", "point d'accès"):
            return None
        hardware = hardware_problem(report)
        if hardware:
            return hardware, HARDWARE_AFTER_S
        if report.get("radio") is False:
            return None
        if report.get("connus_visibles"):
            return "réseau connu visible, mais jamais rejoint", KNOWN_FAIL_AFTER_S
        return None

    def decide(self, report, mode, user_busy=False):
        now = self._clock()
        if now - self.started < GUARD_GRACE_S:
            return None
        found = self.problem(report, mode)
        if found is None:
            self.reset()
            return None
        cause, delay = found
        if self.bad_since is None:
            self.bad_since = now
        self.cause = cause
        if user_busy or now - self.bad_since < delay:
            return None
        wait = MODULE_RETRY_S if self.advise_reboot else STEP_WAIT_S
        if self.last_action is not None and now - self.last_action < wait:
            return None
        self.last_action = now
        if self.step >= len(RECOVERY_STEPS):
            self.advise_reboot = True
            return "module"
        step = RECOVERY_STEPS[self.step]
        self.step += 1
        return step

    def state(self):
        if self.bad_since is None:
            return {"etat": "ok"}
        result = {"etat": "bloque" if self.last_action is not None else "probleme", "cause": self.cause}
        if self.advise_reboot:
            result["conseil"] = "redemarrer-pi"
        return result


def write_guard_state(state):
    state = dict(state)
    state.setdefault("quand", time.time())
    try:
        os.makedirs(GUARD_DIR, exist_ok=True)
        temporary = GUARD_STATE + ".tmp"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.chmod(temporary, 0o644)
        os.replace(temporary, GUARD_STATE)
    except OSError:
        pass


def guard_state(max_age=300.0):
    """Dernier état écrit par le gardien, s'il est récent ; {} sinon."""
    try:
        with open(GUARD_STATE, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(state, dict) or time.time() - float(state.get("quand", 0)) > max_age:
        return {}
    return state


def watch(period=GUARD_PERIOD_S, guard=None, rounds=None):
    """Service num-wifi-garde : surveille et répare (root)."""
    guard = guard or WifiGuard()
    count = 0
    while rounds is None or count < rounds:
        count += 1
        try:
            mode = status()["mode"]
            report = health() if mode not in ("client", "point d'accès") else {}
            step = guard.decide(report, mode, user_busy=recent_action())
            if step is not None:
                print(f"num-wifi garde : Wi-Fi bloqué ({guard.cause}) : {STEP_TEXT[step]}…", flush=True)
                for line in report.get("erreurs", [])[-3:]:
                    print(f"  noyau : {line}", flush=True)
                try:
                    recovery_step(step)
                except (WifiError, OSError, subprocess.TimeoutExpired) as error:
                    print(f"num-wifi garde : {STEP_TEXT[step]} impossible ({error})", flush=True)
                if guard.advise_reboot:
                    print("num-wifi garde : toujours bloqué ; redémarrer le Pi est conseillé "
                          "(Labo > Sans-fil > Redémarrer le Pi)", flush=True)
            write_guard_state(guard.state())
        except WifiError as error:
            print(f"num-wifi garde : {error} ({error.detail or ''})", flush=True)
        time.sleep(period)


# --- Historique des incidents (point 23) ---

INCIDENT_MERGE_S = 90       # incidents de même cause rapprochés : une seule ligne
CAUSE_ROAM = "bascule de point d'accès"
CAUSE_ROLE = "rôle (point d'accès lancé)"
CAUSE_SCAN = "recherche refusée (point d'accès actif)"
CAUSE_CHIP = "puce bloquée"
CAUSE_REJECT = "association refusée"
CAUSE_KEY = "mot de passe refusé"
_MAC = r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}"
_LINE_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")
_PATTERNS = [
    (re.compile(r"reason=WRONG_KEY|4-Way Handshake failed"), CAUSE_KEY),
    (re.compile(r"Activation: starting connection '" + AP_CONNECTION + "'"), CAUSE_ROLE),
    (re.compile(r"CTRL-EVENT-ASSOC-REJECT"), CAUSE_REJECT),
    (re.compile(r"Reject scan trigger|brcmf_escan_timeout|Failed to initiate AP scan"), CAUSE_SCAN),
    # Vraies pannes de la puce seulement : « err:-52 », « txcap_blob »,
    # « power save » et « vndr ie set error » sont du bruit ordinaire.
    (re.compile(r"brcmf.*(?:\(-110\)|err[=:] ?-110|bus is down|firmware has halted|Firmware trap"
                r"|rxctl: resumed on timeout|sdio\w*: .*(?:failed|error))"), CAUSE_CHIP),
]
_AP_STARTED = re.compile(r"AP-ENABLED|Activation: starting connection '" + AP_CONNECTION + "'")
_OWN_AP = "\0point-d-acces"      # ssid fictif : le Pi héberge, ses BSSID ne sont pas des bascules


def _stamp(line):
    """Heure d'une ligne de journalctl -o short-iso (2026-12-14T08:16:10+0100)."""
    match = _LINE_TIME.match(line)
    if not match:
        return None
    try:
        return time.mktime(time.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def summarize_incidents(lines, own_name=None):
    """Incidents Wi-Fi d'un journal (journalctl -o short-iso), pur :
    [{date, cause, detail, nombre, reparation}], triés par date. Bascule =
    changement de BSSID sur le même réseau (« demandé par la box » après un
    « WNM: Disassociation Imminent »), jamais sur le réseau du Pi lui-même ;
    réparations du gardien rattachées à l'incident en cours."""
    incidents = []
    ssid = None
    bssid = {}                      # ssid -> dernier point d'accès
    box_request = None              # heure du dernier « WNM: Disassociation Imminent »
    last = {}                       # cause -> incident (fusion)

    def add(when, cause, detail):
        previous = last.get(cause)
        same = previous is not None and (previous["detail"] == detail or cause == CAUSE_ROAM)
        if same and when is not None and previous["_t"] is not None \
                and when - previous["_t"] <= INCIDENT_MERGE_S:
            previous["nombre"] += 1
            previous["_t"] = when
            if cause == CAUSE_ROAM and "box" in detail and "box" not in previous["detail"]:
                previous["detail"] = detail
            return previous
        incident = {"date": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)) if when else "?",
                    "cause": cause, "detail": detail, "nombre": 1, "reparation": "", "_t": when, "_t0": when or 0}
        incidents.append(incident)
        last[cause] = incident
        return incident

    for line in lines:
        when = _stamp(line)
        if _AP_STARTED.search(line):
            ssid = _OWN_AP
        temp = re.search(r'ssid="([^"]*)"', line)
        if temp:
            ssid = temp.group(1)
        trying = re.search(r"Trying to associate with " + _MAC + r" \(SSID='([^']*)'", line)
        if trying:
            ssid = trying.group(1)
            continue
        connected = re.search(r'Connected to wireless network "([^"]*)"', line)
        if connected:
            ssid = connected.group(1)
            continue
        joined = re.search(r"CTRL-EVENT-CONNECTED - Connection to (" + _MAC + ")", line)
        if joined:
            new = joined.group(1).lower()
            old = bssid.get(ssid)
            if ssid and old and old != new and ssid not in (own_name, _OWN_AP):
                asked = box_request is not None and when is not None and when - box_request <= 30
                add(when, CAUSE_ROAM, f"« {ssid} » : {old} -> {new}" + (" (demandé par la box)" if asked else ""))
            if ssid:
                bssid[ssid] = new
            continue
        if "num-wifi garde" in line and ("…" in line or "impossible" in line or "conseillé" in line):
            repair = line.split("num-wifi garde : ", 1)[-1].strip()
            target = incidents[-1] if incidents else add(when, CAUSE_CHIP, "")
            target["reparation"] = (target["reparation"] + " ; " if target["reparation"] else "") + repair
            continue
        if "WNM: Disassociation Imminent" in line:
            box_request = when
            continue
        for pattern, cause in _PATTERNS:
            if pattern.search(line):
                detail = ""
                if cause == CAUSE_KEY:
                    detail = f"« {ssid} »" if ssid else ""
                elif cause == CAUSE_REJECT:
                    code = re.search(r"status_code=(\d+)", line)
                    detail = f"code {code.group(1)}" if code else ""
                add(when, cause, detail)
                break
    incidents.sort(key=lambda incident: incident["_t0"])
    for incident in incidents:
        incident.pop("_t", None)
        incident.pop("_t0", None)
    return incidents


NUM_WIFI_COMMAND = "/usr/local/sbin/num-wifi"
HISTORY_UNITS = ("NetworkManager", "wpa_supplicant", "num-wifi-garde", "num-link")
_JOURNAL_DENIED = ("not seeing messages from other users", "insufficient permissions",
                   "No journal files were opened")


def journal_lines(days):
    """Lignes (short-iso) du journal persistant sur days jours, tous les
    démarrages : noyau (brcmfmac) et services Wi-Fi. Deux requêtes fusionnées
    par heure : « -k » impliquait « -b » (ce démarrage seulement), d'où un
    historique vide après un redémarrage. (lignes, lisible) : lisible faux
    si l'utilisateur ne voit pas le journal du système."""
    since = f"-{max(1, int(days))}d"
    base = ["journalctl", "-o", "short-iso", "--no-pager", "--since", since]
    kernel = _run(base + ["_TRANSPORT=kernel"], timeout=60)
    units = _run(base + [arg for unit in HISTORY_UNITS for arg in ("-u", unit)], timeout=60)
    lines = []
    for out in (kernel, units):
        lines += [line for line in out.stdout.splitlines() if _LINE_TIME.match(line)]
    stderr = (kernel.stderr or "") + (units.stderr or "")
    readable = not any(text in stderr for text in _JOURNAL_DENIED)
    lines.sort(key=lambda line: _LINE_TIME.match(line).group(1))      # stable : l'ordre d'une même seconde reste
    return lines, readable


def history(days=7):
    lines, readable = journal_lines(days)
    if not readable and os.geteuid() != 0:
        # Journal du système illisible sans droits : num-wifi relancé en root (sudoers de num-link)
        out = _run(["sudo", "-n", NUM_WIFI_COMMAND, "--json", "historique", "--jours", str(int(days))], timeout=120)
        try:
            result = json.loads(out.stdout or "{}")
        except ValueError:
            result = {}
        if isinstance(result, dict) and "incidents" in result:
            return result
        raise WifiError("journal du système illisible : sudo num-wifi historique")
    return {"jours": days, "incidents": summarize_incidents(lines, own_name=unique_name()),
            "lignes_lues": len(lines)}


# --- Point d'accès fixé (point 21 : la Livebox faisait basculer le Pi) ---

def current_bssid():
    out = nmcli("-t", "-f", "ACTIVE,BSSID", "device", "wifi", "list", "--rescan", "no", check=False)
    for line in out.splitlines():
        fields = split_terse(line)
        if len(fields) >= 2 and fields[0] == "yes":
            return ":".join(fields[1:]).lower()
    return None


def pin_bssid(ssid, bssid=None):
    """Fixe le point d'accès (BSSID) d'un réseau connu : NetworkManager ne
    suit plus les demandes de bascule (WNM) de la box. Sans bssid : celui
    auquel le Pi est relié maintenant."""
    touch_action_stamp()
    profiles = [p for p in wifi_profiles() if p["ssid"] == ssid]
    if not profiles:
        raise WifiError(f"« {ssid} » n'est pas mémorisé")
    if bssid is None:
        active = [p for p in profiles if p["interface"]]
        if not active:
            raise WifiError(f"« {ssid} » n'est pas le réseau actuel : donner le BSSID (num-wifi scan --bornes)")
        bssid = current_bssid()
        if not bssid:
            raise WifiError("point d'accès actuel inconnu : donner le BSSID")
    if not re.fullmatch(_MAC, bssid):
        raise WifiError(f"BSSID « {bssid} » invalide (forme aa:bb:cc:dd:ee:ff)")
    for profile in profiles:
        nmcli("connection", "modify", "uuid", profile["uuid"], "802-11-wireless.bssid", bssid.lower())
    return {"reseau": ssid, "borne": bssid.lower()}


def unpin_bssid(ssid):
    touch_action_stamp()
    profiles = [p for p in wifi_profiles() if p["ssid"] == ssid]
    if not profiles:
        raise WifiError(f"« {ssid} » n'est pas mémorisé")
    for profile in profiles:
        nmcli("connection", "modify", "uuid", profile["uuid"], "802-11-wireless.bssid", "")
    return {"reseau": ssid, "borne": None}


# --- Commandes ---

def wifi_connections():
    return [(name, ident, device) for name, ident, kind, device in
            parse_connections(nmcli("-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show"))
            if kind == "802-11-wireless"]


def own_uuids(directory=None) -> set:
    """UUID des profils écrits par num-wifi (keyfile_path : fichiers
    num-*.nmconnection). Les seuls que num-wifi supprime de lui-même : un
    profil créé par l'utilisateur, Raspberry Pi Imager ou nmcli n'est
    jamais touché (sauf « num-wifi oublier », demandé exprès)."""
    directory = directory or CONNECTIONS_DIR
    found = set()
    try:
        names = os.listdir(directory)
    except OSError:
        return found
    for name in names:
        if not (name.startswith("num-") and name.endswith(".nmconnection")):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8", errors="replace") as file:
                text = file.read()
        except OSError:
            continue
        match = re.search(r"^uuid=(\S+)\s*$", text, re.M)
        if match:
            found.add(match.group(1))
    return found


def wifi_profiles():
    """Profils Wi-Fi client enregistrés (mode infrastructure), avec leur
    SSID : le nom d'un profil n'est pas toujours celui du réseau (Raspberry
    Pi Imager crée « preconfigured »). [{nom, uuid, interface, ssid, num}] ;
    num : profil écrit par num-wifi."""
    own = own_uuids()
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
                         "ssid": values.get("802-11-wireless.ssid") or name, "num": ident in own})
    return profiles


def dedupe_profiles(ssid=None):
    """Doublons de num-wifi lui-même (journal du 14 décembre : trois profils
    NUM-061C, un par saisie du mot de passe) : pour un SSID, garde le profil
    actif, sinon le dernier créé par num-wifi, et supprime les autres
    profils de num-wifi. Un profil de l'utilisateur n'est jamais supprimé
    (15 décembre : un réseau enregistré avait disparu). Aucune limite au
    nombre de réseaux. ssid : ce réseau seulement. -> [{ssid, uuid}]."""
    groups = {}
    for profile in wifi_profiles():
        if ssid is None or profile["ssid"] == ssid:
            groups.setdefault(profile["ssid"], []).append(profile)
    removed = []
    for name, profiles in groups.items():
        own = [p for p in profiles if p.get("num")]
        if len(profiles) < 2 or not own:
            continue
        active = [p for p in profiles if p["interface"]]
        keep = active[0] if active else own[-1]
        for profile in own:
            if profile is not keep:
                nmcli("connection", "delete", "uuid", profile["uuid"], check=False)
                removed.append({"ssid": name, "uuid": profile["uuid"]})
    return removed


def visible_security(ssid):
    """Sécurité annoncée par le réseau ssid au dernier scan ("" : ouvert),
    ou None s'il n'est pas visible."""
    for network in parse_scan(nmcli("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                                    "--rescan", "no", check=False)):
        if network["ssid"] == ssid:
            return network["securite"]
    return None


def hosting():
    """Vrai si le point d'accès NUM-xxxx est actif sur l'interface Wi-Fi."""
    try:
        interface = wifi_interface()
    except WifiError:
        return False
    return any(name == AP_CONNECTION and device == interface for name, _, device in wifi_connections())


def scan(bornes=False):
    """Réseaux visibles (bornes=True : avec leurs points d'accès, BSSID).
    En point d'accès, la puce (CYW43436) refuse de
    chercher (« Reject scan trigger since one is already pending »,
    brcmf_escan_timeout, journal du 14 décembre) : on le dit une fois au lieu
    de relancer des recherches qui échouent en boucle."""
    if hosting():
        raise WifiError(HOSTING_TEXT, cause=CAUSE_HOSTING)
    try:
        nmcli("device", "wifi", "rescan", check=False, timeout=15)
        time.sleep(2)
    except WifiError:
        pass
    networks = parse_scan(nmcli("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"))
    known_ssids = {profile["ssid"] for profile in wifi_profiles()}
    for network in networks:
        network["connu"] = network["ssid"] in known_ssids
    if bornes:
        detail = parse_bssids(nmcli("-t", "-f", "IN-USE,BSSID,SSID,SIGNAL,CHAN", "device", "wifi", "list",
                                    "--rescan", "no"))
        for network in networks:
            network["bornes"] = detail.get(network["ssid"], [])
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
    touch_action_stamp()
    dedupe_profiles(ssid)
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
        cause, text = classify_failure(details[-1], ssid)
        if cause != CAUSE_PASSWORD:
            # Puce bloquée ou réseau absent : redemander le mot de passe
            # serait faux (incident des AirPods : « mot de passe » affiché)
            raise WifiError(text, cause=cause, detail=details[-1])
        raise PasswordNeeded(f"« {ssid} » : le mot de passe enregistré sur le Pi est refusé, le retaper",
                             detail=details[-1])
    if not password:
        security = visible_security(ssid)
        if security:
            raise PasswordNeeded(f"« {ssid} » : mot de passe demandé")
        if security is None:
            report = health()
            if hardware_problem(report):
                raise WifiError(UNAVAILABLE_TEXT, cause=CAUSE_UNAVAILABLE, detail=hardware_problem(report))
            raise WifiError(f"Réseau « {ssid} » introuvable (hors de portée ?)", cause=CAUSE_NOT_FOUND)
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
        cause, text = classify_failure(detail, ssid)
        raise WifiError(text, cause=cause, detail=detail)
    # Les anciens profils de num-wifi pour ce réseau sont remplacés par celui
    # qui vient de marcher (relu, pas la liste du début) ; ceux de
    # l'utilisateur restent
    for profile in wifi_profiles():
        if profile["ssid"] == ssid and profile["uuid"] != ident and profile.get("num"):
            nmcli("connection", "delete", "uuid", profile["uuid"], check=False)
    result = status()
    result["profil"] = "nouveau"
    return result


def known():
    if os.geteuid() == 0:                   # supprimer un profil demande root
        dedupe_profiles()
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


def create(keep=True):
    """Point d'accès NUM-xxxx (WPA2-PSK CCMP, PMF coupée, canal fixe),
    toujours le même mot de passe (un camarade qui l'a déjà rejoint s'y
    reconnecte sans rien retaper) ; keep=False seulement sur demande
    explicite (« Changer le mot de passe du réseau »).
    adresse 10.42.0.1 ; NetworkManager donne les adresses aux clients. mDNS
    (avahi) y répond : le Mac (pisim pair) et un autre Pi trouvent le Pi
    sans réglage. Le profil garde son UUID d'une création à l'autre et ses
    réglages sont toujours réécrits ici."""
    touch_action_stamp()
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


def set_ap_password(password):
    """Mot de passe choisi pour le réseau NUM-xxxx (Labo > Connexions >
    Module > Changer le mot de passe du réseau) : gardé, et appliqué tout de
    suite si le réseau est allumé (les appareils déjà reliés devront le
    retaper). « creer » le reprend ensuite toujours."""
    check_password(password)
    touch_action_stamp()
    write_secret_file(SECRET_FILE, password)
    if _status().get("mode") == "point d'accès":
        result = create(keep=True)
        result["applique"] = True
        return result
    return {"enregistre": True, "reseau": unique_name(), "applique": False}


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
    touch_action_stamp()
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
    result = _status()
    guard = guard_state()
    if guard.get("etat") in ("probleme", "bloque") and result["mode"] not in ("client", "point d'accès"):
        result["garde"] = guard
    return result


def _status():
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
    result = {"mode": "client", "nom": name, "reseau": connection, "adresse": ips[0] if ips else None,
              "signal": signal, "interface": interface, "borne": current_bssid()}
    for profile in wifi_profiles():
        if profile["interface"] == interface:
            pinned = nmcli("-g", "802-11-wireless.bssid", "connection", "show", "uuid", profile["uuid"],
                           check=False).strip().replace("\\", "").lower()
            if pinned:
                result["borne_fixee"] = pinned
    return result


MODULE_SSID = re.compile(r"^NUM-[0-9A-F]{4}$")
AUTO_JITTER_S = 8.0       # deux Pi allumés ensemble ne créent pas leur réseau au même instant


def choose_role(own_name, networks, known_ssids):
    """Rôle au démarrage sans réseau connu joint (point 12), pur : un seul
    module héberge, l'autre le rejoint. networks : scan [{ssid, signal}] ;
    known_ssids : réseaux dont le Pi a un profil.
    -> ("rejoindre", ssid) : le réseau d'un autre module, déjà connu (le
       plus fort), plutôt que d'en créer un second ;
       ("attendre", ssid) : un réseau connu (box…) est visible : il va être
       joint, ne pas le quitter pour un point d'accès ;
       ("heberger", None) sinon."""
    visible = [n for n in networks if n.get("ssid") and n["ssid"] != own_name]
    modules = sorted((n for n in visible if MODULE_SSID.match(n["ssid"]) and n["ssid"] in known_ssids),
                     key=lambda n: -(n.get("signal") or 0))
    if modules:
        return "rejoindre", modules[0]["ssid"]
    for n in visible:
        if n["ssid"] in known_ssids:
            return "attendre", n["ssid"]
    return "heberger", None


def auto(wait_s=45, sleep=time.sleep, jitter=None):
    """Au démarrage (service num-wifi-secours) : point d'accès si aucun
    réseau connu n'est joint en wait_s secondes. Jamais pendant une liaison
    entre modules ni une action de l'utilisateur (« num-wifi occupe »,
    connecter, créer : journal du 14 décembre, le Pi quittait NUM-061C 11 s
    après l'avoir rejoint pour lancer son propre réseau) ; un réseau de
    module déjà connu est rejoint au lieu d'en créer un second."""
    try:
        dedupe_profiles()
    except WifiError:
        pass
    end = time.monotonic() + wait_s
    while True:
        state = status()
        if state["mode"] in ("client", "point d'accès"):
            return {"mode": state["mode"], "reseau": state.get("reseau"), "secours": False}
        if time.monotonic() >= end:
            break
        sleep(3)
    if recent_action():
        return {"mode": state["mode"], "secours": False, "raison": "liaison ou action en cours"}
    sleep(random.uniform(0, AUTO_JITTER_S) if jitter is None else jitter)
    try:
        networks = scan()
    except WifiError:
        networks = []
    known_ssids = {p["ssid"] for p in wifi_profiles()}
    role, ssid = choose_role(unique_name(), networks, known_ssids)
    if role == "rejoindre":
        try:
            result = connect(ssid, "")
            result["secours"] = False
            result["role"] = "invité"
            return result
        except WifiError:
            pass
    elif role == "attendre":
        state = status()
        if state["mode"] == "client":
            return {"mode": "client", "reseau": state["reseau"], "secours": False}
    if recent_action() or status()["mode"] in ("client", "point d'accès"):
        return {"mode": status()["mode"], "secours": False, "raison": "réseau rejoint pendant la recherche"}
    result = create(keep=True)
    result["secours"] = True
    result["role"] = "hôte"
    return result


# --- Affichage ---

def show(command, result):
    if command == "scan":
        if not result:
            print("aucun réseau visible")
        for n in result:
            marks = ("  (connecté)" if n["actif"] else "") + ("  (mémorisé)" if n.get("connu") else "")
            print(f"{n['signal']:3d} %  {n['ssid']}  [{n['securite'] or 'ouvert'}]{marks}")
            for b in n.get("bornes", []):
                print(f"         borne {b['borne']}  {b['signal']:3d} %  canal {b['canal']}"
                      + ("  (actuelle)" if b["actif"] else ""))
    elif command in ("etat", "connecter"):
        if result.get("profil") == "enregistré":
            print("profil enregistré utilisé (aucun mot de passe demandé)")
        if result["mode"] == "client":
            print(f"client du réseau « {result['reseau']} », adresse {result.get('adresse') or '?'}"
                  + (f", signal {result['signal']} %" if result.get("signal") is not None else ""))
            if result.get("borne"):
                print(f"point d'accès (borne) {result['borne']}"
                      + ("  (fixé)" if result.get("borne_fixee") == result["borne"] else "")
                      + (f"  ; fixé sur {result['borne_fixee']}" if result.get("borne_fixee")
                         and result.get("borne_fixee") != result["borne"] else ""))
        elif result["mode"] == "point d'accès":
            clients = result.get("clients")
            print(f"point d'accès « {result['reseau']} », adresse {result['adresse']}"
                  + (f", {clients} appareil(s) connecté(s)" if clients is not None else ""))
            print("mot de passe : sudo cat " + SECRET_FILE)
        else:
            print("aucun réseau Wi-Fi" + (f" ({result['erreur']})" if result.get("erreur") else ""))
        print(f"nom du Pi : {result['nom']} ({hostname_for(result['nom'])}.local)")
    elif command == "mot-de-passe-reseau":
        print(f"mot de passe du réseau « {result.get('reseau')} » enregistré"
              + (" et appliqué : les appareils reliés doivent le retaper" if result.get("applique")
                 else " : il servira au prochain « num-wifi creer »"))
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
    elif command == "historique":
        incidents = result.get("incidents") or []
        if not incidents:
            print(f"aucun incident Wi-Fi depuis {result['jours']} jour(s)")
        for i in incidents:
            count = f" (x{i['nombre']})" if i["nombre"] > 1 else ""
            line = f"{i['date']}  {i['cause']}{count}"
            if i["detail"]:
                line += f" : {i['detail']}"
            print(line)
            if i["reparation"]:
                print(f"    réparation : {i['reparation']}")
    elif command in ("fixer-borne", "liberer-borne"):
        if result.get("borne"):
            print(f"« {result['reseau']} » : point d'accès fixé sur {result['borne']} (bascules de la box ignorées)")
        else:
            print(f"« {result['reseau']} » : point d'accès libre (le Pi suit de nouveau la box)")
    elif command == "nettoyer":
        gone = result.get("supprimes") or []
        if not gone:
            print("aucun doublon : un seul profil par réseau")
        for entry in gone:
            print(f"profil en double supprimé : « {entry['ssid']} » ({entry['uuid'][:8]})")
    elif command == "oublier":
        print(f"« {result['oublie']} » oublié")
    elif command == "nom":
        print(result["nom"])
    elif command == "sante":
        print(f"interface : {result.get('interface') or 'aucune'} ({result.get('etat') or '?'}), radio "
              + {True: "allumée", False: "coupée", None: "?"}[result.get("radio")])
        print(f"réseaux vus : {'?' if result.get('reseaux') is None else result['reseaux']}, "
              f"connus : {result.get('connus', 0)}"
              + (f" (visibles : {', '.join(result['connus_visibles'])})" if result.get("connus_visibles") else ""))
        for line in result.get("erreurs") or []:
            print(f"pilote : {line}")
        problem = hardware_problem(result)
        print("Wi-Fi : " + (f"en panne ({problem}) : sudo num-wifi redemarrer-wifi" if problem else "matériel OK"))
        guard = result.get("garde") or {}
        if guard:
            print(f"gardien : {guard.get('etat')}" + (f", {guard['cause']}" if guard.get("cause") else "")
                  + (", redémarrage du Pi conseillé" if guard.get("conseil") else ""))
    elif command == "redemarrer-wifi":
        print(f"Wi-Fi revenu après : {result['etape']}")
        show("etat", result)
    elif command in ("redemarrer-pi", "eteindre"):
        print("le Pi redémarre" if command == "redemarrer-pi" else "le Pi s'éteint")
    elif command == "bluetooth-allumer":
        print("Bluetooth : adaptateur allumé")
    elif command == "son":
        for unit, state in result["son"].items():
            print(f"{unit} : {state}")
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
    scan_parser = sub.add_parser("scan", help="réseaux visibles")
    scan_parser.add_argument("--bornes", action="store_true", help="avec les points d'accès (BSSID) de chaque réseau")
    connecting = sub.add_parser("connecter", help="rejoindre un réseau (mot de passe demandé)")
    connecting.add_argument("ssid")
    connecting.add_argument("--stdin", action="store_true", help="mot de passe sur l'entrée standard")
    forgetting = sub.add_parser("oublier", help="retirer un réseau mémorisé")
    forgetting.add_argument("ssid")
    creating = sub.add_parser("creer", help="réseau NUM-xxxx du Pi")
    creating.add_argument("--nouveau-mot-de-passe", action="store_true", dest="nouveau",
                          help="changer le mot de passe du réseau (sinon toujours le même)")
    creating.add_argument("--garder", action="store_true", help=argparse.SUPPRESS)   # ancien, sans effet
    ap_password_parser = sub.add_parser("mot-de-passe-reseau",
                                        help="choisir le mot de passe du réseau NUM-xxxx (lu sur l'entrée standard)")
    ap_password_parser.add_argument("--stdin", action="store_true", help="mot de passe sur l'entrée standard")
    sub.add_parser("arreter", help="couper le réseau du Pi")
    sub.add_parser("etat", help="mode, réseau, adresse")
    sub.add_parser("connus", help="réseaux mémorisés")
    sub.add_parser("nettoyer", help="un seul profil par réseau : supprime les doublons")
    hist = sub.add_parser("historique", help="incidents Wi-Fi des derniers jours (cause, réparation)")
    hist.add_argument("--jours", type=int, default=7)
    pin = sub.add_parser("fixer-borne", help="fixer le point d'accès d'un réseau connu (ignore les bascules de la box)")
    pin.add_argument("ssid")
    pin.add_argument("bssid", nargs="?")
    unpin = sub.add_parser("liberer-borne", help="ne plus fixer le point d'accès de ce réseau")
    unpin.add_argument("ssid")
    sub.add_parser("occupe", help="liaison entre modules en cours : ni gardien ni point d'accès de secours (2 min)")
    sub.add_parser("nom", help="nom unique du Pi")
    sub.add_parser("diagnostic", help="point d'accès : pays, canal, sécurité, journal")
    sub.add_parser("sante", help="interface, radio, erreurs du pilote, réseaux vus")
    sub.add_parser("redemarrer-wifi", help="Wi-Fi bloqué : radio, interface, pilote, bus SDIO")
    watching = sub.add_parser("surveiller", help="gardien : répare seul un Wi-Fi bloqué (service num-wifi-garde)")
    watching.add_argument("--periode", type=float, default=GUARD_PERIOD_S)
    sub.add_parser("redemarrer-pi", help="redémarre le Pi")
    sub.add_parser("eteindre", help="éteint le Pi")
    sub.add_parser("bluetooth-allumer", help="rallume l'adaptateur Bluetooth (pi-sim, après un plantage)")
    sound = sub.add_parser("son", help="bluealsa (son Bluetooth) : marche, arret, etat")
    sound.add_argument("action", choices=["marche", "arret", "etat"])
    starting = sub.add_parser("auto", help="au démarrage : point d'accès si aucun réseau connu")
    starting.add_argument("--attente", type=float, default=float(os.environ.get("ATTENTE", "45")))
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "son" and args.action == "etat":
            pass
        elif args.command not in ("nom", "etat", "scan", "connus", "sante", "historique") and os.geteuid() != 0:
            raise WifiError("à lancer avec sudo (sudo num-wifi " + args.command + " …)")
        if args.command == "scan":
            result = scan(bornes=args.bornes)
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
            result = create(keep=not args.nouveau)
        elif args.command == "mot-de-passe-reseau":
            result = set_ap_password(read_password(args.stdin))
        elif args.command == "arreter":
            result = stop()
        elif args.command == "etat":
            result = status()
        elif args.command == "nom":
            result = {"nom": unique_name()}
        elif args.command == "connus":
            result = known()
        elif args.command == "historique":
            result = history(args.jours)
        elif args.command == "fixer-borne":
            result = pin_bssid(args.ssid, args.bssid)
        elif args.command == "liberer-borne":
            result = unpin_bssid(args.ssid)
        elif args.command == "occupe":
            touch_action_stamp()
            result = {"occupe": True}
        elif args.command == "nettoyer":
            result = {"supprimes": dedupe_profiles()}
        elif args.command == "diagnostic":
            result = diagnostic()
        elif args.command == "sante":
            result = health()
            result["garde"] = guard_state()
        elif args.command == "redemarrer-wifi":
            result = restart_wifi()
        elif args.command == "surveiller":
            watch(args.periode)
            return 0
        elif args.command in ("redemarrer-pi", "eteindre"):
            result = power(args.command)
        elif args.command == "son":
            result = sound(args.action)
        elif args.command == "bluetooth-allumer":
            result = bluetooth_on()
        else:
            result = auto(args.attente)
    except WifiError as error:
        if args.json:
            answer = {"erreur": str(error)}
            if isinstance(error, PasswordNeeded):
                answer["mot_de_passe_requis"] = True
            if error.cause:
                answer["cause"] = error.cause
            if error.detail:
                answer["detail"] = error.detail       # journal de pi-sim, jamais l'écran
            print(json.dumps(answer, ensure_ascii=False))
        else:
            print(f"num-wifi : {error}" + (f" ({error.detail})" if error.detail else ""), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        show(args.command, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
