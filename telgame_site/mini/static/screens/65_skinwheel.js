/* «گردونه‌ی اسکین» (sk_wheel {key}): a golden wheel of eight pictures under the kaiju, their names in the strip
   below it. A spin takes one of them away for good and the eighth is the skin. Art: design/summon_wheel.html. Paid from the wallet, which is filled once for as many spins
   as the player likes. Rules, prizes and odds: game/skin_wheel.py. Back end: api/skins.py wheel/. */
(function (K) {
  "use strict";
  K.addIcons({
    portal: '<circle cx="12" cy="12" r="8.500"/><circle cx="12" cy="12" r="4"/><path d="M12 1.500v4M12 18.500v4M1.500 12h4M18.500 12h4"/>',
    purse: '<path d="M4 7.500h14.500a1.500 1.500 0 0 1 1.500 1.500v9a1.500 1.500 0 0 1-1.500 1.500h-13A1.500 1.500 0 0 1 4 18z"/><path d="M4 7.500 15 4v3.500M20 12h-4.500a1.800 1.800 0 0 0 0 3.600H20"/>'
  });
  function noop() {}
  function calm() { return K.fxOff("a_wheel") || !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches); }
  function toman(n) { return K.n(n) + " <small>تومان</small>"; }
  function art(name) { return K.asset("img/summon_" + name + ".webp"); }
  function xy(r, i, of) { var a = i * 2 * Math.PI / of; return "left:" + (50 + r * Math.sin(a)).toFixed(2) + "%;top:" + (50 - r * Math.cos(a)).toFixed(2) + "%"; }
  function wait(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function sector(i) {
    function p(r, d) { var a = (i * 45 + d) * Math.PI / 180; return (500 + r * Math.sin(a)).toFixed(1) + " " + (500 - r * Math.cos(a)).toFixed(1); }
    return '<path d="M' + p(150, -22.5) + "L" + p(436, -22.5) + "A436 436 0 0 1 " + p(436, 22.5) + "L" + p(150, 22.5) + "A150 150 0 0 0 " + p(150, -22.5) + 'Z"/>';
  }

  /* what came out bursts from the wheel: the picture flies up, gold rays, falling coins, the number counts.
     o: {art, big, small, note, jackpot, next, open} → true when the player asks for the next spin, "open" for the chests in it */
  function burst(o) {
    var still = calm(), bits = "", i;
    if (!still) for (i = 0; i < (K.lite ? 14 : 40); i++) {
      var a = Math.random() * 6.283, r = 110 + Math.random() * 190;
      bits += '<i class="' + ["c", "r", "s", "c"][i % 4] + '" style="--x:' + Math.round(Math.cos(a) * r) + "px;--y:" + Math.round(Math.sin(a) * r - 90) + "px;--s:" + (.6 + Math.random() * .9).toFixed(2) + ";--t:" + (1.5 + Math.random() * 1.3).toFixed(2) + "s;--w:" + (.25 + Math.random() * .22).toFixed(2) + "s;--q:" + Math.round(360 + Math.random() * 900) + 'deg"></i>';
    }
    var num = /^\d+$/.test(o.big), el = document.createElement("div");
    el.className = "sw-win" + (o.jackpot ? " jack" : "") + (still ? " still" : "");
    el.setAttribute("role", "dialog");
    el.innerHTML = '<div class="rays"></div><div class="flash"></div><div class="bits">' + bits + '</div><div class="in"><small class="hey">' + (o.jackpot ? "مال تو شد!" : "از گردونه دراومد!") + '</small><span class="pic"><img alt="" src="' + art(o.art) + '"></span><b class="big">' + (num ? "<em class=\"num\">" + (still ? o.big : "0") + "</em> " : "") + K.esc(num ? o.small : o.big) + "</b>" +
      (o.note ? "<p>" + K.esc(o.note) + "</p>" : "") + (o.auto ? "" : '<div class="go">' + (o.open ? '<button class="btn gold block lg" data-open>' + K.ic("chest") + o.open + "</button>" : "") + (o.next ? '<button class="btn ' + (o.open ? "" : "gold ") + 'block lg" data-next>' + o.next + "</button>" : "") + '<button class="btn block" data-ok>باشه</button></div>') + "</div>";
    document.body.appendChild(el);
    K.haptic("ok"); K.sfx(o.jackpot ? "win" : "chest"); K.sfx("coin", .45);
    if (num && !still) setTimeout(function () {
      var t0 = performance.now(), to = Number(o.big), out = el.querySelector("em");
      (function step(now) { var k = Math.max(0, Math.min(1, (now - t0) / 750)); out.textContent = Math.round(to * (1 - Math.pow(1 - k, 3))); if (k < 1 && el.isConnected) requestAnimationFrame(step); })(t0);
    }, 520);
    return new Promise(function (done) {
      var shut = false;
      function close(next) { if (shut) return; shut = true; el.classList.add("off"); setTimeout(function () { el.remove(); }, 240); done(next || false); }
      if (o.auto) { setTimeout(close, still ? 700 : o.auto); return; }
      el.addEventListener("click", function (ev) { if (ev.target.closest("[data-open]")) close("open"); else if (ev.target.closest("[data-next]")) close(true); else if (ev.target.closest("[data-ok]")) close(); });
    });
  }

  K.screen("sk_wheel", {
    title: "گردونه‌ی اسکین", tab: "more",
    render: function (root, params, ctx) {
      var d, busy = false, watch = 0, rot = 0;
      function url() { return "skins/wheel/?key=" + encodeURIComponent(params.key || ""); }

      function wheel() {
        var lamps = "", i;
        for (i = 0; i < 24; i++) lamps += '<i style="' + xy(46.2, i, 24) + ";--i:" + i + '"></i>';
        return '<div class="sw-stage' + (d.owned ? " got" : "") + '"><div class="sw-halo"></div><div class="sw-wheel"><div class="sw-disc" style="transform:rotate(' + rot + 'deg);--rot:' + rot + 'deg"><img alt="" src="' + art("disc") + '"><svg viewBox="0 0 1000 1000" aria-hidden="true">' +
          d.cells.map(function (c) { return c.won && !c.skin ? sector(c.i) : ""; }).join("") + "</svg>" + d.cells.map(function (c) {
            return '<span class="sw-ic' + (c.skin ? " top" : "") + (c.won && !c.skin ? " won" : "") + '" style="' + xy(31.6, c.i, 8) + ";--a:" + c.i * 45 + 'deg"><img alt="' + K.esc(c.text) + '" src="' + art(c.art) + '">' + (c.won && !c.skin ? K.ic("check") : "") + "</span>";
          }).join("") + '</div><img class="sw-rim" alt="" src="' + art("rim") + '"><div class="sw-lamps">' + lamps + '</div><img class="sw-pin" alt="" src="' + art("pin") + '">' +
          (d.owned ? '<button class="sw-hub" data-act="look"><b>بپوشش</b><small>مال توئه</small></button>' : '<button class="sw-hub" data-act="' + (d.balance >= d.price ? "spin" : "fill") + '"><b>بچرخون</b><small>' + K.n(d.price) + "</small><small>تومان</small></button>") + "</div></div>";
      }
      function strip() {
        var list = d.cells.slice().sort(function (a, b) { return (a.won && !a.skin) - (b.won && !b.skin); });
        return '<div class="sw-cap"><div class="hd"><b>' + (d.owned ? "جایزه‌های این گردونه" : "چی ممکنه دربیاد؟") + "</b><small>" + K.ic("back") + 'بکش و ببین</small></div><div class="row">' + list.map(function (c) {
          return '<span class="' + (c.skin ? "top" : "") + (c.won && !c.skin ? " won" : "") + '"><img alt="" src="' + art(c.art) + '"><b>' + K.esc(c.skin ? "خود اسکین «" + d.name + "»" : c.text) + "</b>" + (c.won ? "<em>" + (c.skin ? "مال توئه" : "گرفتی") + "</em>" : "") + "</span>";
        }).join("") + "</div></div>";
      }
      function box() { return d.chests ? '<button class="btn gold block sw-box" data-act="chests">' + K.ic("chest") + "باز کردن " + K.n(d.chests) + " جعبه‌ی امگا</button>" : ""; }
      function info() {
        if (d.owned) return box() + '<div class="callout good">' + K.ic("check") + "<span>«" + K.esc(d.name) + "» مال توئه" + (d.serial ? "؛ شماره " + K.n(d.serial) : "") + ".</span></div>";
        var can = d.balance >= d.price;
        return box() + '<div class="sw-pips">' + d.steps.map(function (s) { return '<i class="' + (s.done ? "on" : s.n === d.n + 1 ? "now" : "") + '">' + (s.done ? K.ic("check") : s.n) + "</i>"; }).join("") + "</div>" +
          '<p class="sw-sure">' + K.ic("crown") + "<span>" + (d.sure ? "این چرخش قطعاً خود اسکینه!" : "حداکثر با " + K.n(d.of - d.n) + " چرخش، خود اسکین قطعاً مال توئه.") + "</span></p>" +
          '<button class="sw-purse" data-act="fill">' + K.ic("purse") + "<span><small>کیف پول</small><b>" + toman(d.balance) + "</b></span><em>" + (d.charges.length ? "شارژ" : "کافیه") + "</em></button>" +
          (can && d.balance >= d.rest && !d.sure ? '<button class="btn gold block" data-act="all">پشت سر هم، تا خود اسکین</button>' : "");
      }
      function more() {
        return '<details class="panel sw-steps"><summary>' + K.ic("coin") + "<b>قیمت هر چرخش</b></summary>" + '<div class="hd"><span>چرخش</span><span>قیمت</span></div>' + d.steps.map(function (s) {
            return '<div class="' + (s.done ? "won" : s.n === d.n + 1 && d.going ? "now" : "") + '"><span class="num">' + s.n + "</span><span>" + toman(s.price) + "</span></div>";
          }).join("") + "</details>" +
          '<p class="note">هر جایزه فقط یه بار درمیاد و از گردونه حذف می‌شه تا برسه به خود اسکین. هر وقت خواستی وایسا؛ گردونه‌ت همین‌جا منتظرت می‌مونه. موجودی کیف پول فقط توی فروشگاه بازی خرج می‌شه و نقد نمی‌شه.</p>';
      }
      function draw() {
        root.classList.add("sw"); root.style.setProperty("--g", K.skinGlow(d.key));
        root.innerHTML = '<div class="sw-back" aria-hidden="true"></div><button class="sw-hero" data-act="look" aria-label="دیدن اسکین"><img alt="" src="' + K.sized(d.img, "m") + '"></button><div class="sw-name"><b>' + K.esc(d.name) + "</b><small>انحصاری " + K.esc(d.species) + "</small></div>" +
          wheel() + strip() + '<div class="sw-do">' + info() + "</div>" + more();
      }
      function set(n) { d = n; if (ctx.alive()) draw(); }

      /* The wheel starts at once, keeps its speed while the server decides, then slows down onto the prize
         under the pointer. `asked`: promise of the spin. Resolves with the server's answer. */
      function run(asked, fast) {
        var stage = root.querySelector(".sw-stage"), disc = root.querySelector(".sw-disc"), pin = root.querySelector(".sw-pin");
        if (calm()) return asked.then(function (r) { rot = -45 * r.cell; disc.style.transform = "rotate(" + rot + "deg)"; stage.classList.add("hit"); return wait(400).then(function () { return r; }); });
        stage.classList.remove("hit"); stage.classList.add("run"); K.sfx("wheel");
        var speed = fast ? 1.15 : .95, last = performance.now(), begin = last, peg = Math.floor((rot + 22.5) / 45), stop = null, answer = null, failed = null;
        asked.then(function (r) { answer = r; }, function (e) { failed = e || new Error("spin"); });
        return new Promise(function (done, bad) {
          function finish() { stage.classList.remove("run"); pin.style.transform = ""; if (failed) { bad(failed); return; } stage.classList.add("hit"); K.haptic("ok"); setTimeout(function () { done(answer); }, fast ? 160 : 520); }
          (function step(now) {
            if (!ctx.alive()) { if (failed) bad(failed); else asked.then(done, bad); return; }
            var dt = Math.min(50, Math.max(0, now - last)); last = now;
            if (!stop && (answer || failed) && now - begin > (fast ? 150 : 700)) {
              var aim = answer ? -45 * answer.cell + (Math.random() * 28 - 14) : rot, from = rot;
              var way = ((aim - from) % 360 + 360) % 360 + 360 * (fast ? 1 : 3);
              stop = { from: from, way: way, at: now, ms: 3 * way / speed };   // a cubic ease-out starts at exactly this speed
            }
            if (stop) { var k = Math.min(1, (now - stop.at) / stop.ms); rot = stop.from + stop.way * (1 - Math.pow(1 - k, 3)); }
            else rot += speed * Math.min(1, (now - begin) / 300) * dt;
            disc.style.transform = "rotate(" + rot.toFixed(2) + "deg)";
            var on = Math.floor((rot + 22.5) / 45);
            if (on !== peg) { peg = on; K.sfx("tap"); if (!fast) K.haptic("light"); pin.style.transform = "rotate(-15deg)"; } else pin.style.transform = "";
            if (stop && now - stop.at >= stop.ms) { rot = rot % 360; finish(); return; }
            requestAnimationFrame(step);
          })(last);
        });
      }
      function after() { K.invalidate("skins/", "skins/room/", "creature/skins/", "creature/panel/", "profile/creatures/"); K.refreshMe(true).catch(noop); }
      /* → true: spin again */
      function show(r) {
        var c = d.cells[r.cell], n = r.state;
        if (r.skin) return burst({ art: "skin", big: d.name, small: "", jackpot: true, note: "شماره " + r.serial, auto: 2300 }).then(function () {
          return K.revealDrops([{ key: d.key, name: d.name, species: d.species, img: d.img, serial: r.serial, owned: true }]);
        }).then(function () { return false; });
        if (r.regular) return burst({ art: "regular", big: "اسکین «" + r.regular.name + "»", small: "", auto: 1700 }).then(function () { return K.revealDrops([r.regular]); }).then(function () { return false; });
        return burst({ art: c.art, big: c.amount, small: r.text.replace(/^\d+\s*/, ""), note: n.sure ? "چرخش بعدی قطعاً خود اسکینه!" : "حداکثر " + (n.of - n.n) + " چرخش دیگه تا خود اسکین", next: n.going && n.balance >= n.price ? (n.sure ? "گرفتن خود اسکین" : "چرخش بعدی") + " · " + toman(n.price) : "", open: r.cell === 3 && n.chests ? "باز کردن " + n.chests + " جعبه" : "" });
      }
      function spin(fast) {
        return run(K.api.post("skins/wheel/spin/", { key: d.key, n: d.n }), fast).then(function (r) { after(); return r; });
      }
      function once() {
        if (busy) return; busy = true; root.classList.add("busy");
        spin(false).then(function (r) { return show(r).then(function (again) { set(r.state); return again; }); }).catch(function () { reload(); return false; })
          .then(function (again) { busy = false; root.classList.remove("busy"); if (!ctx.alive()) return; if (again === true) once(); else if (again === "open") chests(); });
      }
      /* the chests this wheel gave are opened on the spot */
      function chests(el) {
        if (busy) return;
        K.api.post("skins/wheel/open/", { key: d.key }, el).then(function (o) {
          after(); set(o.state);
          return K.reward({ title: o.count + " جعبه باز شد!", icon: "chest", coins: o.coins, dna: o.dna, diamonds: o.diamonds, creatures: o.creatures, text: o.lines.join(" · "), button: "برگشت به گردونه" });
        }).catch(noop);
      }
      function pop(r) {
        var c = d.cells[r.cell], el = document.createElement("div");
        el.className = "sw-pop"; el.innerHTML = '<img alt="" src="' + art(c.art) + '"><b>' + K.esc(r.text) + "</b>";
        root.querySelector(".sw-stage").appendChild(el); K.sfx("coin"); K.haptic("ok");
        return wait(calm() ? 500 : 950);
      }
      function all() {
        if (busy) return;
        K.confirm({ title: "تا خود اسکین؟", ok: "بزن بریم", cancel: "نه", text: "پشت سر هم می‌چرخه تا «" + d.name + "» دربیاد. حداکثر " + Number(d.rest).toLocaleString("en-US") + " تومان از کیف پولت کم می‌شه؛ زودتر دربیاد، کمتر." }).then(function (yes) {
          if (!yes || busy) return; busy = true; root.classList.add("busy");
          var got = [];
          (function next() {
            return spin(true).then(function (r) {
              got.push(r);
              if (!ctx.alive()) return null;
              if (!r.skin) return pop(r).then(function () { set(r.state); return next(); });
              return show(r).then(function () {
                set(r.state);
                if (got.length < 2 || !ctx.alive()) return null;
                K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:20px">توی راه اینا رو هم گرفتی</div><div class="sw-list">' + got.filter(function (x) { return !x.skin; }).map(function (x) {
                  return '<div><img alt="" src="' + art(d.cells[x.cell].art) + '"><b>' + K.esc(x.text) + "</b></div>";
                }).join("") + '</div><button class="btn gold block mt" data-close>عالیه</button></div>');
                return null;
              });
            });
          })().catch(function () { reload(); }).then(function () { busy = false; root.classList.remove("busy"); });
        });
      }

      function reload() { K.invalidate(url()); return K.api.get(url()).then(set).catch(noop); }
      /* paid at the gateway or by receipt, the money arrives later: look at the wallet until it does */
      function expect() {
        var had = d.balance, until = Date.now() + 15 * 60000;
        clearInterval(watch); watch = setInterval(look, 5000);
        return look;
        function look() {
          if (!ctx.alive() || Date.now() > until) { clearInterval(watch); return; }
          if (document.hidden || busy) return;
          K.invalidate(url());
          K.api.get(url()).then(function (n) {
            if (n.balance <= had || !ctx.alive() || busy) return;
            clearInterval(watch); K.closeSheet(); set(n); K.haptic("ok"); K.toast("کیف پولت شارژ شد؛ بچرخون!", "ok");
          }, noop);
        }
      }
      function fill() {
        if (busy) return;
        if (!d.charges.length) { K.toast("کیف پولت برای همه‌ی چرخش‌ها کافیه.", "ok"); return; }
        if (!d.ready) { K.toast("پرداخت فعلاً فعال نیست.", "bad"); return; }
        var left = d.of - d.n;
        var box = K.sheet('<div class="grab"></div><div class="pad sw-fill"><div class="ttl" style="font-size:20px">چند چرخش؟</div><p class="muted sm">یه بار پرداخت می‌کنی و پشت سر هم می‌چرخونی. اسکین زودتر دربیاد، بقیه‌ی پول توی کیف پولت می‌مونه برای اسکین بعدی یا هر خریدی از فروشگاه.</p>' +
          d.charges.map(function (c) {
            var full = c.spins === left;
            return '<button class="' + (full ? "best" : "") + '" data-n="' + c.spins + '"><span><b>' + (full ? "تا خود اسکین" : K.n(c.spins) + " چرخش") + "</b><small>" + (full ? "قطعی؛ حداکثر " + K.n(c.spins) + " چرخش" : "از کیف پولت هر بار فقط قیمت همون چرخش کم می‌شه") + "</small></span><em>" + toman(c.amount) + "</em></button>";
          }).join("") + (d.balance ? '<p class="muted xs">' + K.n(d.balance) + " تومانی که توی کیف پولته از این مبلغ‌ها کم شده.</p>" : "") + "</div>");
        box.addEventListener("click", function (ev) {
          var b = ev.target.closest("[data-n]"); if (!b) return;
          K.api.post("skins/wheel/charge/", { key: d.key, spins: Number(b.dataset.n) }, b).then(function (p) { K.closeSheet(); K.paySheet(p, reload, expect()); }).catch(noop);
        });
      }

      return K.api.get(url()).then(function (n) {
        d = n; draw();
        K.on(root, "spin", once); K.on(root, "all", all); K.on(root, "fill", fill); K.on(root, "chests", chests);
        K.on(root, "look", function () { if (!busy) K.go("sk_room", { key: d.key }); });
      });
    }
  });

  K.onLink.push(function (go) { var m = /^summon_([a-z_]{3,60})$/.exec(go); if (m) K.go("sk_wheel", { key: m[1] }); else if (go === "summon") K.go("sk_hall"); });
})(window.K);
