from strates import config, serve

def play(link, session, host=None):
    serve(link, session, config([]), host=host)
