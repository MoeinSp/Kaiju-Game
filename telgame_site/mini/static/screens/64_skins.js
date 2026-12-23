/* «گالری اسکین‌ها»: the capsule an active player earns, the exclusives sold for money (three more every
   week) and the player's sticker album. Back end: api/skins.py. Every picture opens «اتاق پرو»
   (63_skinroom.js), where a skin is bought, put on and sent to friends. */
(function (K) {
  "use strict";
  K.addIcons({
    mask: '<path d="M4 5c5 1.500 11 1.500 16 0 .8 8-2 14-8 15.500C6 19 3.200 13 4 5z"/><path d="M8 10.500c1-.8 2.200-.8 3 0M13 10.500c.8-.8 2-.8 3 0M9.500 15c1.600 1 3.400 1 5 0"/>'
  });
  K.hub("more", { id: "skins", title: "گالری اسکین‌ها", sub: "کپسول، انحصاری‌ها و کلکسیون تو", icon: "mask", color: "var(--mythic)", go: "sk_hall", order: 2 });

  var TONE = { shadow: "shadow", cyber: "cyber", undead: "undead", divine: "divine", cosmic: "cosmic" };
  function noop() {}
  function toman(n) { return K.n(n) + " <small>تومان</small>"; }

  function capsule(d) {
    var c = d.capsule, full = c.ready > 0, dots = "";
    for (var i = 0; i < c.need; i++) dots += '<i class="' + (i < c.days ? "on" : "") + '">' + (i < c.days ? K.ic("check") : "") + "</i>";
    return '<div class="panel pad sk-cap' + (full ? " full" : "") + '"><div class="sk-pod" aria-hidden="true"><span></span>' + K.ic("mask") + '</div><div class="grow"><b>کپسول اسکین</b>' +
      '<div class="sk-days">' + dots + "</div>" +
      (full ? '<button class="btn good block" data-act="open">باز کردن 1 کپسول</button>' +
          (c.ready > 1 ? '<button class="btn gold block" data-act="open" data-count="2">باز کردن 2 کپسول</button>' : "")
        : '<small class="muted">امروز: ' + K.n(c.today) + " از " + K.n(c.today_need) + " شکار یا نبرد آرنا" + (c.today >= c.today_need ? " " + K.ic("check") : "") + "</small>") + "</div></div>" +
      '<details class="panel pad sk-odds"><summary>توش چی هست و چطور شانسم رو بالا ببرم؟</summary><p class="xs muted">هر ' + K.n(c.need) + " روزی که " + K.n(c.today_need) + " نبرد داشته باشی، یه اسکین تازه برای یکی از هیولاهای خودت می‌گیری. راه هر سبک رو بری، شانسش بیشتر می‌شه.</p>" +
      d.odds.map(function (o) {
        return '<div class="sk-odd ' + TONE[o.theme] + (o.done ? " done" : "") + '" style="--g:' + K.skinGlow("x_" + o.theme) + '"><span class="dot"></span><div class="grow"><b>' + K.esc(o.name) + "</b><small>" + (o.done ? K.ic("check") + " " : "") + K.esc(o.way) + '</small></div><b class="num">' + o.pct + "%</b></div>";
      }).join("") + "</details>";
  }
  function cut(name) { return '<b class="sk-nm">' + K.esc(name) + "</b>"; }

  /* the window: this week's exclusives, one whole picture at a time */
  function poster(x) {
    return '<button class="sk-post' + (x.owned ? " owned" : "") + '" data-act="room" data-key="' + x.key + '" style="--g:' + K.skinGlow(x.key) + '"><span class="pic"><img decoding="async" src="' + K.sized(x.img, "l") + '" alt="">' + K.skinFx(x.key, 12) +
      (x.owned ? K.serialTag(x.serial) : '<span class="sk-new">تازه</span>') + "</span>" + cut(x.name) + "<small>انحصاری " + K.esc(x.species) + (x.sold ? " · " + K.n(x.sold) + " نفر دارنش" : "") + "</small><em>" + (x.owned ? "مال توئه" : "از " + toman(x.spin)) + "</em></button>";
  }
  function soonHtml(d) {
    var s = d.sale;
    if (!d.soon.length) return "";
    return '<button class="panel sk-soon" data-act="soon"><span class="sk-shapes">' + d.soon.map(function (u) { return '<i><img alt="" loading="lazy" src="' + K.esc(u) + '"><b>؟</b></i>'; }).join("") + '</span><span class="t"><b>هفته‌ی بعد کی میاد؟</b><small>سه‌تای تازه تا</small><time class="sk-clock num" dir="ltr">' + clock(s.next_at - K.now()) + "</time></span></button>";
  }
  function clock(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    function two(n) { return (n < 10 ? "0" : "") + n; }
    return [[Math.floor(sec / 86400), "روز"], [Math.floor(sec % 86400 / 3600), "ساعت"], [Math.floor(sec % 3600 / 60), "دقیقه"], [sec % 60, "ثانیه"]].reverse().map(function (p) { return "<span><b>" + two(p[0]) + "</b><small>" + p[1] + "</small></span>"; }).reverse().join("");
  }
  function card(x) {
    return '<button class="sk-card' + (x.owned ? " owned" : "") + '" data-act="room" data-key="' + x.key + '" style="--g:' + K.skinGlow(x.key) + '"><span class="pic"><img loading="lazy" decoding="async" src="' + K.sized(x.img, "m") + '" alt="">' + (x.owned ? K.serialTag(x.serial) : "") + "</span>" +
      cut(x.name) + "<small>" + K.esc(x.species) + "</small><em>" + (x.owned ? "مال توئه" : x.open ? "از " + toman(x.spin) : "فروشی نیست") + "</em></button>";
  }

  /* the album: a page per kaiju, a sticker per skin; the missing ones are grey places to fill */
  function page(r) {
    var full = r.owned === r.total;
    return '<div class="panel sk-page' + (full ? " full" : "") + '"><button class="hd" data-act="room" data-id="' + r.id + '"><img loading="lazy" decoding="async" src="' + K.sized(r.img, "s") + '" alt=""><span class="t"><b>' + K.esc(r.species) + "</b><small>" +
      (full ? "صفحه کامل شد" : r.level >= r.need ? K.n(r.total - r.owned) + " برچسب مونده" : "معمولی‌ها از سطح " + K.n(r.need) + " · الان " + K.n(r.level)) + '</small></span><span class="v num" dir="ltr">' + K.frac(r.owned, r.total) + '</span></button><div class="sk-stick">' +
      r.items.map(function (x) {
        return x.key ? '<button class="' + (x.own ? "own" : "") + (x.key === r.current ? " worn" : "") + '" data-act="room" data-id="' + r.id + '" data-key="' + x.key + '" style="--g:' + K.skinGlow(x.key) + '" aria-label="' + K.esc(r.species) + '"><img loading="lazy" decoding="async" alt="" src="' + K.sized(x.img, "s") + '"></button>'
          : '<button class="q" data-act="room" data-id="' + r.id + '" aria-label="به‌زودی">؟</button>';
      }).join("") + "</div></div>";
  }
  function album(d) {
    var own = 0, all = 0; d.collection.forEach(function (r) { own += r.owned; all += r.total; });
    var pct = all ? own / all : 0;
    return '<div class="h2">' + K.ic("claw") + 'آلبوم من</div><div class="panel pad sk-sum"><b class="num">' + (own && pct < .01 ? "1" : Math.floor(pct * 100)) + '%</b><div class="grow"><span>' + K.n(own) + " از " + K.n(all) + " برچسب هیولاهایی که داری</span>" + K.bar(pct, "gold", "thick") + "</div></div>" + d.collection.map(page).join("");
  }

  K.screen("sk_hall", {
    title: "گالری اسکین‌ها", tab: "more",
    render: function (root, params, ctx) {
      var d = null, until = 0, timer = 0;
      function draw() {
        var s = d.sale, h = "", fresh = d.exclusives.filter(function (x) { return x.fresh; }), old = d.exclusives.filter(function (x) { return !x.fresh; });
        if (fresh.length) h += '<div class="sk-win"><div class="sk-win-t">ویترین این هفته</div><div class="sk-posts">' + fresh.map(poster).join("") + '</div><div class="sk-dots">' + fresh.map(function (x, i) { return "<i" + (i ? "" : ' class="on"') + "></i>"; }).join("") + "</div></div>";
        else if (!old.length) h += K.state("mask", "ویترین به‌زودی باز می‌شه", "هر هیولا یه اسکین انحصاری داره؛ هر هفته 3 تا رو می‌شه.");
        h = d.going.map(function (g) { return '<button class="panel sk-going" data-act="wheel" data-key="' + g.key + '"><img alt="" src="' + K.sized(g.img, "s") + '"><span class="t"><b>گردونه‌ی «' + K.esc(g.name) + '» نیمه‌کاره‌ست</b><small>از همون‌جایی که بودی ادامه بده</small></span>' + K.ic("portal") + "</button>"; }).join("") + h;
        h += soonHtml(d) + capsule(d);
        if (old.length) h += '<div class="h2">' + K.ic("mask") + 'انحصاری‌های قبلی</div><div class="sk-shelf">' + old.map(card).join("") + "</div>";
        if (s.on) h += '<p class="note">' + K.n(s.count) + " از " + K.n(s.total) + " انحصاری عرضه شده؛ هر کدوم بیاد، می‌مونه.</p>";
        root.innerHTML = h + album(d);
        var row = root.querySelector(".sk-posts");
        if (row) row.addEventListener("scroll", function () {
          var mid = row.getBoundingClientRect(), best = 0, gap = 1e9; mid = mid.left + mid.width / 2;
          [].forEach.call(row.children, function (el, i) { var r = el.getBoundingClientRect(), g = Math.abs(r.left + r.width / 2 - mid); if (g < gap) { gap = g; best = i; } });
          root.querySelectorAll(".sk-dots i").forEach(function (el, i) { el.classList.toggle("on", i === best); });
        }, { passive: true });
        until = s.next_at || 0;
        clearInterval(timer);
        if (until && d.soon.length) timer = setInterval(function () {
          var el = root.querySelector(".sk-clock");
          if (!ctx.alive() || !el) { clearInterval(timer); return; }
          if (document.hidden) return;
          el.innerHTML = clock(until - K.now());
          if (K.now() > until + 2) { clearInterval(timer); K.invalidate("skins/"); ctx.reload(); }
        }, 1000);
      }
      function set(n) { d = n; if (ctx.alive()) draw(); }
      function changed() { K.invalidate("profile/creatures/"); K.refreshMe(true).catch(noop); }

      var opening = false;
      function openCapsule(el) {
        if (opening) return;
        opening = true;
        K.api.post("skins/capsule/", {count:Number(el.dataset.count || 1)}, el).then(function (r) {
          set(r.state); changed();
          K.invalidate("creature/skins/", "creature/panel/");
          var list = r.skins || (r.skin ? [r.skin] : []);
          if (!list.length) return K.reward({ title:"همه‌ی اسکین‌ها رو داری!", icon:"mask", extra:[K.ic("skin_shard") + "+" + K.n(r.shards) + " تکه"] });
          return K.revealDrops(list).then(function () {
            if (!ctx.alive()) return;
            var box = K.sheet('<div class="grab"></div><div class="pad">' + list.map(function (skin,i) {
              return '<div class="flex panel pad"><img width="66" height="66" style="border-radius:14px" alt="" src="' + K.esc(skin.img) + '"><div class="grow"><b>' + K.esc(skin.name) + '</b><div class="sm">' + K.esc(skin.species) + '</div></div>' +
                (skin.can_wear ? '<button class="btn primary" data-wear="'+i+'">بپوش</button>' : '<small>از سطح '+K.n(skin.need)+'</small>') + '</div>';
            }).join("") + (r.shards ? '<p>'+K.ic("skin_shard")+" +"+K.n(r.shards)+" تکه</p>" : "") + '<button class="btn block" data-close>تمام</button></div>');
            box.querySelectorAll("[data-wear]").forEach(function (w) {
              w.onclick = function () {
                var skin = list[Number(w.dataset.wear)];
                K.api.post("skins/wear/", {id:skin.kaiju,key:skin.key}, w).then(function (n) {
                  changed(); set(n); K.toast("تنش کردی","ok");
                  box.querySelectorAll("[data-wear]").forEach(function (btn) {
                    if (list[Number(btn.dataset.wear)].kaiju === skin.kaiju) btn.textContent = btn === w ? "فعال" : "بپوش";
                  });
                }).catch(noop);
              };
            });
          });
        }).catch(noop).finally(function () { opening = false; });
      }

      return K.api.get("skins/").then(function (n) {
        d = n; draw(); K.skinsArrived(d.exclusives);
        K.on(root, "open", openCapsule);
        K.on(root, "room", function (el) { K.go("sk_room", { id: +el.dataset.id || 0, key: el.dataset.key || "" }); });
        K.on(root, "wheel", function (el) { K.go("sk_wheel", { key: el.dataset.key }); });
        K.on(root, "soon", function () { K.toast("اسم و عکسشون تا روز عرضه رازه.", "ok"); });
        if (params.key) { var key = params.key; params.key = null; K.go("sk_room", { key: key }); }
      });
    }
  });
})(window.K);
