"""Point d'entrée du catalogue NUM Jeux, sur le port rapide de Strates."""

from games.veillees.session import play as _play


def play(link, session, host=None):
    return _play(link, session, host=host)


__all__ = ["play"]
