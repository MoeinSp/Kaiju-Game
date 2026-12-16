"""Public site copy for Enamad / payment-gateway review.

Fill these via env on the VPS so the pages match the exact identity you register
at enamad.ir (name, landline, postal address must match the application form).
"""

from __future__ import annotations

import os


def _s(key: str, default: str = "") -> str:
    return (os.environ.get(key) or default).strip()


def site_info() -> dict:
    brand = _s("SITE_BRAND", "کایجو لجندز")
    domain = _s("SITE_DOMAIN", "kaijulegend.ir")
    return {
        "brand": brand,
        "domain": domain,
        "base_url": f"https://{domain}",
        "tagline": _s("SITE_TAGLINE", "بازی هیولاها در تلگرام — رشد، نبرد و خرید درون‌برنامه‌ای"),
        "owner_name": _s("SITE_OWNER_NAME", "معین فیروزآبادی"),
        "owner_type": _s("SITE_OWNER_TYPE", "شخص حقیقی"),
        "national_id_hint": _s("SITE_NATIONAL_ID_HINT", ""),  # never put full ID on the page
        "address": _s(
            "SITE_ADDRESS",
            "ایران — لطفاً آدرس پستی دقیق ثبت‌شده در اینماد را در متغیر SITE_ADDRESS قرار دهید",
        ),
        "postal_code": _s("SITE_POSTAL_CODE", ""),
        "phone": _s("SITE_PHONE", ""),  # landline required by Enamad
        "mobile": _s("SITE_MOBILE", ""),
        "email": _s("SITE_EMAIL", f"info@{domain}"),
        "support_hours": _s("SITE_SUPPORT_HOURS", "همه‌روزه ۹ تا ۲۱"),
        "bot_username": _s("BOT_USERNAME", "KaijuLegendbot").lstrip("@"),
        "activity": (
            "ارائه خدمات سرگرمی دیجیتال در بستر تلگرام: بازی نقش‌آفرینی هیولا "
            f"«{brand}» شامل رشد موجود، نبرد، اتحاد و فروش اعتبار / الماس / بسته‌های "
            "درون‌برنامه‌ای به‌صورت آنلاین."
        ),
    }


# Sample digital offers shown on /pricing/ — amounts are illustrative; live packs
# live in the bot/mini store. Enamad wants visible prices for online purchase.
def pricing_packs() -> list[dict]:
    return [
        {"title": "بسته الماس کوچک", "desc": "۱۰۰ الماس دیجیتال داخل بازی", "price": "۹۹٬۰۰۰", "unit": "تومان"},
        {"title": "بسته الماس متوسط", "desc": "۲۵۰ الماس دیجیتال داخل بازی", "price": "۲۲۹٬۰۰۰", "unit": "تومان"},
        {"title": "بسته الماس بزرگ", "desc": "۵۰۰ الماس دیجیتال داخل بازی", "price": "۴۲۹٬۰۰۰", "unit": "تومان"},
        {"title": "اشتراک نقره‌ای ۳۰ روزه", "desc": "سقف انرژی بالاتر و مزایای VIP", "price": "۱۰۰٬۰۰۰", "unit": "تومان"},
        {"title": "اشتراک طلایی ۳۰ روزه", "desc": "مزایای کامل اشتراک طلایی", "price": "۲۵۰٬۰۰۰", "unit": "تومان"},
    ]
