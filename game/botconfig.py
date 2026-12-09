"""Owner-tunable global settings, read from an in-memory cache.

Only one row ever exists (id=1). The cache exists for the same reason
game.button_emoji's does: the "join the game group" button is built inside
async handler code, so a lazy DB read would raise Django's
SynchronousOnlyOperation. bot.main warms the cache once at startup, and every
write refreshes it, so reads are always pure in-memory and handler-safe.
"""

from __future__ import annotations

import logging
import os

from bio_lab.models import BotConfig

log = logging.getLogger(__name__)

DEFAULT_GROUP_TITLE = "🎮 ورود به گروه بازی"
DEFAULT_BUY_TITLE = "🛒 خرید درون‌بازی"
DEFAULT_ENERGY_REFILL_DIAMONDS = 25

# Starts at defaults; never lazily populated on read.
_cache: dict[str, object] = {
    "group_game_url": "",
    "group_game_title": "",
    "buy_url": "",
    "buy_title": "",
    "energy_refill_diamonds": DEFAULT_ENERGY_REFILL_DIAMONDS,
    "buy_price_per_gold": 0.0,
    "buy_price_per_dna": 0.0,
    "buy_price_per_diamond": 0.0,
    "buy_card_number": "",
    "buy_card_holder": "",
    "buy_min_toman": 0,
    "buy_channel_id": None,
    "active_pack_count": 0,
    "zibal_enabled": False,
    "zibal_test_mode": False,
    "zibal_merchant_set": False,  # encrypted/env present — never cache plaintext merchant
    "zibal_callback_base": "",
}


def _row_to_cache(row) -> dict:
    if row is None:
        return {
            "group_game_url": "", "group_game_title": "", "buy_url": "", "buy_title": "",
            "energy_refill_diamonds": DEFAULT_ENERGY_REFILL_DIAMONDS,
            "buy_price_per_gold": 0.0, "buy_price_per_dna": 0.0, "buy_price_per_diamond": 0.0,
            "buy_card_number": "", "buy_card_holder": "", "buy_min_toman": 0,
            "buy_channel_id": None,
            "zibal_enabled": False, "zibal_test_mode": False, "zibal_merchant_set": False,
            "zibal_callback_base": "",
        }
    return {
        "group_game_url": row.group_game_url or "",
        "group_game_title": row.group_game_title or "",
        "buy_url": row.buy_url or "",
        "buy_title": row.buy_title or "",
        "energy_refill_diamonds": row.energy_refill_diamonds or DEFAULT_ENERGY_REFILL_DIAMONDS,
        "buy_price_per_gold": row.buy_price_per_gold or 0.0,
        "buy_price_per_dna": row.buy_price_per_dna or 0.0,
        "buy_price_per_diamond": row.buy_price_per_diamond or 0.0,
        "buy_card_number": row.buy_card_number or "",
        "buy_card_holder": row.buy_card_holder or "",
        "buy_min_toman": row.buy_min_toman or 0,
        "buy_channel_id": row.buy_channel_id,
        "zibal_enabled": bool(row.zibal_enabled),
        "zibal_test_mode": bool(row.zibal_test_mode),
        "zibal_merchant_set": bool((row.zibal_merchant_enc or "").strip()) or bool(
            (os.environ.get("ZIBAL_MERCHANT") or "").strip()
        ),
        "zibal_callback_base": (row.zibal_callback_base or "").strip().rstrip("/"),
    }


def refresh_cache() -> None:
    """Reload from the DB. Sync context only (startup or right after a write)."""
    global _cache
    _cache = _row_to_cache(BotConfig.objects.filter(id=1).first())
    # active purchase-pack count lives in a separate table — count it here so the menu
    # (built in async handler code) can decide the buy button without a DB hit
    from bio_lab.models import PurchasePack

    _cache["active_pack_count"] = PurchasePack.objects.filter(active=True).count()


def get_buy_link() -> tuple[str, str] | None:
    """(url, button_title) for the in-game buy button, or None if unset. Pure in-memory
    read — safe from async handler code."""
    url = _cache.get("buy_url") or ""
    if not url:
        return None
    title = _cache.get("buy_title") or DEFAULT_BUY_TITLE
    return url, title


def set_buy_link(url: str, title: str = "") -> None:
    """Persist the in-game buy link (and optional label). Empty url clears the button."""
    url = (url or "").strip()
    title = (title or "").strip()[:48]
    BotConfig.objects.update_or_create(id=1, defaults={"buy_url": url[:256], "buy_title": title})
    refresh_cache()


def get_buy_prices() -> dict:
    """Toman price per unit for each resource (0 = that resource isn't for sale).
    Pure in-memory read — safe from async handler code."""
    return {
        "coins": float(_cache.get("buy_price_per_gold") or 0.0),
        "dna": float(_cache.get("buy_price_per_dna") or 0.0),
        "diamonds": float(_cache.get("buy_price_per_diamond") or 0.0),
    }


def get_buy_card() -> tuple[str, str]:
    """(card_number, holder_name) the owner registered for in-bot payments."""
    return (str(_cache.get("buy_card_number") or ""), str(_cache.get("buy_card_holder") or ""))


def zibal_enabled() -> bool:
    return bool(_cache.get("zibal_enabled"))


def zibal_test_mode() -> bool:
    return bool(_cache.get("zibal_test_mode"))


def zibal_merchant_set() -> bool:
    """True if a merchant is available (encrypted DB, env, or test mode)."""
    return bool(_cache.get("zibal_test_mode")) or bool(_cache.get("zibal_merchant_set"))


def get_zibal_merchant() -> str:
    """Resolve the Zibal merchant code. Live path prefers env ``ZIBAL_MERCHANT``
    (never log/print it). Encrypted BotConfig is a fallback only.
    Test mode always returns the sandbox merchant ``zibal``."""
    from game.creature import GameError

    if zibal_test_mode():
        return "zibal"
    env = (os.environ.get("ZIBAL_MERCHANT") or "").strip()
    if env:
        return env
    from game import zibal as zibal_api

    row = BotConfig.objects.filter(id=1).first()
    enc = ((row.zibal_merchant_enc if row else "") or "").strip()
    if enc:
        try:
            return zibal_api.decrypt_merchant(enc)
        except Exception:
            log.exception("zibal merchant decrypt failed")
            raise GameError("تنظیمات درگاه بانکی ناقص است. به پشتیبانی پیام بده.")
    raise GameError("درگاه بانکی هنوز پیکربندی نشده (ZIBAL_MERCHANT).")


def zibal_ready() -> bool:
    """Gateway is turned on and a merchant is resolvable (test/env/DB)."""
    return zibal_enabled() and zibal_merchant_set()


def _payment_available() -> bool:
    """Card-to-card or Zibal — either is enough to open the store."""
    return bool(_cache.get("buy_card_number")) or zibal_ready()


def inbot_purchase_ready() -> bool:
    """True when the CUSTOM-amount in-bot flow is configured — payment (card or
    Zibal) is set and at least one resource has a per-unit price."""
    prices = get_buy_prices()
    return _payment_available() and any(p > 0 for p in prices.values())


def packs_ready() -> bool:
    """True when at least one active purchase pack exists and payment is configured
    (packs carry their own price, so per-unit prices aren't required for them)."""
    return _payment_available() and int(_cache.get("active_pack_count") or 0) > 0


def store_ready() -> bool:
    """True when the in-bot store has anything to sell — either the custom-amount flow
    or at least one pack. Pure in-memory read (safe from async handlers). Daily/weekly
    paid deals are gated separately in the buy handler via a sync DB check."""
    return inbot_purchase_ready() or packs_ready()


def set_zibal_enabled(enabled: bool) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"zibal_enabled": bool(enabled)})
    refresh_cache()


def set_zibal_test_mode(enabled: bool) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"zibal_test_mode": bool(enabled)})
    refresh_cache()


def set_zibal_merchant(merchant: str) -> None:
    """Encrypt and store the live merchant code. Empty string clears the DB value
    (env ZIBAL_MERCHANT still applies if set)."""
    from game import zibal as zibal_api

    raw = (merchant or "").strip()
    enc = zibal_api.encrypt_merchant(raw) if raw else ""
    BotConfig.objects.update_or_create(id=1, defaults={"zibal_merchant_enc": enc})
    refresh_cache()


def get_zibal_callback_base() -> str:
    """Configured callback origin (may be empty — purchase.public_base_url resolves fallback)."""
    return str(_cache.get("zibal_callback_base") or "")


def set_zibal_callback_base(url: str) -> None:
    raw = (url or "").strip().rstrip("/")
    if raw and not (raw.startswith("http://") or raw.startswith("https://")):
        raw = "https://" + raw
    BotConfig.objects.update_or_create(id=1, defaults={"zibal_callback_base": raw[:256]})
    refresh_cache()


def zibal_merchant_hint() -> str:
    """Masked hint for admin UI — never the full merchant."""
    if zibal_test_mode():
        return "zibal (تست)"
    env = (os.environ.get("ZIBAL_MERCHANT") or "").strip()
    if env:
        if len(env) <= 4:
            return "env:****"
        return f"env:{env[:2]}…{env[-2:]}"
    row = BotConfig.objects.filter(id=1).first()
    enc = ((row.zibal_merchant_enc if row else "") or "").strip()
    if enc:
        try:
            from game import zibal as zibal_api

            m = zibal_api.decrypt_merchant(enc)
            if len(m) <= 4:
                return "****"
            return m[:2] + "…" + m[-2:]
        except Exception:
            return "(ذخیره‌شده)"
    return "—"


def set_buy_prices(coins: float, dna: float, diamonds: float) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={
        "buy_price_per_gold": max(0.0, float(coins)),
        "buy_price_per_dna": max(0.0, float(dna)),
        "buy_price_per_diamond": max(0.0, float(diamonds)),
    })
    refresh_cache()


def get_buy_min() -> int:
    """Minimum purchase in Toman (0 = no minimum). Pure in-memory read."""
    return int(_cache.get("buy_min_toman") or 0)


def set_buy_min(toman: int) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"buy_min_toman": max(0, int(toman))})
    refresh_cache()


def get_buy_channel_id() -> int | None:
    """Chat id of the purchase-report channel (None = only the owner's DM). In-memory read."""
    return _cache.get("buy_channel_id")


def set_buy_channel_id(channel_id: int | None) -> None:
    """Persist the purchase-report channel id. Pass None/0 to clear it."""
    val = int(channel_id) if channel_id else None
    BotConfig.objects.update_or_create(id=1, defaults={"buy_channel_id": val})
    refresh_cache()


def set_buy_card(number: str, holder: str) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={
        "buy_card_number": (number or "").strip()[:64],
        "buy_card_holder": (holder or "").strip()[:96],
    })
    refresh_cache()


def get_energy_refill_cost() -> int:
    """Diamonds for an instant full energy refill. Pure in-memory read — safe from
    async handler code (the refill button is built there)."""
    val = _cache.get("energy_refill_diamonds") or DEFAULT_ENERGY_REFILL_DIAMONDS
    return int(val)


def set_energy_refill_cost(diamonds: int) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"energy_refill_diamonds": max(1, int(diamonds))})
    refresh_cache()


def get_group_link() -> tuple[str, str] | None:
    """(url, button_title) for the game-group button, or None if unset. Pure
    in-memory read — safe from async handler code."""
    url = _cache.get("group_game_url") or ""
    if not url:
        return None
    title = _cache.get("group_game_title") or DEFAULT_GROUP_TITLE
    return url, title


def set_group_link(url: str, title: str = "") -> None:
    """Persist the game-group link (and optional button label) and refresh the
    cache. Pass an empty url to clear the button."""
    url = (url or "").strip()
    title = (title or "").strip()[:48]
    BotConfig.objects.update_or_create(
        id=1, defaults={"group_game_url": url[:256], "group_game_title": title}
    )
    refresh_cache()


def get_backup_interval() -> int:
    """Auto-backup interval in hours (0 = off)."""
    row = BotConfig.objects.filter(id=1).first()
    return row.backup_interval_hours if row else 0


def set_backup_interval(hours: int) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"backup_interval_hours": max(0, int(hours))})


def get_backup_chat_id() -> int | None:
    """Chat the auto-backup file is sent to, or None to use the owner's own DM."""
    row = BotConfig.objects.filter(id=1).first()
    return row.backup_chat_id if row else None


def set_backup_chat_id(chat_id: int | None) -> None:
    BotConfig.objects.update_or_create(id=1, defaults={"backup_chat_id": chat_id})


def due_backup() -> bool:
    """True if auto-backup is on and its interval has elapsed since the last one."""
    import datetime

    from django.utils import timezone

    row = BotConfig.objects.filter(id=1).first()
    if row is None or row.backup_interval_hours <= 0:
        return False
    if row.backup_last_at is None:
        return True
    return timezone.now() - row.backup_last_at >= datetime.timedelta(hours=row.backup_interval_hours)


def mark_backup_done() -> None:
    from django.utils import timezone

    BotConfig.objects.filter(id=1).update(backup_last_at=timezone.now())
