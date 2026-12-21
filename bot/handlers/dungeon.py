"""«سیاه‌چال» — the bot screens of game/dungeon.py (home, the run, shop, relics).

Every callback starts with «dg:». The run screen is drawn from the run's phase (doors / fight /
rune / merchant), so any tap that arrives late just redraws the current state.
"""

import html

from telegram import InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.repository import creature_name, get_or_create_user
from bot.buttons import BATTLE, CONFIRM, DANGER, NAV, PRIMARY, SHOP, back_btn, btn
from bot.utils import alert_text, run_db, safe_edit_message_text, send_screen
from game import constants, dungeon as D, relics
from game.creature import GameError
from game.emoji import get_emoji as _E   # «🆕 بخش‌های جدید» keys, set from the admin panel

_DIV = "━━━━━━━━━━━━━━━━━━━━"


def _bar(hp: int) -> str:
    full = max(0, min(5, round(hp / 20)))
    return "▰" * full + "▱" * (5 - full)


def _el(element: str) -> str:
    return constants.element_label(element)


def _fmt_left(seconds: int) -> str:
    days, rem = divmod(max(0, seconds), 86400)
    hours = rem // 3600
    return f"{days} روز و {hours} ساعت" if days else f"{hours} ساعت"


# ══════════════════════════ home ══════════════════════════
def _home_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    v = D.view(user)
    v["relics"] = len(relics.active(user)) if v["unlocked"] else 0
    return v


def _home_render(v: dict) -> tuple[str, InlineKeyboardMarkup]:
    if not v["unlocked"]:
        done = min(v["stage"], v["unlock_stage"])
        filled = round(10 * done / v["unlock_stage"])
        text = "\n".join([
            f"{_E('dungeon_pit')} <b>سیاه‌چال</b>",
            _DIV,
            f"🔒 بعد از فتح هر <b>{v['unlock_stage']}</b> مرحله‌ی دانجن باز می‌شه.",
            f"{'▰' * filled}{'▱' * (10 - filled)} <code>{done}</code>/<code>{v['unlock_stage']}</code>",
            _DIV,
            f"<i>یه سیاه‌چال پر از نبرد و در مرموز، با باس آخر، رون‌های سیاه و آثار باستانی</i> {_E('relic')}",
        ])
        return text, InlineKeyboardMarkup([[back_btn("menu:campaign", "بازگشت به دانجن")]])
    lines = [
        f"{_E('dungeon_pit')} <b>سیاه‌چال</b>",
        _DIV,
        f"{_E('dungeon_key')} کلید: <b>{v['keys']}</b> · روزی {v['daily_keys']} تا رایگان",
        *([f"      ⚠️ پره: از {v['key_cap']} تا به بالا، کلید رایگان اضافه نمی‌شه"] if v["keys"] >= v["key_cap"]
          else [f"      تا {v['key_cap']} تا برات جمع می‌شه"]),
        f"{_E('black_rune')} رون سیاه: <b>{v['black_runes']:,}</b>",
        f"{_E('shadow_core')} هسته‌ی سایه: <b>{v['shadow_cores']:,}</b>",
        f"🏆 ورود موفق: <code>{v['clears']}/{v['runs']}</code>",
        f"{_E('relic')} آثار فعال: {v['relics']}",
        "",
        f"{_E('endless')} عنصر هفته: <b>{_el(v['week_el'])}</b>",
        "      بیشتر دشمن‌ها این عنصرن",
        "✨ برکت هفته: " + " و ".join(_el(e) for e in v["week_favoured"]),
        f"      {round(D.WEEK_BOOST * 100)}% قدرت بیشتر",
    ]
    rows = []
    if v["run"]:
        st = v["run"]["state"]
        lines += [_DIV, f"⚠️ یه ورود نیمه‌کاره داری — <b>{_where(st)}</b>"]
        rows.append([btn("ادامه‌ی ورود", emoji_key="btn_dungeon", style=BATTLE, callback_data="dg:run")])
    else:
        lines += [_DIV, "<i>با تیم حمله‌ات وارد شو: 7 اتاق، سر هر اتاق چند در، آخرش باس.</i>",
                  "<i>جون هیولاها تا آخر ورود می‌مونه · هر ورود 1 کلید</i>"]
        entries = []
        for d in v["difficulties"]:
            if d["open"]:
                entries.append(btn(d["label"], emoji_key="btn_dungeon", style=BATTLE, callback_data=f"dg:start:{d['key']}"))
            else:
                lines.append(f"🔒 <i>سختی «{d['label']}» بعد از یه برد در سختی قبلی باز می‌شه.</i>")
        if v["endless_open"]:
            entries.append(btn("بی‌انتها", emoji_key="btn_dungeon_endless", style=BATTLE, callback_data="dg:start:endless"))
        else:
            lines.append("🔒 <i>«بی‌انتها» بعد از یه برد در سختی «سخت» باز می‌شه.</i>")
        rows += [entries[i:i + 2] for i in range(0, len(entries), 2)]   # two entries a row
    rows.append([
        btn("فرم سیاه", emoji_key="btn_shadow_form", style=PRIMARY, callback_data="dg:sh"),
        btn("جدول بی‌انتها", emoji_key="btn_rank", style=PRIMARY, callback_data="dg:lb"),
    ])
    rows.append([
        btn("فروشگاه", emoji_key="btn_dungeon_shop", style=SHOP, callback_data="dg:shop"),
        btn("آثار باستانی", emoji_key="btn_relics", style=SHOP, callback_data="dg:relics"),
    ])
    rows.append([back_btn("menu:hub_battle", "بازگشت به نبرد")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _dungeon_photo() -> str | None:
    from game.media import get_feature_image_path

    return get_feature_image_path("dungeon")


async def dungeon_home(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        try:
            await update.callback_query.answer()
        except TelegramError:
            pass   # already answered (opened through the «سیاه‌چال» menu button)
    v = await run_db(_home_sync, update.effective_user)
    text, kb = _home_render(v)
    return await send_screen(update, text, photo=_dungeon_photo(), parse_mode="HTML", reply_markup=kb)


# ══════════════════════════ the run ══════════════════════════
def _run_render(v: dict, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    run = v["run"]
    if run is None:
        return _home_render(v)
    st = run["state"]
    tier = D._diff(st.get("difficulty"))["label"]
    phase = st["phase"]
    lines = [f"{_E('dungeon_pit')} <b>سیاه‌چال · {tier}</b> · {_where(st, html_=True)}", _DIV]
    if note:
        lines += [note, _DIV]
    # on a fight the enemy name/power come first — burying them under the team + runes made
    # endless boss floors look like they had no boss at all (owner, 2026-11-24)
    if phase == "fight":
        e = st.get("enemy") or {}
        kind = {"elite": " 💀 <b>نخبه</b>", "boss": " 👑 <b>باس</b>"}.get(e.get("kind"), "")
        lines += [
            f"👹 دشمن: <b>{html.escape(str(e.get('name') or '—'))}</b> · {_el(e.get('element') or 'fire')}{kind}",
            f"💪 قدرت دشمن: <code>{int(e.get('power') or 0):,}</code>",
            _DIV,
        ]
        if st.get("first_strike"):
            lines.append("<i>«ضربه‌ی اول» فعاله: +۳۰٪ قدرت توی این نبرد.</i>")
        if st.get("ward"):
            lines.append("<i>«سپر سایه» آماده‌ست: اگه ببازی، هیولات با ۲۰٪ جون سرپا می‌مونه.</i>")
        lines.append("⚔️ <b>کی بجنگه؟</b>")
    for m in run["members"]:
        if m["hp"] <= 0:
            lines.append(f"💀 <s>{html.escape(m['name'])}</s> <i>از پا افتاده</i>")
        else:
            lines.append(f"🟢 <b>{html.escape(m['name'])}</b> · {_el(m['element'])} {_bar(m['hp'])} "
                         f"<code>{m['hp']}%</code> · 💪 <code>{m['now_power']:,}</code>")
    active = [D.rune_label(r) for r in dict.fromkeys(st["runes"])]
    ready = [D.rune_label(k) for k in ("first_strike", "ward") if st.get(k)]
    if active or ready:
        lines.append(f"{_E('black_rune')} <b>رون‌های فعال:</b>")
        lines += [f"  ▫️ <b>{label}</b>: <i>{desc}</i>" for label, desc in active]
        lines += [f"  ⚡ <b>{label}</b> آماده‌ست: <i>{desc}</i>" for label, desc in ready]
    loot = st["loot"]
    lines.append(f"{_E('dg_loot')} غنیمت: 💰 <code>{loot['coins']:,}</code> · 🧬 <code>{loot['dna']:,}</code> · {_E('black_rune')} <code>{loot['runes']}</code>")
    if st.get("log"):
        lines += [_DIV] + [f"<i>{html.escape(x)}</i>" for x in st["log"][-2:]]
    lines.append(_DIV)

    rows = []
    if phase == "doors":
        lines.append(f"{_E('dg_door')} <b>کدوم در رو باز می‌کنی؟</b>")
        if all(d in D.COMBAT_DOORS for d in st["doors"]):
            lines.append("<i>اینجا راهی جز نبرد نیست — بعد از هر اتاق آروم، اتاق بعدی نبرده.</i>")
        if "mystery" in st["doors"]:
            lines.append(f"{_E('dg_mystery')} <i>پشت در مرموز: گنج، تله یا کمین.</i>")
        rows.append([btn(f"{D.DOORS[d][0]} {D.DOORS[d][1]}", style=PRIMARY, callback_data=f"dg:d:{i}")
                     for i, d in enumerate(st["doors"])])
    elif phase == "fight":
        for m in run["members"]:
            if m["hp"] > 0:
                mark = "✅" if m.get("wins") else "❌"
                rows.append([btn(f"{mark} {m['name']} · {m['vs']:,}",
                                 style=CONFIRM if m.get("wins") else NAV, callback_data=f"dg:f:{m['id']}")])
    elif phase == "rune":
        lines.append(f"{_E('black_rune')} <b>یه رون انتخاب کن</b> (رون‌ها تا آخر همین ورود می‌مونن؛ هر کدوم یه بار):")
        for i, r in enumerate(st["rune_offer"]):
            label, desc = D.rune_label(r)
            lines.append(f"▫️ <b>{label}</b>: {desc}")
            rows.append([btn(label, style=SHOP, callback_data=f"dg:r:{i}")])
    elif phase == "merchant":
        lines.append("🛒 <b>تاجر سرگردان</b> یه رون با طلا بهت می‌فروشه:")
        for i, o in enumerate(st["merchant"]):
            label, desc = D.rune_label(o["rune"])
            lines.append(f"▫️ <b>{label}</b>: {desc} — <code>{int(o['price']):,}</code> طلا")
            rows.append([btn(f"{label} · {int(o['price']):,} طلا", style=SHOP, callback_data=f"dg:m:{i}")])
        rows.append([btn("رد شدن", style=NAV, callback_data="dg:m:x")])
    if v.get("heal_serums") and any(0 < m["hp"] < 100 for m in run["members"]):
        rows.append([btn(f"سرم ترمیم · {v['heal_serums']}", emoji_key="btn_serum_use", style=CONFIRM, callback_data="dg:h")])
    rows.append([btn("ترک سیاه‌چال", emoji_key="btn_cancel", style=DANGER, callback_data="dg:quit")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _where(st: dict, html_: bool = False) -> str:
    """«اتاق ۳ از ۷» / «باس» — or «طبقه ۱۲» / «باس طبقه ۲۰» in the endless dungeon."""
    room = st["room"]
    b = (lambda x: f"<b>{x}</b>") if html_ else (lambda x: x)
    c = (lambda x: f"<code>{x}</code>") if html_ else (lambda x: str(x))
    if st.get("endless"):
        return ("👑 " + b(f"باس طبقه‌ی {room}")) if room % D.ENDLESS_BOSS_EVERY == 0 else f"طبقه‌ی {c(room)}"
    return ("👑 " + b("باس سیاه‌چال")) if room > D.ROOMS else f"اتاق {c(room)} از {c(D.ROOMS)}"


def _finish_render(fin: dict, v: dict) -> tuple[str, InlineKeyboardMarkup]:
    loot = fin["loot"]
    head = {
        "won": "🏆 <b>باس سیاه‌چال رو شکست دادی!</b>",
        "lost": "💀 <b>تیمت از پا افتاد…</b>",
        "quit": f"{_E('dg_door')} <b>از سیاه‌چال بیرون اومدی.</b>",
    }[fin["status"]]
    if fin.get("endless"):
        head = (f"{_E('endless')} <b>سفرت توی بی‌انتها تموم شد</b>" if fin["status"] == "lost" else f"{_E('dg_door')} <b>از بی‌انتها بیرون اومدی.</b>")
    lines = [head, _DIV]
    if fin.get("endless"):
        lines += [f"🏁 رسیدی به طبقه‌ی <b>{fin['floor']}</b>"
                  + (" — <b>رکورد جدید این هفته!</b> 🎉" if fin.get("new_record") else ""),
                  f"🏆 رکورد هفته‌ات: طبقه‌ی <code>{fin['week_best']}</code> · رتبه‌ی <code>{fin['rank'] or '—'}</code>", _DIV]
    if fin["share"] < 1:
        lines.append(f"<i>نصف غنیمت جمع‌شده بهت رسید (رسیدی به {'باس' if fin['room'] > D.ROOMS else 'اتاق ' + str(fin['room'])}).</i>")
    lines += [
        f"💰 طلا: <code>+{loot['coins']:,}</code>",
        f"🧬 دی‌ان‌ای: <code>+{loot['dna']:,}</code>",
        f"{_E('black_rune')} رون سیاه: <code>+{loot['runes']}</code>",
    ]
    if loot.get("cores"):
        lines.append(f"{_E('shadow_core')} هسته‌ی سایه: <code>+{loot['cores']}</code>")
    if fin.get("mat_dust"):
        lines.append(f"{_E('metal_dust')} خاکه: <code>+{fin['mat_dust']:,}</code>")
    if fin.get("mat_shards"):
        lines.append(f"{_E('star_shard')} خرده: <code>+{fin['mat_shards']}</code>")
    if fin.get("star_core"):
        lines.append(f"{_E('star_core')} هسته‌ی ستاره: <code>+1</code>")
    if fin.get("unlocked"):
        lines += [_DIV, f"🔓 <b>سختی «{html.escape(str(fin['unlocked']))}» باز شد!</b>"]
    if fin.get("badge"):
        b_icon = fin['badge'][0]
        b_title = html.escape(str(fin['badge'][1]))
        lines += [_DIV, f"{b_icon} <b>نشان جدید: {b_title}</b>\n<i>از این به بعد کنار اسم آزمایشگاهت دیده می‌شه.</i>"]
    if fin.get("relic"):
        r = fin["relic"]
        r_lbl = html.escape(str(r['label']))
        r_desc = html.escape(str(r['desc']))
        lines += [_DIV, f"{_E('relic')} <b>اثر باستانی: {r_lbl}</b>",
                  f"<i>{r_desc}</i>",
                  "⏳ " + ("۳ روز به زمانش اضافه شد" if r["extended"] else "۳ روز فعاله")]
    # «سیاه‌چال» comes first and «دوباره» only asks: the again-button sat exactly where the fight
    # button had been, so tapping fast through a run started the next one and spent a key
    # without the player noticing («کلیدم ۴ بود دوتا هس», 2026-11-16)
    rows = [[btn("سیاه‌چال", emoji_key="btn_dungeon", style=NAV, callback_data="dg:home")]]
    if v["keys"] > 0:
        rows.append([btn(f"دوباره · {v['keys']} کلید", emoji_key="btn_dungeon", style=BATTLE,
                         callback_data=f"dg:again:{fin.get('difficulty', 'normal')}")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _act_sync(tg_user, action: str, arg):
    user, _ = get_or_create_user(tg_user)
    out = None
    if action == "start":
        D.start(user, arg or "normal")
    elif action == "door":
        out = D.choose_door(user, arg)
    elif action == "fight":
        out = D.fight(user, arg)
    elif action == "rune":
        out = D.pick_rune(user, arg)
    elif action == "merchant":
        out = D.merchant_buy(user, arg)
    elif action == "quit":
        out = D.quit_run(user)
    elif action == "heal":
        from game import serums

        out = serums.use(user, "heal")
    v = D.view(user)
    # no run any more (a stale «ادامه‌ی ورود» tap) → _run_render falls back to the home screen
    v["relics"] = len(relics.active(user)) if v["unlocked"] else 0
    return out, v


def _fight_note(out: dict) -> str:
    member_name = html.escape(str(out.get('member', '')))
    if out.get("won"):
        got = out.get("got") or {}
        return (f"✅ <b>{member_name}</b> برد! (<code>{out['mine']:,}</code> در برابر <code>{out['theirs']:,}</code>)"
                f" · −{out.get('hp_lost', 0)}٪ جون\n{_E('dg_loot')} +{got.get('coins', 0):,} طلا · +{got.get('dna', 0):,} دی‌ان‌ای · +{got.get('runes', 0)} {_E('black_rune')}")
    if out.get("warded"):
        return (f"🛡 <b>{member_name}</b> باخت ولی «سپر سایه» با ۲۰٪ جون سرپا نگهش داشت "
                f"(<code>{out['mine']:,}</code> در برابر <code>{out['theirs']:,}</code>).")
    return (f"❌ <b>{member_name}</b> باخت و از پا افتاد "
            f"(<code>{out['mine']:,}</code> در برابر <code>{out['theirs']:,}</code>). یکی دیگه رو بفرست!")


async def dungeon_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    cmd = parts[1]
    action, arg = {
        "run": ("view", None), "start": ("start", None),
        "d": ("door", None), "f": ("fight", None), "r": ("rune", None), "m": ("merchant", None),
        "quitok": ("quit", None), "h": ("heal", None),
    }.get(cmd, (None, None))
    if cmd == "again":   # «دوباره» from the end screen: one more tap, so a key is never spent by accident
        tier = parts[2] if len(parts) > 2 else "normal"
        label = D.ENDLESS_DIFF["label"] if tier == D.ENDLESS else D.DIFFICULTIES.get(tier, D.DIFFICULTIES["normal"])["label"]
        await query.answer()
        await send_screen(
            update,
            f"{_E('dungeon_key')} <b>دوباره وارد «{html.escape(label)}» بشی؟</b>\n\nیه کلید خرج می‌شه.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [btn("آره، ورود", emoji_key="btn_confirm", style=BATTLE, callback_data=f"dg:start:{tier}")],
                [btn("نه، سیاه‌چال", emoji_key="btn_dungeon", style=NAV, callback_data="dg:home")],
            ]),
        )
        return
    if cmd == "quit":
        await query.answer()
        await safe_edit_message_text(
            query,
            f"{_E('dg_door')} <b>از سیاه‌چال بیرون بیای؟</b>\n\nنصف غنیمتی که تا الان جمع کردی بهت می‌رسه و کلیدت برنمی‌گرده.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                btn("بیرون بیا", emoji_key="btn_confirm", style=DANGER, callback_data="dg:quitok"),
                btn("ادامه می‌دم", emoji_key="btn_cancel", style=NAV, callback_data="dg:run"),
            ]]),
        )
        return
    if action is None:
        await query.answer()
        return
    if cmd == "start":
        arg = parts[2] if len(parts) > 2 else "normal"
    elif cmd in ("d", "f", "r"):
        arg = int(parts[2])
    elif cmd == "m":
        arg = None if parts[2] == "x" else int(parts[2])
    try:
        out, v = await run_db(_act_sync, update.effective_user, action, arg)
    except D.EmptyTeamError as exc:
        # no dead end: the note comes with the way to fill the team (and back here after)
        await query.answer()
        await send_screen(update, f"⚠️ <b>{html.escape(str(exc))}</b>\n\nتا ۳ هیولا انتخاب کن و بعد برگرد و وارد شو.",
                          parse_mode="HTML", reply_markup=InlineKeyboardMarkup([
                              [btn("چیدن تیم حمله", emoji_key="btn_team", style=PRIMARY, callback_data="dg_team")],
                              [back_btn("dg:home", "بازگشت به سیاه‌چال")]]))
        return
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer()
    note = ""
    photo = _dungeon_photo()  # keep the same photo card so group edits don't tear down the message
    if isinstance(out, dict) and out.get("finish"):
        text, kb = _finish_render(out["finish"], v)
        await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=kb)
        return
    if action == "door" and isinstance(out, dict) and out.get("mystery"):
        note = _E("dg_mystery") + " " + {"treasure": "پشت در مرموز <b>گنج</b> بود!", "trap": "پشت در مرموز <b>تله</b> بود!",
                                         "ambush": "پشت در مرموز <b>کمین</b> بود — آماده‌ی نبرد شو!"}[out["mystery"]]
    elif action == "fight":
        note = _fight_note(out)
    elif action == "rune":
        note = f"{_E('black_rune')} «{D.rune_label(out['rune'])[0]}» گرفتی."
    elif action == "heal":
        note = f"{_E('serum_heal')} سرم ترمیم · {html.escape(out['note'])}"
    text, kb = _run_render(v, note)
    await send_screen(update, text, photo=photo, parse_mode="HTML", reply_markup=kb)


# ══════════════════════════ shop & relics ══════════════════════════
def _shop_render(v: dict, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    lines = [f"{_E('black_rune')} <b>فروشگاه سیاه‌چال</b>", _DIV, f"{_E('black_rune')} رون سیاه: <code>{v['black_runes']}</code>"]
    if note:
        lines += [_DIV, note]
    odds = [f"{_E('chest_magical' if i['key'] == 'magical_chest' else 'chest_mega')} {i['label']}: <b>{i['odds']}</b>"
            for i in v["shop"] if i.get("odds")]
    if odds:
        lines += [_DIV, *odds, "<i>جعبه‌ها همون لحظه‌ی خرید باز می‌شن؛ حداقلش به کاپ فعلیت بستگی داره.</i>"]
    rows = []
    for item in v["shop"]:
        if item["left"] == 0:
            label, style = f"{item['label']} · امروز خریدی", NAV
        else:
            cap = " (روزی ۱)" if item["left"] is not None else ""
            label, style = f"{item['label']} · {item['price']} 🔮{cap}", SHOP if v["black_runes"] >= item["price"] else NAV
        rows.append([btn(label, style=style, callback_data=f"dg:buy:{item['key']}")])
    rows.append([back_btn("dg:home", "بازگشت به سیاه‌چال")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _buy_sync(tg_user, key):
    user, _ = get_or_create_user(tg_user)
    got = D.shop_buy(user, key)
    note = f"✅ «{got['label']}» خریدی."
    if got.get("relic"):
        note += f"\n{_E('relic')} {got['relic']['label']}: <i>{got['relic']['desc']}</i>"
    if got.get("item") is not None:
        note += f"\n⚔️ {html.escape(got['item'].name)}"
    if got.get("chest"):   # opened on the spot: show all of it — the creature / gear too, not just the gold
        from bot.loot_text import chest_card

        note = f"✅ «{got['label']}» خریدی و همون لحظه باز شد:\n\n" + chest_card(got["chest"])
    return note, D.view(user)


async def dungeon_shop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    note = ""
    if parts[1] == "buy":
        try:
            note, v = await run_db(_buy_sync, update.effective_user, parts[2])
        except GameError as exc:
            await query.answer(alert_text(exc), show_alert=True)
            return
    else:
        v = await run_db(_home_sync, update.effective_user)
    await query.answer()
    text, kb = _shop_render(v, note)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _relics_sync(tg_user):
    user, _ = get_or_create_user(tg_user)
    return relics.album(user)


async def dungeon_relics(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    rows = await run_db(_relics_sync, update.effective_user)
    await query.answer()
    lines = [f"{_E('relic')} <b>آثار باستانی</b>", _DIV,
             f"<i>از باس سیاه‌چال میان و {relics.RELIC_DAYS} روز فعالن؛ اگه دوباره بگیریش "
             f"{relics.RELIC_DAYS} روز اضافه می‌شه (تا {relics.RELIC_MAX_DAYS} روز).</i>", _DIV]
    for r in rows:
        if r["active"]:
            lines.append(f"🟢 <b>{r['label']}</b>: {r['desc']}\n    ⏳ {_fmt_left(r['seconds_left'])} مونده")
        elif r["times"]:
            lines.append(f"⚪️ {r['label']}: {r['desc']} <i>(تموم شده)</i>")
        else:
            lines.append(f"🔒 <i>{r['label']}: ؟</i>")
    await safe_edit_message_text(query, "\n".join(lines), parse_mode="HTML",
                                 reply_markup=InlineKeyboardMarkup([[back_btn("dg:home", "بازگشت به سیاه‌چال")]]))


# ══════════════════════════ «فرم سیاه» ══════════════════════════
def _shadow_sync(tg_user, action: str | None, cid: int | None):
    from game import shadow

    user, _ = get_or_create_user(tg_user)
    done = None
    if action == "ok":
        done = shadow.ascend(user, cid)
    prof = D.profile(user) if D.unlocked(user) else None
    return {"rows": shadow.candidates(user), "cores": prof.shadow_cores if prof else 0,
            "coins": type(user).objects.values_list("coins", flat=True).get(id=user.id), "done": done}


def _shadow_render(v: dict, focus: int | None = None) -> tuple[str, InlineKeyboardMarkup]:
    from game import shadow

    lines = ["🌑 <b>فرم سیاه</b>", _DIV,
             f"{_E('shadow_core')} هسته‌ی سایه: <code>{v['cores']}</code> · 💰 طلا: <code>{v['coins']:,}</code>",
             f"<i>هیولای اساطیری ۵ ستاره‌ای که قدرتش به سقف ({constants.MAX_KAIJU_POWER:,}) رسیده، با هسته‌ی سایه "
             f"تا {constants.SHADOW_MAX_LEVEL} سطح فرم سیاه می‌گیره: هر سطح +{constants.SHADOW_POWER_PER_LEVEL} قدرت "
             f"و سقفش هم همون‌قدر بالا می‌ره. هسته از باس کابوس (حتماً)، باس سخت (گاهی)، طبقه‌ی ۳۰ بی‌انتها، جدول هفتگی یا فروشگاه سیاه‌چال میاد.</i>", _DIV]
    if v.get("done"):
        d = v["done"]
        lines += [f"✨ <b>{html.escape(d['creature'].name)} به {shadow.LEVEL_NAMES[d['level']]} رسید!</b>"
                  + ("\n👑 <b>ارباب سایه شدی!</b> نشان 🌑 کنار اسمت نشست." if d["lord"] else ""), _DIV]
    rows = []
    if not v["rows"]:
        lines.append("<i>هنوز هیولای اساطیری ۵ ستاره نداری.</i>")
    for r in v["rows"][:8]:
        c = r["creature"]
        lvl = f" · {shadow.LEVEL_NAMES[r['level']]}" if r["level"] else ""
        lines.append(f"{'🌑' if r['level'] else '▫️'} <b>{html.escape(c.name)}</b>{lvl} · 💪 <code>{r['power']:,}</code>")
        if r["next"] is None:
            lines.append("   👑 <i>آخرین سطح</i>")
        elif not r["ok"]:
            lines.append(f"   <i>{html.escape(r['why'])}</i>")
        else:
            nxt = r["next"]
            lines.append(f"   سطح بعد: {_E('shadow_core')} <code>{nxt['cores']}</code> هسته · 💰 <code>{nxt['coins']:,}</code> طلا")
            if focus == c.id:
                rows.append([btn(f"تأیید: {creature_name(c)} ← {shadow.LEVEL_NAMES[r['level'] + 1]}", emoji_key="btn_confirm",
                                 style=CONFIRM, callback_data=f"dg:shok:{c.id}")])
            else:
                rows.append([btn(f"{creature_name(c)} ← {shadow.LEVEL_NAMES[r['level'] + 1]}", emoji_key="btn_shadow_form",
                                 style=PRIMARY, callback_data=f"dg:sha:{c.id}")])
    rows.append([back_btn("dg:home", "بازگشت به سیاه‌چال")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def shadow_screen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    action = {"sha": "ask", "shok": "ok"}.get(parts[1])
    cid = int(parts[2]) if len(parts) > 2 else None
    try:
        v = await run_db(_shadow_sync, update.effective_user, action, cid)
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✨ فرم سیاه!" if v.get("done") else None)
    text, kb = _shadow_render(v, focus=cid if action == "ask" else None)
    await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


# ══════════════════════════ «بی‌انتها»: the weekly table ══════════════════════════
def _board_sync(tg_user):
    from bio_lab.repository import lab_mention

    user, _ = get_or_create_user(tg_user)
    b = D.board(user)
    b["rows"] = [dict(r, name=lab_mention(r["user"])) for r in b["rows"]]
    if b["last"]:
        from bio_lab.models import User as U

        ids = [r["user_id"] for r in b["last"]["results"][:3]]
        names = {u.id: lab_mention(u) for u in U.objects.filter(id__in=ids)}
        b["last_top"] = [(r["rank"], names.get(r["user_id"], "—"), r["floor"]) for r in b["last"]["results"][:3]]
    return b


async def dungeon_board(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    b = await run_db(_board_sync, update.effective_user)
    await query.answer()
    text, kb = _board_render(b)
    await safe_edit_message_text(query, text, parse_mode="HTML", reply_markup=kb)


def _board_render(b: dict) -> tuple[str, InlineKeyboardMarkup]:
    days, rem = divmod(b["left"], 86400)
    lines = [f"{_E('endless')} <b>جدول هفتگی سیاه‌چال بی‌انتها</b>", _DIV,
             f"⏳ <code>{days}</code> روز و <code>{rem // 3600}</code> ساعت تا پایان هفته", _DIV]
    medals = ("🥇", "🥈", "🥉")
    if not b["rows"]:
        lines.append("<i>هنوز کسی این هفته وارد بی‌انتها نشده — اولین نفر باش!</i>")
    for r in b["rows"]:
        lines.append(f"{medals[r['rank'] - 1] if r['rank'] <= 3 else str(r['rank']) + '.'} {r['name']} — طبقه‌ی <code>{r['floor']}</code>")
    if b["rows"]:   # ties on a floor are common (the boss floors are walls): say how they're broken
        lines.append("<i>رتبه به ترتیب طبقه‌ست؛ اگه طبقه برابر باشه، اونی که زودتر رسیده بالاتره.</i>")
    lines.append(_DIV)
    lines.append(f"📍 تو: طبقه‌ی <code>{b['mine']['floor']}</code> · رتبه‌ی <code>{b['mine']['rank']}</code>" if b["mine"]
                 else "📍 تو هنوز این هفته طبقه‌ای ثبت نکردی.")
    lines += [_DIV, "🎁 <b>جایزه‌ی آخر هفته:</b>",
              f"🥇 ۳۰۰ {_E('black_rune')} + ۵ {_E('shadow_core')} · 🥈 ۲۰۰ {_E('black_rune')} + ۴ {_E('shadow_core')} · 🥉 ۱۵۰ {_E('black_rune')} + ۳ {_E('shadow_core')}",
              f"۴ تا ۱۰: ۸۰ {_E('black_rune')} + ۱ {_E('shadow_core')}"]
    if b.get("last_top"):
        lines += [_DIV, f"🏁 <b>برنده‌های هفته‌ی قبل ({b['last']['week']}):</b>"]
        lines += [f"{medals[rank - 1]} {name} — طبقه‌ی <code>{floor}</code>" for rank, name, floor in b["last_top"]]
    return "\n".join(lines), InlineKeyboardMarkup([[back_btn("dg:home", "بازگشت به سیاه‌چال")]])


async def dungeon_week_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pays last week's «بی‌انتها» top 10 once the week turns over, and DMs them."""
    import asyncio

    from telegram.error import TelegramError

    try:
        dms = await run_db(D.settle_due_week)
    except Exception:  # noqa: BLE001 — a settle hiccup must not stop the job queue
        import logging

        logging.getLogger(__name__).exception("dungeon week settle failed")
        return
    for uid, text in dms:
        try:
            await context.bot.send_message(chat_id=uid, text=text, parse_mode="HTML")
        except TelegramError:
            pass
        await asyncio.sleep(0.05)


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(dungeon_board, pattern=r"^dg:lb$"))
    if application.job_queue:
        application.job_queue.run_repeating(dungeon_week_job, interval=1800, first=90)
    application.add_handler(CallbackQueryHandler(dungeon_home, pattern=r"^dg:home$"))
    application.add_handler(CallbackQueryHandler(dungeon_shop, pattern=r"^dg:(shop|buy:[a-z_]+)$"))
    application.add_handler(CallbackQueryHandler(dungeon_relics, pattern=r"^dg:relics$"))
    application.add_handler(CallbackQueryHandler(dungeon_callback, pattern=r"^dg:(run|start(:[a-z]+)?|again(:[a-z]+)?|quit|quitok|h|d:\d+|f:\d+|r:\d+|m:(\d+|x))$"))
    application.add_handler(CallbackQueryHandler(shadow_screen, pattern=r"^dg:(sh|sha:\d+|shok:\d+)$"))
