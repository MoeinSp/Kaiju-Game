/* Menus and deep links must work before the renderer is fetched. */
(function (K) {
  "use strict";
  K.addIcons({
    recycle: '<path d="M7 19H4.500l3-5M17 19h2.500l-3-5M12 4 9.500 8.500M12 4l2.500 4.500M7.500 14 10 9.500M16.500 14 14 9.500M9 19h6"/>',
    tagp: '<path d="M4 4h7.500l8.500 8.500-7.500 7.500L4 11.500zM8.500 8.500h.1"/>'
  });
  K.hub("more", { id: "boxes", title: "باکس‌ها", sub: "هیولا و تجهیزات شانسی", icon: "box", color: "var(--gold)", go: "sh_boxes", order: 10,
                  badge: function () { var h = K.dy && K.dy.last && K.dy.last(); return K.freeBoxes != null ? K.freeBoxes : (h && h.free_boxes) || 0; } });
  K.hub("more", { id: "shop", title: "فروشگاه", sub: "آفر روزانه، سپر، طلا با الماس", icon: "cart", color: "var(--good)", go: "sh_shop", order: 11 });
  K.hub("more", { id: "exchange", title: "صرافی", sub: "طلا، دی‌ان‌ای و بازیافت", icon: "swap", color: "var(--dna)", go: "sh_exchange", order: 13, hall: 2 });
  K.hub("more", { id: "energy", title: "شارژ انرژی", sub: "پر کردن انرژی با الماس", icon: "bolt", color: "var(--energy)", go: "sh_energy", order: 14 });
  K.hub("more", { id: "vip", title: "اشتراک VIP", sub: "نقره‌ای و طلایی", icon: "crown", color: "var(--legendary)", go: "sh_vip", order: 15 });

  K.lazyScreen("shop", "sh_boxes", { title: "باکس‌ها", tab: "more" });
  K.lazyScreen("shop", "sh_shop", { title: "فروشگاه", tab: "more" });
  K.lazyScreen("shop", "sh_exchange", { title: "صرافی", tab: "more" });
  K.lazyScreen("shop", "sh_energy", { title: "شارژ انرژی", tab: "more" });
  K.lazyScreen("shop", "sh_vip", { title: "اشتراک VIP", tab: "more" });
})(window.K);
