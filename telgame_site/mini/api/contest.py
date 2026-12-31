"""Private high-score challenges, separate from the single-player bonus endpoint."""
from telgame_site.mini import contests
from telgame_site.mini.core import endpoint, need_str


def _paid(user, out):
    """A finished contest may have just paid this player: send the new balances along."""
    m = out.get("match", out)
    if m.get("prize") or m.get("newbie"):
        user.refresh_from_db()
        out.pop("res", None)
    return out


@endpoint(track=False)
def lobby(request, user):
    return _paid(user, contests.lobby(user, request.GET.get("code")))


@endpoint("POST")
def change(request, user, data):
    return _paid(user, contests.manage(user, need_str(data, "action"), data.get("code"), data.get("game"),
                                       data.get("capacity", 2)))


@endpoint("POST", track=False)
def play(request, user, data):
    visit = data.get("visit")
    return _paid(user, contests.step(user, need_str(data, "token", max_len=12), data.get("wave"), data.get("shots"),
                                     data.get("focus"), visit[:16] if isinstance(visit, str) else None))


routes = [("", lobby), ("change/", change), ("play/", play)]
