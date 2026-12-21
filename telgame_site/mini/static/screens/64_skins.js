/* «گالری اسکین‌ها»: the capsule an active player earns, the exclusives sold for money (three more every
   week) and the player's own collection. Back end: api/skins.py. Paying opens the store's sheet
   (K.paySheet); the wardrobe of one kaiju stays on its own page (30_creature.js). */
(function (K) {
  "use strict";
  K.addIcons({
    mask: '<path d="M4 5c5 1.500 11 1.500 16 0 .8 8-2 14-8 15.500C6 19 3.200 13 4 5z"/><path d="M8 10.500c1-.8 2.200-.8 3 0M13 10.500c.8-.8 2-.8 3 0M9.500 15c1.600 1 3.400 1 5 0"/>'
  });
  K.hub("more", { id: "skins", title: "گالری اسکین‌ها", sub: "کپسول، انحصاری‌ها و کلکسیون تو", icon: "mask", color: "var(--mythic)", go: "sk_hall", order: 2 });

  var TONE = { shadow: "shadow", cyber: "cyber", undead: "undead", divine: "divine", cosmic: "cosmic" };
  function noop() {}
  function toman(n) { return K.n(n) + " <small>تومان</small>"; }
  function days(sec) { var d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600); return d ? K.n(d) + " روز و " + K.n(h) + " ساعت" : K.n(Math.max(1, h)) + " ساعت"; }
  function stage(key, img, extra) { return '<div class="sk-stage' + (extra || "") + '" style="--g:' + K.skinGlow(key) + '"><img src="' + img + '&s=l" alt="">' + K.skinFx(key, 14) + "</div>"; }

  function capsule(d) {
    var c = d.capsule, full = c.ready > 0, dots = "";
    for (var i = 0; i < c.need; i++) dots += '<i class="' + (i < c.days ? "on" : "") + '">' + (i < c.days ? K.ic("check") : "") + "</i>";
    return '<div class="panel pad sk-cap' + (full ? " full" : "") + '"><div class="sk-pod" aria-hidden="true"><span></span>' + K.ic("mask") + '</div><div class="grow"><b>کپسول اسکین</b>' +
      '<div class="sk-days">' + dots + "</div>" +
      (full ? '<button class="btn good block" data-act="open">باز کن' + (c.ready > 1 ? " · " + K.n(c.ready) + " تا" : "") + "</button>"
        : '<small class="muted">امروز: ' + K.n(c.today) + " از " + K.n(c.today_need) + " شکار یا نبرد آرنا" + (c.today >= c.today_need ? " " + K.ic("check") : "") + "</small>") + "</div></div>" +
      '<details class="panel pad sk-odds"><summary>توش چی هست و چطور شانسم رو بالا ببرم؟</summary><p class="xs muted">هر ' + K.n(c.need) + " روزی که " + K.n(c.today_need) + " نبرد داشته باشی، یه اسکین تازه برای یکی از هیولاهای خودت می‌گیری. راه هر سبک رو بری، شانسش بیشتر می‌شه.</p>" +
      d.odds.map(function (o) {
        return '<div class="sk-odd ' + TONE[o.theme] + (o.done ? " done" : "") + '" style="--g:' + K.skinGlow("x_" + o.theme) + '"><span class="dot"></span><div class="grow"><b>' + K.esc(o.name) + "</b><small>" + (o.done ? K.ic("check") + " " : "") + K.esc(o.way) + '</small></div><b class="num">' + o.pct + "%</b></div>";
      }).join("") + "</details>";
  }
  function price(x) { return (x.discount ? '<s class="num">' + Number(x.list_price).toLocaleString("en-US") + "</s> " : "") + toman(x.price); }
  function card(x, i) {
    return '<button class="sk-card' + (x.owned ? " owned" : "") + '" data-act="show" data-i="' + i + '" style="--g:' + K.skinGlow(x.key) + '"><img loading="lazy" src="' + x.img + '&s=m" alt=""><span class="shade"></span>' +
      (x.owned ? K.serialTag(x.serial) : x.fresh ? '<span class="sk-new">تازه</span>' : "") + '<span class="body"><b>' + K.esc(x.name) + "</b><small>" + K.esc(x.species) + "</small><em>" + (x.owned ? "مال توئه" : price(x)) + "</em></span></button>";
  }

  K.screen("sk_hall", {
    title: "گالری اسکین‌ها", tab: "more",
    render: function (root, params, ctx) {
      var d = null;
      function draw() {
        var s = d.sale, h = capsule(d);
        h += '<div class="h2">' + K.ic("mask") + "انحصاری‌ها</div>";
        if (d.exclusives.length) {
          h += '<div class="sk-shelf">' + d.exclusives.map(card).join("") + "</div>";
          if (s.on) h += '<p class="note">' + K.n(s.count) + " از " + K.n(s.total) + " عرضه شده" + (s.next_in != null ? " · 3 تای بعدی تا " + days(s.next_in) + " دیگه" : "") + ".</p>";
        } else h += K.state("mask", "به‌زودی باز می‌شه", "هر هیولا یه اسکین انحصاری داره؛ هر هفته 3 تا عرضه می‌شه.");
        h += '<div class="h2">' + K.ic("claw") + 'کلکسیون من</div><div class="panel list sk-col">' + d.collection.map(function (r) {
          return '<button data-act="closet" data-id="' + r.id + '"><img loading="lazy" src="' + r.img + '&s=s" alt=""><span class="t">' + K.esc(r.species) + "<small>" +
            (r.level >= r.need ? "آماده‌ی پوشیدن" : "پوشیدن از سطح " + K.n(r.need) + " · الان " + K.n(r.level)) + '</small></span><span class="v num">' + r.owned + " / " + r.total + "</span></button>";
        }).join("") + "</div>";
        root.innerHTML = h;
      }
      function set(n) { d = n; if (ctx.alive()) draw(); }
      function changed() { K.invalidate("profile/creatures/"); K.refreshMe(true).catch(noop); }

      function openCapsule(el) {
        K.api.post("skins/capsule/", {}, el).then(function (r) {
          set(r.state); K.refreshMe(true).catch(noop);
          if (!r.skin) return K.reward({ title: "همه‌ی اسکین‌ها رو داری!", icon: "mask", extra: [K.ic("skin_shard") + "+" + K.n(r.shards) + " تکه"] });
          var s = r.skin, box = K.sheet('<div class="grab"></div><div class="sk-reveal" style="--g:' + K.skinGlow(s.key) + '"><div class="sk-burst"><span></span></div>' + stage(s.key, s.img) + "<h3>" + K.esc(s.name) + '</h3><p class="lead">' + K.esc(s.species) + "</p>" +
            (s.can_wear ? "" : '<p class="sm muted">وقتی ' + K.esc(s.species) + " به سطح " + K.n(s.need) + " برسه می‌تونی تنش کنی.</p>") + '<div class="pad btns">' +
            (s.can_wear ? '<button class="btn primary" data-wear>بپوش</button>' : "") + '<button class="btn" data-close>' + (s.can_wear ? "بعداً" : "عالیه") + "</button></div></div>");
          K.sfx("chest"); K.sfx("levelup", .9); K.haptic("ok");
          var w = box.querySelector("[data-wear]");
          if (w) w.onclick = function () { K.api.post("skins/wear/", { id: s.kaiju, key: s.key }, w).then(function (n) { K.closeSheet(); changed(); set(n); K.toast("تنش کردی", "ok"); }).catch(noop); };
        }).catch(noop);
      }

      function show(i) {
        var x = d.exclusives[i];
        var box = K.sheet('<div class="grab"></div><div class="sk-show" style="--g:' + K.skinGlow(x.key) + '">' + stage(x.key, x.img, " big") + '<div class="pad"><div class="flex between"><div><h3>' + K.esc(x.name) + '</h3><small class="muted">انحصاری ' + K.esc(x.species) + "</small></div>" +
          (x.owned && x.serial ? '<span class="sk-no big">شماره <b class="num">' + x.serial + "</b></span>" : "") + "</div>" +
          '<ul class="sk-perks"><li>' + K.ic("spark") + "جلوه‌ی مخصوص خودش توی خونه و دوئل</li><li>" + K.ic("swords") + "ورود ویژه به میدون نبرد</li><li>" + K.ic("users") + "توی پیام‌های گروه هم دیده می‌شه</li><li>" + K.ic("star") + "قاب انحصاری با شماره‌ی خودت</li></ul>" +
          '<p class="xs muted">فقط ظاهره و قدرت نمی‌ده. از هر سطحی می‌شه پوشیدش.' + (x.sold ? " تا حالا " + K.n(x.sold) + " نفر دارنش." : "") + "</p>" +
          (x.owned ? (x.kaiju ? '<button class="btn ' + (x.worn ? "" : "primary") + ' block lg" data-do="wear">' + (x.worn ? "درآوردن" : "پوشیدن") + "</button>" : '<p class="callout">' + K.ic("info") + "<span>هنوز " + K.esc(x.species) + " نداری؛ هر وقت گرفتیش این اسکین منتظرته.</span></p>")
            : (x.kaiju ? "" : '<p class="callout warn">' + K.ic("warn") + "<span>الان " + K.esc(x.species) + " نداری. می‌تونی بخری و وقتی گرفتیش بپوشونیش.</span></p>") +
              (x.discount ? '<p class="callout good">' + K.ic("check") + "<span>6 اسکین این هیولا رو کامل کردی: " + K.n(x.discount) + "% تخفیف گرفتی.</span></p>" : "") +
              (d.sale.ready && x.open ? '<button class="btn primary block lg" data-do="buy">خرید · ' + price(x) + "</button>" : '<button class="btn block lg" disabled>فروش الان بسته‌ست</button>')) +
          (d.sale.ready && x.open ? '<button class="btn ghost block mt" data-do="gift">' + K.ic("gift") + "هدیه به دوست</button>" : "") + '<div data-gift></div></div></div>');
        K.sfx("mirror");
        function pay(body, el) { K.api.post("skins/buy/", body, el).then(function (p) { if (K.paySheet) K.paySheet(p); }).catch(noop); }
        box.addEventListener("click", function (ev) {
          var el = ev.target.closest("[data-do]"); if (!el) return;
          var act = el.dataset.do, area = box.querySelector("[data-gift]");
          if (act === "buy") pay({ key: x.key }, el);
          else if (act === "wear") K.api.post("skins/wear/", { id: x.kaiju, key: x.worn ? "" : x.key }, el).then(function (n) { K.closeSheet(); changed(); set(n); K.toast(x.worn ? "درآوردی" : "تنش کردی", "ok"); }).catch(noop);
          else if (act === "gift") { area.innerHTML = '<input class="input mt" inputmode="numeric" placeholder="شناسه‌ی عددی تلگرام دوستت"><button class="btn block mt" data-do="who">بررسی</button>'; area.querySelector("input").focus(); }
          else if (act === "who") {
            var id = Number(area.querySelector("input").value);
            if (!Number.isSafeInteger(id) || id < 1) return K.toast("شناسه درست نیست.", "err");
            K.api.get("skins/giftee/?id=" + id + "&key=" + encodeURIComponent(x.key)).then(function (g) {
              if (g.has) return K.toast(g.name + " این اسکین رو داره.", "err");
              area.innerHTML = '<button class="btn primary block mt" data-do="give" data-id="' + g.id + '">خرید برای ' + K.esc(g.name) + " · " + price(x) + "</button>";
            }).catch(function (e) { K.toast(e.message, "err"); });
          } else if (act === "give") pay({ key: x.key, target: Number(el.dataset.id) }, el);
        });
      }
      return K.api.get("skins/").then(function (n) {
        d = n; draw();
        K.on(root, "open", openCapsule);
        K.on(root, "show", function (el) { show(+el.dataset.i); });
        K.on(root, "closet", function (el) { K.closetFor = +el.dataset.id; K.go("creature", { id: K.closetFor }); });
        if (params.key) { var i = d.exclusives.findIndex(function (x) { return x.key === params.key; }); params.key = null; if (i >= 0) show(i); }
      });
    }
  });
})(window.K);
