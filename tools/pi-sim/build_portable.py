"""Fabrique pi-sim portable pour Windows 10/11 x64 (clé USB, sans
installation ni droits administrateur).

À lancer sous Windows, depuis la racine du dépôt :

    py tools\\pi-sim\\build_portable.py                    (dist\\NUM-Link-Portable)
    py tools\\pi-sim\\build_portable.py E:\\NUM-Link-Portable

Bibliothèque standard seulement. Le script :
- télécharge le Python embarquable officiel de python.org (x64) et vérifie
  son empreinte SHA-256, puis règle son fichier ._pth ;
- télécharge les roues Windows (pip download --platform win_amd64
  --only-binary=:all:) de pyusb, libusb-package, lz4, Pillow et av, et les
  extrait dans python\\Lib\\site-packages ;
- copie pisim\\ et samples\\, crée videos\\ et les lanceurs .bat ;
- affiche la taille finale.

Dossier produit :
    NUM-Link-Portable\\
      python\\            Python embarqué et bibliothèques
      pisim\\  samples\\  videos\\ (vos films ; jamais effacé)
      pisim.bat  Console.bat  Discussion.bat  Videos.bat  LISEZMOI.txt

Refaire le dossier au même endroit remplace tout sauf videos\\. Un dossier
non vide qui n'a pas été fait par ce script n'est jamais touché.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DEFAULT_DEST = os.path.join(REPO, "dist", "NUM-Link-Portable")

# Version testée, et son empreinte publiée par python.org
# (https://www.python.org/api/v2/downloads/release_file/?release=1171)
PYTHON_VERSION = "3.14.10"
PINNED_SHA256 = {
    "3.14.10": "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159",
}
EMBED_URL = "https://www.python.org/ftp/python/{v}/python-{v}-embed-amd64.zip"
API = "https://www.python.org/api/v2/downloads/"

EXTRA_PACKAGES = ["av"]             # facultatif dans requirements.txt, voulu ici
SKIPPED_PACKAGES = {"pytest"}
MARKER = "LISEZMOI.txt"
KEPT = {"videos"}                   # jamais effacé en refaisant le dossier


def log(text):
    print(text, flush=True)


class BuildError(Exception):
    pass


# --- Python embarquable ------------------------------------------------------

def fetch(url, path):
    request = urllib.request.Request(url, headers={"User-Agent": "build_portable"})
    with urllib.request.urlopen(request, timeout=60) as response, open(path, "wb") as out:
        shutil.copyfileobj(response, out, 1 << 20)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def published_sha256(version):
    """Empreinte de l'archive embarquable x64 publiée par python.org."""
    def get(path):
        request = urllib.request.Request(API + path, headers={"User-Agent": "build_portable"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    releases = get("release/?name=Python%20" + version)
    if not releases:
        raise BuildError(f"Python {version} inconnu de python.org")
    release_id = releases[0]["resource_uri"].rstrip("/").rsplit("/", 1)[-1]
    wanted = EMBED_URL.format(v=version)
    for entry in get("release_file/?release=" + release_id):
        if entry.get("url") == wanted and entry.get("sha256_sum"):
            return entry["sha256_sum"].lower()
    raise BuildError(f"pas d'archive embarquable x64 publiée pour Python {version}")


def expected_sha256(version):
    if version in PINNED_SHA256:
        return PINNED_SHA256[version]
    log(f"empreinte de Python {version} demandée à python.org")
    return published_sha256(version)


def install_python(version, folder, work):
    archive = os.path.join(work, f"python-{version}-embed-amd64.zip")
    url = EMBED_URL.format(v=version)
    log(f"téléchargement de {url}")
    fetch(url, archive)
    expected = expected_sha256(version)
    actual = sha256_of(archive)
    if actual != expected:
        raise BuildError(f"empreinte SHA-256 fausse pour {url}\n  attendue {expected}\n  obtenue  {actual}")
    log(f"empreinte SHA-256 vérifiée ({actual[:16]}…)")
    with zipfile.ZipFile(archive) as z:
        z.extractall(folder)
    configure_pth(folder)


def configure_pth(folder):
    """Le ._pth remplace sys.path : la bibliothèque standard (pythonXY.zip),
    python\\, ses bibliothèques, et le dossier parent pour pisim. Il isole
    aussi des Python installés sur le PC (PYTHONPATH et site utilisateur
    ignorés)."""
    names = [n for n in os.listdir(folder) if n.endswith("._pth")]
    if len(names) != 1:
        raise BuildError(f"fichier ._pth introuvable dans {folder}")
    path = os.path.join(folder, names[0])
    with open(path, encoding="utf-8") as f:
        original = f.read().splitlines()
    stdlib = [line for line in original if line.strip().endswith(".zip")]
    lines = stdlib + [".", "Lib\\site-packages", "..", "", "import site"]
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")
    os.makedirs(os.path.join(folder, "Lib", "site-packages"), exist_ok=True)
    return path


# --- Roues --------------------------------------------------------------------

def packages_from_requirements(path):
    packages = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            name = line
            for sep in "<>=!~;[ ":
                name = name.split(sep, 1)[0]
            if name.lower() not in SKIPPED_PACKAGES:
                packages.append(line)
    for extra in EXTRA_PACKAGES:
        if extra.lower() not in {p.lower() for p in packages}:
            packages.append(extra)
    return packages


def pip_download_command(packages, version, dest):
    major_minor = ".".join(version.split(".")[:2])
    tag = "cp" + major_minor.replace(".", "")
    return [sys.executable, "-m", "pip", "download", "--disable-pip-version-check",
            "--only-binary=:all:", "--platform", "win_amd64",
            "--python-version", major_minor, "--implementation", "cp",
            "--abi", tag, "--abi", "abi3", "--abi", "none",
            "-d", dest] + packages


def download_wheels(packages, version, work):
    dest = os.path.join(work, "wheels")
    os.makedirs(dest, exist_ok=True)
    log("roues Windows : " + ", ".join(packages))
    command = pip_download_command(packages, version, dest)
    if subprocess.run(command).returncode != 0:
        raise BuildError("pip download a échoué (pip absent ? essayer : py -m ensurepip --user)")
    wheels = sorted(os.path.join(dest, n) for n in os.listdir(dest) if n.endswith(".whl"))
    if not wheels:
        raise BuildError("aucune roue téléchargée")
    return wheels


def extract_wheel(wheel, site_packages):
    """Comme pip install, sans pip : le contenu de la roue va dans
    site-packages ; nom.data/purelib et platlib aussi, le reste (scripts,
    en-têtes) est ignoré."""
    with zipfile.ZipFile(wheel) as z:
        for info in z.infolist():
            name = info.filename
            parts = name.split("/")
            if any(p in ("..", "") for p in parts[:-1]) or name.startswith("/") or ":" in parts[0]:
                raise BuildError(f"chemin suspect dans {os.path.basename(wheel)} : {name}")
            if parts[0].endswith(".data"):
                if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                    continue
                parts = parts[2:]
            if info.is_dir() or not parts[-1]:
                continue
            target = os.path.join(site_packages, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


# --- Dossier portable ---------------------------------------------------------

def prepare_destination(dest):
    """Dossier absent ou vide : on le crée. Déjà fait par ce script (MARKER) :
    on enlève tout sauf videos\\. Autre chose : on refuse."""
    if os.path.isdir(dest) and os.listdir(dest):
        if not os.path.isfile(os.path.join(dest, MARKER)):
            raise BuildError(f"{dest} n'est pas vide et n'a pas été fait par ce script : "
                             "choisir un autre dossier")
        log(f"{dest} existe déjà : remplacé, sauf videos\\")
        for name in os.listdir(dest):
            if name in KEPT:
                continue
            path = os.path.join(dest, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
    elif os.path.exists(dest) and not os.path.isdir(dest):
        raise BuildError(f"{dest} est un fichier")
    os.makedirs(dest, exist_ok=True)


def copy_sources(dest):
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
    shutil.copytree(os.path.join(HERE, "pisim"), os.path.join(dest, "pisim"), ignore=ignore)
    shutil.copytree(os.path.join(HERE, "samples"), os.path.join(dest, "samples"), ignore=ignore)
    os.makedirs(os.path.join(dest, "videos"), exist_ok=True)


LAUNCHERS = {
    # Ligne de commande : pisim.bat library, pisim.bat send script.py…
    "pisim.bat": '@"%~dp0python\\python.exe" -m pisim %*\n',
    # Double-clic : une console déjà dans le dossier, « pisim … » y marche
    "Console.bat": (
        "@echo off\n"
        'cd /d "%~dp0"\n'
        'set "PATH=%~dp0;%PATH%"\n'
        "echo NUM Link portable. Exemples :\n"
        "echo   pisim usb                  (app Discussion)\n"
        "echo   pisim library              (app Video : samples\\ et videos\\)\n"
        "echo   pisim send mon_script.py   pisim ls py   pisim bench   pisim pong\n"
        "echo   pisim --help\n"
        "cmd /k\n"
    ),
    "Discussion.bat": '@echo off\n"%~dp0python\\python.exe" -m pisim usb %*\npause\n',
    "Videos.bat": '@echo off\n"%~dp0python\\python.exe" -m pisim library %*\npause\n',
}

README = """NUM Link portable : pi-sim pour Windows 10/11 x64, sans installation
ni droits administrateur. Fait par tools/pi-sim/build_portable.py
(Python {version}).

Double-clic :
  Discussion.bat   chat avec l'app Discussion de la calculatrice (USB)
  Videos.bat       bibliothèque pour l'app Vidéo (samples\\ et videos\\)
  Console.bat      invite de commandes où « pisim ... » marche, par exemple :
                     pisim send mon_script.py
                     pisim ls py
                     pisim get mon_script.py copie.py --crlf
                     pisim bench
                     pisim pong
                     pisim library --cache-mo 100
                     pisim video --check videos\\film.mp4

Mettre les films (MP4, MOV, MKV, GIF…) dans videos\\ : ce dossier est gardé
quand on refait la clé. Windows installe seul le pilote WinUSB de la
calculatrice. Ne pas débrancher la clé pendant que pi-sim tourne.
"""


def write_launchers(dest, version):
    for name, text in LAUNCHERS.items():
        with open(os.path.join(dest, name), "w", encoding="ascii", newline="\r\n") as f:
            f.write(text)
    with open(os.path.join(dest, MARKER), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(README.format(version=version))


def folder_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def build(dest, version):
    dest = os.path.abspath(dest)
    prepare_destination(dest)
    with tempfile.TemporaryDirectory(prefix="num-portable-") as work:
        python = os.path.join(dest, "python")
        install_python(version, python, work)
        site_packages = os.path.join(python, "Lib", "site-packages")
        packages = packages_from_requirements(os.path.join(HERE, "requirements.txt"))
        for wheel in download_wheels(packages, version, work):
            log(f"  {os.path.basename(wheel)}")
            extract_wheel(wheel, site_packages)
    copy_sources(dest)
    write_launchers(dest, version)
    size = folder_size(dest)
    log(f"\nNUM Link portable prêt : {dest}")
    log(f"taille : {size / 1e6:.0f} Mo (dont python\\ : {folder_size(os.path.join(dest, 'python')) / 1e6:.0f} Mo)")
    return size


def main(argv=None):
    parser = argparse.ArgumentParser(description="pi-sim portable pour Windows x64 (clé USB)")
    parser.add_argument("destination", nargs="?", default=DEFAULT_DEST,
                        help="dossier à fabriquer (par défaut : dist\\NUM-Link-Portable)")
    parser.add_argument("--python", default=PYTHON_VERSION, metavar="X.Y.Z",
                        help=f"version de Python embarquée (par défaut : {PYTHON_VERSION}, testée)")
    args = parser.parse_args(argv)
    try:
        build(args.destination, args.python)
    except BuildError as error:
        log(f"erreur : {error}")
        return 1
    except OSError as error:
        log(f"erreur : {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
