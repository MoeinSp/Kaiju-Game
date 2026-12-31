"""The lock on group panels (bot/gates.py): the guard really runs, and every button is on the
right side of it.

Run: python -m bot.gates_selftest   (builds the bot without starting it; sends nothing)
"""

from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
django.setup()

from telegram.ext import Application, CallbackQueryHandler, TypeHandler  # noqa: E402

from bot import gates  # noqa: E402

# one real button per alternative of SHARED_CALLBACK_RE
SHARED = (
    "grp:help:123456", "grpa:hunt_next:123456", "grph:cmds:123456", "grp_collect:123456",
    "gatk:1:2", "gatk_back:1:2", "gatk_cancel:1", "gatk_opp:1:2", "gatkc:1:2", "gsrm:1:2",
    "enr:ask:123456", "enr:do:123456:ghunt", "bank_move:out:123456", "bank_max:in:123456",
    "bank_amt:out:123456:5000", "exch:home:123456", "exchgo:buy_gold:10:123456",
    "fr:yes:1:2", "frcfree:ask:1:2", "raidatk:123456", "raidlb", "raidrankall",
    "battle_accept:1", "battle_decline:1", "battle_action:1:attack", "xfo:acc:token",
    "ainv_ok:1", "exp_join:1", "exp_launch:1", "gdrop:1",
    "spit:go:1:hide", "spit:go:1:luck", "spit:b:1:1:6", "spit:no:1", "spit:c:1:1:15", "spit:n:1:1:7", "spit:lie:1:1", "spit:wind:1:1",
    "spit:rc:1:aim:1:00:abcdefghijkl", "spit:rt:1:orbit:1:01:abcdefghijkl", "spit:rj:0123456789ab", "spit:rw:0123456789ab",
    "spit:rx:0123456789ab", "spit:redo:1:1", "spit:ok:1:1", "spit:me:1", "spit:again:1", "skp:v:1:0", "skp:d:1",
    "admin_ban:1", "adm_stats:2026-12-01", "buyok:1", "buyno:1", "buyblk:1", "buyunblk:1", "buymgr:1",
)
# buttons of one player's panel: the shops first (a stranger used to be able to buy from them),
# then the prefixes the old list had wrong
PERSONAL = (
    "shop_buy:energy", "shop_confirm_buy:energy:1", "shop_do_buy:cap_small:1", "gemk_buy", "gemk_do_buy",
    "gemk_do_buy:1a2b", "gemk_ancient_do:1a2b", "sitem_do_buy:1", "gold_do_buy:1", "shield_do_buy:x:y",
    "gshield_do_buy:x:y", "pass_buy_do", "bld_buy_builder_do", "bld_upgrade:1", "wboss:hit", "sr:home",
    "mo:home", "mugen:swap", "dg:home", "rsch:pick:might", "today:all", "dsp:collect_all", "asc:home",
    "perk:home", "melt:menu", "enr:ask", "ally_leave_confirm",
)


def main():
    built = {}
    Application.run_polling = lambda self, *a, **k: built.setdefault("app", self)
    Application.run_webhook = lambda self, *a, **k: built.setdefault("app", self)
    from bot import main as bot_main

    bot_main.main()
    handlers = built["app"].handlers

    # Only the first matching handler of a group runs, so two «match everything» handlers in
    # one group means the second never does. That is how the lock was off for two weeks.
    for group, items in handlers.items():
        names = [h.callback.__name__ for h in items if isinstance(h, TypeHandler)]
        assert len(names) <= 1, f"group {group}: only {names[0]} runs, not {names[1:]}"
    where = [g for g, items in handlers.items() for h in items if getattr(h.callback, "__name__", "") == "guard"]
    others = [g for g, items in handlers.items() if any(isinstance(h, TypeHandler) for h in items) and -5 < g < 0]
    assert where == [-5] and others, (where, others)
    print("ok the guard runs, before the middlewares")

    patterns = [h.pattern for items in handlers.values() for h in items
                if isinstance(h, CallbackQueryHandler) and hasattr(h.pattern, "match")]
    for data in SHARED:
        assert gates.is_shared_callback(data) and not gates.is_personal_callback(data), data
        assert any(p.match(data) for p in patterns), f"no such button: {data}"
    for data in PERSONAL:
        assert gates.is_personal_callback(data) and not gates.is_shared_callback(data), data
        assert any(p.match(data) for p in patterns), f"no such button: {data}"
    for data in ("menu:shop", "noop"):
        assert not gates.is_personal_callback(data) and not gates.is_shared_callback(data), data
    print(f"ok {len(SHARED)} shared and {len(PERSONAL)} personal buttons")
    print("gates selftest passed")


if __name__ == "__main__":
    main()
