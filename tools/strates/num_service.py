"""Lance le service NUM standard avec un seul gestionnaire local supplémentaire."""
import sys
from strates import config, serve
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
            serve_catalogue(server.link,session)
        else:
            serve(server.link,session,config([]))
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
