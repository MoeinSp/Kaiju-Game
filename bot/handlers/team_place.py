"""The question after «انتخاب»: the attack team is full, so who leaves for the new active creature?
(rules: game/team_place.py). Used by the DM collection, the upgrade panel and the group card."""

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bio_lab.repository import creature_name, get_or_create_user
from bot.buttons import CONFIRM, LIST, back_btn, btn
from bot.utils import alert_text, run_db, safe_edit_message_text
from game import team_place
from game.creature import GameError


def _short(name: str) -> str:
    return name if len(name) <= 16 else name[:15] + "…"


def offer_text(offer: dict) -> str:
    name = creature_name(offer["creature"])
    lines = [
        f"🟢 <b>{name}</b> هیولای فعالت شد!",
        f"💪 قدرت: <code>{offer['power']:,}</code>",
        "",
        "ولی <b>تیم حمله‌ت پره</b> و توی آرنا و سیاه‌چال فقط اعضای تیم می‌جنگن.",
        "",
        f"👇 <b>کی بره بیرون تا «{name}» بیاد جاش؟</b>",
        "<blockquote>⚔️ <b>تیم حمله:</b> خودت باهاش می‌جنگی.",
    ]
    if offer["defense"] is not None:
        lines.append("🛡 <b>تیم دفاع:</b> وقتی بهت حمله کنن ازت دفاع می‌کنه.")
    lines[-1] += "</blockquote>"
    return "\n".join(lines)


def offer_rows(offer: dict, cb) -> list[list]:
    """One button per seat; `cb(kind, out_id)` makes its callback data. The weakest member is marked."""
    rows = []
    for kind, members, key, title in ((team_place.ATTACK, offer["attack"], "btn_attack_team", "حمله"),
                                      (team_place.DEFENSE, offer["defense"] or [], "btn_defense_team", "دفاع")):
        weakest = team_place.weakest_id(members)
        for c, power in members:
            tail = " · ضعیف‌ترین" if c.id == weakest else ""
            rows.append([btn(f"{title}: جای {_short(creature_name(c, mark=False))} ({power:,}){tail}", emoji_key=key,
                             style=CONFIRM if c.id == weakest else LIST, callback_data=cb(kind, c.id))])
    if offer["defense_free"]:
        rows.append([btn("دفاع: جای خالی داره، بیاد توش", emoji_key="btn_defense_team", style=CONFIRM,
                         callback_data=cb(team_place.DEFENSE, 0))])
    return rows


def offer_keyboard(offer: dict, origin: str = "c") -> InlineKeyboardMarkup:
    """`origin`: "c" the collection, "u" the upgrade panel — where the player lands afterwards."""
    cid = offer["creature"].id
    rows = offer_rows(offer, lambda kind, out: f"tm_put:{kind}:{out}:{cid}:{origin}")
    rows.append([back_btn(f"{'upg_pick' if origin == 'u' else 'coll_pick'}:{cid}", "فعلاً همین‌طور بمونه")])
    return InlineKeyboardMarkup(rows)


def _put_sync(tg_user, creature_id: int, kind: str, out_id: int) -> str:
    user, _ = get_or_create_user(tg_user)
    return team_place.put(user, creature_id, kind, out_id)


async def team_put_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers import private

    query = update.callback_query
    _, kind, out_id, creature_id, origin = query.data.split(":")
    try:
        note = await run_db(_put_sync, update.effective_user, int(creature_id), kind, int(out_id))
    except GameError as exc:
        await query.answer(alert_text(exc), show_alert=True)
        return
    await query.answer("✅ اومد توی تیم!")
    if origin == "u":
        await private.show_upgrade_panel(update, context, int(creature_id), lead=f"✅ {note}")
        return
    await private.show_selected(update, int(creature_id), lead=f"✅ {note}")


def register(application) -> None:
    application.add_handler(CallbackQueryHandler(team_put_callback, pattern=r"^tm_put:[ad]:\d+:\d+:[cu]$"))
