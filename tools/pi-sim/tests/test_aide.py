"""AIDE.md : chaque commande citée se lit avec le vrai parseur de pi-sim,
et chaque option citée existe (l'aide ne doit rien inventer)."""

import os
import re

import pytest

from pisim.__main__ import build_parser, split_command

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AIDE = open(os.path.join(HERE, "AIDE.md"), encoding="utf-8").read()

# Options citées qui ne sont pas à pisim
OTHER_OPTIONS = {"--user", "--maj", "--python", "--only-binary", "--platform", "--headless"}


def _commands():
    """« pisim … » des blocs de code et des `…` en ligne (sans le
    préfixe py -m / .venv/bin/python -m)."""
    found = []
    in_code = False
    for line in AIDE.splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code and line.strip().startswith("pisim "):
            found.append(line.strip())
    for span in re.findall(r"`([^`]*)`", AIDE):
        span = re.sub(r"^(py -m |\.venv/bin/python -m )", "", span)
        if span.startswith("pisim ") and "COMMANDE" not in span and "…" not in span and "--help" not in span:
            found.append(span)
    return found


def _is_reference(command):
    """« pisim prepare » cité dans une phrase : la commande seule, sans
    ses arguments obligatoires."""
    return len(command.split()) == 2


COMMANDS = _commands()


def test_found_enough_commands():
    assert len(COMMANDS) > 40
    names = {c.split()[1] for c in COMMANDS}
    assert {"usb", "tcp", "ls", "send", "get", "rm", "video", "stream", "library", "pong", "bench",
            "prepare", "profile"} <= names


@pytest.mark.parametrize("command", COMMANDS)
def test_command_parses(command):
    words = split_command(command)[1:]
    if _is_reference(command):
        assert words[0] in build_parser()._subparsers._group_actions[0].choices
        return
    build_parser().parse_args(words)


def _all_options():
    options = set()
    parser = build_parser()
    for action in parser._subparsers._group_actions:
        for sub in action.choices.values():
            for a in sub._actions:
                options.update(a.option_strings)
                if a.option_strings and a.option_strings[0].startswith("--") and a.nargs == 0 \
                        and type(a).__name__ == "BooleanOptionalAction":
                    options.add("--no-" + a.option_strings[0][2:])
    return options


def test_every_option_exists():
    known = _all_options() | OTHER_OPTIONS
    cited = set(re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*)", AIDE))
    assert cited - known == set()


def test_split_command_keeps_windows_paths():
    assert split_command(r"send C:\Users\moi\a.py") == ["send", r"C:\Users\moi\a.py"]
    assert split_command(r'send "C:\Mes scripts\l\'essai.py" essai.py'.replace("\\'", "'")) == \
        ["send", r"C:\Mes scripts\l'essai.py", "essai.py"]
    assert split_command(r'get a.py "C:\x y" --crlf') == ["get", "a.py", r"C:\x y", "--crlf"]
    with pytest.raises(ValueError):
        split_command(r"send C:\d'été\a.py")
