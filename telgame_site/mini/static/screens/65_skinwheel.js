/* «احضار انحصاری» (sk_wheel {key}): eight places round the kaiju, the skin on top. A spin takes one of them
   away for good and the eighth is the skin. Paid from the wallet, which is filled once for as many spins
   as the player likes. Rules, prizes and odds: game/skin_wheel.py. Back end: api/skins.py wheel/. */
(function (K) {
  "use strict";
  K.addIcons({
    portal: '<circle cx="12" cy="12" r="8.500"/><circle cx="12" cy="12" r="4"/><path d="M12 1.500v4M12 18.500v4M1.500 12h4M18.500 12h4"/>',
    purse: '<path d="M4 7.500h14.500a1.500 1.500 0 0 1 1.500 1.500v9a1.500 1.500 0 0 1-1.500 1.500h-13A1.500 1.500 0 0 1 4 18z"/><path d="M4 7.500 15 4v3.500M20 12h-4.500a1.800 1.800 0 0 0 0 3.600H20"/>'
  });
  function noop() {}
  function calm() { return K.lite || (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches); }
  function toman(n) { return K.n(n) + " <small>تومان</small>"; }
  function wait(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }

  K.screen("sk_wheel", {
    title: "احضار انحصاری", tab: "more",
    render: function (root, params, ctx) {
      var d, busy = false, watch = 0;
      function url() { return "skins/wheel/?key=" + encodeURIComponent(params.key || ""); }

      function medal(c) {
        var a = c.i * Math.PI / 4;
        return '<span class="sw-cell' + (c.skin ? " top" : "") + (c.won ? " won" : "") + '" data-i="' + c.i + '" style="left:' + (50 + 39.5 * Math.sin(a)).toFixed(2) + "%;top:" + (50 - 39.5 * Math.cos(a)).toFixed(2) + '%"><i>' + K.ic(c.icon) +
          "</i><b>" + K.esc(c.amount) + "</b><small>" + K.esc(c.unit) + "</small>" + (c.won ? "<u>" + K.ic("check") + "</u>" : "") + "</span>";
      }
      function ring() {
        return '<div class="sw-ring' + (d.owned ? " got" : "") + '"><svg class="sw-runes" viewBox="0 0 200 200" aria-hidden="true"><circle cx="100" cy="100" r="98"/><circle cx="100" cy="100" r="58" class="b"/><path d="M100 21 156 156 21 100 156 44 100 179 44 44 179 100 44 156z"/></svg>' +
          '<button class="sw-pic" data-act="look" aria-label="دیدن اسکین"><img alt="" src="' + K.sized(d.img, "m") + '"></button>' + d.cells.map(medal).join("") + "</div>";
      }
      function pips() {
        return '<div class="sw-pips">' + d.steps.map(function (s) { return '<i class="' + (s.done ? "on" : s.n === d.n + 1 && d.going ? "now" : "") + '">' + (s.done ? K.ic("check") : s.n) + "</i>"; }).join("") + "</div>";
      }
      function actions() {
        if (d.owned) return '<div class="callout good">' + K.ic("check") + "<span>«" + K.esc(d.name) + "» مال توئه" + (d.serial ? "؛ شماره " + K.n(d.serial) : "") + '.</span></div><button class="btn primary block lg" data-act="look">بپوشش</button>';
        var can = d.balance >= d.price;
        return '<div class="sw-odds"><span><b class="num">' + d.cells[0].pct + '%</b><small>شانس اسکین</small></span><span><b class="num">' + K.n(d.n + 1) + " از " + K.n(d.of) + "</b><small>چرخش بعدی</small></span><span>" +
          '<b class="num">' + K.n(d.balance) + "</b><small>تومان توی کیف پول</small></span></div>" + pips() +
          '<button class="btn gold block lg" data-act="' + (can ? "spin" : "fill") + '">' + K.ic("portal") + (d.sure ? "گرفتن خود اسکین" : "چرخش") + " · " + toman(d.price) + "</button>" +
          (can && d.balance >= d.rest && !d.sure ? '<button class="btn block" data-act="all">پشت سر هم، تا خود اسکین</button>' : "") +
          (can ? "" : '<p class="sw-tip">' + K.ic("purse") + "یه بار کیف پولت رو شارژ می‌کنی و پشت سر هم می‌چرخونی. هر چی بمونه مال خودته.</p>") +
          '<p class="sw-sure">' + K.ic("shield") + (d.sure ? "این چرخش قطعاً خود اسکینه." : "حداکثر با " + K.n(d.of - d.n) + " چرخش دیگه، قطعاً خود اسکین رو می‌گیری.") + "</p>";
      }
      function prizes() {
        return '<div class="h2">' + K.ic("gift") + 'همه‌ی جایزه‌ها</div><div class="panel sw-list">' + d.cells.map(function (c) {
          return '<div class="' + (c.skin ? "top" : "") + (c.won ? " won" : "") + '"><span>' + K.ic(c.icon) + '</span><b class="t">' + K.esc(c.skin ? "خود اسکین «" + d.name + "»" : c.text) + "</b><em class=\"num\">" + (c.won ? (c.skin ? "مال توئه" : "گرفتی") : d.going ? c.pct + "%" : "") + "</em></div>";
        }).join("") + '</div><p class="note">هر جایزه فقط یه بار درمیاد و از حلقه حذف می‌شه؛ برای همین شانس اسکین هر بار بیشتر می‌شه.' + (d.cells[4].icon === "spark" ? " اسکین معمولی، یکی از اونایی‌ه که از این هیولا نداری." : "") + "</p>" +
          '<div class="h2">' + K.ic("portal") + 'قیمت و شانس هر چرخش</div><div class="panel sw-steps"><div class="hd"><span>چرخش</span><span>قیمت</span><span>شانس اسکین</span></div>' + d.steps.map(function (s) {
            return '<div class="' + (s.done ? "won" : s.n === d.n + 1 && d.going ? "now" : "") + '"><span class="num">' + s.n + "</span><span>" + toman(s.price) + '</span><span class="num">' + s.pct + "%</span></div>";
          }).join("") + "</div>" +
          '<p class="note">کل حلقه با هم ' + K.n(d.steps.reduce(function (a, s) { return a + s.price; }, 0)) + " تومانه؛ هر وقت خواستی وایسا، حلقه‌ت همین‌جا منتظرت می‌مونه. موجودی کیف پول فقط توی فروشگاه بازی خرج می‌شه و نقد نمی‌شه.</p>" +
          (d.going ? '<button class="btn block" data-act="direct">بدون شانس: خرید مستقیم · ' + toman(d.direct) + "</button>" : "");
      }
      function draw() {
        root.classList.add("sw"); root.style.setProperty("--g", K.skinGlow(d.key));
        root.innerHTML = '<div class="sw-back" aria-hidden="true"' + (K.lite ? "" : ' style="background-image:url(\'' + K.sized(d.img, "s") + "')\"") + '></div><div class="sw-name"><b>' + K.esc(d.name) + "</b><small>انحصاری " + K.esc(d.species) + "</small></div>" +
          ring() + '<div class="sw-do">' + actions() + '</div><div class="sw-more">' + prizes() + "</div>";
      }
      function set(n) { d = n; if (ctx.alive()) draw(); }

      /* the light jumps from place to place, slower and slower, and stops on what the server gave */
      function run(to, fast) {
        var el = {}, order = d.cells.filter(function (c) { return !c.won; }).map(function (c) { return c.i; });
        root.querySelectorAll(".sw-cell").forEach(function (c) { el[c.dataset.i] = c; });
        if (calm() || order.length < 2) { if (el[to]) el[to].classList.add("hit"); return wait(fast ? 250 : 500); }
        var laps = fast ? 1 : Math.max(3, Math.ceil(22 / order.length)), steps = laps * order.length + order.indexOf(to), i = 0;
        root.querySelector(".sw-ring").classList.add("run");
        return new Promise(function (done) {
          (function step() {
            if (!ctx.alive()) { done(); return; }
            var on = root.querySelector(".sw-cell.lit"); if (on) on.classList.remove("lit");
            el[order[i % order.length]].classList.add("lit");
            if (i === steps) { el[to].classList.add("hit"); K.haptic("ok"); root.querySelector(".sw-ring").classList.remove("run"); setTimeout(done, fast ? 260 : 620); return; }
            if (!fast || i % 2) K.haptic();
            var left = steps - i; i++;
            setTimeout(step, fast ? 55 : left > 9 ? 62 : 62 + (10 - left) * (10 - left) * 4.2);
          })();
        });
      }
      function after() { K.invalidate("skins/", "skins/room/", "creature/skins/", "creature/panel/", "profile/creatures/"); K.refreshMe(true).catch(noop); }
      function show(r) {
        if (r.skin) return K.revealDrops([{ key: d.key, name: d.name, species: d.species, img: d.img, serial: r.serial, owned: true }]);
        if (r.regular) return K.revealDrops([r.regular]);
        var c = d.cells[r.cell];
        return K.reward({ title: "از حلقه دراومد!", icon: "gift", extra: [K.ic(c.icon) + "<span>" + K.esc(r.text) + "</span>"] });
      }
      function spin(el, fast) {
        return K.api.post("skins/wheel/spin/", { key: d.key, n: d.n }, el).then(function (r) {
          return run(r.cell, fast).then(function () { after(); return r; });
        });
      }
      function once(el) {
        if (busy) return; busy = true;
        spin(el, false).then(function (r) { return show(r).then(function () { set(r.state); }); }).catch(function () { reload(); }).finally(function () { busy = false; });
      }
      function all(el) {
        if (busy) return;
        K.confirm({ title: "تا خود اسکین؟", ok: "بزن بریم", cancel: "نه", text: "پشت سر هم می‌چرخه تا «" + d.name + "» دربیاد. حداکثر " + Number(d.rest).toLocaleString("en-US") + " تومان از کیف پولت کم می‌شه؛ زودتر دربیاد، کمتر." }).then(function (yes) {
          if (!yes || busy) return; busy = true;
          var got = [];
          (function next() {
            return spin(null, true).then(function (r) {
              got.push(r); set(r.state);
              if (!r.skin && ctx.alive()) return next();
              if (!r.skin) return null;
              return show(r).then(function () {
                if (got.length < 2 || !ctx.alive()) return null;
                K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:20px">توی راه اینا رو هم گرفتی</div><div class="panel sw-list">' + got.filter(function (x) { return !x.skin; }).map(function (x) {
                  return "<div><span>" + K.ic(d.cells[x.cell].icon) + '</span><b class="t">' + K.esc(x.text) + "</b></div>";
                }).join("") + '</div><button class="btn primary block mt" data-close>عالیه</button></div>');
                return null;
              });
            });
          })().catch(function () { reload(); }).finally(function () { busy = false; });
        });
      }

      function reload() { K.invalidate(url()); return K.api.get(url()).then(set).catch(noop); }
      /* paid at the gateway or by receipt, the money arrives later: look at the wallet until it does */
      function expect() {
        var had = d.balance, until = Date.now() + 15 * 60000;
        clearInterval(watch);
        watch = setInterval(function () {
          if (!ctx.alive() || Date.now() > until) { clearInterval(watch); return; }
          if (document.hidden || busy) return;
          K.invalidate(url());
          K.api.get(url()).then(function (n) {
            if (n.balance <= had || !ctx.alive() || busy) return;
            clearInterval(watch); K.closeSheet(); set(n); K.haptic("ok"); K.toast("کیف پولت شارژ شد؛ بچرخون!", "ok");
          }, noop);
        }, 5000);
      }
      function fill() {
        if (!d.ready) { K.toast("پرداخت فعلاً فعال نیست.", "bad"); return; }
        var left = d.of - d.n;
        var box = K.sheet('<div class="grab"></div><div class="pad sw-fill"><div class="ttl" style="font-size:20px">چند چرخش؟</div><p class="muted sm">یه بار پرداخت می‌کنی. اسکین زودتر دربیاد، بقیه‌ی پول توی کیف پولت می‌مونه برای اسکین بعدی یا هر خریدی از فروشگاه.</p>' +
          d.charges.map(function (c) {
            var full = c.spins === left;
            return '<button class="' + (full ? "best" : "") + '" data-n="' + c.spins + '"><span><b>' + (full ? "تا خود اسکین" : K.n(c.spins) + " چرخش") + "</b><small>" + (full ? "قطعی؛ حداکثر " + K.n(c.spins) + " چرخش" : "از کیف پولت هر بار فقط قیمت همون چرخش کم می‌شه") + "</small></span><em>" + toman(c.amount) + "</em></button>";
          }).join("") + (d.balance ? '<p class="muted xs">' + K.n(d.balance) + " تومانی که توی کیف پولته از این مبلغ‌ها کم شده.</p>" : "") + "</div>");
        box.addEventListener("click", function (ev) {
          var b = ev.target.closest("[data-n]"); if (!b) return;
          K.api.post("skins/wheel/charge/", { key: d.key, spins: Number(b.dataset.n) }, b).then(function (p) { K.closeSheet(); K.paySheet(p, reload); expect(); }).catch(noop);
        });
      }

      return K.api.get(url()).then(function (n) {
        d = n; draw();
        K.on(root, "spin", once); K.on(root, "all", all); K.on(root, "fill", fill);
        K.on(root, "look", function () { if (!busy) K.go("sk_room", { key: d.key }); });
        K.on(root, "direct", function (el) { if (!busy) K.buySkin(d.key, el); });
      });
    }
  });

  K.onLink.push(function (go) { var m = /^summon_([a-z_]{3,60})$/.exec(go); if (m) K.go("sk_wheel", { key: m[1] }); else if (go === "summon") K.go("sk_hall"); });
})(window.K);
