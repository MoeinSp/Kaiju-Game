"""Private high-score challenges, separate from the single-player bonus endpoint."""
from telgame_site.mini import contests
from telgame_site.mini.core import endpoint, need_str


@endpoint(track=False)
def lobby(request, user):
    return contests.lobby(user, request.GET.get("code"))


@endpoint("POST")
def change(request, user, data):
    return contests.manage(user, need_str(data, "action"), data.get("code"), data.get("game"),
                           data.get("capacity", 2))


@endpoint("POST", track=False)
def play(request, user, data):
    visit = data.get("visit")
    return contests.step(user, need_str(data, "token", max_len=12), data.get("wave"), data.get("shots"),
                         data.get("focus"), visit[:16] if isinstance(visit, str) else None)


routes = [("", lobby), ("change/", change), ("play/", play)]
