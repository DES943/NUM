"""Fichiers d'installation du Pi (pi/) : cohérents avec pi-sim."""

import os
import shlex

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
    args = build_parser().parse_args(["library"] + shlex.split(default[0]) + ["/videos"])
    assert args.profil == "auto" and args.precalc and args.folders == ["/videos"]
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
