from telgame_site.mini.abilities import play
from telgame_site.mini.core import endpoint, need_int, need_str


@endpoint("POST")
def move(request, user, data):
    return play(user, need_str(data, "token", max_len=36), need_int(data, "turn", 0, 5),
                need_str(data, "move", max_len=16), boost=data.get("boost") is True)


routes = [("move/", move)]
