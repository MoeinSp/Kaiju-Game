/* Menus and deep links must work before the renderer is fetched. */
(function (K) {
  "use strict";
  K.addIcons({
    revenge: '<path d="M4 12a8 8 0 1 0 2.600-5.900M4 4.500v4h4M9.500 9.500l5 5M14.500 9.500l-5 5"/>',
    hpbar: '<path d="M3.500 9h17v6h-17zM3.500 9v6M12 9v6"/>'
  });
  var HU = K.hu;
  K.hub("battle", { id: "arena", title: "آرنا", sub: "غارت، کاپ و لیگ", icon: "swords", color: "var(--bad)", go: "ar_home", order: 2 });
  K.hub("battle", { id: "chests", title: "جعبه‌ها", sub: "جایزه‌ی بردهای آرنا", icon: "chest", color: "var(--gold)", go: "ar_chests", order: 3, badge: function () { return HU.hubStatus().ready_chests || 0; } });
  K.hub("more", { id: "league", title: "لیگ", sub: "پاداش آخر فصل و جایزه‌ی رتبه", icon: "medal", color: "var(--cup)", go: "ar_league", hall: 3, order: 58 });

  K.lazyScreen("arena", "ar_home", { title: "آرنا", tab: "battle" });
  K.lazyScreen("arena", "ar_opponent", { title: "حریف", tab: "battle" });
  K.lazyScreen("arena", "ar_revenge", { title: function (p) { return p && p.id ? "انتقام" : "انتقام‌ها"; }, tab: "battle" });
  K.lazyScreen("arena", "ar_chests", { title: "جعبه‌های آرنا", tab: "battle" });
  K.lazyScreen("arena", "ar_league", { title: "لیگ", tab: "more" });
})(window.K);
