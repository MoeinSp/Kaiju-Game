/* Menus and deep links must work before the renderer is fetched. */
(function (K) {
  "use strict";
  K.addIcons({
    merge: '<circle cx="8.500" cy="12" r="5.500"/><circle cx="15.500" cy="12" r="5.500"/>',
    cave: '<path d="M3 20c0-9 3.500-15.500 9-15.500S21 11 21 20zM9 20c0-4 1-6.500 3-6.500s3 2.500 3 6.500"/>',
    hatch: '<path d="M12 3c3.500 0 6.500 5.500 6.500 10a6.500 6.500 0 0 1-13 0C5.500 8.500 8.500 3 12 3z"/><path d="m5.800 12 2.700 1.800 2-2.300 1.500 2.300 2-2.300 1.800 2.300 2.400-1.800"/>'
  });
  var HALL = 2;   // SECTION_HALL_REQ["fusion"] / ["breeding"] — the server enforces it

  K.hub("base", { id: "fusion", title: "ادغام", sub: "دو هیولای یکسان، یه ستاره بالاتر", icon: "merge", color: "var(--accent-2)", go: "br_fusion", order: 40, hall: HALL });
  K.hub("base", { id: "cave", title: "غار", sub: "جفت بفرست، تخم بگیر", icon: "egg", color: "var(--dna)", go: "br_cave", order: 42, hall: HALL });

  /* «ادغام» on the creature screen, like the bot's «ورود به فیوژن (N ستاره)»: always there below the last
     star — the fusion card explains what is missing. With the collection cached it also says whether a
     twin is waiting. Drawn as one of the upgrade-path tiles of 30_creature. */
  if (K.creatureActions) K.creatureActions.push({
    order: 40,
    render: function (c, me) {
      if (!me || me.hall_level < HALL || c.star >= 5) return "";
      var data = K.cache["profile/creatures/"], twins = 0;
      if (data) data.creatures.forEach(function (x) { if (x.id !== c.id && x.species === c.species && x.rarity === c.rarity && x.star === c.star) twins++; });
      return '<button class="cr-path wide' + (twins ? "" : " dim") + '" data-act="br-fuse" style="--pc:var(--accent-2)"><span class="ico-box">' + K.ic("merge") + '</span><span class="grow"><b>ادغام · رسیدن به ' + K.n(c.star + 1) + " ستاره</b><small>" +
        (twins ? K.n(twins) + " هیولای یکسان داری؛ سقف سطح و اندام‌ها بالاتر می‌ره" : "یه «" + K.esc(c.species) + "» دیگه با همین نایابی و ستاره لازمه") + '</small></span><span class="chev">' + K.ic("chevron") + "</span></button>";
    },
    bind: function (root, c) { K.on(root, "br-fuse", function () { K.go("br_fuse", { id: c.id, from: "creature" }); }); }
  });
  K.lazyScreen("breed", "br_fusion", { title: "تالار ادغام", tab: "base" });
  K.lazyScreen("breed", "br_fuse", { title: "ادغام", tab: "base" });
  K.lazyScreen("breed", "br_cave", { title: "غار هیولا", tab: "base" });
  K.lazyScreen("breed", "br_pair", { title: "جفت بفرست غار", tab: "base" });
})(window.K);
