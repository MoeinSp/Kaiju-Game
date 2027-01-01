"""URLs for the operator web panel.

Mounted under /panel/ (see telgame_site/urls.py). Django's own /admin/ stays
where it is — it's the raw table editor of last resort, while this panel is the
task-shaped one: change the palette, switch a theme, take a backup.
"""

from django.contrib.auth import views as auth_views
from django.urls import path

from panel import views

app_name = "panel"

urlpatterns = [
    path(
        "login/",
        auth_views.LoginView.as_view(
            template_name="panel/login.html", redirect_authenticated_user=True
        ),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(next_page="panel:login"), name="logout"),
    path("", views.dashboard, name="dashboard"),
    path("stats/", views.stats, name="stats"),
    path("stats/comeback/", views.comeback_switch, name="comeback_switch"),
    path("buttons/", views.button_styles, name="button_styles"),
    path("buttons/emoji/", views.button_emoji_view, name="button_emoji"),
    path("emoji/", views.text_emoji_view, name="text_emoji"),
    path("loadouts/", views.loadouts, name="loadouts"),
    path("loadouts/<int:loadout_id>/export/", views.loadout_export, name="loadout_export"),
    path("backups/", views.backups, name="backups"),
    path("backups/download/", views.backup_download, name="backup_download"),
    path("players/", views.players, name="players"),
    path("players/<int:user_id>/", views.player_detail, name="player_detail"),
    path("gainers/", views.gainers, name="gainers"),
    path("players/<int:user_id>/creatures/", views.player_creatures, name="player_creatures"),
    path("channels/", views.channels, name="channels"),
    path("ads/", views.ads_panel, name="ads"),
    path("ads/tutorial/", views.tutorial_panel, name="tutorial"),
    path("rewards/", views.rewards_panel, name="rewards"),
    path("offers/", views.offers_panel, name="offers"),
    path("offers/item/<int:pk>/", views.offer_item, name="offer_item"),
    path("offers/pack/<int:pk>/", views.offer_pack, name="offer_pack"),
    path("shop/", views.shop_panel, name="shop"),
    path("discounts/", views.discounts_panel, name="discounts"),
    path("mailing/", views.mailing_panel, name="mailing"),
    path("auctions/", views.auctions, name="auctions"),
]
