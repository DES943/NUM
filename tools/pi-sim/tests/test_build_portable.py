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
    assert sorted(os.listdir(dest)) == ["videos"]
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
