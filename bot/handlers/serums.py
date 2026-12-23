"""«آزمایشگاه سرم» and «انبار» — the bot screens of game/serums.py and the backpack (prize boxes
waiting to be opened, speed-up cards, serums).

Callbacks: «sr:» for the lab (home, b:<kind> brew, u:<kind> use, c:<kind> put a chosen serum
back, n notify, up upgrades, ug:<kind> start an upgrade, d the «حذف سرم» screen, dk:<q|s>:<kind>:<n>
the how-many picker for a queued / shelf kind, dx:<q|s>:<kind>:<n> remove n of them, da / dax ask /
remove everything, f / fy:<price> ask / finish all the brewing with diamonds; dq / ds / dy are the
older one-by-one buttons, still answered for messages sent before), «bp:home» for the backpack.
"""

from pathlib import Path

from django.conf import settings
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.repository import get_or_create_user
from bot import nav
from bot.buttons import BUILD, CONFIRM, DANGER, NAV, PRIMARY, SHOP, back_btn, btn
from bot.nav import ORIGINS
from bot.utils import RichHtml, html_table, rich_page, run_db, safe_edit_message_text, send_screen
from game import serums as SR
from game.blackmarket import format_time_remaining as _left
from game.creature import GameError
from game.emoji import get_emoji

_DIV = "──────────"

# Short «کجا» labels for the lab table (full where-text is too wide for a cell).
_WHERE_SHORT = {
    "rage": "آرنا",
    "tracker": "شکار",
    "warrior": "اتک گروه",
    "shell": "دفاع آرنا",
    "heal": "دانجن",
    "slayer": "غول",
}


class _Icons:
    """«سرم خشم» … icons: the panel keys serum_<kind> («🆕 بخش‌های جدید»), read at render time."""

    def __getitem__(self, kind: str) -> str:
        return get_emoji(f"serum_{kind}")


_ICON = _Icons()


def _photo(level: int) -> Path:
    base = Path(settings.BASE_DIR) / "assets" / "images" / "buildings"
    p = base / f"bld_serum_lab_lvl{max(1, min(5, level))}.jpg"
    return p if p.exists() else base / "bld_serum_lab.jpg"


# ── the «سر بزنگاه» toggle on an action screen (arena attack, hunt card, group «اتک», boss) ──
def moment_lines(m: dict | None) -> list[str]:
    """The serum part of an action card (empty when there is nothing to offer)."""
    if not m:
        return []
    icon = _ICON[m["kind"]]
    if m["on"]:
        return [f"{icon} <b>سرم {m['label']} انتخاب شد</b> (سطح {m['level']})",
                f"<i>{m['effect']} · اگه نخوای، با دکمه‌ی سرم برش گردون توی قفسه.</i>"]
    return [f"{icon} سرم {m['label']} داری: <code>{m['stock']}</code> عدد (سطح {m['level']})",
            f"<i>{m['effect']} · فقط اگه خودت انتخابش کنی خرج می‌شه.</i>"]


def moment_btn(m: dict | None, callback_data: str):
    """The toggle button for that serum, or None."""
    if not m:
        return None
    if m["on"]:
        if m.get("spent"):
            return None
        return btn(f"برداشتن سرم {m['label']}", emoji_key="btn_serum_use", style=NAV, callback_data=callback_data)
    return btn(f"سرم {m['label']} · {m['stock']}", emoji_key="btn_serum_use", style=CONFIRM, callback_data=callback_data)


def moment_locked_lines(kind: str = "rage") -> list[str]:
    """Caption lines when the opponent's cup blocks this arena serum."""
    label = SR.KINDS[kind]["label"]
    return [f"🔒 سرم {label} روی این حریف قفله.",
            f"<i>{SR.TARGET_NO_SERUM_TEXT}</i>"]


def moment_locked_btn(kind: str = "rage", *, callback_data: str = "arena_srm_lock"):
    """Locked inline button (lock glyph in the label — colour alone is never the cue)."""
    label = SR.KINDS[kind]["label"]
    return btn(f"🔒 سرم {label}", emoji_key="btn_serum_use", style=NAV, callback_data=callback_data)


def moment_toast(m: dict | None, kind: str) -> str:
    if m and m["on"]:
        return f"سرم {m['label']} برای این کار انتخاب شد."
    return f"سرم {SR.KINDS[kind]['label']} برگشت توی قفسه."


# ── the lab ─────────────────────────────────────────────────────────────────────
def _counts(kinds_in_order: list[str]) -> list[tuple[str, int]]:
    """[(kind, how many)] in first-seen order."""
    out: dict[str, int] = {}
    for k in kinds_in_order:
        out[k] = out.get(k, 0) + 1
    return list(out.items())


def _fx_short(k: dict) -> str:
    """Compact effect for a table cell (full sentence is too wide)."""
    if not k["unlocked"]:
        return "—"
    v = SR.effect(k["key"], k["level"])
    key = k["key"]
    if key == "tracker":
        return f"×{v:g} جایزه"
    if key == "heal":
        return f"+{v:g}٪ جون"
    if key == "slayer":
        return f"+{v:g}٪ آسیب"
    if key == "shell":
        return f"+{v:g}٪ دفاع"
    return f"+{v:g}٪ قدرت"


def _lab_keyboard(st: dict) -> InlineKeyboardMarkup:
    kinds = st["kinds"]
    brew = [btn(
                f"{k['label']} · {k.get('brew_cost', st['brew_cost']):,}",
                emoji_key="btn_serum_brew", style=BUILD, callback_data=f"sr:b:{k['key']}",
            )
            for k in kinds if k["unlocked"]]
    acts = []
    for k in kinds:
        if k["moment"] and k["armed"]:
            acts.append(btn(f"برداشتن {k['label']}", emoji_key="btn_cancel", style=NAV, callback_data=f"sr:c:{k['key']}"))
        elif k["unlocked"] and k["stock"] and not k["moment"]:
            acts.append(btn(f"مصرف {k['label']}", emoji_key="btn_serum_use", style=CONFIRM, callback_data=f"sr:u:{k['key']}"))
    rows = [brew[i:i + 2] for i in range(0, len(brew), 2)] + [acts[i:i + 2] for i in range(0, len(acts), 2)]
    if st.get("finish"):
        f = st["finish"]
        rows.append([btn(f"همه · {f['cost']} الماس", emoji_key="btn_instant", style=SHOP, callback_data="sr:f")])
    mid = []
    if st["queue"] or st["stock_total"]:
        mid.append(btn("حذف سرم", emoji_key="btn_delete", style=NAV, callback_data="sr:d"))
    if not st.get("group"):
        mid.append(btn(
            "اعلان آماده‌شدن: " + ("روشن" if st.get("notify") else "خاموش"),
            emoji_key="btn_notify", style=NAV, callback_data="sr:n",
        ))
    if mid:
        rows.append(mid)
    # Last content row: ارتقا | انبار. DM also gets «بازگشت» (group stays without it —
    # typed «سرم» has nowhere private to jump back to).
    if st.get("group"):
        back = st.get("back") or ("bp:home", "انبار")
        bag = back_btn(back[0], "انبار" if back[0].startswith("bp:") else back[1])
    else:
        bag = btn("انبار", emoji_key="btn_backpack", style=SHOP, callback_data="bp:home:sr")
    rows.append([
        btn("ارتقای سرم‌ها", emoji_key="btn_serum_up", style=PRIMARY, callback_data="sr:up"),
        bag,
    ])
    if not st.get("group"):
        cb, label = st.get("back") or ("menu:hub_base", "پایگاه")
        rows.append([back_btn(cb, label)])
    return InlineKeyboardMarkup(rows)


def _lab_render(st: dict, note: str = "") -> tuple[str | RichHtml, InlineKeyboardMarkup]:
    if not st["level"]:
        text = "\n".join([
            f"{get_emoji('serum_lab')} <b>آزمایشگاه سرم</b>", _DIV,
            "🔒 هنوز ساخته نشده.",
            "از سطح ۲ تالار مِهر توی «ساختمان‌ها» می‌سازیش.", _DIV,
            "<i>سرم‌ها مثل اسپل‌ها هستن: می‌سازی، صبر می‌کنی و سر بزنگاه مصرف می‌کنی.</i>",
        ])
        return text, InlineKeyboardMarkup([[btn("ساختمان‌ها", emoji_key="btn_buildings", style=PRIMARY, callback_data="menu:buildings")]])

    kinds = st["kinds"]
    caption = ""
    if note:
        caption += note.strip().replace("\n", "<br/>") + "<br/>"
    caption += (
        f"🧪 <b>آزمایشگاه سرم</b> · سطح {st['level']}<br/>"
        f"🧴 قفسه <code>{st['stock_total']}/{st['capacity']}</code> · "
        f"⏱ هر سرم <code>{st['brew_minutes']}</code> دقیقه"
    )
    if st["all_in"] is not None and st["all_in"] > 0 and st["queue"]:
        first = (
            f"اولی {_left(st['next_in'])} · "
            if len(st["queue"]) > 1 and st["next_in"] != st["all_in"] else ""
        )
        caption += f"<br/>⏳ صف: {first}همه {_left(st['all_in'])}"
    elif st["queue"]:
        caption += "<br/>⏸ آماده‌ست ولی قفسه جا نداره"
    if st["upgrading"]:
        caption += f"<br/>⏫ ارتقای «{st['upgrading']['label']}»: {_left(st['upgrading']['left'])}"
    for k in kinds:
        if not k["armed"]:
            continue
        if k["key"] == "shell" and st.get("shell_left"):
            caption += (
                f"<br/>✅ فعال: {_ICON['shell']} <b>{k['label']}</b> · "
                f"{_left(st['shell_left'])} دفاع"
            )
        else:
            caption += (
                f"<br/>📌 انتخاب‌شده: {_ICON[k['key']]} <b>{k['label']}</b> · "
                f"{_WHERE_SHORT.get(k['key'], k['where'])}"
            )

    serum_rows = []
    for k in kinds:
        if k["unlocked"]:
            lvl = str(k["level"])
            stock = f"×{k['stock']}" if k["stock"] else "—"
        else:
            lvl = f"🔒{k['unlock']}"
            stock = "—"
        serum_rows.append([
            f"{_ICON[k['key']]} {k['label']}",
            lvl,
            stock,
            _fx_short(k),
            _WHERE_SHORT.get(k["key"], k["where"]),
        ])
    blocks = [html_table(["سرم", "سطح", "قفسه", "اثر", "کجا"], serum_rows)]

    if st["queue"]:
        labels = {k["key"]: k["label"] for k in kinds}
        lefts = st.get("queue_left") or []
        q_rows = []
        for i, kind in enumerate(st["queue"]):
            left = lefts[i] if i < len(lefts) else None
            if left is None:
                status, remain = "در صف", "—"
            elif left <= 0:
                status, remain = "آماده", "قفسه پر"
            else:
                status, remain = "در حال ساخت", _left(left)
            q_rows.append([
                f"{_ICON[kind]} {labels.get(kind, kind)}",
                status,
                remain,
            ])
        blocks.append("<p>⚗️ در صف ساخت:</p>")
        blocks.append(html_table(["سرم", "وضعیت", "مانده"], q_rows))

    return rich_page(caption, *blocks), _lab_keyboard(st)


def _mini_render(st: dict, note: str = "", just: tuple[str, int] | None = None) -> tuple[str, InlineKeyboardMarkup]:
    """The small group answer to «سرم غول ۲»: what happened, one status line, and only «لغو» and
    «تموم کردن با الماس». `just` = (kind, n) brewed by this word — «لغو» takes back only those."""
    lines = [note] if note else []
    labels = {k["key"]: k["label"] for k in st["kinds"]}
    if st["queue"]:
        parts = [f"{labels[k]}" + (f" ×{n}" if n > 1 else "") for k, n in _counts(st["queue"])]
        when = f" · آماده تا {_left(st['all_in'])}" if st["all_in"] else ""
        lines.append(f"⏳ در حال ساخت: {'، '.join(parts)}{when}")
    lines.append(f"🧴 قفسه <code>{st['stock_total']}/{st['capacity']}</code>")
    # the same look as the yes / no of the diamond confirm: the action CONFIRM, «لغو» NAV
    row = []
    if st.get("finish"):
        row.append(btn(f"تموم کن · {st['finish']['cost']} الماس", emoji_key="btn_confirm", style=CONFIRM, callback_data="sr:f"))
    if st["queue"]:
        if just and st["queue"].count(just[0]) >= 1:
            n = min(just[1], st["queue"].count(just[0]))
            row.append(btn("لغو", emoji_key="btn_cancel", style=NAV, callback_data=f"sr:xk:{just[0]}:{n}"))
        else:
            row.append(btn("لغو همه", emoji_key="btn_cancel", style=NAV, callback_data="sr:xq"))
    rows = [row] if row else []
    # a full shelf: the ways to make room right under the message
    if st["capacity"] and st["stock_total"] + len(st["queue"]) >= st["capacity"]:
        shelf = [k for k in st["kinds"] if k["stock"]]
        dels = [btn(f"حذف {k['label']} (×{k['stock']})", emoji_key="btn_delete", style=DANGER,
                    callback_data=f"sr:dk:s:{k['key']}:1") for k in shelf]
        rows += [dels[i:i + 2] for i in range(0, len(dels), 2)]
        if st["stock_total"] + len(st["queue"]) > 1:
            rows.append([btn("حذف همه", emoji_key="btn_delete", style=DANGER, callback_data="sr:da")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _del_render(st: dict, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    """«حذف سرم»: pick a kind in the queue (cancel, دی‌ان‌ای back) or on the shelf (thrown away, no
    refund) — the next screen asks how many — or «حذف همه»."""
    labels = {k["key"]: k["label"] for k in st["kinds"]}
    lines = [f"{get_emoji('delete')} <b>حذف سرم</b>", _DIV]
    if note:
        lines += [note, _DIV]
    rows = []
    queued = _counts(st["queue"])
    if queued:
        lines.append("⚗️ <b>در حال ساخت</b> · <i>لغو کنی دی‌ان‌ای‌ش کامل برمی‌گرده</i>")
        for k, n in queued:
            lines.append(f"   {_ICON[k]} {labels[k]} ×{n}")
            rows.append([btn(f"لغو {labels[k]} (×{n})", emoji_key="btn_cancel", style=NAV, callback_data=f"sr:dk:q:{k}:1")])
    shelf = [k for k in st["kinds"] if k["stock"]]
    if shelf:
        if queued:
            lines.append("")
        lines.append("📦 <b>روی قفسه</b> · <i>دور ریختن جا باز می‌کنه ولی دی‌ان‌ای برنمی‌گرده</i>")
        for k in shelf:
            lines.append(f"   {_ICON[k['key']]} {k['label']} ×{k['stock']}")
            rows.append([btn(f"دور ریختن {k['label']} (×{k['stock']})", emoji_key="btn_delete", style=DANGER, callback_data=f"sr:dk:s:{k['key']}:1")])
    if not queued and not shelf:
        lines.append("<i>نه سرمی در حال ساخت داری نه روی قفسه.</i>")
    elif len(st["queue"]) + st["stock_total"] > 1:
        rows.append([btn("حذف همه", emoji_key="btn_delete", style=DANGER, callback_data="sr:da")])
    rows.append([back_btn("sr:home", "آزمایشگاه سرم")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _have(st: dict, where: str, kind: str) -> int:
    if where == "q":
        return st["queue"].count(kind)
    return next((k["stock"] for k in st["kinds"] if k["key"] == kind), 0)


def _pick_render(st: dict, where: str, kind: str, n: int) -> tuple[str, InlineKeyboardMarkup]:
    """How many to remove: «−  n  +», «حذف n تا» and «حذف همه»."""
    label = SR.KINDS[kind]["label"]
    have = _have(st, where, kind)
    if not have:
        return _del_render(st, f"⚠️ «{label}» دیگه {'توی صف' if where == 'q' else 'روی قفسه'} نیست.")
    n = max(1, min(n, have))
    verb = "لغو" if where == "q" else "دور ریختن"
    lines = [f"{get_emoji('delete')} <b>{verb} {_ICON[kind]} {label}</b>", _DIV,
             f"{'در حال ساخت' if where == 'q' else 'روی قفسه'}: <code>{have}</code> عدد",
             f"انتخاب شده: <b>{n}</b> عدد",
             "<i>دی‌ان‌ای‌ی سرم‌های لغو شده کامل برمی‌گرده.</i>" if where == "q"
             else "<i>دور ریختن جا باز می‌کنه ولی دی‌ان‌ای برنمی‌گرده.</i>"]
    rows = []
    if have > 1:
        rows.append([
            btn("➖", style=NAV, callback_data=f"sr:dk:{where}:{kind}:{max(1, n - 1)}"),
            btn(f"{n} از {have}", style=NAV, callback_data=f"sr:dk:{where}:{kind}:{n}"),
            btn("➕", style=NAV, callback_data=f"sr:dk:{where}:{kind}:{min(have, n + 1)}"),
        ])
    style = NAV if where == "q" else DANGER
    act = [btn(f"{verb} {n} تا" if have > 1 else verb, emoji_key="btn_confirm", style=style, callback_data=f"sr:dx:{where}:{kind}:{n}")]
    if have > 1 and n < have:
        act.append(btn(f"همه ({have})", emoji_key="btn_delete", style=style, callback_data=f"sr:dx:{where}:{kind}:{have}"))
    rows.append(act)
    rows.append([back_btn("sr:mini", "برگشت") if st.get("group") else back_btn("sr:d", "حذف سرم")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _all_ask(st: dict) -> tuple[str, InlineKeyboardMarkup]:
    if not st["queue"] and not st["stock_total"]:
        return _del_render(st)
    body = []
    if st["queue"]:
        body.append(f"⚗️ <code>{len(st['queue'])}</code> سرم در حال ساخت لغو می‌شه و دی‌ان‌ای‌ش برمی‌گرده.")
    if st["stock_total"]:
        body.append(f"📦 <code>{st['stock_total']}</code> سرم روی قفسه دور ریخته می‌شه (بدون برگشت دی‌ان‌ای).")
    body.append("<i>سرمی که برای کاری انتخاب کردی (📌) سر جاش می‌مونه.</i>")
    return _ask_render("🗑 <b>حذف همه‌ی سرم‌ها</b>", body, "بله، همه رو حذف کن", "sr:dax", "sr:mini" if st.get("group") else "sr:d")


def _ask_render(title: str, body: list[str], yes_label: str, yes_cb: str, no_cb: str) -> tuple[str, InlineKeyboardMarkup]:
    return "\n".join([title, _DIV, *body]), InlineKeyboardMarkup([[
        btn(yes_label, emoji_key="btn_confirm", style=CONFIRM, callback_data=yes_cb),
        btn("نه", emoji_key="btn_cancel", style=NAV, callback_data=no_cb)]])


def _discard_ask(st: dict, kind: str) -> tuple[str, InlineKeyboardMarkup]:
    label = SR.KINDS[kind]["label"]
    have = next((k["stock"] for k in st["kinds"] if k["key"] == kind), 0)
    if not have:
        return _del_render(st, f"⚠️ سرم «{label}» روی قفسه نداری.")
    return _ask_render(f"🗑 <b>دور ریختن سرم {label}</b>",
                       [f"یه {_ICON[kind]} «{label}» از قفسه دور ریخته بشه؟ (داری: <code>{have}</code>)",
                        "<i>دی‌ان‌ای‌ی ساختش برنمی‌گرده؛ فقط یه جا روی قفسه باز می‌شه.</i>"],
                       "بله، دور بریز", f"sr:dy:{kind}", "sr:d")


def _finish_ask(st: dict) -> tuple[str, InlineKeyboardMarkup]:
    f = st.get("finish")
    if not f:
        msg = "⚠️ چیزی نیست که با الماس تموم بشه (صف خالیه یا قفسه پره)."
        return _mini_render(st, msg) if st.get("group") else _lab_render(st, msg)
    body = [f"⚗️ هر <code>{f['count']}</code> سرم با هم همین الان آماده می‌شن، به‌جای {_left(f['left'])} صبر.",
            f"{get_emoji('diamond')} هزینه: <code>{f['cost']}</code> الماس (هر سرم حداکثر {f['per_serum']}، کمتر وقتی ساختش جلو رفته)"
            f" · داری: <code>{st.get('diamonds', 0):,}</code>"]
    if f["count"] < len(st["queue"]):
        body.append("<i>بقیه‌ی صف جا روی قفسه نداره و منتظر می‌مونه.</i>")
    return _ask_render("⚡ <b>تموم کردن همه با الماس</b>", body, f"بله، {f['cost']} الماس", f"sr:fy:{f['cost']}",
                       "sr:mini" if st.get("group") else "sr:home")


def _up_render(st: dict, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    lines = ["⏫ <b>ارتقای سرم‌ها</b>", _DIV,
             f"سطح هر سرم تا سطح آزمایشگاه (<code>{st['level']}</code>) بالا می‌ره؛ هر بار یکی."]
    if st["upgrading"]:
        lines.append(f"⏳ الان: «{st['upgrading']['label']}» · {_left(st['upgrading']['left'])} مونده")
    lines.append(_DIV)
    rows = []
    for k in st["kinds"]:
        if not k["unlocked"]:
            continue
        up = k["upgrade"]
        if not up:
            lines.append(f"{_ICON[k['key']]} <b>{k['label']}</b> · سطح ۵ (کامل)")
            continue
        lines.append(f"{_ICON[k['key']]} <b>{k['label']}</b> · سطح {k['level']} ← {k['level'] + 1}")
        lines.append(f"     {k['next_effect']}")
        if up["capped"]:
            lines.append(f"     🔒 آزمایشگاه باید سطح {k['level'] + 1} باشه")
        else:
            lines.append(f"     💰 {up['gold']:,} طلا · 🧬 {up['dna']:,} دی‌ان‌ای · ⏱ {up['hours']} ساعت")
            if not st["upgrading"]:
                rows.append([btn(f"ارتقای {k['label']} · {k['level'] + 1}", emoji_key="btn_serum_up", style=BUILD, callback_data=f"sr:ug:{k['key']}")])
    if note:
        lines += [_DIV, note]
    rows.append([back_btn("sr:home", "آزمایشگاه سرم")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _lab_sync(tg_user, action: str, kind: str | None, arg: int | None = None):
    user, _ = get_or_create_user(tg_user)
    note = ""
    brewed = 0
    shown = None
    try:
        if action == "b":
            r = SR.brew(user, kind, arg or 1)
            brewed = r["queued"]
            shown = r["state"]
            many = f"<code>{r['queued']}</code> تا " if r["queued"] > 1 else ""
            note = f"⚗️ {many}«{SR.KINDS[kind]['label']}» رفت توی ساخت · <code>{r['cost']:,}</code> دی‌ان‌ای"
        elif action == "xk":   # arg = n — take back the serums a group word just queued
            r = SR.remove_kind(user, kind, arg)
            shown = r["state"]
            note = f"↩️ <code>{r['count']}</code> «{r['label']}» لغو شد · <code>{r['refund']:,}</code> دی‌ان‌ای برگشت"
        elif action == "xq":   # the whole queue, دی‌ان‌ای back
            refund = n_all = 0
            for k in dict.fromkeys(SR.queued_kinds(user)):
                r = SR.remove_kind(user, k, 50)
                shown = r["state"]
                refund += r["refund"]; n_all += r["count"]
            note = f"↩️ <code>{n_all}</code> سرم لغو شد · <code>{refund:,}</code> دی‌ان‌ای برگشت" if n_all else "صفی برای لغو نبود."
        elif action == "u":
            r = SR.use(user, kind)
            shown = r["state"]
            note = f"✅ «{r['label']}» · {r['note']}"
        elif action == "c":
            SR.unarm(user, kind)
            note = f"↩️ «{SR.KINDS[kind]['label']}» برگشت توی قفسه."
        elif action == "x":
            r = SR.cancel_last(user)
            shown = r["state"]
            note = f"↩️ آخرین سرم صف لغو شد · <code>{r['refund']:,}</code> دی‌ان‌ای برگشت"
        elif action == "n":
            on = not SR.notify_enabled(user)
            SR.set_notify(user, on)
            note = "🔔 وقتی سرم‌هات آماده شد خبرت می‌کنم (حداکثر روزی ۲ بار)" if on else "🔕 اعلان آماده‌شدن سرم خاموش شد"
        elif action == "ug":
            r = SR.upgrade(user, kind)
            shown = r["state"]
            note = f"⏫ ارتقای «{SR.KINDS[kind]['label']}» به سطح {r['to']} شروع شد · {r['hours']} ساعت"
        elif action == "dq":
            r = SR.remove_queued(user, arg, kind)
            shown = r["state"]
            note = f"↩️ «{r['label']}» از صف ساخت حذف شد · <code>{r['refund']:,}</code> دی‌ان‌ای برگشت"
        elif action == "dy":
            r = SR.discard(user, kind)
            shown = r["state"]
            note = f"🗑 یه «{r['label']}» دور ریخته شد."
        elif action == "dx":   # arg = (where, n)
            where, n = arg
            if where == "q":
                r = SR.remove_kind(user, kind, n)
                note = f"↩️ <code>{r['count']}</code> «{r['label']}» از صف ساخت لغو شد · <code>{r['refund']:,}</code> دی‌ان‌ای برگشت"
            else:
                r = SR.discard(user, kind, n)
                note = f"🗑 <code>{r['count']}</code> «{r['label']}» دور ریخته شد."
            shown = r["state"]
        elif action == "dax":
            r = SR.clear_all(user)
            shown = r["state"]
            bits = []
            if r["queued"]:
                bits.append(f"{r['queued']} سرم از صف لغو شد · <code>{r['refund']:,}</code> دی‌ان‌ای برگشت")
            if r["shelf"]:
                bits.append(f"{r['shelf']} سرم از قفسه دور ریخته شد")
            note = "🗑 " + " · ".join(bits)
        elif action == "fy":
            r = SR.finish_with_diamonds(user, max_cost=arg)
            shown = r["state"]
            note = f"⚡ <code>{r['count']}</code> سرم آماده شد و رفت روی قفسه · <code>{r['cost']}</code> الماس"
    except GameError as e:
        note = f"⚠️ {e}"
        shown = None
    user.refresh_from_db(fields=["diamonds"])
    st = shown if shown is not None else SR.state(user)
    st["diamonds"] = user.diamonds
    st["brewed"] = brewed
    return st, note


def _in_group(update: Update) -> bool:
    chat = update.effective_chat
    return chat is not None and chat.type in ("group", "supergroup")


async def serum_lab(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if q is not None and _in_group(update):
        from bot.gates import tap_refusal

        refusal = tap_refusal(update)   # a group panel belongs to whoever typed «سرم»
        if refusal:
            await q.answer(refusal, show_alert=True)
            return
    parts = (q.data if q and q.data.startswith("sr:") else "sr:home").split(":")
    action = parts[1] if len(parts) > 1 else "home"
    arg = None
    if action == "dq":       # sr:dq:<index>:<kind>
        arg, parts = int(parts[2]), [*parts[:2], parts[3]]
    elif action == "fy":     # sr:fy:<price seen>
        arg = int(parts[2])
    elif action in ("dk", "dx"):   # sr:dk:<q|s>:<kind>:<n>
        arg, parts = (parts[2], int(parts[4])), [*parts[:2], parts[3]]
    elif action == "xk":           # sr:xk:<kind>:<n>
        arg = int(parts[3])
    kind = parts[2] if len(parts) > 2 and parts[2] in SR.KINDS else None
    # Stamp origin even in groups when the callback carries it (``sr:home:bp`` from انبار).
    # Plain ``sr:home`` keeps the previous origin; typed DM word (data=None) → «m».
    origin = nav.origin_of(q.data if q else None, "sr:home", "serums")
    if origin is not None:
        nav.remember(context, "serums", origin)
    if q and q.data and q.data.startswith("sr:"):   # «menu:serums» was answered by the menu router
        await q.answer()
    act = action if action in ("b", "u", "c", "x", "ug", "n", "dq", "dy", "dx", "dax", "fy", "xk", "xq") else ""
    st, note = await run_db(_lab_sync, update.effective_user, act, kind, arg)
    st["group"] = _in_group(update)
    if st["group"]:
        st["back"] = nav.group_safe_back(context, "serums", "bp")
    else:
        st["back"] = nav.back_of(context, "serums", "hub")
    if action in ("mini", "xk", "xq") or (st["group"] and action in ("fy", "dx", "dax")):
        text, kb = _mini_render(st, note)
    elif action in ("up", "ug"):
        text, kb = _up_render(st, note)
    elif action in ("d", "dq", "dy", "dx", "dax"):
        text, kb = _del_render(st, note)
    elif action == "dk" and kind:
        text, kb = _pick_render(st, arg[0], kind, arg[1])
    elif action == "da":
        text, kb = _all_ask(st)
    elif action == "ds" and kind:
        text, kb = _discard_ask(st, kind)
    elif action == "f":
        text, kb = _finish_ask(st)
    else:
        text, kb = _lab_render(st, note)
    if q and action not in ("home",):
        await safe_edit_message_text(q, text, parse_mode="HTML", reply_markup=kb)
    else:
        await send_screen(update, text, photo=_photo(st["level"]), parse_mode="HTML", reply_markup=kb)


# ── group words: «سرم», «ساخت سرم غول ۲», «تکمیل سرم» ──────────────────────────
# names a player may type for each serum (compared without spaces / half-spaces)
_NAMES = {
    "rage": ("خشم", "سرمخشم"), "tracker": ("ردیاب", "ردیابی"), "warrior": ("جنگاور", "جنگجو"),
    "shell": ("پوسته", "سپر", "دفاع"), "heal": ("ترمیم", "درمان", "جون"), "slayer": ("غولکش", "غول", "باس"),
}
_KIND_OF = {name: kind for kind, names in _NAMES.items() for name in names}
_OPEN = {"سرم", "سرمها", "سرم ها", "آزمایشگاه سرم", "ازمایشگاه سرم", "ساخت سرم", "پنل سرم", "آزمایشگاهسرم"}
_FINISH = {"تکمیل سرم", "تموم کردن سرم", "تمام کردن سرم", "سرم الماس", "تکمیل سرمها", "تکمیل سرم ها"}
_DELETE = {"حذف سرم", "حذف سرمها", "حذف سرم ها", "پاک کردن سرم"}


def parse_word(norm: str) -> tuple[str, str | None, int] | None:
    """A group message → (action, kind, count): «سرم» opens the lab, «ساخت سرم غول ۳» / «سرم
    خشم» brew, «تکمیل سرم» finishes with diamonds, «حذف سرم» opens the delete screen. `norm` is
    keywords.normalize()d (ASCII digits, half-spaces as spaces). None = not a serum word."""
    if norm in _OPEN:
        return "home", None, 0
    if norm in _FINISH:
        return "f", None, 0
    if norm in _DELETE:
        return "d", None, 0
    for head in ("ساخت سرم ", "بساز سرم ", "سرم "):
        if norm.startswith(head):
            rest = norm[len(head):].split()
            count = 1
            if rest and rest[-1].isdigit():
                count = max(1, min(int(rest.pop()), 8))
            kind = _KIND_OF.get("".join(rest))
            if kind:
                return "b", kind, count
            return ("unknown", None, 0) if head == "ساخت سرم " else None
    return None


async def group_word(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str, kind: str | None, count: int) -> None:
    """Answer a serum word in a group with the sender's own lab panel (locked to them)."""
    from bot.gates import remember_card_owner

    message = update.effective_message
    if action == "unknown":
        names = "، ".join(f"«{SR.KINDS[k]['label']}»" for k in SR.ORDER)
        await message.reply_text(f"🧪 کدوم سرم؟ اسم‌ها: {names}\nمثال: <code>ساخت سرم غول</code> یا <code>سرم خشم ۲</code>",
                                 parse_mode="HTML")
        return
    st, note = await run_db(_lab_sync, update.effective_user, "b" if action == "b" else "", kind, count if action == "b" else None)
    st["group"] = True
    if action == "f":
        text, kb = _finish_ask(st)
    elif action == "d":
        text, kb = _del_render(st)
    elif action == "b":
        text, kb = _mini_render(st, note, just=(kind, st["brewed"]) if st["brewed"] else None)
    else:
        text, kb = _lab_render(st, note)
    sent = await send_screen(update, text, photo=_photo(st["level"]) if action == "home" else None,
                             parse_mode="HTML", reply_markup=kb)
    if sent is not None and getattr(sent, "message_id", None):
        remember_card_owner(message.chat_id, sent.message_id, update.effective_user.id)


# ── the backpack ────────────────────────────────────────────────────────────────
def loot_nav_rows(user, *, skip: set[str] | None = None, backpack: bool = True) -> list[list]:
    """Cross-links between offer chests, creature picks, and the warehouse so opening
    one never hides the other. ``skip`` = {"chests"|"picks"|"backpack"} for the current screen."""
    from game import creature_pick, reward_chests

    skip = skip or set()
    rows: list[list] = []
    offer = reward_chests.unopened(user, "offer").count()
    picks = creature_pick.pending_count(user)
    if offer and "chests" not in skip:
        rows.append([btn(
            f"باز کردن جعبه‌ها ({offer})", emoji_key="btn_chest_open", style=CONFIRM,
            callback_data="rc:open:offer",
        )])
    if picks and "picks" not in skip:
        from game import constants as _c

        label = creature_pick.pick_button_text(user) or f"انتخاب هیولای دلخواه ({picks})"
        nxt = creature_pick.next_rarity(user) or "mythic"
        rar_key = f"btn_rarity_{nxt}" if nxt in _c.RARITY_ORDER else "btn_rarity_mythic"
        rows.append([btn(
            label, emoji_key=rar_key, style=PRIMARY,
            callback_data="cpick:open",
        )])
    if backpack and "backpack" not in skip:
        rows.append([btn("انبار", emoji_key="btn_backpack", style=SHOP, callback_data="bp:home")])
    return rows


def _format_speedup_total(cards: list[tuple[int, int]]) -> str:
    """Sum every speed-up card into one readable span (ماه / روز / ساعت / دقیقه)."""
    total_min = sum(int(m) * int(n) for m, n in (cards or []))
    if total_min <= 0:
        return "—"
    months, rem = divmod(total_min, 30 * 24 * 60)
    days, rem = divmod(rem, 24 * 60)
    hours, minutes = divmod(rem, 60)
    parts: list[str] = []
    if months:
        parts.append(f"{months} ماه")
    if days:
        parts.append(f"{days} روز")
    if hours:
        parts.append(f"{hours} ساعت")
    if minutes or not parts:
        parts.append(f"{minutes} دقیقه")
    return " و ".join(parts)


def _bp_sync(tg_user):
    from bio_lab.models import SerumLab
    from game import alchemy as alchemy_mod
    from game import creature_pick, forge_mats, reward_chests
    from game.arena_chests import ARENA_CHEST_TIERS, get_user_chests
    from game.buildings import list_speedup_cards

    user, _ = get_or_create_user(tg_user)
    row = SerumLab.objects.filter(user_id=user.id).first()
    tickets = alchemy_mod.ticket_balance(user)
    # Timers advance inside get_user_chests — ready = unlock finished, waiting to claim.
    arena_ready = []
    for c in get_user_chests(user):
        if c.status != "ready":
            continue
        cfg = ARENA_CHEST_TIERS.get(c.chest_type) or {}
        arena_ready.append({
            "id": c.id,
            "slot": c.slot,
            "name": cfg.get("name") or "جعبه آرنا",
            "type": c.chest_type,
        })
    return {
        "boss": reward_chests.unopened(user, "worldboss").count(),
        "cup": reward_chests.unopened(user, "tournament").count(),
        "war": reward_chests.unopened(user, "alliance_war").count(),
        "offer": reward_chests.unopened(user, "offer").count(),
        "pass": reward_chests.unopened(user, "pass").count(),
        "picks": creature_pick.pending_count(user),
        "pick_label": creature_pick.pick_button_text(user),
        "next_rarity": creature_pick.next_rarity(user),
        "cards": [(c.minutes, c.count) for c in list_speedup_cards(user)],
        "serums": [(k, SR.KINDS[k]["label"], int((row.stock or {}).get(k, 0))) for k in SR.ORDER if row and int((row.stock or {}).get(k, 0)) > 0],
        "mats": forge_mats.snapshot(user),
        "alchemy": [
            (size, alchemy_mod.TICKET_LABEL[size], tickets[size])
            for size in alchemy_mod.TICKET_SIZES
            if tickets[size] > 0
        ],
        "arena_ready": arena_ready,
    }


def _bp_render(v: dict) -> tuple[str | RichHtml, InlineKeyboardMarkup]:
    """Loot waiting to be opened + materials. No cross-links to arena/serum/lab hubs."""
    in_group = bool(v.get("group"))
    mats = v.get("mats") or {}
    alchemy = v.get("alchemy") or []
    arena_ready = v.get("arena_ready") or []
    openable = bool(
        arena_ready or v["boss"] or v["cup"] or v["war"] or v["offer"] or v.get("pass") or v["picks"]
    )
    kb_rows: list[list] = []
    blocks: list[str] = []

    mat_rows = [
        [f"{get_emoji('metal_dust')} خاکه", f"{mats.get('metal_dust', 0):,}"],
        [f"{get_emoji('star_shard')} خرده", f"{mats.get('star_shards', 0):,}"],
        [f"{get_emoji('star_core')} هسته", f"{mats.get('star_cores', 0):,}"],
        [f"{get_emoji('cosmic_fragment')} تکه", f"{mats.get('cosmic_fragments', 0):,}"],
    ]
    if any(mats.get(k) for k in ("metal_dust", "star_shards", "star_cores", "cosmic_fragments")):
        blocks.append("<p><b>مواد کوره</b></p>")
        blocks.append(html_table(["ماده", "تعداد"], mat_rows))

    open_rows: list[list[str]] = []
    for chest in arena_ready:
        open_rows.append([f"🏟 {chest['name']}", f"جایگاه {chest['slot']}"])
        kb_rows.append([btn(
            f"باز کردن {chest['name']}",
            emoji_key="btn_chest_open",
            style=CONFIRM,
            callback_data=f"arena_chest_open:{chest['id']}",
        )])
    if v["boss"]:
        open_rows.append(["🐉 غول", str(v["boss"])])
        kb_rows.append([btn(f"باز کردن غول ({v['boss']})", emoji_key="btn_chest_open", style=CONFIRM, callback_data="wboss:open:all:bp")])
    if v["cup"]:
        open_rows.append(["🏟 جام", str(v["cup"])])
        kb_rows.append([btn(f"باز کردن جام ({v['cup']})", emoji_key="btn_chest_open", style=CONFIRM, callback_data="tour:open:bp")])
    if v["war"]:
        open_rows.append(["⚔️ جنگ اتحاد", str(v["war"])])
        kb_rows.append([btn(f"باز کردن جنگ ({v['war']})", emoji_key="btn_chest_open", style=CONFIRM, callback_data="ally_war_open:bp")])
    if v["offer"]:
        open_rows.append(["🎁 بستهٔ خریدنی", str(v["offer"])])
        kb_rows.append([btn(f"باز کردن بسته ({v['offer']})", emoji_key="btn_chest_open", style=CONFIRM, callback_data="rc:open:offer")])
    if v.get("pass"):
        open_rows.append(["👑 پاس سلطنتی", str(v["pass"])])
        kb_rows.append([btn(f"باز کردن پاس ({v['pass']})", emoji_key="btn_chest_open", style=CONFIRM, callback_data="rc:open:pass")])
    if v["picks"]:
        from game import constants as _c

        open_rows.append(["🦕 بلیت دلخواه", str(v["picks"])])
        nxt = v.get("next_rarity") or "mythic"
        rar_key = f"btn_rarity_{nxt}" if nxt in _c.RARITY_ORDER else "btn_rarity_mythic"
        kb_rows.append([btn(
            v.get("pick_label") or f"انتخاب هیولا ({v['picks']})",
            emoji_key=rar_key, style=PRIMARY,
            callback_data="cpick:open",
        )])

    blocks.append("<p><b>آمادهٔ باز کردن</b></p>")
    if openable:
        blocks.append(html_table(["آیتم", "تعداد"], open_rows))
    else:
        blocks.append("<p><i>چیزی نداری</i></p>")

    stock_rows = [
        ["⏱ کارت سرعت", _format_speedup_total(v.get("cards") or [])],
    ]
    if v["serums"]:
        stock_rows.append([
            f"{get_emoji('serum_lab')} سرم",
            "، ".join(f"{label} ×{n}" for _k, label, n in v["serums"]),
        ])
    else:
        stock_rows.append([f"{get_emoji('serum_lab')} سرم", "—"])
    if alchemy:
        stock_rows.append([
            "🧪 مُهر کیمیا",
            " · ".join(f"{label} ×{n}" for _size, label, n in alchemy),
        ])
    else:
        stock_rows.append(["🧪 مُهر کیمیا", "—"])
    blocks.append("<p><b>موجودی</b></p>")
    blocks.append(html_table(["آیتم", "مقدار"], stock_rows))

    # Seals are usable in alchemy — DM only (group menu:blackmarket is blocked).
    if alchemy and not in_group:
        kb_rows.append([btn("کیمیاگری", emoji_key="btn_alchemy", style=SHOP, callback_data="menu:blackmarket")])

    back = v.get("back")
    if back is not None:
        kb_rows.append([back_btn(back[0], back[1])])
    return rich_page("🎒 <b>انبار</b>", *blocks), InlineKeyboardMarkup(kb_rows)


def _backpack_back(update: Update, context) -> tuple[str, str] | None:
    """Where «بازگشت» on انبار goes — never the private root menu inside a group."""
    q = update.callback_query
    chat = update.effective_chat
    in_group = chat is not None and chat.type in ("group", "supergroup")
    data = q.data if q else None

    if in_group:
        # Typed «انبار» / plain bp:home: clear any stale menu:me origin from a prior DM visit.
        if data is None or data == "bp:home":
            if data is None:
                nav.clear(context, "backpack")
            return None
        origin = nav.origin_of(data, "bp:home", "backpack")
        if origin in nav.ORIGINS and not nav.ORIGINS[origin][0].startswith("menu:"):
            nav.remember(context, "backpack", origin)
            return nav.ORIGINS[origin]
        return None

    nav.remember(context, "backpack", nav.origin_of(data, "bp:home", "backpack"))
    return nav.back_of(context, "backpack", "hub")


async def backpack(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if q and q.data and q.data.startswith("bp:"):
        await q.answer()
    chat = update.effective_chat
    in_group = chat is not None and chat.type in ("group", "supergroup")
    v = await run_db(_bp_sync, update.effective_user)
    v["group"] = in_group
    v["back"] = _backpack_back(update, context)
    # So opening a ready arena chest from here returns to انبار, not آرنا.
    if v.get("arena_ready"):
        nav.remember(context, "arena_chests", "bp")
    text, kb = _bp_render(v)
    await send_screen(update, text, parse_mode="HTML", reply_markup=kb)


def _open_sync(tg_user, source):
    from bot.loot_text import chests_text
    from game import reward_chests

    user, _ = get_or_create_user(tg_user)
    text = chests_text(reward_chests.open_all(user, source))
    return text, loot_nav_rows(user, skip={"chests"})


async def open_chests(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«باز کردن جعبه‌ها» for boxes that have no screen of their own (rc:open:<source>) —
    today the boxes inside a bought pack. Keeps the pick / warehouse buttons so opening
    chests never strand a pending «اساطیری دلخواه»."""
    q = update.callback_query
    try:
        text, rows = await run_db(_open_sync, update.effective_user, q.data.split(":")[2])
    except GameError as e:
        await q.answer(str(e), show_alert=True)
        return
    await q.answer("🎁 باز شد!")
    await send_screen(
        update, text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows) if rows else None,
    )


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(serum_lab, pattern=r"^sr:(home(?::[a-z]+)?|up|x|n|d|f|da|dax|mini|xq|xk:[a-z]+:\d+|[buc]:[a-z]+|ug:[a-z]+|d[sy]:[a-z]+|dq:\d+:[a-z]+|d[kx]:[qs]:[a-z]+:\d+|fy:\d+)$"))
    application.add_handler(CallbackQueryHandler(backpack, pattern=r"^bp:home(?::[a-z]+)?$"))
    application.add_handler(CallbackQueryHandler(open_chests, pattern=r"^rc:open:(offer|pass)$"))
