from telgame_site.mini.abilities import play
from telgame_site.mini import aim
from telgame_site.mini.core import endpoint, need_int, need_str


@endpoint("POST")
def shoot(request, user, data):
    return aim.wave(user, need_str(data, "token", max_len=36), data.get("wave"),
                    data.get("shots"), data.get("focus"))


@endpoint("POST")
def move(request, user, data):
    return play(user, need_str(data, "token", max_len=36), need_int(data, "turn", 0, 5),
                need_str(data, "move", max_len=16), boost=data.get("boost") is True)


@endpoint()
def academy(request,user):
    from telgame_site.mini.core import own_creature, active_creature
    from telgame_site.mini.mastery import panel
    c = own_creature(user,need_int(request.GET,"id",1)) if request.GET.get("id") else active_creature(user)
    return panel(user,c)


@endpoint("POST")
def change(request,user,data):
    from telgame_site.mini.mastery import update
    return update(user,need_int(data,"id",1),data)


routes = [("aim/", shoot), ("move/", move),("academy/",academy),("change/",change)]
