from strates import config, serve

def play(link, session):
    serve(link, session, config([]))
