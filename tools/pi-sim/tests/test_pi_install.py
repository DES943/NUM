"""Fichiers d'installation du Pi (pi/) : cohérents avec pi-sim."""

import os
import shlex
import subprocess
from pathlib import Path

import pytest

from pisim.__main__ import build_parser

PI = os.path.join(os.path.dirname(__file__), "..", "pi")


def _read(name):
    with open(os.path.join(PI, name), encoding="utf-8") as f:
        return f.read()


def test_service_arguments_parse():
    service = _read("num-link.service")
    assert "@UTILISATEUR@" in service and "@DOSSIER@" in service
    default = [line.split("=", 2)[2] for line in service.splitlines() if line.startswith("Environment=PISIM_ARGS=")]
    assert default
    wireless = [line.split("=", 2)[2] for line in service.splitlines()
                if line.startswith("Environment=PISIM_SANS_FIL=")]
    assert wireless and "$PISIM_SANS_FIL $PISIM_ARGS" in service
    args = build_parser().parse_args(["library"] + shlex.split(wireless[0]) + shlex.split(default[0]) + ["/videos"])
    assert args.profil == "auto" and args.precalc and args.folders == ["/videos"] and args.sans_fil
    # Celui écrit par install-pi.sh dans /etc/default/num-link
    script = _read("install-pi.sh")
    line = next(l for l in script.splitlines() if l.startswith("PISIM_ARGS="))
    words = shlex.split(line.split("=", 1)[1].replace("$VIDEOS", "/v").replace("$DIR", "/d"))
    args = build_parser().parse_args(["library"] + words)
    assert args.profil == "auto" and args.precalc and args.folders == ["/v", "/d/samples"]


def test_udev_rule_matches_link_ids():
    from pisim import link_usb
    rule = _read("99-num-link.rules")
    assert f'ATTR{{idVendor}}=="{link_usb.VENDOR_ID:04x}"' in rule
    assert f'ATTR{{idProduct}}=="{link_usb.PRODUCT_ID:04x}"' in rule


def test_hotspot_files_installed():
    script = _read("install-pi.sh")
    assert "num-wifi-secours.sh" in script and "num-wifi-secours.service" in script
    assert "/etc/num-link/point-acces" in script
    unit = _read("num-wifi-secours.service")
    assert "ExecStart=/usr/local/sbin/num-wifi-secours auto" in unit


def test_wifi_guard_and_sound_on_demand():
    script = _read("install-pi.sh")
    assert "num-wifi-garde.service" in script and "systemctl enable num-wifi-garde.service" in script
    unit = _read("num-wifi-garde.service")
    assert "ExecStart=/usr/local/sbin/num-wifi surveiller" in unit and "Restart=always" in unit
    assert "RuntimeDirectory=num-wifi" in unit and "RuntimeDirectoryMode=0755" in unit
    # bluealsa (1,1 s au démarrage) : retiré du démarrage, lancé par num son marche
    assert 'systemctl disable "$unit"' in script and "bluealsa.service" in script
    num = _read("num.sh")
    assert "num son" in num and "systemctl \"$verb\" \"$unit\"" in num


def test_install_sets_up_the_pi_once_and_for_all():
    script = _read("install-pi.sh")
    # P4 : avahi en IPv4 seulement ; P5 : journal persistant
    assert "use-ipv6=no" in script and "Storage=persistent" in script and "/var/log/journal" in script
    # P6 : chemins de l'ancienne installation réécrits, ~/pi-sim retiré
    assert 's|$HOME_DIR/pi-sim/samples|$DIR/samples|g' in script and 'rm -rf "$OLD"' in script
    # Nom unique, commandes, sudo limité à num-wifi
    assert "/etc/num-link/nom" in script and "hostnamectl set-hostname" in script
    assert "NOPASSWD: /usr/local/sbin/num-wifi" in script and "visudo -cf" in script
    assert "/usr/local/bin/num" in script and "num_wifi.py" in script
    assert "Résumé" in script and "pisim selftest" in script
    # P7 : un venv qui n'importe pas les paquets du système est refait
    assert "import PIL, lz4, usb" in script
    # Démarrage rapide : cloud-init coupé après le premier démarrage, noyau silencieux
    assert "cloud-init.disabled" in script and "boot-finished" in script and " quiet/" in script


def test_num_command_lists_useful_commands():
    num = _read("num.sh")
    assert "@DOSSIER@" in num and "@UTILISATEUR@" in num
    for word in ("etat", "wifi", "appairage", "journal", "maj", "selftest", "demarrage", "lecture-seule"):
        assert f"num {word}" in num
    out = subprocess.run(["sh", "-n", os.path.join(PI, "num.sh")], capture_output=True)
    assert out.returncode == 0
    shim = _read("num-wifi-secours.sh")
    assert "/usr/local/sbin/num-wifi auto" in shim


def test_service_notify_et_tot():
    text = _read("num-link.service")
    assert "Type=notify" in text
    assert "DefaultDependencies=no" in text
    unit = text.split("[Service]")[0]
    after = [line for line in unit.splitlines() if line.startswith("After=")]
    assert after and "network" not in after[0]
    # local-fs.target et tmpfiles attendent tmp.mount, donc swap.target (~8 s sur le Pi)
    assert "local-fs.target" not in after[0] and "tmpfiles" not in after[0] and "swap" not in after[0]
    assert "RuntimeDirectory=num-link" in text and "Environment=TMPDIR=/run/num-link" in text


def test_demarrage_rapide_garde():
    script = _read("install-pi.sh")
    assert "/etc/num-link/demarrage-rapide" in script and "--demarrage-normal" in script
    # Point 24 : le swap zram en dépend ; jamais masqué, démasqué s'il l'était
    assert "systemctl mask rpi-resize-swap-file" not in script
    assert "systemctl unmask rpi-resize-swap-file.service" in script


def test_demarrage_rapide_firmware():
    """Point 27 : réglages du firmware sans risque, ajoutés sous [all]."""
    script = _read("install-pi.sh")
    assert "camera_auto_detect=0 display_auto_detect=0" in script
    assert "printf '[all]\\n%s\\n'" in script
    assert "dtparam=audio=off" in script and "initial_turbo" not in script


def test_swap_de_secours():
    script = _read("install-pi.sh")
    assert "/usr/local/sbin/num-swap" in script and "systemctl enable num-swap.service" in script
    unit = _read("num-swap.service")
    assert "After=swap.target" in unit and "ExecStart=/usr/local/sbin/num-swap" in unit
    shim = _read("num-swap.sh")
    assert "/proc/swaps" in shim and "zramctl --find" in shim and "swapon" in shim


def test_notify_ready(monkeypatch):
    import socket
    import tempfile
    from pisim.__main__ import notify_ready
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    assert notify_ready() is False
    folder = tempfile.mkdtemp(dir="/tmp")    # chemin AF_UNIX court (macOS)
    path = os.path.join(folder, "n.sock")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    server.bind(path)
    try:
        monkeypatch.setenv("NOTIFY_SOCKET", str(path))
        assert notify_ready() is True
        assert server.recv(100).startswith(b"READY=1")
    finally:
        server.close()
        os.unlink(path)
        os.rmdir(folder)


def test_selftest_only_on_request():
    """Point 25 : pas de selftest par défaut ; --selftest l'ajoute,
    --sans-selftest reste accepté."""
    import re
    script = _read("install-pi.sh")
    assert re.search(r"^SELFTEST=0$", script, re.M)
    assert "--selftest) SELFTEST=1" in script and "--sans-selftest) SELFTEST=0" in script
    deploy = open(os.path.join(os.path.dirname(__file__), "..", "..", "..", "scripts", "deploy-pi.sh"),
                  encoding="utf-8").read()
    assert "-- --selftest" in deploy


def test_boot_timing_in_monotonic_time_with_both_references(tmp_path):
    """Point 30 : critical-chain compte depuis le lancement de systemd,
    *TimestampMonotonic et journalctl -o short-monotonic depuis le noyau ;
    l'écart (10,56 s contre 5,6 s) est le temps du noyau. num demarrage
    donne les deux, nommés, et le vrai temps jusqu'à « pi-sim prêt »."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stubs = {
        "systemd-analyze": 'case "$1" in critical-chain) echo "num-link.service @5.620s";; '
                           'blame) echo "3.1s NetworkManager.service";; '
                           '*) echo "Startup finished in 4.960s (kernel) + 9.000s (userspace)";; esac',
        "systemctl": r'''
case "$*" in
  *UserspaceTimestampMonotonic*) echo 4960000 ;;
  *InactiveExitTimestampMonotonic*) echo 10580000 ;;
  *"-p After"*) echo "systemd-udevd.service basic.target" ;;
  *ActiveEnterTimestampMonotonic*systemd-udevd.service) echo 10560000 ;;
  *ActiveEnterTimestampMonotonic*basic.target) echo 9800000 ;;
  *) echo 0 ;;
esac''',
        "journalctl": 'cat <<"F"\n[   10.700000] num-pi pisim[512]: démarrage : lancement\n'
                      '[   12.345678] num-pi pisim[512]: démarrage : liaison ouverte\nF',
    }
    for name, body in stubs.items():
        path = bin_dir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin")
    out = subprocess.run(["sh", os.path.join(PI, "num.sh"), "demarrage"], env=env, capture_output=True,
                         text=True, check=True).stdout
    assert "  10.56    5.60   systemd-udevd.service" in out        # même instant, deux repères
    assert "num-link lancé à 10.58 s depuis le noyau (5.62 s depuis systemd)" in out
    assert "Noyau : 4.96 s" in out
    assert "pi-sim prêt (USB ouvert) : 12.35 s depuis le noyau = 7.39 s depuis systemd" in out
    assert "Vrai temps depuis la mise sous tension : 14.3 à 15.3 s" in out
    assert "  12.34 s  liaison ouverte" in out


def test_deploy_removes_files_retired_from_the_repo(tmp_path):
    """Point 28 : deploy-pi.sh efface sur le Pi les fichiers retirés du
    dépôt (manifeste précédent, pi/retires.txt), jamais les vidéos ni ce
    qui n'a jamais été copié."""
    root = os.path.join(os.path.dirname(__file__), "..", "..", "..")
    pi = tmp_path / "pi"
    (pi / "samples").mkdir(parents=True)
    (pi / "videos").mkdir()
    (pi / "pisim").mkdir()
    (pi / "samples" / "test-160x120-256c.gif").write_text("ancien")
    (pi / "pisim" / "retire.txt").write_text("ancien")
    (pi / "pisim" / "a-moi.txt").write_text("jamais copié")
    (pi / "videos" / "film.mp4").write_text("film")
    (pi / ".num-deploy-manifest").write_text("pisim/retire.txt\nsamples/test.gif\n../dehors\n")
    out = subprocess.run(["sh", os.path.join(root, "scripts", "deploy-pi.sh"), "--essai", str(pi)],
                         capture_output=True, text=True, check=True).stdout
    assert "retiré du Pi (plus dans le dépôt) : pisim/retire.txt" in out
    assert not (pi / "samples" / "test-160x120-256c.gif").exists()
    assert (pi / "samples" / "test.gif").exists() and (pi / "videos" / "film.mp4").exists()
    assert (pi / "pisim" / "a-moi.txt").exists()
    manifest = (pi / ".num-deploy-manifest").read_text().splitlines()
    assert "pisim/__main__.py" in manifest and "samples/test.gif" in manifest
    assert not (pi / ".num-deploy-manifest.old").exists()


def test_deploy_ships_the_games_and_install_builds_them(tmp_path):
    """Point 31 : Jeux du Pi part avec pi-sim (jeux/ : catalogue, moteur,
    wire.h ; jamais build/ ni saves/), install-pi.sh l'installe dans
    ~/NUM-jeux, compile strates.so (g++, make) et retire 80-strates.conf."""
    root = os.path.join(os.path.dirname(__file__), "..", "..", "..")
    pi = tmp_path / "pi"
    subprocess.run(["sh", os.path.join(root, "scripts", "deploy-pi.sh"), "--essai", str(pi)],
                   capture_output=True, text=True, check=True)
    jeux = pi / "jeux"
    for name in ("catalogue.py", "strates.py", "native.py", "Makefile", "wire.h",
                 "games/strates/game.json", "games/strates/game.py"):
        assert (jeux / name).is_file(), name
    assert not (jeux / "build").exists() and not (jeux / "saves").exists()
    assert not (jeux / "num_service.py").exists()
    manifest = (pi / ".num-deploy-manifest").read_text().splitlines()
    assert "jeux/catalogue.py" in manifest and "jeux/wire.h" in manifest
    script = open(os.path.join(os.path.dirname(__file__), "..", "pi", "install-pi.sh")).read()
    assert 'GAMES="$HOME_DIR/NUM-jeux"' in script
    assert " g++ make " in script
    assert 'make -C "$GAMES"' in script and "80-strates.conf" in script


@pytest.fixture
def deploy(tmp_path, monkeypatch):
    """Deux cibles SSH fictives, sans réseau ni accès à la config du Mac."""
    remembered = tmp_path / "num-link" / "deploy-cible"
    remembered.parent.mkdir()
    remembered.write_text("ancien@num-a.local\n")
    log = tmp_path / "commands"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("COMMAND_LOG", str(log))
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    for tool, body in {
        "ssh": """
case "$*" in
    *"command -v rsync"*) exit "$PROBE" ;;
    *"sudo sh pi/install-pi.sh"*) echo NUM-NOM-HOTE=num-c; exit "$INSTALL_RC" ;;
    *"tar -xzf"*) cat >/dev/null ;;
esac
""",
        "rsync": 'exit "$COPY_RC"',
    }.items():
        stub = tmp_path / tool
        stub.write_text('#!/bin/sh\necho "$0 $*" >> "$COMMAND_LOG"\n' + body + '\n')
        stub.chmod(0o755)
    script = Path(__file__).resolve().parents[3] / "scripts/deploy-pi.sh"

    def run(*args, probe=0, copy=0, install=0):
        log.write_text("")
        env = dict(os.environ, PROBE=str(probe), COPY_RC=str(copy), INSTALL_RC=str(install))
        result = subprocess.run(["sh", script, *args], env=env, capture_output=True, text=True)
        return result.returncode, log.read_text(), remembered.read_text().strip()

    return run


def test_deploy_explicit_target_wins_and_follows_rename(deploy):
    code, commands, target = deploy("admin@num-b.local", "--", "--selftest", probe=42)
    assert code == 0 and "ancien@" not in commands
    assert "admin@num-b.local:./" in commands and "apt-get install" in commands
    assert "sudo sh pi/install-pi.sh '--selftest'" in commands
    assert "admin@num-b.local rm -f --" in commands
    assert target == "admin@num-c.local"
    code, commands, target = deploy("--copie-seule")
    assert code == 0 and "admin@num-c.local:./" in commands
    assert target == "admin@num-c.local"


def test_deploy_never_falls_back_on_empty_or_failed_target(deploy):
    assert deploy("") == (2, "", "ancien@num-a.local")
    code, commands, target = deploy("admin@num-b.local", probe=255)
    assert code == 255 and target == "ancien@num-a.local"
    assert len(commands.splitlines()) == 1 and "command -v rsync" in commands


def test_deploy_two_pis_remember_separate_accounts(deploy, tmp_path):
    config = tmp_path / "num-link"
    # Migration du dernier Pi enregistré par l'ancienne version.
    (config / "deploy-cible").write_text("alice@num-abcd.local\n")
    for arg, expected in [
        ("bob@num-1234", "bob@num-1234.local"),
        ("NUM-ABCD", "alice@num-abcd.local"),
        ("num-1234.local", "bob@num-1234.local"),
        ("carol@num-abcd.local", "carol@num-abcd.local"),
        ("num-1234", "bob@num-1234.local"),
        ("num-abcd", "carol@num-abcd.local"),
        ("num-0000", "num-0000.local"),  # compte SSH par défaut, jamais celui d'un autre Pi
    ]:
        code, commands, target = deploy("--copie-seule", arg)
        assert code == 0 and target == expected
        assert expected + ":./" in commands
    code, commands, target = deploy("autre@num-1234", probe=255)
    assert code == 255 and target == "num-0000.local"
    assert (config / "deploy-comptes" / "num-1234.local").read_text().strip() == "bob"


@pytest.mark.parametrize("options,copy,install", [
    ([], 23, 0), (["--redemarrer"], 23, 0), ([], 0, 7), (["--complet"], 0, 7),
])
def test_deploy_propagates_errors_without_confirming_target(deploy, options, copy, install):
    code, commands, target = deploy(*options, "admin@num-b.local", copy=copy, install=install)
    assert code == (copy or install) and target == "ancien@num-a.local"
    assert "rm -f -- 'NUM/tools/pi-sim/.num-deploy-pending'" not in commands
    if copy:
        assert "sudo sh pi/install-pi.sh" not in commands


def test_install_keeps_separately_installed_veillees(tmp_path):
    source = tmp_path / "jeux"
    dest = tmp_path / "NUM-jeux"
    game = Path("games/veillees")
    for root, title in ((source, "Port"), (dest, "Bac")):
        (root / game).mkdir(parents=True)
        (root / game / "game.json").write_text('{"title":"' + title + '"}')
        (root / game / "game.py").write_text(title)
    (source / "catalogue.py").write_text("nouveau")
    function = _read("install-pi.sh").split("copy_games() {", 1)[1].split("\n}", 1)[0]
    script = "sudo() { shift 2; \"$@\"; }\nnote() { :; }\ncopy_games() {" + function + "\n}\ncopy_games"
    env = dict(os.environ, DIR=str(tmp_path), GAMES=str(dest), USER_NAME="test")
    subprocess.run(["sh", "-ec", script], env=env, check=True)
    assert (dest / "catalogue.py").read_text() == "nouveau"
    assert (dest / game / "game.py").read_text() == "Bac"
    (source / game / "game.json").write_text('{"title":"Bac"}')
    subprocess.run(["sh", "-ec", script], env=env, check=True)
    assert (dest / game / "game.py").read_text() == "Port"
