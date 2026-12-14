"""Lance le service NUM standard avec un seul gestionnaire local supplémentaire."""
import os
import sys
from pathlib import Path

# Le catalogue et les autres applications doivent démarrer même si le moteur
# d'un jeu est endommagé. Charger chaque jeu seulement à son ouverture.
root = Path(__file__).resolve().parent
num = root.parents[1] if (root.parent / "pi-sim").is_dir() else root.parent / "NUM"
sys.path.insert(0, str(Path(os.environ.get("NUM_ROOT", num)) / "tools" / "pi-sim"))
from catalogue import serve_catalogue
from pisim import library
from pisim.__main__ import main

original = library.Server.serve


def route(server):
    session = server.session
    if not session.connected or session.remote_hello.name not in ("NUM Strates","NUM Jeux"):
        return original(server)
    if server.precalc:
        server.precalc.pause()
    try:
        if session.remote_hello.name == "NUM Jeux":
            serve_catalogue(server.link, session)
        else:
            from strates import config, serve
            serve(server.link, session, config([]))
    except Exception as err:
        server.log(f"Strates : {err!r}")
        session.close()
    finally:
        if server.precalc:
            server.precalc.resume()
    return True


if __name__=="__main__":
    library.Server.serve = route
    sys.exit(main())
