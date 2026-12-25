/* «کیمیاگری» (hub slot formerly the black market). Back end: api/market.py → game/alchemy.py.
   Screens: mk_market (the three seals + golden patience), mk_rite (the furnace: victims sit around it,
   the bar fills live, the server's own odds show once it is full, then the fire animation). */
(function (K) {
  "use strict";

  K.addIcons({
    flask: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3"/>',
    flame: '<path d="M12 3c1 4 5 5.500 5 10.500a5 5 0 0 1-10 0c0-2 1-3.200 2-4.200.3 1.700 1 2.400 1.800 2.700C10.500 9 10.500 6 12 3z"/>'
  });

  K.hub("base", {
    id: "market", title: "کیمیاگری", sub: "قربانی بده، شانس اساطیری بگیر",
    icon: "flask", color: "var(--accent-2)", go: "mk_market", order: 12, hall: 4
  });

  var SIZES = [6, 4, 2], TONE = { 2: "#5ee6a8", 4: "#ff8a3d", 6: "#c77bff" };
  function noop() {}
  function word(d, n) { return K.esc(d.labels[n]); }
  function seal(n) {   // the seal: a ring with one gem per victim
    var dots = "";
    for (var i = 0; i < n; i++) {
      var a = Math.PI * 2 * i / n - Math.PI / 2;
      dots += '<circle cx="' + (32 + 22 * Math.cos(a)).toFixed(1) + '" cy="' + (32 + 22 * Math.sin(a)).toFixed(1) + '" r="4.500" fill="currentColor"/>';
    }
    return '<svg class="mk-seal" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="29" fill="none" stroke="currentColor" stroke-width="2" opacity=".45"/>' +
      '<circle cx="32" cy="32" r="11" fill="currentColor" opacity=".22"/><path d="M32 23c1 4 5 5 5 9.500a5 5 0 0 1-10 0c0-3.500 4-5 5-9.500z" fill="currentColor"/>' + dots + "</svg>";
  }
  function patience(d) {
    return '<div class="panel pad mk-pity"><div class="flex between"><b>' + K.ic("star", "f") + ' صبر طلایی</b><span class="num">' + d.pity + " / " + d.pity_goal + "</span></div>" +
      K.bar(d.pity / d.pity_goal, "gold", "thick") + '<p class="xs muted">فقط مُهر سیمرغ با کوره‌ی حداقل ' + K.n(d.pity_min) + '% پر: اگه ' + K.n(d.pity_goal) + ' بار پشت‌سرهم اساطیری نیاد، یه هیولای اساطیری به انتخاب خودت می‌گیری.</p></div>';
  }
  function oddsRows(L) {
    return (L.sure ? '<p class="mk-el">' + K.ic("crown") + "جایزه‌ی قطعی: یه هیولای اساطیری</p>" : "") + (L.sure ? [["اساطیری 1 ستاره", L.sure.stars1, "var(--mythic)"], ["اساطیری 2 ستاره", L.sure.stars2, "var(--gold)"]] : [[L.unit_tip, L.unit_chance_pct, "var(--mythic)"], ["هیولا یا تجهیز ضعیف‌تر", L.weak_chance_pct, "var(--muted)"], ["خاکه و خرده", L.mats_chance_pct, "var(--gold)"],
            ["بوست یک‌روزه", L.buff_chance_pct, "var(--good)"], [L.diamonds_today ? "الماس (امروز گرفتی)" : "الماس " + L.diamonds_range[0] + " تا " + L.diamonds_range[1], L.diamonds_chance_pct, "var(--diamond)"]]).filter(function (r) { return r[1] || r[0] !== "هیولا یا تجهیز ضعیف‌تر"; }).map(function (r) {
      return '<div class="mk-odd" style="--c:' + r[2] + '"><span>' + K.esc(r[0]) + '</span><i><i style="width:' + Math.max(2, r[1]) + '%"></i></i><b class="num">' + r[1] + "%</b></div>";
    }).join("");
  }

  K.screen("mk_market", {
    title: "کیمیاگری", tab: "base",
    render: function (root) {
      return K.api.get("market/").then(function (d) {
        var h = '<div class="banner mk-top"' + ' style="background-image:url(\'' + K.hubArt(K.hubTile("market"), "l") + '\')"' + '><div class="grow"><div class="ttl">کیمیاگری</div>' +
          '<div class="sm" style="color:#e9dcff">هیولا و تجهیز اضافه رو توی کوره بنداز.</div></div></div>';
        if (d.disabled) h += K.state("flask", "فعلاً خاموشه", d.message || "");
        else {
          if (d.picks_waiting) h += '<button class="btn good block mt" data-act="pick">' + K.ic("star", "f") + "انتخاب اساطیری دلخواه (" + K.n(d.picks_waiting) + ")</button>";
          h += SIZES.map(function (n) {
            var have = d.tickets[n] || 0, poor = d.dna < d.dna_costs[n];
            return '<div class="panel mk-card' + (have ? "" : " none") + '" style="--c:' + TONE[n] + '"><div class="mk-row">' + seal(n) +
              '<div class="grow"><b>' + word(d, n) + '</b><small>' + K.n(n) + " قربانی · " + K.ic("dna") + K.n(d.dna_costs[n]) + '</small></div><span class="mk-have"><b class="num">' + have + '</b><small>از ' + K.n(d.caps[n]) + "</small></span></div>" +
              '<details><summary>شانس جایزه با کوره‌ی پر</summary>' + oddsRows(d.odds[n]) + '<p class="xs muted">هیولا یک ستاره و سطح 1، تجهیز هم سطح 1. الماس فقط روزی یه بار.</p>' + "</details>" +
              '<button class="btn block ' + (have && !poor ? "primary" : "") + '" data-act="rite" data-size="' + n + '"' + (have ? "" : " disabled") + ">" +
              K.ic("flame") + (have ? (poor ? "DNA کم داری" : "شروع آیین") : "مُهر نداری") + "</button></div>";
          }).join("") + patience(d);
          if (d.buffs.length) h += '<div class="h2">' + K.ic("spark") + 'بوست‌های فعال</div><div class="panel list">' + d.buffs.map(function (b) {
            return '<div><span class="t">' + K.esc(b.label) + "</span>" + (b.charges ? '<span class="v">' + K.n(b.charges) + " بار</span>" : "") + "</div>"; }).join("") + "</div>";
          h += '<p class="note">مُهرها از باکس حماسی و افسانه‌ای و جعبه‌های جادویی و امگا میان. جات پر باشه، مُهر اضافه طلا می‌شه: ' + SIZES.map(function (n) { return word(d, n) + " " + K.n(d.overflow[n]); }).join(" · ") + ".</p>";
        }
        if (d.unopened) h += '<button class="btn ghost block mt" data-act="open">جعبه‌های مزایده‌ی قبلی (' + K.n(d.unopened) + ")</button>";
        root.innerHTML = h;
        K.on(root, "rite", function (el) { K.go("mk_rite", { size: +el.dataset.size }); });
        K.on(root, "pick", function () { K.go("cp_pick"); });
        K.on(root, "open", function (el) {
          K.api.post("market/open/", {}, el).then(function (o) {
            return K.reward({ title: "جعبه‌ها باز شد", coins: o.coins, dna: o.dna, diamonds: o.diamonds, creatures: o.creatures });
          }).then(function () { K.reload(); }).catch(noop);
        });
      });
    }
  });

  function furnace() {
    return '<div class="mk-pot" aria-hidden="true"><svg viewBox="0 0 120 120"><defs><clipPath id="mkPot"><path d="M22 46h76c4 34-12 58-38 58S18 80 22 46z"/></clipPath>' +
      '<linearGradient id="mkLiq" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--c)"/><stop offset="1" stop-color="#2b0f4a"/></linearGradient></defs>' +
      '<path d="M22 46h76c4 34-12 58-38 58S18 80 22 46z" fill="#0d1222" stroke="var(--c)" stroke-width="2.500"/>' +
      '<g clip-path="url(#mkPot)"><g class="mk-liq"><path d="M-60 0q15-7 30 0t30 0 30 0 30 0 30 0 30 0 30 0v80H-60z" fill="url(#mkLiq)"/></g></g>' +
      '<rect x="15" y="38" width="90" height="10" rx="5" fill="#26304c" stroke="var(--c)" stroke-width="1.500"/><path d="M40 104l-6 11M80 104l6 11" stroke="#3a4668" stroke-width="5" stroke-linecap="round"/></svg>' +
      '<b class="num mk-pct">0%</b></div>';
  }

  K.screen("mk_rite", {
    title: "آیین کیمیا", tab: "base",
    render: function (root, params, ctx) {
      var size = SIZES.indexOf(+params.size) >= 0 ? +params.size : 2;
      var tab = "creature", lists = {}, picks = [], d = null, prev = null, seq = 0, busy = false;
      function key(p) { return p.kind + ":" + p.id; }
      function find(k) { return picks.findIndex(function (p) { return key(p) === k; }); }
      function body() { return { size: size, picks: picks.map(function (p) { return { kind: p.kind, id: p.id }; }) }; }
      function fill() {   // as game/alchemy.normalize_score, for the live bar only
        var raw = picks.reduce(function (a, p) { return a + p.score; }, 0);
        return Math.min(1, raw / d.score_caps[size]);
      }
      function ring() {
        var h = "";
        for (var i = 0; i < size; i++) {
          var a = Math.PI * 2 * i / size - Math.PI / 2, p = picks[i];
          h += '<button class="mk-slot' + (p ? " on " + p.rarity : "") + '" style="left:' + (50 + 40 * Math.cos(a)).toFixed(1) + "%;top:" + (50 + 40 * Math.sin(a)).toFixed(1) + '%" ' +
            (p ? 'data-act="drop" data-key="' + key(p) + '" aria-label="برداشتن ' + K.esc(p.label) + '"><img src="' + p.card.img + '" alt="">' : 'disabled>' + K.ic("plus")) + "</button>";
        }
        return h;
      }
      function drawTop() {
        var f = prev ? prev.fill : fill(), full = picks.length === size;
        var top = root.querySelector(".mk-altar");
        top.querySelector(".mk-ring").innerHTML = ring();
        top.querySelector(".mk-pct").textContent = Math.round(f * 100) + "%";
        top.style.setProperty("--f", f.toFixed(3));
        top.classList.toggle("hot", f > .6); top.classList.toggle("ready", full);
        root.querySelector(".mk-info").innerHTML = prev ? oddsRows(prev.loot) + (prev.element ? '<p class="mk-el">' + K.ic("spark") + "همه هم‌عنصرن: هیولای جایزه از عنصر " + K.esc(prev.element) + " میاد.</p>" : "") +
            (prev.pity_on ? '<p class="xs muted center">' + (prev.pity_counts ? "این آیین برای صبر طلایی حساب می‌شه." : "برای صبر طلایی حساب نمی‌شه؛ کوره باید حداقل " + K.n(prev.pity_min) + "% پر باشه.") + "</p>" : "")
          : '<p class="sm muted center">' + (full ? "در حال محاسبه…" : K.n(size - picks.length) + " قربانی دیگه بذار تا شانس‌ها رو ببینی.") + "</p>" + (size === 6 ? '<p class="xs muted center">هر 6 قربانی هیولای اساطیری باشن، جایزه حتماً هیولای اساطیریه.</p>' : "");
        var go = root.querySelector('[data-act="fire"]'), poor = d.dna < d.dna_costs[size];
        go.disabled = !prev || poor || busy;
        go.innerHTML = K.ic("flame") + (poor ? "DNA کم داری" : "آتش بزن") + '<span class="cost">' + K.ic("dna") + K.n(d.dna_costs[size]) + "</span>";
      }
      function tile(it) {
        var o = { sel: find(it.kind + ":" + it.id) >= 0, flag: it.guarded || undefined, attrs: 'data-act="tog" data-key="' + it.kind + ":" + it.id + '"' };
        return it.kind === "creature" ? K.creatureTile(it.card, o) : K.itemTile(it.card, o).replace('<span class="shade">', (o.flag ? '<span class="flag new">' + K.esc(o.flag) + "</span>" : "") + '<span class="shade">');
      }
      function drawList() {
        var list = lists[tab];
        root.querySelector(".mk-list").innerHTML = '<div class="seg"><button data-act="tab" data-tab="creature" class="' + (tab === "creature" ? "on" : "") + '">هیولا</button><button data-tab="equipment" data-act="tab" class="' + (tab === "equipment" ? "on" : "") + '">تجهیزات</button></div>' +
          (!list ? K.skeleton("grid") : list.length ? K.grid(list, tile, 60) : K.state("claw", "چیزی برای قربانی نیست", "هیولای فعال، مشغول و تجهیز پوشیده‌شده نشون داده نمی‌شن."));
      }
      function changed() {
        prev = null; var mine = ++seq; drawTop();
        root.querySelectorAll(".mk-list [data-key]").forEach(function (t) { t.classList.toggle("sel", find(t.dataset.key) >= 0); });
        if (picks.length !== size) return;
        K.api.post("market/preview/", body()).then(function (p) { if (mine === seq && ctx.alive()) { prev = p; drawTop(); } }, function () { if (mine === seq && ctx.alive()) { picks.pop(); changed(); } });
      }
      function load() {
        if (lists[tab]) { drawList(); return Promise.resolve(); }
        var t = tab; drawList();
        return K.api.get("market/candidates/?tab=" + t).then(function (r) { lists[t] = r.items; if (ctx.alive() && tab === t) drawList(); });
      }
      function burn() {   // the victims dive into the pot, then the flash; resolves when it is over
        return new Promise(function (done) {
          var top = root.querySelector(".mk-altar"); top.classList.add("burn"); K.haptic("ok"); K.sfx("forge"); K.sfx("rift", .7);
          setTimeout(function () { K.sfx("nova"); top.classList.add("flash"); }, 1250);
          setTimeout(done, 1750);
        });
      }
      function reveal(r) {
        var extra = [];
        if (r.mats) { if (r.mats.dust) extra.push(K.ic("mdust") + "+" + K.n(r.mats.dust) + " خاکه‌ی فلز"); if (r.mats.shards) extra.push(K.ic("mshard") + "+" + K.n(r.mats.shards) + " خرده‌ی ستاره"); }
        if (r.buff) extra.push(K.ic("spark") + K.esc(r.buff));
        if (r.pity_on) extra.push(K.ic("star", "f") + "صبر طلایی " + K.n(r.pity) + " / " + K.n(r.pity_goal));
        var top = (r.creature || r.item || {}).rarity;
        return K.reward({ icon: "flask", title: top === "mythic" ? "اساطیری!" : "کوره جواب داد", text: (r.creature ? "هیولای «" + r.creature.name + "»" + (r.creature.star > 1 ? " 2 ستاره" : "") + " گرفتی." : r.item ? "تجهیز «" + r.item.name + "» گرفتی." : "") + (r.pity_paid ? " صبر طلایی پر شد: یه اساطیری به انتخاب خودت داری." : ""),
          creatures: r.creature ? [r.creature] : [], items: r.item ? [r.item] : [], diamonds: r.diamonds, extra: extra, button: r.pity_paid ? "انتخاب اساطیری" : "عالیه" });
      }
      function fire(el) {
        var keep = picks.filter(function (p) { return p.guarded || p.rarity === "mythic"; });
        K.confirm({ title: "کوره روشن بشه؟", icon: "flame", danger: keep.length > 0, ok: "آتش بزن",
          text: keep.length ? "این‌ها برای همیشه می‌سوزن: " + keep.map(function (p) { return p.label + (p.guarded ? " (" + p.guarded + ")" : ""); }).join("، ")
            : K.esc(String(size)) + " قربانی برای همیشه می‌سوزن." }).then(function (yes) {
          if (!yes || busy) return;
          busy = true; drawTop();
          K.api.post("market/perform/", body(), el).then(function (r) {
            K.invalidate("profile/creatures/", "profile/equipment/");
            return burn().then(function () { return reveal(r); }).then(function () { if (!ctx.alive()) return; if (r.pity_paid) K.go("cp_pick"); else K.go("mk_market"); });
          }).catch(function () { busy = false; if (ctx.alive()) drawTop(); });
        });
      }
      return K.api.get("market/").then(function (r) {
        d = r;
        if (d.disabled || !(d.tickets[size] > 0)) { root.innerHTML = K.state("flask", d.disabled ? "فعلاً خاموشه" : "این مُهر رو نداری", d.message || "مُهرها از باکس‌ها و جعبه‌ها میان."); return; }
        root.innerHTML = '<div class="mk-altar" style="--c:' + TONE[size] + '"><div class="mk-glow"></div><div class="mk-ring"></div>' + furnace() + "</div>" +
          '<div class="center mk-name"><b>' + word(d, size) + '</b></div><div class="panel pad mk-info"></div>' +
          '<div class="btns mt"><button class="btn" data-act="auto">' + K.ic("spark") + 'چیدن خودکار</button><button class="btn ghost" data-act="clear">پاک کردن</button></div><div class="mk-list mt"></div>' +
          '<div class="mk-foot"><button class="btn primary block lg" data-act="fire" disabled></button></div>';
        K.on(root, "tab", function (el) { tab = el.dataset.tab; load().catch(noop); });
        K.on(root, "drop", function (el) { if (busy) return; picks.splice(find(el.dataset.key), 1); changed(); });
        K.on(root, "clear", function () { if (busy) return; picks = []; changed(); });
        K.on(root, "tog", function (el) {
          if (busy) return;
          var i = find(el.dataset.key);
          if (i >= 0) picks.splice(i, 1);
          else if (picks.length >= size) return K.toast("جای خالی نمونده؛ اول یکی رو بردار.", "err");
          else { picks.push(lists[tab].filter(function (x) { return x.kind + ":" + x.id === el.dataset.key; })[0]); K.sfx("card"); }
          changed();
        });
        K.on(root, "auto", function (el) {
          if (busy) return;
          K.api.get("market/suggest/?size=" + size).then(function (s) {
            if (!ctx.alive()) return;
            picks = s.items; changed();
            if (s.items.length < size) K.toast("قربانی اضافه کم داری؛ بقیه رو خودت انتخاب کن.", "err");
          }).catch(function (e) { K.toast(e.message, "err"); });
        });
        K.on(root, "fire", fire);
        drawTop();
        return load();
      });
    }
  });
})(window.K);
