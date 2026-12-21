"""Mini App — «تف‌بازی» (game/spitgame.py): the lobby, the random queue, practice, invite links and
the match itself. The same match can be open in a group message at the same time.

A running match is polled every couple of seconds, so those answers leave out the resource bar
(`res`), which costs more queries than the match. It is sent again when a match ends."""

from __future__ import annotations

from types import SimpleNamespace

from django.utils import timezone

from bio_lab.models import SpitMatch
from bio_lab.repository import lab_plain
from config import BOT_USERNAME
from game import outbox, spit_texts, spitgame
from game.spit_rules import GAMES
from telgame_site.mini.core import GameError, creature_img, endpoint, first_form_img, need_int, need_str, resources, species_img


def _portrait(who: dict, solo_rival: bool) -> str | None:
    """The kaiju's real card picture (no query: the match remembers what the picture depends on)."""
    if who["pic"]:
        return creature_img(SimpleNamespace(**who["pic"]))
    return species_img(who["name"], who["el"], "mythic") if solo_rival else None


def _snap(m: SpitMatch, user) -> dict:
    out = {"match": spitgame.snapshot(m, user.id), "res": None}
    from game.skins import SPECIES_TO_SLUG
    for i, who in enumerate(out["match"].get("who", ())):
        who["img"] = _portrait(who, m.solo and i == 1)
        art = first_form_img((who["pic"] or {}).get("species") or who["name"], who["el"])
        who["art"] = art and art + "&s=l"   # the large thumbnail: the 320 px one was blurry on a 3x screen
        species = (who["pic"] or {}).get("species") or who["name"]
        who["character"] = SPECIES_TO_SLUG.get(species, species if species in SPECIES_TO_SLUG.values() else None)
        del who["pic"]
    prize = out["match"].get("prize")
    if prize and m.winner_id != user.id:   # the rival's prize is not this player's
        out["match"]["prize"] = None
    if m.status == SpitMatch.DONE:
        out["res"] = resources(user)
    return out


def _game(data: dict) -> str:
    return need_str(data, "game", choices=GAMES)


@endpoint()
def lobby(request, user):
    live = spitgame.live_match(user.id)
    return {
        "games": [dict(id=key, **g) for key, g in spit_texts.GAMES.items()],
        "timing": spit_texts.TIMING, "emotes": spit_texts.EMOTES,
        "spits": spit_texts.SPITS, "targets": spit_texts.TARGETS, "gadgets": spit_texts.GADGETS, "gadget_notes": spit_texts.GADGET_NOTES,
        "gadget_how": spit_texts.GADGET_HOW,
        "live": live.id if live else None,
        "record": spitgame.record(user.id), "prize_taken": spitgame.prize_taken(user),
        "prizes_paid": spitgame.prizes_paid(user),
        "wins_today": spitgame.wins_today(user), "day_wins": spitgame.DAY_WINS, "week": spitgame.week_info(user.id), "newbie_diamonds": spitgame.NEWBIE_DIAMONDS,
        "cheers": spit_texts.CHEERS,
        "cheer_boost": list(spit_texts.CHEER_BOOST),
        "cheer_roast": list(spit_texts.CHEER_ROAST),
    }


@endpoint(track=False)
def match(request, user, match_id: int):
    return _snap(spitgame.look(match_id, user.id), user)


@endpoint("POST")
def queue(request, user, data):
    return _snap(spitgame.join_queue(user, _game(data)), user)


@endpoint("POST")
def solo(request, user, data):
    return _snap(spitgame.start_solo(user, _game(data)), user)


@endpoint("POST")
def link(request, user, data):
    m = spitgame.make_link(user, _game(data))
    return {**_snap(m, user), "url": f"https://t.me/{BOT_USERNAME}?start=spit_c{m.code}",
            "text": spit_texts.DARES[m.game]}


@endpoint()
def invite(request, user):
    """What an invite link leads to, before the player says yes."""
    m = spitgame.by_code(request.GET.get("code", "")[:12])
    if m is None:
        raise GameError("این دعوت پیدا نشد.")
    if spitgame.side_of(m, user.id) is not None:   # my own link, or a match I already accepted
        return {"match_id": m.id}
    if m.status != SpitMatch.INVITE or m.deadline is None or m.deadline < timezone.now():
        raise GameError("این دعوت دیگه باز نیست.")
    return {"from": lab_plain(m.a), "game": m.game}


@endpoint("POST")
def join(request, user, data):
    code = need_str(data, "code", max_len=12)
    m = spitgame.by_code(code)
    if m is None:
        raise GameError("این دعوت پیدا نشد.")
    m = spitgame.accept(m.id, user, m.game)
    # the one who sent the link may have closed the app: the bot calls them back
    outbox.push("spit_started", {"user_id": m.a_id, "match_id": m.id, "name": lab_plain(user)})
    return _snap(m, user)


@endpoint("POST", track=False)
def pick(request, user, data):
    """A choice for this round. `draft: true` only stores it (no «ok»): what the player has
    chosen so far then still counts when the clock runs out before they press the button."""
    draft = data.get("draft") is True
    choice: dict = {"ok": not draft}
    for key in ("to", "shot", "n", "box"):
        if data.get(key) is not None:
            choice[key] = need_int(data, key)
        elif draft and key in data:
            choice[key] = None
    for key in ("lie", "wind"):
        choice[key] = data.get(key) is True
    match_id, rnd = need_int(data, "id"), need_int(data, "round")
    if not draft:
        return _snap(spitgame.pick(match_id, user.id, rnd, choice), user)
    try:
        m = spitgame.pick(match_id, user.id, rnd, choice)
    except GameError:       # the round was played meanwhile, or the real choice is already in
        m = spitgame.look(match_id, user.id)
    return _snap(m, user)


@endpoint("POST", track=False)
def emote(request, user, data):
    return _snap(spitgame.emote(need_int(data, "id"), user.id, need_str(data, "key")), user)


@endpoint("POST", track=False)
def cheer(request, user, data):
    """Spectator emoji react aimed at one side (0/1)."""
    key = need_str(data, "key", choices=spit_texts.CHEERS)
    side = need_int(data, "side")
    if side not in (0, 1):
        raise GameError("طرف نامعتبره.")
    spitgame.cheer(need_int(data, "id"), user, key, side)
    return _snap(spitgame.look(need_int(data, "id"), user.id), user)


@endpoint("POST")
def leave(request, user, data):
    return _snap(spitgame.leave(need_int(data, "id"), user.id), user)


@endpoint("POST")
def again(request, user, data):
    return _snap(spitgame.again(need_int(data, "id"), user), user)


def hub_badges(user) -> dict:
    return {"spit": "live"} if spitgame.live_match(user.id) else {}


routes = [
    ("", lobby),
    ("match/<int:match_id>/", match),
    ("queue/", queue),
    ("solo/", solo),
    ("link/", link),
    ("invite/", invite),
    ("join/", join),
    ("pick/", pick),
    ("emote/", emote),
    ("cheer/", cheer),
    ("leave/", leave),
    ("again/", again),
]
