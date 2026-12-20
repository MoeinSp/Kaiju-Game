"""Public API for advertisers and partner bots.

"Has this Telegram user started the bot?" — a partner hands over a user id or
@username and gets a plain true/false. The shared public key still works, and
each personal key created in the panel works the same way. A successful check
of a fresh starter is attributed to that key so the panel can score the traffic.

"Started" == the user's `started_gate` flag (turned on by /start), including
while they are still behind this bot's own join gate.
"""

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from bio_lab.models import User
from game import ads


def _lookup(ident: str) -> User | None:
    if ident.isdigit():
        return User.objects.filter(id=int(ident)).first()
    return User.objects.filter(username__iexact=ident).first()


@csrf_exempt
@require_GET
def user_started(request):
    key = request.GET.get("key") or request.headers.get("X-API-Key", "")
    campaign = ads.campaign_for_key(key)
    if campaign is None:
        return JsonResponse({"ok": False, "error": "unauthorized"}, status=403)

    ident = (request.GET.get("user") or request.GET.get("user_id") or "").strip().lstrip("@")
    if not ident:
        return JsonResponse({"ok": False, "error": "missing 'user' parameter"}, status=400)

    user = _lookup(ident)
    started = bool(user is not None and user.started_gate)
    if started:
        ads.note_api_arrival(campaign, user)
    if user is None or not started:
        return JsonResponse({"ok": True, "started": False, "blocked": bool(user and user.is_banned)})
    return JsonResponse(
        {
            "ok": True,
            "started": True,
            "blocked": bool(user.is_banned),
            "id": user.id,
            "username": user.username,
            "joined": user.created_at.date().isoformat(),
        }
    )
