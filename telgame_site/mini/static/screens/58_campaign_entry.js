/* Menus and deep links must work before the renderer is fetched. */
(function (K) {
  "use strict";
  var HALL = 4;   // SECTION_HALL_REQ["campaign"] — the server enforces it
  K.hub("battle", {
    id: "campaign", title: "دانجن", sub: "۵۰ مرحله · پاداش فتح",
    icon: "map", color: "var(--accent)", go: "cp_home", order: 5, hall: HALL,
  });
  K.lazyScreen("quests", "cp_home", { title: "دانجن", tab: "battle" });
})(window.K);
