/* «اتاق پرو» (sk_room {id, key}): every look of one kaiju, full width, turned with a swipe. The light of
   the page follows the skin on show; «قبل و بعد» lays the kaiju's own look over it with a line to drag;
   putting one on melts the old look into the new. Back end: api/skins.py room + creature/skin/. */
(function (K) {
  "use strict";
  K.addIcons({
    halves: '<rect x="3.500" y="5" width="17" height="14" rx="2.500"/><path d="M12 3v18M8.500 10l-2 2 2 2M15.500 10l2 2-2 2"/>',
    sendoff: '<path d="M21 3.500L3 10.500l6.500 2.700L21 3.500zM21 3.500l-6 16-5.500-6.300M9.500 13.200V20l3.200-3.600"/>'
  });
  function noop() {}
  function calm() { return K.lite || (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches); }
  function big(url) { return K.sized(url, "l"); }

  /* The player sends the card themselves: Telegram opens its chat list on a prepared message, or
     (an older app) on the bot's inline search with the skin's name already written. */
  K.shareSkin = function (cid, key, el) {
    return K.api.post("skins/share/", { id: cid, key: key }, el).then(function (r) {
      var tg = K.tg || {}, at = tg.isVersionAtLeast ? function (v) { return tg.isVersionAtLeast(v); } : function () { return false; };
      if (r.id && tg.shareMessage && at("8.0")) { tg.shareMessage(r.id); return; }
      if (tg.switchInlineQuery && at("6.7")) {
        try { tg.switchInlineQuery(r.query, ["users", "groups", "channels"]); return; } catch (e) { /* inline mode is off */ }
      }
      K.toast("برای فرستادن، تلگرامت رو به‌روز کن.", "err");
    }).catch(noop);
  };

  /* An exclusive paid for at the gateway or by receipt arrives later: its key waits in this phone, and
     the next screen that sees it owned plays its reveal. */
  function pendingId() { var u = K.tg && K.tg.initDataUnsafe && K.tg.initDataUnsafe.user; return u ? "kaiju:pending-skins:" + u.id : ""; }
  K.skinsArrived = function (list) {
    try {
      var id = pendingId(); if (!id) return;
      var wait = JSON.parse(localStorage.getItem(id) || "[]"), got = list.filter(function (x) { return x.owned && wait.indexOf(x.key) >= 0; });
      if (!got.length) return;
      localStorage.setItem(id, JSON.stringify(wait.filter(function (k) { return !got.some(function (x) { return x.key === k; }); })));
      K.revealDrops(got);
    } catch (ignore) {}
  };
  K.buySkin = function (key, el) {
    return K.api.post("skins/buy/", { key: key }, el).then(function (p) {
      try { var id = pendingId(), wait = JSON.parse(localStorage.getItem(id) || "[]"); if (id && wait.indexOf(key) < 0) localStorage.setItem(id, JSON.stringify(wait.concat(key))); } catch (ignore) {}
      if (K.paySheet) K.paySheet(p);
    }).catch(noop);
  };

  K.screen("sk_room", {
    title: "اتاق پرو", tab: "creatures",
    render: function (root, params, ctx) {
      var d, items, at = 0, compare = false, busy = false, asking = "", track, scrollT = 0, placed = false;

      function arrange() {   // like the group card: its own look, what is owned, the rest, the surprise last
        var rest = d.items.slice().sort(function (a, b) { return (!!a.hidden - !!b.hidden) || (b.owned - a.owned); });
        items = [{ key: "", name: "ظاهر اصلی", owned: true, base: true, img: d.base }].concat(rest);
      }
      function find(key) { var i = items.findIndex(function (x) { return x.key === key; }); return i < 0 ? 0 : i; }
      function glow(x) { return x.key && !x.hidden ? K.skinGlow(x.key) : x.hidden ? "#8f6bff" : "#7fa8e8"; }
      function wearLevel(x) { return x.exclusive || x.base ? 1 : d.minimum; }
      function freeLocked(x) { return !x.base && !x.exclusive && !x.price && !x.owned && !d.free.ready; }

      function slide(x, i) {
        return '<div class="rm-slide" role="img" aria-label="' + K.esc(x.hidden ? "به‌زودی" : x.name) + '" data-i="' + i + '" style="--g:' + glow(x) + '">' + (x.hidden
          ? '<div class="rm-pic rm-secret">' + K.ic("lock") + "<b>به‌زودی</b><small>هر هفته 3 اسکین انحصاری تازه رو می‌شه</small></div>"
          : '<div class="rm-pic">' + (K.lite || x.base || x.exclusive ? "" : '<span class="rm-fill"><img alt="" loading="lazy" src="' + K.esc(K.sized(x.img, "s")) + '"></span>') + '<img alt="" decoding="async" ' + (Math.abs(i - at) < 2 ? "src" : "data-src") + '="' + K.esc(big(x.img)) + '"></div>') + "</div>";
      }
      function near() {   // the neighbours' pictures arrive before the finger does; the scene plays on one only
        track.querySelectorAll(".rm-slide").forEach(function (el) {
          var i = +el.dataset.i, im = el.querySelector("img[data-src]"), fx = el.querySelector(".skfx");
          if (im && Math.abs(i - at) < 2) { im.src = im.dataset.src; im.removeAttribute("data-src"); }
          if (i === at && !fx && items[i].key && !items[i].hidden && !compare) el.querySelector(".rm-pic").insertAdjacentHTML("beforeend", K.skinFx(items[i].key, 14));
          if ((i !== at || compare) && fx) el.querySelectorAll(".skfx").forEach(function (n) { n.remove(); });
        });
      }
      function light() {
        var x = items[at]; root.style.setProperty("--g", glow(x));
        var back = root.querySelector(".rm-back");
        if (back && !K.lite) back.style.backgroundImage = x.hidden ? "none" : 'url("' + K.sized(x.img, "s") + '")';
        root.querySelectorAll(".rm-thumb").forEach(function (b, i) {
          b.classList.toggle("on", i === at);
          if (i === at) { var bar = b.parentNode, r = b.getBoundingClientRect(), p = bar.getBoundingClientRect(); bar.scrollBy({ left: r.left + r.width / 2 - p.left - p.width / 2, behavior: calm() ? "auto" : "smooth" }); }
        });
      }
      function status(x) {
        if (x.hidden) return ["به‌زودی", ""];
        if (d.id && x.key === d.current) return ["تن هیولاته", "good"];
        if (x.base) return ["ظاهر خودش", ""];
        return x.owned ? ["مال توئه", "good"] : x.exclusive ? ["انحصاری", "gold"] : ["هنوز نداری", ""];
      }
      function btn(act, label, cls) { return '<button class="btn block ' + (cls || "") + '" data-act="' + act + '">' + label + "</button>"; }
      function words() {
        var x = items[at], st = status(x), h = "";
        h += '<div class="rm-name"><b>' + (x.hidden ? "؟" : K.esc(x.name)) + '</b><small>' + K.esc(d.name === d.species ? d.species : d.name + " · " + d.species) + '</small><span class="rm-tags"><i class="' + st[1] + '">' + st[0] + "</i>" +
          (x.owned && x.serial ? '<i class="gold">شماره <b class="num">' + x.serial + "</b></i>" : "") + (x.sold ? "<i>" + K.n(x.sold) + " نفر دارنش</i>" : "") + "</span></div>";
        h += '<div class="rm-do">' + action(x) + "</div>";
        if (x.owned && !x.base && d.id) h += '<div class="rm-duo"><button class="btn" data-act="halves">' + K.ic("halves") + (compare ? "بستن مقایسه" : "قبل و بعد") + '</button><button class="btn" data-act="share">' + K.ic("sendoff") + "بفرست برای دوستات</button></div>";
        else if (!x.base && !x.hidden) h += '<div class="rm-duo one"><button class="btn" data-act="halves">' + K.ic("halves") + (compare ? "بستن مقایسه" : "قبل و بعد") + "</button></div>";
        root.querySelector(".rm-words").innerHTML = h;
      }
      function action(x) {
        if (asking) return '<p class="rm-ask">' + (asking === "buy" ? "«" + K.esc(x.name) + "» با " + K.n(x.price) + " الماس؟" : "ساخت «" + K.esc(x.name) + "» با " + K.n(x.craft) + " تکه؟") + "</p>" +
          '<div class="rm-duo"><button class="btn primary" data-act="yes">آره، بگیرش</button><button class="btn" data-act="no">نه</button></div>';
        if (x.hidden) return "";
        if (x.base) return d.current ? btn("reset", "برگشت به ظاهر اصلی", "lg") : "";
        if (x.owned) {
          if (!d.id) return "";
          if (x.key === d.current) return btn("reset", "درآوردن", "lg");
          return d.level < wearLevel(x) ? '<p class="rm-hint">' + K.ic("lock") + "از سطح " + K.n(wearLevel(x)) + " پوشیده می‌شه · الان " + K.n(d.level) + "</p>" : btn("equip", "بپوش", "primary lg");
        }
        if (x.exclusive) return (x.sale && x.sale.open ? btn("summon", K.ic("portal") + "احضار · از " + K.n(x.sale.spin) + " تومان", "gold lg") + btn("pay", "خرید مستقیم · " + K.n(x.sale.price) + " تومان") : '<p class="rm-hint">' + (x.monthly ? K.ic("spark") + "جایزه‌ی آخر پاس این ماهه و هیچ‌وقت فروخته نمی‌شه." : x.month ? "مخصوص پاس " + K.esc(x.month) + " بود و هیچ‌وقت فروخته نمی‌شه." : "الان فروشی نیست.") + "</p>") +
          (d.id ? "" : '<p class="rm-hint">هنوز ' + K.esc(d.species) + " نداری؛ بگیریش، این اسکین منتظرته.</p>") +
          '<p class="xs muted rm-c">فقط ظاهره و قدرت نمی‌ده. از هر سطحی پوشیده می‌شه، توی گروه هم دیده می‌شه و برای همیشه مال خودته.</p>';
        if (!d.id) return "";
        var h = "";
        if (freeLocked(x)) return '<p class="rm-hint">' + K.ic("lock") + "رایگانه، ولی فقط برای هیولای کامل</p>";
        if (!d.unlocked) return '<p class="rm-hint">' + K.ic("lock") + "از سطح " + K.n(d.minimum) + " باز می‌شه · الان " + K.n(d.level) + "</p>";
        h += x.price ? btn("ask-buy", "گرفتن با " + K.n(x.price) + " " + K.ic("diamond"), "primary lg") : btn("buy", "رایگان بگیرش", "good lg");
        if (x.craft && d.shards >= x.craft) h += btn("ask-craft", "ساخت با " + K.n(x.craft) + " " + K.ic("skin_shard"), "gold");
        return h;
      }
      function below() {   // the ways to get one: shards, the daily chest, the set's prize, the free one
        if (!d.id) return "";
        var x = items[at], craft = x.craft && !x.owned ? x.craft : 0, h = "";
        if (freeLocked(x)) h += '<div class="panel pad cr-free"><b>' + K.ic("lock") + " این اسکین مال هیولای کامله</b><p class=\"xs muted\">5 ستاره، سطح آخر و هر چهار عضو توی سقف؛ بعدش رایگان مال خودته.</p>" +
          d.free.rows.map(function (r) { var ok = r.have >= r.need; return '<div class="cr-free-row' + (ok ? " ok" : "") + '"><span>' + K.ic(ok ? "check" : "lock") + K.esc(r.name) + '</span><bdi class="num" dir="ltr">' + K.frac(r.have, r.need) + "</bdi></div>"; }).join("") + "</div>";
        h += '<div class="panel pad"><div class="flex between"><b>' + K.ic("skin_shard") + " تکه‌های اسکین</b><span class=\"num\">" + (craft ? K.frac(d.shards, craft) : K.n(d.shards)) + "</span></div>" +
          (craft ? K.bar(Math.min(1, d.shards / craft), "gold", "thick") : "");
        if (!d.chest_open) h += '<p class="xs muted">صندوق روزانه از سطح ' + K.n(d.chest_level) + " باز می‌شه.</p>";
        else if (!d.available) h += '<p class="xs muted">صندوق امروز رو گرفتی؛ بعدی فردا.</p>';
        else if (d.fights >= d.fights_need) h += btn("chest", K.ic("gift") + "صندوق روزانه · " + K.n(d.daily) + " تکه", "good mt");
        else h += '<p class="xs muted">صندوق روزانه (' + K.n(d.daily) + " تکه): امروز " + K.n(d.fights) + " از " + K.n(d.fights_need) + " شکار یا نبرد آرنا</p>";
        h += "</div>";
        if (!d.rewarded) h += d.complete && d.unlocked ? btn("reward", "جایزه‌ی مجموعه · " + K.n(d.reward) + " " + K.ic("diamond"), "good") : '<p class="note">هر 6 اسکین معمولی رو که جمع کنی، ' + K.n(d.reward) + " الماس جایزه می‌گیری.</p>";
        return h;
      }
      function paint() { params.at = items[at].key; light(); near(); words(); root.querySelector(".rm-below").innerHTML = below(); }

      function draw() {
        root.classList.add("rm");
        root.innerHTML = '<div class="rm-back" aria-hidden="true"></div><div class="rm-track">' + items.map(slide).join("") + "</div>" +
          '<div class="rm-strip">' + items.map(function (x, i) {
            return '<button class="rm-thumb' + (x.owned ? "" : " no") + (d.id && x.key === d.current ? " worn" : "") + '" data-act="pick" data-i="' + i + '" style="--g:' + glow(x) + '" aria-label="' + K.esc(x.name) + '">' +
              (x.hidden ? "<b>؟</b>" : '<img alt="" loading="lazy" src="' + K.esc(K.sized(x.img, "s")) + '">') + (d.id && x.key === d.current ? "<i>" + K.ic("check") + "</i>" : x.owned || x.hidden ? "" : "<u>" + K.ic("lock") + "</u>") + "</button>";
          }).join("") + '</div><div class="rm-words"></div><div class="rm-below"></div>';
        track = root.querySelector(".rm-track");
        track.addEventListener("scroll", function () { if (!scrollT) scrollT = requestAnimationFrame(settle); }, { passive: true });
        paint(); place();
      }
      /* the screen may still be waiting to be shown: it has no width until then, and nowhere to scroll */
      function place(n) {
        if (track.clientWidth) { jump(at, true); placed = true; light(); return; }
        placed = false; if ((n || 0) < 120) requestAnimationFrame(function () { place((n || 0) + 1); });
      }
      function middle(el) { var r = el.getBoundingClientRect(); return r.left + r.width / 2; }
      function settle() {   // whichever slide is nearest the middle is the one on show (works in RTL and LTR)
        scrollT = 0; if (!placed || !ctx.alive()) return;
        var mid = middle(track), best = at, dist = 1e9;
        track.querySelectorAll(".rm-slide").forEach(function (el, i) { var g = Math.abs(middle(el) - mid); if (g < dist) { dist = g; best = i; } });
        if (best !== at) { at = best; asking = ""; stopCompare(); K.haptic(); paint(); }
      }
      function jump(i, now) { var el = track.children[i]; if (el) track.scrollTo({ left: track.scrollLeft + middle(el) - middle(track),   // (scrollBy would stop at the very next picture)
        behavior: now || calm() ? "auto" : "smooth" }); }

      /* before / after: the kaiju's own look on one side of a line that follows the finger */
      function stopCompare() { if (!compare) return; compare = false; var el = root.querySelector(".rm-cmp"); if (el) el.remove(); track.classList.remove("held"); }
      function startCompare() {
        compare = true; track.classList.add("held"); near();
        var pic = track.children[at].querySelector(".rm-pic"), el = document.createElement("div");
        el.className = "rm-cmp"; el.style.setProperty("--p", "50%");
        el.innerHTML = '<img alt="" src="' + K.esc(big(d.base)) + '"><span class="l">قبل</span><span class="r">بعد</span><i>' + K.ic("halves") + "</i>";
        pic.appendChild(el); K.sfx("mirror");
        function move(ev) { var r = el.getBoundingClientRect(); el.style.setProperty("--p", Math.max(4, Math.min(96, (ev.clientX - r.left) / r.width * 100)) + "%"); }
        el.addEventListener("pointerdown", function (ev) { el.classList.add("own"); try { el.setPointerCapture(ev.pointerId); } catch (e) {} move(ev); });
        el.addEventListener("pointermove", function (ev) { if (ev.buttons || ev.pointerType === "touch") move(ev); });
      }

      /* wearing: a band of light crosses the picture and leaves the new look behind it */
      function wearing(from, x) {
        var pic = track.children[at].querySelector(".rm-pic");
        K.haptic("ok");   // (its sound comes with the answer: 05_fx.js)
        if (calm() || !from || from === x.img) return;
        var el = document.createElement("div"); el.className = "rm-morph";
        el.innerHTML = '<img alt="" src="' + K.esc(big(from)) + '"><s></s>' + Array(15).join("<i></i>");
        el.querySelectorAll("i").forEach(function (s, i) { s.style.cssText = "--y:" + (6 + i * 6.4) + "%;--a:" + (i * 37 % 30 - 15) + "px;--w:" + (i * 53 % 10) * 45 + "ms"; });
        pic.appendChild(el); setTimeout(function () { el.remove(); }, 1500);
      }
      function send(action, el) {
        if (busy) return; busy = true;
        var x = items[at], before = items[find(d.current)].img;
        K.api.post("creature/skin/", { id: d.id, key: x.key, price: x.price, cost: x.craft, action: action }, el).then(function (n) {
          d = n; asking = ""; arrange();
          K.invalidate("profile/creatures/", "profile/equipment/", "creature/skins/", "creature/panel/", "skins/", "skins/room/?id=" + d.id);
          if (K.forgetPanel) K.forgetPanel(d.id);
          if (action === "chest" || action === "reward") {
            K.refreshMe(true).catch(noop); if (ctx.alive()) paint();
            K.toast(action === "chest" ? K.n(d.daily) + " تکه گرفتی" : K.n(d.reward) + " الماس گرفتی", "ok"); return;
          }
          K.refreshMe(true).catch(noop);
          var fresh = action === "buy" || action === "craft";
          (fresh ? Promise.resolve(K.revealDrops([Object.assign({ species: d.species }, x)])) : Promise.resolve()).then(function () {
            if (!ctx.alive()) return;
            stopCompare(); at = find(action === "reset" ? "" : x.key); draw();
            wearing(before, items[at]);
          });
        }).catch(noop).finally(function () { busy = false; });
      }

      return K.api.get("skins/room/?" + (params.id ? "id=" + Number(params.id) : "key=" + encodeURIComponent(params.key || ""))).then(function (n) {
        d = n; arrange(); at = find(params.at != null ? params.at : params.key || d.current); draw();   // (a quiet refresh keeps the skin on show)
        params.id = d.id || 0;   // coming back finds the same kaiju
        K.skinsArrived(d.items.map(function (x) { return Object.assign({ species: d.species }, x); }));
        K.on(root, "pick", function (el) { stopCompare(); jump(+el.dataset.i); if (calm()) settle(); });
        K.on(root, "halves", function () { if (compare) { stopCompare(); near(); } else startCompare(); words(); });
        K.on(root, "share", function (el) { K.shareSkin(d.id, items[at].key, el); });
        ["ask-buy", "ask-craft"].forEach(function (a) { K.on(root, a, function () { asking = a.slice(4); words(); }); });
        K.on(root, "no", function () { asking = ""; words(); });
        K.on(root, "yes", function (el) { send(asking, el); });
        ["equip", "reset", "buy", "chest", "reward"].forEach(function (a) { K.on(root, a, function (el) { send(a, el); }); });
        K.on(root, "summon", function () { K.go("sk_wheel", { key: items[at].key }); });
        K.on(root, "pay", function (el) { K.buySkin(items[at].key, el); });
      });
    }
  });

  // from the bot: «skins» → the gallery, «skins_<key>» → that skin in the fitting room
  K.onLink.push(function (go) {
    var m = /^skins(?:_([a-z_]{3,60}))?$/.exec(go); if (!m) return;
    if (m[1]) K.go("sk_room", { key: m[1] }); else K.go("sk_hall");
  });
})(window.K);
