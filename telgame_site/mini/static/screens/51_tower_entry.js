/* Menus and deep links must work before the renderer is fetched. */
(function (K) {
  "use strict";
  var HALL = 5;   // SECTION_HALL_REQ["mugen_tower"] — the server enforces it (with the story exemption)
  var HU = K.hu;
  var tile = { id: "tower", title: "برج موگن", sub: "طبقه به طبقه، جایزه‌ی بزرگ‌تر", icon: "tower", color: "var(--epic)", go: "tw_tower", order: 6 };
  /* `hall: 5`, except for the player whose active story quest sends them to the tower (the
     bot's exemption) — the hub status says whether the server would let them in. */
  Object.defineProperty(tile, "hall", { enumerable: true, get: function () { return HU.hubStatus().tower_open ? 0 : HALL; } });
  K.hub("battle", tile);
  K.lazyScreen("quests", "tw_tower", { title: "برج موگن", tab: "battle" });
})(window.K);
