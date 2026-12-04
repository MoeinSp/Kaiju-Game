"""Player-to-player trading of creatures and equipment (group «انتقال …» words).

Rules (see constants.py):
* the RECEIVER pays diamonds, scaled by what they're getting;
* creatures and gear: no cooldown for the sender, a short one (2-12 h by rarity) for the receiver;
* the receiver must have progressed far enough (building levels) to hold it, which
  is the real gate against a fresh fake account instantly hoarding rare items.
Gold transfers stay in game/… «انتقال طلا» — this module is only creatures/gear.
"""

from __future__ import annotations

import datetime

from django.db import transaction
from django.utils import timezone

from bio_lab.models import Creature, Equipment, User
from bio_lab.repository import creature_name
from game import constants
from game.buildings import building_level
from game.creature import GameError


class TransferFundsError(GameError):
    """Raised when the receiver can't afford a transfer — carries the numbers so the
    handler can render a nice message with the diamond emoji + a price-guide button."""

    def __init__(self, cost: int, have: int, kind: str):
        self.cost, self.have, self.kind = cost, have, kind
        super().__init__(f"گیرنده {cost} الماس لازم داره ولی {have} تا داره.")


def _fa(n: int) -> str:
    """Numbers are shown with Latin (Western) digits everywhere in the bot."""
    return str(n)


def creature_prices_text() -> str:
    """Full diamond-cost breakdown for creature transfers, by rarity then star. Rarest
    first (the interesting end), each rarity on its own line, so it's easy to scan."""
    from game.emoji import get_emoji

    d = get_emoji("diamond")
    lines = [f"{d} <b>هزینه‌ی انتقال هیولا</b>  <i>(الماس — گیرنده می‌ده)</i>", ""]
    for rarity in reversed(constants.RARITY_ORDER):
        stars = " · ".join(
            f"{_fa(star)}★ <b>{_fa(constants.creature_transfer_cost(star, rarity))}</b>"
            for star in sorted(constants.CREATURE_TRANSFER_STAR_COST)
        )
        lines.append(f"{constants.RARITY_LABELS[rarity]}\n<blockquote>{stars}</blockquote>")
    return "\n".join(lines)


def equip_prices_text() -> str:
    from game.emoji import get_emoji

    d = get_emoji("diamond")
    lines = [
        f"{d} <b>هزینه‌ی انتقال تجهیزات</b>  <i>(الماس — گیرنده می‌ده)</i>",
        "<i>قیمت‌های زیر برای آیتم مکس‌ان؛ هرچی سطح آیتم پایین‌تر باشه ارزون‌تره "
        "(۲۰٪ تا ۸۰٪ قیمت مکس).</i>",
        "",
    ]
    for rarity in reversed(constants.RARITY_ORDER):
        lines.append(f"{constants.RARITY_LABELS[rarity]} — <b>{_fa(constants.equip_transfer_cost(rarity))}</b>")
    return "\n".join(lines)


def _fmt_wait(seconds: int) -> str:
    hours, rem = divmod(max(0, seconds), 3600)
    minutes = rem // 60
    if hours:
        return f"{hours} ساعت و {minutes} دقیقه"
    return f"{minutes} دقیقه"


def _check_cooldown(user: User, field: str, who: str) -> None:
    ready = getattr(user, field)
    if ready is not None and ready > timezone.now():
        wait = int((ready - timezone.now()).total_seconds())
        raise GameError(
            f"⏳ محدودیت انتقال فعاله\n\n"
            f"{who} به‌تازگی انتقال داشته است.\n\n"
            f"⏱ زمان مجاز بعدی: {_fmt_wait(wait)} دیگر"
        )


def _set_cooldown(users: list[User], field: str, hours: int = constants.TRANSFER_COOLDOWN_HOURS) -> None:
    ready = timezone.now() + datetime.timedelta(hours=hours)
    for u in users:
        setattr(u, field, ready)
        u.save(update_fields=[field])


def reset_user_transfer_cooldown(user: User) -> None:
    """Reset both creature and equipment transfer cooldowns for a user."""
    user.kaiju_transfer_ready_at = None
    user.equip_transfer_ready_at = None
    user.save(update_fields=["kaiju_transfer_ready_at", "equip_transfer_ready_at"])


def check_no_diamond_debt(sender: User, receiver: User | None) -> None:
    """A player whose diamond balance is NEGATIVE (diamonds taken back after an exploit) can
    neither give nor receive anything — kaiju, gear or gold — until the debt is paid off."""
    for who, u in (("فرستنده", sender), ("گیرنده", receiver)):
        if u is not None and u.diamonds < 0:
            raise GameError(
                "⛔️ داد و ستد قفله!\n\n"
                f"موجودی الماس {who} منفیه ({u.diamonds:,} 💎). تا وقتی این بدهی صاف نشه، "
                f"{who} نمی‌تونه هیولا، تجهیزات یا طلا بده یا بگیره.\n\n"
                "💡 الماس‌هایی که از جایزه‌های بازی میاد اول صرف صاف کردن بدهی می‌شه؛ "
                "وقتی موجودی به صفر یا بیشتر برسه، داد و ستد خودکار باز می‌شه."
            )


def _check_transfers_enabled(receiver: User) -> None:
    """The receiver can switch OFF incoming transfers (group «انتقال خاموش»). When
    off, nobody can send them gold/kaiju/equipment."""
    if not getattr(receiver, "transfers_enabled", True):
        raise GameError("🔒 این کاربر دریافت انتقال رو خاموش کرده — نمی‌تونی بهش چیزی منتقل کنی.")


def _check_trade_hall_built(user: User, who: str) -> None:
    """Both sides need the bank (building type trade_hall, level ≥ 1) before any trade."""
    if building_level(user, "trade_hall") < 1:
        raise GameError(
            f"{who} باید اول «🏦 بانک طلا» را بسازد تا بشود انتقال داد یا گرفت "
            "(از بخش «ساختمان‌ها»)."
        )


def _check_creature_trade_gate(sender: User, receiver: User, star_level: int) -> None:
    """An N★ creature changes hands only when BOTH banks are at level ≥ N."""
    for u, who in ((sender, "فرستنده"), (receiver, "گیرنده")):
        th = building_level(u, "trade_hall")
        if th < star_level:
            raise GameError(
                f"برای انتقال هیولای {star_level}⭐ باید «🏦 بانک طلا» {who} حداقل سطح "
                f"{star_level} باشد (الان {th}). اول بانک را ارتقا بدهید."
            )


def _check_equip_blacksmith(receiver: User, item: Equipment) -> None:
    """The receiver's forge must be able to support the item's level (blacksmith
    caps equipment at level×5), so nobody suddenly receives gear far beyond what
    their own base could produce. Raises GameError if their forge is too low."""
    bs_req = constants.equip_transfer_blacksmith_req(item.level)
    bs = building_level(receiver, "blacksmith")
    if bs < bs_req:
        raise GameError(
            f"گیرنده برای گرفتن تجهیزاتِ +{item.level} باید آهنگری سطح {bs_req} داشته باشه "
            f"(الان {bs}). اول آهنگریش رو ارتقا بده."
        )


def _check_account_maturity_gate(sender: User) -> None:
    """Anti-abuse gate: sender must have an account at least 3 days old
    and have at least 100 Arena wins.
    This restriction ONLY applies to sending, allowing new players to freely receive items/creatures."""
    from bio_lab.models import AttackLog

    now = timezone.now()
    min_age_days = 3
    min_arena_wins = 100

    if sender.created_at:
        age_days = (now - sender.created_at).total_seconds() / 86400.0
        if age_days < min_age_days:
            raise GameError(
                f"🔒 محدودیت امنیت انتقال:\n\n"
                f"اکانت فرستنده باید حداقل {min_age_days} روز قدمت داشته باشه "
                f"(قدمت فعلی شما: {int(age_days)} روز)."
            )
    from django.db.models import Count

    won = AttackLog.objects.filter(attacker=sender, attacker_won=True)
    # bots count in full; wins over the same real player are capped (anti alt-farming)
    wins = won.filter(defender__isnull=True).count() + sum(
        min(n, constants.TRANSFER_GATE_MAX_WINS_PER_OPPONENT)
        for n in won.filter(defender__isnull=False).values("defender_id")
        .annotate(n=Count("id")).values_list("n", flat=True)
    )
    if wins < min_arena_wins:
        raise GameError(
            f"🔒 محدودیت تجربه انتقال:\n\n"
            f"برای انتقال باید حداقل {min_arena_wins} پیروزی در آرنا داشته باشی "
            f"(پیروزی‌های فعلی شما: {wins} برد)."
        )


def _creature_reqs(star_level: int) -> dict:
    return constants.CREATURE_TRANSFER_REQS.get(
        star_level, constants.CREATURE_TRANSFER_REQS[max(constants.CREATURE_TRANSFER_REQS)]
    )


def preview_creature_transfer(sender: User, receiver: User, creature_id: int) -> dict:
    """Validate a creature transfer WITHOUT moving anything — used to show the receiver
    a confirm prompt before their diamonds are spent. Raises GameError on any problem.
    Returns {creature, cost, sender_cd, receiver_cd}."""
    if sender.id == receiver.id:
        raise GameError("نمی‌تونی به خودت منتقل کنی.")
    _check_transfers_enabled(receiver)
    check_no_diamond_debt(sender, receiver)
    _check_account_maturity_gate(sender)
    _check_cooldown(sender, "kaiju_transfer_ready_at", "فرستنده")
    _check_cooldown(receiver, "kaiju_transfer_ready_at", "گیرنده")
    creature = Creature.objects.filter(id=creature_id, owner=sender).first()
    if creature is None:
        raise GameError("همچین هیولایی با این کد توی کلکسیونت نیست.")
    if creature.element in ("crystal", "plasma"):
        raise GameError(
            f"🚫 هیولاهای باستانی و برتر با عنصر {constants.element_label(creature.element)} "
            "دارای پیوند بیولوژیک بوده و غیرقابل انتقال هستند!"
        )
    if creature.is_active:
        raise GameError("هیولای فعال رو نمی‌شه منتقل کرد — اول یکی دیگه رو فعال کن.")
    from game.workers import creature_status, is_mining

    status = creature_status(sender, creature)
    if status is not None:
        from game.creature import CreatureBusyError

        raise CreatureBusyError(creature, status, freeable=is_mining(sender, creature))
    _check_creature_trade_gate(sender, receiver, creature.star_level)
    reqs = _creature_reqs(creature.star_level)
    mh, fl = building_level(receiver, "main_hall"), building_level(receiver, "fusion_lab")
    if mh < reqs["main_hall"] or fl < reqs["fusion_lab"]:
        need = f"تالار مِهر سطح {reqs['main_hall']}"
        if reqs["fusion_lab"]:
            need += f" و تالار ادغام سطح {reqs['fusion_lab']}"
        raise GameError(
            f"گیرنده برای گرفتن یه هیولای {creature.star_level}⭐ باید {need} داشته باشه "
            f"(الان: مِهر {mh}، ادغام {fl})."
        )
    cost = constants.creature_transfer_cost(creature.star_level, creature.rarity)
    if receiver.diamonds < cost:
        raise TransferFundsError(cost, receiver.diamonds, "creature")
    sender_cd = constants.transfer_sender_cooldown_hours(creature.rarity)
    receiver_cd = constants.transfer_receiver_cooldown_hours(creature.rarity, creature.star_level)
    return {"creature": creature, "cost": cost, "sender_cd": sender_cd, "receiver_cd": receiver_cd}


def preview_equip_transfer(sender: User, receiver: User, equip_id: int) -> dict:
    """Validate an equipment transfer without moving anything. Returns {item, cost, sender_cd, receiver_cd}."""
    if sender.id == receiver.id:
        raise GameError("نمی‌تونی به خودت منتقل کنی.")
    _check_transfers_enabled(receiver)
    check_no_diamond_debt(sender, receiver)
    _check_account_maturity_gate(sender)
    _check_cooldown(sender, "equip_transfer_ready_at", "فرستنده")
    _check_cooldown(receiver, "equip_transfer_ready_at", "گیرنده")
    item = Equipment.objects.filter(id=equip_id, owner=sender).first()
    if item is None:
        raise GameError("همچین تجهیزاتی با این کد توی انبارت نیست.")
    if item.rarity in constants.EQUIP_ASCENDED_RARITIES:
        raise GameError(
            f"تجهیزات {constants.equip_rarity_label(item.rarity)} قابل انتقال نیست."
        )
    _check_trade_hall_built(sender, "فرستنده")
    _check_trade_hall_built(receiver, "گیرنده")
    mh_req = constants.EQUIP_TRANSFER_MAIN_HALL_REQ.get(item.rarity, 1)
    mh = building_level(receiver, "main_hall")
    if mh < mh_req:
        raise GameError(
            f"گیرنده برای گرفتن تجهیزاتِ {constants.equip_rarity_label(item.rarity)} باید تالار مِهر سطح "
            f"{mh_req} داشته باشه (الان {mh})."
        )
    _check_equip_blacksmith(receiver, item)
    cost = constants.equip_transfer_cost(item.rarity, item.level)
    if receiver.diamonds < cost:
        raise TransferFundsError(cost, receiver.diamonds, "equip")
    return {"item": item, "cost": cost, "sender_cd": constants.transfer_sender_cooldown_hours(item.rarity),
            "receiver_cd": constants.transfer_receiver_cooldown_hours(item.rarity)}


@transaction.atomic
def transfer_creature(sender: User, receiver: User, creature_id: int, price: int = 0) -> dict:
    """Give one of the sender's creatures to the receiver. The receiver pays the
    diamond fee (a sink) plus, if the seller set one, `price` gold that goes TO the
    seller. Enforces the shared cooldown, the receiver's building prerequisites, and
    that the creature isn't the sender's active/busy one.

    The creature leaves the sender COMPLETELY: any gear it wears is returned to the
    sender's inventory first, so the transferred creature carries no trace of the
    sender's data (no equipped items, not active, not a worker)."""
    price = max(0, int(price))
    if sender.id == receiver.id:
        raise GameError("نمی‌تونی به خودت منتقل کنی.")
    # Lock BOTH user rows in a stable id order (not sender-then-receiver), so two
    # crossing transfers — A→B and B→A firing at once — can't grab the rows in
    # opposite orders and deadlock.
    ids = sorted({sender.id, receiver.id})
    locked = {u.id: u for u in User.objects.select_for_update().filter(id__in=ids).order_by("id")}
    sender, receiver = locked[sender.id], locked[receiver.id]
    _check_transfers_enabled(receiver)
    check_no_diamond_debt(sender, receiver)
    _check_account_maturity_gate(sender)
    _check_cooldown(sender, "kaiju_transfer_ready_at", "فرستنده")
    _check_cooldown(receiver, "kaiju_transfer_ready_at", "گیرنده")

    # Lock the creature row too (owner-filtered): with the sender row already locked
    # this fully serialises concurrent transfers of the SAME creature — the second one
    # re-reads owner=sender and finds nothing once the first has moved it, so a single
    # creature can never be handed to two people or used to dodge the cooldown.
    creature = Creature.objects.select_for_update().filter(id=creature_id, owner=sender).first()
    if creature is None:
        raise GameError("همچین هیولایی با این کد توی کلکسیونت نیست.")
    if creature.element in ("crystal", "plasma"):
        raise GameError(
            f"🚫 هیولاهای باستانی و برتر با عنصر {constants.element_label(creature.element)} "
            "دارای پیوند بیولوژیک بوده و غیرقابل انتقال هستند!"
        )
    if creature.is_active:
        raise GameError("هیولای فعال رو نمی‌شه منتقل کرد — اول یکی دیگه رو فعال کن.")
    from game.workers import creature_status

    status = creature_status(sender, creature)
    if status is not None:
        raise GameError(f"«{creature_name(creature)}» الان مشغوله ({status}) — اول آزادش کن.")
    bounds = constants.creature_transfer_price_bounds(creature.rarity, creature.star_level)
    if bounds is None:
        cap = constants.CREATURE_TRANSFER_MAX_STAR.get(creature.rarity, 5)
        raise GameError(
            f"هیولای {constants.RARITY_LABELS.get(creature.rarity, creature.rarity)} "
            f"بالاتر از {cap}⭐ قابل انتقال نیست. ستاره‌ی بالاتر فقط با ادغام هیولاهای خودت ساخته می‌شود."
        )
    floor, ceiling = bounds
    if price < floor or price > ceiling:
        raise GameError(
            f"قیمت این هیولا از {floor:,} تا {ceiling:,} طلاست "
            f"({constants.RARITY_LABELS.get(creature.rarity, creature.rarity)}، {creature.star_level}⭐)."
        )

    _check_creature_trade_gate(sender, receiver, creature.star_level)

    # receiver must have a mature enough base for this star
    reqs = constants.CREATURE_TRANSFER_REQS.get(
        creature.star_level, constants.CREATURE_TRANSFER_REQS[max(constants.CREATURE_TRANSFER_REQS)]
    )
    mh = building_level(receiver, "main_hall")
    fl = building_level(receiver, "fusion_lab")
    if mh < reqs["main_hall"] or fl < reqs["fusion_lab"]:
        need = f"تالار مِهر سطح {reqs['main_hall']}"
        if reqs["fusion_lab"]:
            need += f" و تالار ادغام سطح {reqs['fusion_lab']}"
        raise GameError(
            f"گیرنده برای گرفتن یه هیولای {creature.star_level}⭐ باید {need} داشته باشه "
            f"(الان: مِهر {mh}، ادغام {fl})."
        )

    cost = constants.creature_transfer_cost(creature.star_level, creature.rarity)
    if receiver.diamonds < cost:
        raise TransferFundsError(cost, receiver.diamonds, "creature")
    from game.bank import pay_seller_from_earned
    from game.buildings import building_level as _hall_level

    pay_seller_from_earned(receiver, sender, price, seller_level=_hall_level(sender, "trade_hall"))

    # strip the creature clean: return every worn item to the SENDER's armory so the
    # creature transfers naked and leaves no equipped-gear trace on the sender.
    Equipment.objects.filter(equipped_on=creature).update(equipped_on=None)

    receiver.diamonds -= cost
    # A transferred creature is reset to a fresh statline for the new owner: level → 1,
    # every body-part upgrade cleared, base stats reset for its rarity — only the STAR
    # survives. Both parties are warned of this before they confirm (see bot handlers).
    from game.creature import reset_progression_for_transfer

    reset_progression_for_transfer(creature)
    from game.guardian import release_seats_of

    release_seats_of(creature.id)
    creature.owner = receiver
    creature.is_active = False
    creature.save()  # full save — the reset touched level, xp, base stats and parts

    # the cooldown for the sender is 1-star base hours, receiver scales by 2^(star-1)
    sender_cd = constants.transfer_sender_cooldown_hours(creature.rarity)
    receiver_cd = constants.transfer_receiver_cooldown_hours(creature.rarity, creature.star_level)
    _set_cooldown([sender], "kaiju_transfer_ready_at", sender_cd)
    _set_cooldown([receiver], "kaiju_transfer_ready_at", receiver_cd)
    sender.save(update_fields=["kaiju_transfer_ready_at", "bank_gold"])
    receiver.save(update_fields=["diamonds", "coins", "kaiju_transfer_ready_at"])
    return {"creature": creature, "cost": cost, "price": price, "sender_cd": sender_cd, "receiver_cd": receiver_cd}


@transaction.atomic
def transfer_equipment(sender: User, receiver: User, equip_id: int, price: int = 0) -> dict:
    """Give one of the sender's equipment pieces to the receiver. Receiver pays the
    diamond fee (sink) plus, if set, `price` gold to the seller. Auto-unequips it
    from the sender's creature first, so nothing of the sender's remains on it."""
    price = max(0, int(price))
    if sender.id == receiver.id:
        raise GameError("نمی‌تونی به خودت منتقل کنی.")
    # stable id-ordered lock (see transfer_creature) to avoid crossing-transfer deadlocks
    ids = sorted({sender.id, receiver.id})
    locked = {u.id: u for u in User.objects.select_for_update().filter(id__in=ids).order_by("id")}
    sender, receiver = locked[sender.id], locked[receiver.id]
    _check_transfers_enabled(receiver)
    check_no_diamond_debt(sender, receiver)
    _check_account_maturity_gate(sender)
    _check_cooldown(sender, "equip_transfer_ready_at", "فرستنده")
    _check_cooldown(receiver, "equip_transfer_ready_at", "گیرنده")

    # lock the item row (owner-filtered) so the same piece can't be transferred twice
    item = Equipment.objects.select_for_update().filter(id=equip_id, owner=sender).first()
    if item is None:
        raise GameError("همچین تجهیزاتی با این کد توی انبارت نیست.")
    if item.rarity in constants.EQUIP_ASCENDED_RARITIES:
        raise GameError(
            f"تجهیزات {constants.equip_rarity_label(item.rarity)} قابل انتقال نیست."
        )
    _check_trade_hall_built(sender, "فرستنده")
    _check_trade_hall_built(receiver, "گیرنده")

    mh_req = constants.EQUIP_TRANSFER_MAIN_HALL_REQ.get(item.rarity, 1)
    mh = building_level(receiver, "main_hall")
    if mh < mh_req:
        raise GameError(
            f"گیرنده برای گرفتن تجهیزاتِ {constants.equip_rarity_label(item.rarity)} باید تالار مِهر سطح "
            f"{mh_req} داشته باشه (الان {mh})."
        )
    _check_equip_blacksmith(receiver, item)

    if price > constants.EQUIP_TRANSFER_MAX_GOLD_PRICE:
        raise GameError(f"حداکثر قیمت طلا برای انتقال تجهیزات {constants.EQUIP_TRANSFER_MAX_GOLD_PRICE:,} طلاست.")
    # the receiver's diamond fee (a sink) — this line was dropped when the gold-price cap
    # was added, which left `cost` undefined and broke every equipment transfer
    cost = constants.equip_transfer_cost(item.rarity, item.level)
    if receiver.diamonds < cost:
        raise TransferFundsError(cost, receiver.diamonds, "equip")
    from game.bank import pay_seller_from_earned
    from game.buildings import building_level as _hall_level

    if price > 0:
        pay_seller_from_earned(receiver, sender, price, seller_level=_hall_level(sender, "trade_hall"))

    receiver.diamonds -= cost
    item.owner = receiver
    item.equipped_on = None  # can't stay equipped on the sender's creature
    item.save(update_fields=["owner", "equipped_on"])

    # same rule as kaiju: no sender cooldown, the receiver waits 2-12 h by rarity
    sender_cd = constants.transfer_sender_cooldown_hours(item.rarity)
    receiver_cd = constants.transfer_receiver_cooldown_hours(item.rarity)
    _set_cooldown([sender], "equip_transfer_ready_at", sender_cd)
    _set_cooldown([receiver], "equip_transfer_ready_at", receiver_cd)
    sender.save(update_fields=["equip_transfer_ready_at", "bank_gold"])
    receiver.save(update_fields=["diamonds", "coins", "equip_transfer_ready_at"])
    return {"item": item, "cost": cost, "price": price, "sender_cd": sender_cd, "receiver_cd": receiver_cd}
