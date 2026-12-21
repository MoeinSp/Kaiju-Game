"""«مبادله» — a two-way gold ↔ دی‌ان‌ای converter (DM and, scoped, in groups).

Two directions:
* buy_dna  — pay gold, get دی‌ان‌ای  (GOLD_PER_DNA_BUY gold per 1 دی‌ان‌ای)
* buy_gold — pay دی‌ان‌ای, get gold  (GOLD_PER_DNA_SELL gold per 1 دی‌ان‌ای)

Buying دی‌ان‌ای costs more gold per unit than selling it returns, so a full round-trip
loses value — it's a convenience, not an arbitrage loop. Amounts are always a whole
number of دی‌ان‌ای (the atomic unit), so the math is exact and never rounds. Preset
sizes plus a free-form custom amount are both supported. The swap is a single
atomic, row-locked, balance-checked update — funds are re-checked at the instant of
confirmation, so a stale or spammed button can never over-convert.

Every committed swap is recorded twice, so a «صرافی زدم چیزی نداد» report can be checked:
* the gain ledger (source "exchange"): دی‌ان‌ای gained = buy_dna, gold gained = buy_gold. The
  spent side follows from the fixed rates (gold spent = دی‌ان‌ای × BUY, دی‌ان‌ای spent = gold / SELL);
* one «EXCHANGE» line in the container log (bot or web) with the time, player, direction,
  amounts, balances before and after, and where it came from (bot / mini).
"""

from __future__ import annotations

import logging

from django.db import transaction

from bio_lab.models import User
from game.creature import GameError

# Its own handler: the web container has no Django LOGGING config, so INFO lines on the
# root logger would be dropped there. propagate=False keeps the bot from printing it twice.
log = logging.getLogger("kaiju.exchange")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

ENABLED = True

# gold per 1 دی‌ان‌ای in each direction. BUY > SELL, so a full round-trip loses gold.
GOLD_PER_DNA_BUY = 10    # buy_dna:  spend 10 gold to gain 1 دی‌ان‌ای
GOLD_PER_DNA_SELL = 10   # buy_gold: gain 10 gold for 1 دی‌ان‌ای spent

PRESET_DNA = [10, 50, 200]     # quick-pick sizes (in دی‌ان‌ای) offered when BUYING دی‌ان‌ای
# دی‌ان‌ای → gold: also in دی‌ان‌ای, the number the player GIVES. It used to be the gold to receive,
# so «60000» typed as 60,000 دی‌ان‌ای sold only 6,000 («یه صفر می‌خوره», reported 2026-12-21).
PRESET_SELL = [50, 250, 1_000]
MAX_EXCHANGE_DNA = 1_000_000   # sane upper bound on a single custom exchange

DIRECTIONS = ("buy_dna", "buy_gold")


def buy_gold_cost(dna: int) -> int:
    """Gold you PAY to buy `dna` دی‌ان‌ای."""
    return int(dna) * GOLD_PER_DNA_BUY


def sell_gold_gain(dna: int) -> int:
    """Gold you GET for selling `dna` دی‌ان‌ای."""
    return int(dna) * GOLD_PER_DNA_SELL


def all_dna(coins: int, dna: int, direction: str) -> int:
    """Every whole unit the player can convert right now, capped at one exchange."""
    if direction == "buy_dna":
        amount = int(coins) // GOLD_PER_DNA_BUY
        if amount <= 0:
            raise GameError(f"حداقل {GOLD_PER_DNA_BUY:,} طلا برای ۱ دی‌ان‌ای لازم است.")
    elif direction == "buy_gold":
        amount = int(dna)
        if amount <= 0:
            raise GameError("دی‌ان‌ای برای تبدیل نداری.")
    else:
        raise GameError("جهت مبادله نامعتبره.")
    return min(amount, MAX_EXCHANGE_DNA)


def dna_for_gold(gold: int) -> int:
    """How many دی‌ان‌ای you must sell to RECEIVE about `gold` gold (buy_gold direction).
    Rounds to the nearest whole دی‌ان‌ای — the atomic unit — so the received gold may differ
    slightly from the requested amount. At least 1 دی‌ان‌ای."""
    return max(1, round(int(gold) / GOLD_PER_DNA_SELL))


def describe(direction: str, dna: int) -> dict:
    """Resolve a would-be exchange of `dna` دی‌ان‌ای in `direction` to
    {direction, dna, gold} (gold = gold paid for buy_dna / gold gained for buy_gold).
    Raises GameError on a bad direction or a non-positive/oversized amount."""
    if direction not in DIRECTIONS:
        raise GameError("جهت مبادله نامعتبره.")
    dna = int(dna)
    if dna <= 0:
        raise GameError("تعداد باید بزرگ‌تر از صفر باشه.")
    if dna > MAX_EXCHANGE_DNA:
        raise GameError(f"حداکثر {MAX_EXCHANGE_DNA:,} دی‌ان‌ای در هر مبادله.")
    gold = buy_gold_cost(dna) if direction == "buy_dna" else sell_gold_gain(dna)
    return {"direction": direction, "dna": dna, "gold": gold}


def _record(u: User, via: str, pack: dict, before: tuple[int, int]) -> None:
    """Runs only after the swap committed. Never lets a logging problem reach the player."""
    from game.ledger import record_gain

    buy_dna = pack["direction"] == "buy_dna"
    record_gain(u, "exchange", coins=0 if buy_dna else pack["gold"], dna=pack["dna"] if buy_dna else 0)
    try:
        log.info(
            "EXCHANGE user=%s via=%s dir=%s dna=%s gold=%s coins=%s->%s dna_bal=%s->%s",
            u.id, via, pack["direction"], pack["dna"], pack["gold"],
            before[0], u.coins, before[1], u.dna_fragments,
        )
    except Exception:  # noqa: BLE001 — diagnostic only
        pass


@transaction.atomic
def exchange(user: User, direction: str, dna: int, via: str = "bot") -> dict:
    """Perform one exchange atomically: lock the user row, RE-check the balance under
    the lock, then move both currencies in a single save. Returns
    {direction, dna, gold, new_coins, new_dna}. `via` ("bot" / "mini") only goes to the log."""
    pack = describe(direction, dna)  # validates
    u = User.objects.select_for_update().get(id=user.id)
    before = (u.coins, u.dna_fragments)
    dna, gold = pack["dna"], pack["gold"]

    if direction == "buy_dna":  # pay gold, get دی‌ان‌ای
        if u.coins < gold:
            raise GameError(f"طلا کافی نداری! این مبادله {gold:,} طلا می‌خواد (الان {u.coins:,} داری).")
        u.coins -= gold
        u.dna_fragments += dna
    else:  # buy_gold: pay دی‌ان‌ای, get gold
        if u.dna_fragments < dna:
            raise GameError(f"دی‌ان‌ای کافی نداری! این مبادله {dna:,} دی‌ان‌ای می‌خواد (الان {u.dna_fragments:,} داری).")
        u.dna_fragments -= dna
        u.coins += gold

    u.save(update_fields=["coins", "dna_fragments"])
    transaction.on_commit(lambda: _record(u, via, pack, before))
    return {**pack, "new_coins": u.coins, "new_dna": u.dna_fragments}
