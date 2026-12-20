from telgame_site.mini.abilities import play
from telgame_site.mini.core import endpoint, need_int, need_str


@endpoint("POST")
def move(request, user, data):
    return play(user, need_str(data, "token", max_len=36), need_int(data, "turn", 0, 3),
                need_str(data, "move", max_len=16))


routes = [("move/", move)]
