"""build_portable.py : ._pth, roues, protection du dossier de destination.
Sans réseau (le vrai téléchargement se teste en lançant le script)."""

import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build_portable as bp  # noqa: E402


def test_pth(tmp_path):
    (tmp_path / "python314._pth").write_text("python314.zip\n.\n\n# Uncomment to run site.main() automatically\n#import site\n")
    path = bp.configure_pth(str(tmp_path))
    data = open(path, "rb").read().decode()
    assert data.split("\r\n")[:4] == ["python314.zip", ".", "Lib\\site-packages", ".."]
    assert "\r\nimport site\r\n" in data and "#import" not in data
    assert (tmp_path / "Lib" / "site-packages").is_dir()


def test_packages_from_requirements():
    packages = bp.packages_from_requirements(os.path.join(bp.HERE, "requirements.txt"))
    names = [p.split(">")[0].lower() for p in packages]
    assert "pytest" not in names
    assert {"pyusb", "libusb-package", "pillow", "lz4", "av"} <= set(names)


def test_pip_command_targets_windows():
    command = bp.pip_download_command(["lz4>=4"], "3.14.10", "out")
    joined = " ".join(command)
    assert "--platform win_amd64" in joined and "--only-binary=:all:" in joined
    assert "--python-version 3.14" in joined and "--abi cp314" in joined
    assert command[-1] == "lz4>=4"


def make_wheel(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)


def test_extract_wheel(tmp_path):
    wheel = tmp_path / "demo-1.0-py3-none-any.whl"
    make_wheel(wheel, {
        "demo/__init__.py": "x = 1\n",
        "demo-1.0.dist-info/METADATA": "Name: demo\n",
        "demo-1.0.data/platlib/demo_ext.pyd": "bin",
        "demo-1.0.data/scripts/demo.exe": "exe",
    })
    site = tmp_path / "site"
    bp.extract_wheel(str(wheel), str(site))
    assert (site / "demo" / "__init__.py").read_text() == "x = 1\n"
    assert (site / "demo_ext.pyd").exists()
    assert not (site / "demo.exe").exists() and not (site / "demo-1.0.data").exists()


def test_extract_wheel_refuses_escape(tmp_path):
    wheel = tmp_path / "evil-1.0-py3-none-any.whl"
    make_wheel(wheel, {"../evil.py": "x"})
    with pytest.raises(bp.BuildError):
        bp.extract_wheel(str(wheel), str(tmp_path / "site"))
    assert not (tmp_path / "evil.py").exists()


def test_destination_kept_videos(tmp_path):
    dest = tmp_path / "NUM-Link-Portable"
    bp.prepare_destination(str(dest))
    bp.copy_sources(str(dest))
    bp.write_launchers(str(dest), "3.14.10")
    (dest / "videos" / "film.mp4").write_bytes(b"film")
    bp.prepare_destination(str(dest))               # refaire la clé
    assert sorted(os.listdir(dest)) == [bp.MARKER, "videos"]
    assert (dest / "videos" / "film.mp4").read_bytes() == b"film"


def test_destination_foreign_folder_untouched(tmp_path):
    (tmp_path / "photo.jpg").write_bytes(b"x")
    with pytest.raises(bp.BuildError):
        bp.prepare_destination(str(tmp_path))
    assert (tmp_path / "photo.jpg").exists()


def test_launchers(tmp_path):
    bp.write_launchers(str(tmp_path), "3.14.10")
    bat = (tmp_path / "pisim.bat").read_bytes()
    assert bat == b'@"%~dp0python\\python.exe" -m pisim %*\r\n'
    assert b"3.14.10" in (tmp_path / bp.MARKER).read_bytes()
    for name in bp.LAUNCHERS:
        (tmp_path / name).read_bytes().decode("ascii")


def test_markdown_to_text():
    text = bp.markdown_to_text(
        "# Titre\n\nUn `code` et **gras**.\n\n| Message | Que faire |\n|---|---|\n| `a` | b |\n| c | d |\n\n"
        "```\npisim usb\n```\n")
    assert "TITRE\n=====" in text
    assert "Un code et gras." in text
    assert "  Message : a\n  Que faire : b\n\n  Message : c\n  Que faire : d\n" in text
    assert "    pisim usb\n" in text and "`" not in text and "|" not in text


def test_help_written_for_notepad(tmp_path):
    bp.write_launchers(str(tmp_path), "3.14.10")
    data = (tmp_path / bp.HELP_NAME).read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")             # UTF-8 avec BOM
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
    text = data.decode("utf-8-sig")
    assert "ERREURS POSSIBLES" in text and "Que faire :" in text
    assert "AIDE.txt" in (tmp_path / bp.MARKER).read_text(encoding="utf-8")


def fake_portable(dest, version="3.14.10", packages=None):
    """Dossier comme après une construction complète, sans réseau."""
    packages = packages or bp.packages_from_requirements(os.path.join(bp.HERE, "requirements.txt"))
    bp.prepare_destination(str(dest))
    python = dest / "python"
    (python / "Lib" / "site-packages").mkdir(parents=True)
    (python / "python.exe").write_bytes(b"MZ")
    (python / "python314._pth").write_text("python314.zip\n")
    bp.copy_sources(str(dest))
    bp.write_launchers(str(dest), version)
    bp.write_manifest(str(dest), version, packages, ["x.whl"])


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise bp.BuildError("réseau (reconstruction complète)")
    monkeypatch.setattr(bp, "install_python", refuse)
    return calls


def test_maj_copies_code_only(tmp_path, no_network):
    dest = tmp_path / "NUM-Link-Portable"
    fake_portable(dest)
    (dest / "videos" / "film.mp4").write_bytes(b"film")
    (dest / "pisim" / "vieux.py").write_text("x")
    (dest / "Videos.bat").write_text("ancien")
    bp.build(str(dest), "3.14.10", maj=True)
    assert no_network == []
    assert not (dest / "pisim" / "vieux.py").exists()
    assert (dest / "pisim" / "__main__.py").exists() and (dest / "samples" / "test.gif").exists()
    assert (dest / "Videos.bat").read_bytes() == bp.LAUNCHERS["Videos.bat"].replace("\n", "\r\n").encode()
    assert (dest / "videos" / "film.mp4").read_bytes() == b"film"
    assert (dest / "python" / "python.exe").read_bytes() == b"MZ"
    assert (dest / bp.HELP_NAME).exists()


def test_maj_reasons(tmp_path):
    dest = tmp_path / "NUM-Link-Portable"
    packages = bp.packages_from_requirements(os.path.join(bp.HERE, "requirements.txt"))
    assert "pas de dossier portable" in bp.update_refused(str(dest), "3.14.10", packages)
    fake_portable(dest)
    assert bp.update_refused(str(dest), "3.14.10", packages) is None
    assert "Python 3.14.10 sur la clé, 3.14.11 demandé" in bp.update_refused(str(dest), "3.14.11", packages)
    assert "+numpy" in bp.update_refused(str(dest), "3.14.10", packages + ["numpy"])
    assert "-av" in bp.update_refused(str(dest), "3.14.10", [p for p in packages if p != "av"])
    (dest / "python" / "python.exe").unlink()
    assert "python.exe manque" in bp.update_refused(str(dest), "3.14.10", packages)
    (dest / bp.MANIFEST).unlink()
    assert "fait avant --maj" in bp.update_refused(str(dest), "3.14.10", packages)


def test_maj_falls_back_to_full_build(tmp_path, no_network, capsys):
    dest = tmp_path / "NUM-Link-Portable"
    fake_portable(dest, version="3.14.9")
    (dest / "videos" / "film.mp4").write_bytes(b"film")
    with pytest.raises(bp.BuildError):
        bp.build(str(dest), "3.14.10", maj=True)
    assert len(no_network) == 1                         # reconstruction complète tentée
    assert "--maj impossible : Python 3.14.9 sur la clé, 3.14.10 demandé" in capsys.readouterr().out
    # Interrompue : videos et LISEZMOI restent, on peut relancer
    assert sorted(os.listdir(dest)) == [bp.MARKER, "videos"]
    bp.prepare_destination(str(dest))
