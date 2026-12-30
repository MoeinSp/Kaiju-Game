/* «آزمایشگاه سرم» and «انبار» (api/serums.py → game/serums.py, game/arena_chests.py).
   Lab: one card per serum (picture, level, effect, how many on the shelf) with «ساخت» and
   «مصرف»; the brewing queue with its clock; a details sheet with every level and the upgrade.
   Backpack: unopened prize boxes (boss, cup, alliance war), speed-up cards, serums. */
(function (K) {
  "use strict";
  function pn(n) { return Number(n || 0).toLocaleString("en-US"); }   // a plain number, for toasts (K.n returns HTML)
  function dna(n) { return '<span class="t-dna b">' + K.ic("dna") + " " + K.n(n) + "</span>"; }
  function money(gold, d) { return '<span class="t-coin b">' + K.ic("coin") + " " + K.n(gold) + "</span> + " + dna(d); }

  K.hub("base", { id: "serums", title: "آزمایشگاه سرم", sub: "بساز، صبر کن، استفاده کن", icon: "vial", color: "var(--good)", go: "sr_lab", order: 46, hall: 2 });
  K.hub("base", { id: "backpack", title: "انبار", sub: "جعبه‌ها، کارت سرعت و سرم‌ها", icon: "box", color: "var(--gold)", go: "bp_home", order: 47 });

  K.screen("sr_lab", {
    title: "آزمایشگاه سرم", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("serums/").then(function (st) {
        var busy = false;
        function draw() {
          if (!st.level) {
            root.innerHTML = '<div class="banner sr-ban" style="background-image:url(\'' + K.asset("img/hub_serums.jpg") + '\')"><div><div class="ttl">آزمایشگاه سرم</div><div class="sm">هنوز ساخته نشده</div></div></div>' +
              K.state("vial", "اول آزمایشگاه سرم رو بساز", "از سطح ۲ تالار مِهر باز می‌شه. برو «پایگاه ← ساختمان‌ها».",
                '<button class="btn primary" data-act="build" style="margin-top:14px">' + K.ic("building") + "ساختمان‌ها</button>");
            return;
          }
          var shelf = st.stock_total, cap = st.capacity, queued = st.queue.length;
          var html = '<div class="banner sr-ban" style="background-image:url(\'' + K.asset("img/hub_serums.jpg") + '\')"><div class="grow">' +
            '<div class="ttl">آزمایشگاه سرم · سطح ' + K.n(st.level) + "</div>" +
            '<div class="sr-meta"><span>' + K.ic("vial") + "قفسه " + K.frac(shelf, cap) + "</span><span>" + K.ic("clock") + K.n(st.brew_minutes) + " دقیقه هر سرم</span></div>" + K.bar(cap ? (shelf + queued) / cap : 0, "good") + "</div></div>";
          // armed serums waiting for their moment
          var armed = st.kinds.filter(function (k) { return k.armed; });
          if (armed.length) html += '<div class="sr-armed">' + armed.map(function (k) {
            return '<span class="sr-chip"><img src="' + K.asset(k.img) + '" alt="">' + K.esc(k.label) + "<small>" + K.esc(k.where) + "</small>" +
              (k.key === "shell" && st.shell_left ? ' <span class="timer" data-left="' + st.shell_left + '"></span>' : "") + "</span>";
          }).join("") + "</div>";
          // the brewing queue
          if (queued) {
            var lefts = st.queue_left || [];
            html += '<div class="h2">' + K.ic("hourglass") + 'در حال ساخت (همه با هم)</div><div class="panel pad sr-queue">' + st.queue.map(function (key, i) {
              var k = st.kinds.filter(function (x) { return x.key === key; })[0];
              return '<button class="sr-q now" data-act="qdel" data-i="' + i + '" data-key="' + key + '"><img src="' + K.asset(k.img) + '" alt="">' +
                (lefts[i] ? '<span class="timer" data-left="' + lefts[i] + '"></span>' : "") + "</button>";
            }).join("") +
              (st.finish ? '<button class="btn sm primary" data-act="finish">' + K.ic("bolt") + "تموم کردن همه (" + K.n(st.finish.count) + ") با " + K.n(st.finish.cost) + " الماس</button>" : "") +
              '<p class="note">برای لغو هر سرم روش بزن؛ دی‌ان‌ای‌ش کامل برمی‌گرده.</p></div>';
          }
          if (queued + shelf > 1) {
            html += '<button class="btn sm ghost block mt" data-act="clear">' + K.ic("close") + "حذف همه‌ی سرم‌ها</button>";
          }
          if (st.upgrading) html += '<div class="callout good mt">' + K.ic("up") + "<div>در حال ارتقای «" + K.esc(st.upgrading.label) + '» · <span class="timer" data-left="' + st.upgrading.left + '"></span></div></div>';
          html += '<div class="h2">' + K.ic("flask") + 'سرم‌ها</div><div class="sr-grid">' + st.kinds.map(card).join("") + "</div>" +
            '<div class="callout mt">' + K.ic("info") + "<div>سرم‌ها خودبه‌خود خرج نمی‌شن: خشم، ردیاب و غول‌کش رو همون لحظه توی صفحه‌ی حمله‌ی آرنا، شکار یا غول انتخاب می‌کنی (جنگاور توی پیش‌نمایش اتک گروه). پوسته رو همین‌جا برای دفاع فعال می‌کنی.</div></div>" +
            '<p class="note">هزینه‌ی ساخت از ' + dna(st.brew_cost) + " (سطح ۱) و با سطح سرم بیشتر می‌شه · سرم‌ها رو اینجا ارتقا می‌دی؛ سطح هر سرم از سطح ساختمون بالاتر نمی‌ره.</p>" +
            '<button class="panel sr-notify" data-act="notify">' + K.ic("bell") + '<span class="grow">خبرم کن وقتی سرم‌ها آماده شد<small>حداکثر روزی ۲ پیام توی ربات</small></span>' +
            K.tag(st.notify ? "روشن" : "خاموش", st.notify ? "var(--good)" : "var(--muted)") + "</button>";
          root.innerHTML = html;
          K.timers(root, function () { K.after(1200, ctx.reload); });
        }
        function card(k) {
          if (!k.unlocked) return '<div class="sr-card locked"><img src="' + K.asset(k.img) + '" alt=""><b>' + K.esc(k.label) + "</b><small>از سطح " + K.n(k.unlock) + " آزمایشگاه</small></div>";
          return '<div class="sr-card' + (k.armed ? " armed" : "") + '" data-key="' + k.key + '">' +
            '<button class="sr-art" data-act="info" data-key="' + k.key + '"><img src="' + K.asset(k.img) + '" alt=""><span class="sr-lv">سطح ' + K.n(k.level) + "</span>" +
            (k.stock ? '<span class="sr-cnt num">×' + K.n(k.stock) + "</span>" : "") + "</button>" +
            "<b>" + K.esc(k.label) + "</b><small>" + K.esc(k.effect) + "</small>" +
            '<div class="sr-btns"><button class="btn sm" data-act="brew" data-key="' + k.key + '">' + K.ic("plus") + "ساخت" + (k.brew_cost ? " · " + dna(k.brew_cost) : "") + "</button>" +
            (k.moment && k.armed ? '<button class="btn sm" data-act="unarm" data-key="' + k.key + '">' + K.ic("close") + "برداشتن</button>"
              : k.moment ? '<button class="btn sm" data-act="where" data-key="' + k.key + '"' + (k.stock ? "" : " disabled") + ">استفاده</button>"
              : '<button class="btn sm primary" data-act="use" data-key="' + k.key + '"' + (k.stock ? "" : " disabled") + ">مصرف</button>") +
            (k.stock ? '<button class="btn sm ghost" data-act="discard" data-key="' + k.key + '">' + K.ic("close") + "دور ریختن</button>" : "") + "</div></div>";
        }
        function info(key) {
          var k = st.kinds.filter(function (x) { return x.key === key; })[0]; if (!k) return;
          var up = k.upgrade, rows = "";
          for (var l = 1; l <= 5; l++) rows += '<div class="sr-lrow' + (l === k.level ? " on" : l < k.level ? " done" : "") + '"><span>سطح ' + K.n(l) + "</span><span>" +
            K.esc((k.all || [])[l - 1] || "") + "</span></div>";
          var box = K.sheet('<div class="grab"></div><div class="pad sr-info"><img src="' + K.asset(k.img) + '" alt=""><div class="ttl" style="font-size:22px">' + K.esc(k.label) + "</div>" +
            '<p class="lead">' + K.esc(k.effect) + " · " + K.esc(k.where) + "</p>" + '<div class="panel list sr-levels">' + rows + "</div>" +
            (up ? (up.capped ? '<div class="callout mt">' + K.ic("lock") + "<div>برای سطح " + K.n(k.level + 1) + " باید آزمایشگاه سرم سطح " + K.n(k.level + 1) + " باشه.</div></div>"
              : '<button class="btn gold block lg mt" data-up="' + k.key + '"' + (st.upgrading ? " disabled" : "") + ">" + K.ic("up") + "ارتقا به سطح " + K.n(k.level + 1) +
                '<span class="cost">' + K.n(up.hours) + " ساعت</span></button>" + '<p class="note center">هزینه: ' + money(up.gold, up.dna) + "</p>")
              : '<div class="callout good mt">' + K.ic("check") + "<div>به بالاترین سطح رسیده.</div></div>") + "</div>");
          box.addEventListener("click", function (ev) {
            var b = ev.target.closest("[data-up]"); if (!b || busy) return; busy = true;
            K.api.post("serums/upgrade/", { kind: b.dataset.up }, b).then(function (r) {
              busy = false; st = r.state; K.closeSheet(); draw(); K.toast("ارتقای «" + k.label + "» به سطح " + pn(r.to) + " شروع شد · " + pn(r.hours) + " ساعت", "ok");
            }, function () { busy = false; });
          });
        }
        draw();
        K.on(root, "build", function () { K.go("bs_buildings"); });
        K.on(root, "info", function (el) { info(el.dataset.key); });
        K.on(root, "brew", function (el) {
          if (busy) return; busy = true;
          K.api.post("serums/brew/", { kind: el.dataset.key }, el).then(function (r) {
            busy = false; st = r.state; draw(); K.toast("رفت توی صف ساخت · " + pn(r.cost) + " دی‌ان‌ای", "ok");
          }, function () { busy = false; });
        });
        K.on(root, "use", function (el) {
          if (busy) return; busy = true;
          K.api.post("serums/use/", { kind: el.dataset.key }, el).then(function (r) {
            busy = false; st = r.state; draw(); K.toast("«" + r.label + "» · " + r.note, "ok"); if (K.sfx) K.sfx("serum");
          }, function () { busy = false; });
        });
        K.on(root, "where", function (el) {
          var k = st.kinds.filter(function (x) { return x.key === el.dataset.key; })[0];
          if (k) K.toast("«" + k.label + "» رو موقع استفاده انتخاب کن: توی " + k.moment + " دکمه‌ی سرم رو بزن.");
        });
        K.on(root, "unarm", function (el) {
          if (busy) return; busy = true;
          K.api.post("serums/unarm/", { kind: el.dataset.key }, el).then(function (r) {
            busy = false; st = r.state; draw(); K.toast("برگشت توی قفسه.", "ok");
          }, function () { busy = false; });
        });
        K.on(root, "notify", function (el) {
          if (busy) return; busy = true;
          K.api.post("serums/notify/", { on: !st.notify }, el).then(function (r) {
            busy = false; st = r.state; draw(); K.toast(st.notify ? "وقتی سرم‌ها آماده شد خبرت می‌کنم" : "اعلان خاموش شد", "ok");
          }, function () { busy = false; });
        });
        K.on(root, "qdel", function (el) {
          var k = st.kinds.filter(function (x) { return x.key === el.dataset.key; })[0];
          K.confirm({ title: "لغو سرم «" + k.label + "»؟", icon: "close", ok: "لغو کن", cancel: "نه",
            html: "<p>از صف ساخت حذف می‌شه و دی‌ان‌ای‌ش کامل برمی‌گرده.</p>" }).then(function (yes) {
            if (!yes || busy) return; busy = true;
            K.api.post("serums/remove/", { index: +el.dataset.i, kind: el.dataset.key }, el).then(function (r) {
              busy = false; st = r.state; draw(); K.toast("لغو شد · " + pn(r.refund) + " دی‌ان‌ای برگشت", "ok");
            }, function () { busy = false; });
          });
        });
        K.on(root, "clear", function (el) {
          K.confirm({ title: "حذف همه‌ی سرم‌ها؟", danger: true, icon: "close", ok: "همه رو حذف کن", cancel: "نه",
            html: "<p>سرم‌های در حال ساخت لغو می‌شن و دی‌ان‌ای‌شون برمی‌گرده؛ سرم‌های روی قفسه دور ریخته می‌شن (بدون برگشت دی‌ان‌ای).</p>" }).then(function (yes) {
            if (!yes || busy) return; busy = true;
            K.api.post("serums/clear/", {}, el).then(function (r) {
              busy = false; st = r.state; draw(); K.toast("همه حذف شد" + (r.refund ? " · " + pn(r.refund) + " دی‌ان‌ای برگشت" : ""), "ok");
            }, function () { busy = false; });
          });
        });
        function howMany(k, have, onGo) {
          var n = 1;
          var box = K.sheet('<div class="grab"></div><div class="pad sr-info"><img src="' + K.asset(k.img) + '" alt=""><div class="ttl" style="font-size:20px">دور ریختن «' + K.esc(k.label) + '»</div>' +
            '<p class="lead">روی قفسه: ' + K.n(have) + " · دی‌ان‌ای برنمی‌گرده</p>" +
            '<div class="row center" style="gap:12px;margin:12px 0"><button class="btn" data-step="-1">−</button><b class="num" data-n style="font-size:22px">1</b><button class="btn" data-step="1">+</button></div>' +
            '<button class="btn danger block" data-go="n">دور ریختن <span data-n>1</span> تا</button>' +
            '<button class="btn ghost block mt" data-go="all">همه (' + K.n(have) + ")</button></div>");
          box.addEventListener("click", function (ev) {
            var s = ev.target.closest("[data-step]"), g = ev.target.closest("[data-go]");
            if (s) { n = Math.max(1, Math.min(have, n + Number(s.dataset.step))); box.querySelectorAll("[data-n]").forEach(function (x) { x.textContent = n; }); }
            if (g) { K.closeSheet(); onGo(g.dataset.go === "all" ? have : n); }
          });
        }
        K.on(root, "discard", function (el) {
          var k = st.kinds.filter(function (x) { return x.key === el.dataset.key; })[0];
          if (k.stock > 1) return howMany(k, k.stock, function (n) {
            if (busy) return; busy = true;
            K.api.post("serums/discard/", { kind: k.key, count: n }, el).then(function (r) {
              busy = false; st = r.state; draw(); K.toast(pn(r.count) + " تا دور ریخته شد.", "ok");
            }, function () { busy = false; });
          });
          K.confirm({ title: "یه «" + k.label + "» دور ریخته بشه؟", danger: true, icon: "close", ok: "دور بریز", cancel: "نه",
            html: "<p>دی‌ان‌ای‌ی ساختش برنمی‌گرده؛ فقط یه جا روی قفسه باز می‌شه.</p>" }).then(function (yes) {
            if (!yes || busy) return; busy = true;
            K.api.post("serums/discard/", { kind: el.dataset.key }, el).then(function (r) {
              busy = false; st = r.state; draw(); K.toast("دور ریخته شد.", "ok");
            }, function () { busy = false; });
          });
        });
        K.on(root, "finish", function (el) {
          var f = st.finish; if (!f) return;
          K.confirm({ title: "تموم کردن ساخت با الماس", icon: "bolt", ok: K.n(f.cost) + " الماس", cancel: "نه",
            html: "<p>هر " + K.n(f.count) + " سرم با هم همین الان آماده می‌شن و می‌رن روی قفسه.</p>" }).then(function (yes) {
            if (!yes || busy) return; busy = true;
            K.api.post("serums/finish/", { price: f.cost }, el).then(function (r) {
              busy = false; st = r.state; draw(); K.haptic("ok"); K.toast(K.n(r.count) + " سرم آماده شد · " + K.n(r.cost) + " الماس", "ok");
            }, function () { busy = false; });
          });
        });
        K.on(root, "cancel", function (el) {
          if (busy) return; busy = true;
          K.api.post("serums/cancel/", {}, el).then(function (r) { busy = false; st = r.state; draw(); K.toast("لغو شد · " + pn(r.refund) + " دی‌ان‌ای برگشت", "ok"); },
            function () { busy = false; });
        });
      });
    }
  });

  /* «سر بزنگاه»: the serum toggle on an action screen (arena attack, hunt card, boss). A serum is
     never spent unless the player picks it here; a second tap puts it back on the shelf. */
  K.serumRow = function (m) {
    if (!m) return "";
    if (m.locked) {
      return '<button class="panel sr-moment" data-act="serum-lock" data-kind="' + m.kind + '" data-reason="' + K.esc(m.lock_reason || "") + '">' +
        '<img src="' + K.asset(m.img) + '" alt=""><span class="grow"><b>🔒 سرم ' + K.esc(m.label) + " قفله</b>" +
        "<small>" + K.esc(m.lock_reason || "") + "</small></span></button>";
    }
    var note = m.on ? "دوباره بزن تا برگرده توی قفسه · فقط یه ضربه"
      : K.n(m.stock) + " عدد داری · فقط اگه انتخابش کنی خرج می‌شه";
    return '<button class="panel sr-moment' + (m.on ? " on" : "") + '" data-act="serum" data-kind="' + m.kind + '">' +
      '<img src="' + K.asset(m.img) + '" alt=""><span class="grow"><b>' + (m.on ? "سرم " + K.esc(m.label) + " انتخاب شد" : "استفاده از سرم " + K.esc(m.label)) + "</b>" +
      "<small>" + K.esc(m.effect) + " · " + note + "</small></span>" +
      '<span class="sr-sw' + (m.on ? " on" : "") + '"><i></i></span></button>';
  };
  /* Toggle it; resolves with the fresh {serum} (callers redraw their card). */
  K.serumToggle = function (el, extra) {
    var kind = el.dataset.kind;
    var body = Object.assign({ kind: kind }, extra || {});
    return K.api.post("serums/toggle/", body, el).then(function (r) {
      K.invalidate("serums/"); K.haptic(r.serum && r.serum.on ? "ok" : "");
      K.toast(r.serum && r.serum.on ? "سرم «" + r.serum.label + "» انتخاب شد." : "سرم برگشت توی قفسه.", "ok");
      return r;
    });
  };

  K.screen("bp_home", {
    title: "انبار", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("serums/backpack/").then(function (d) {
        function draw() {
          var html = '<div class="banner sr-ban" style="background-image:url(\'' + K.asset("img/hub_backpack.jpg") + '\')"><div><div class="ttl">انبار</div>' +
            '<div class="sm">جعبه‌ها، بلیت اساطیری دلخواه، کارت سرعت، سرم و مُهر کیمیاگری — تا بازشون کنی اینجا می‌مونن.</div></div></div>';
          if (d.offer_chests) html += '<div class="h2">' + K.ic("gift") + 'جعبه‌های بسته‌ی خریدنی</div><div class="panel info"><span class="ic t-gold">' + K.ic("chest") +
            "</span><div class='grow'><b>" + K.n(d.offer_chests) + ' جعبه‌ی بازنشده</b><small class="muted">از بسته‌ای که خریدی</small></div><button class="btn sm gold" data-act="offer">باز کن</button></div>';
          if (d.pass_chests) html += '<div class="h2">' + K.ic("crown") + 'جعبه‌های مسیر سلطنتی</div><div class="panel info"><span class="ic t-gold">' + K.ic("chest") +
            "</span><div class='grow'><b>" + K.n(d.pass_chests) + ' جعبه‌ی بازنشده</b><small class="muted">جایزه‌ی پاس فصلی</small></div><button class="btn sm gold" data-act="passbox">باز کن</button></div>';
          if (d.mythic_picks) html += '<div class="h2">' + K.ic("spark") + 'اساطیری دلخواه</div><div class="panel info"><span class="ic t-mythic">' + K.ic("spark") +
            "</span><div class='grow'><b>" + K.n(d.mythic_picks) + ' بلیت باقی</b><small class="muted">گونه رو خودت انتخاب کن</small></div><button class="btn sm" data-act="pick">انتخاب</button></div>';
          if (!d.boss_chests && !d.cup_chests && !d.war_chests && !d.offer_chests && !d.pass_chests && !d.mythic_picks) html += '<div class="h2">' + K.ic("chest") + 'جعبه‌های جایزه</div><p class="note">چیزی برای باز کردن نداری.</p>';
          if (d.boss_chests) html += '<div class="h2">' + K.ic("skull") + 'جعبه‌های غول</div><div class="panel info"><span class="ic t-mythic">' + K.ic("chest") +
            "</span><div class='grow'><b>" + K.n(d.boss_chests) + ' جعبه‌ی بازنشده</b><small class="muted">از نبرد با غول سرگردان</small></div><button class="btn sm gold" data-act="boss">باز کن</button></div>';
          if (d.cup_chests) html += '<div class="h2">' + K.ic("trophy") + 'جعبه‌های جام</div><button class="panel info" data-act="cup"><span class="ic t-coin">' + K.ic("chest") +
            "</span><div class='grow'><b>" + K.n(d.cup_chests) + ' جعبه‌ی بازنشده</b><small class="muted">جایزه‌ی جام آخر هفته</small></div>' + K.ic("chevron") + "</button>";
          if (d.war_chests) html += '<div class="h2">' + K.ic("swords") + 'جعبه‌های جنگ اتحاد</div><div class="panel info"><span class="ic t-accent">' + K.ic("chest") +
            "</span><div class='grow'><b>" + K.n(d.war_chests) + ' جعبه‌ی بازنشده</b><small class="muted">جایزه‌ی جنگ یک‌روزه</small></div><button class="btn sm gold" data-act="war">باز کن</button></div>';
          html += '<div class="h2">' + K.ic("hourglass") + "کارت‌های سرعت</div>" + (d.speedups.length
            ? '<div class="bp-chips">' + d.speedups.map(function (s) { return '<span class="bp-chip">' + K.ic("hourglass") + K.n(s.minutes) + " دقیقه <b>×" + K.n(s.count) + "</b></span>"; }).join("") +
              '</div><p class="note">کارت سرعت رو موقع ارتقای ساختمون‌ها مصرف می‌کنی.</p>'
            : '<p class="note">کارت سرعتی نداری.</p>');
          html += '<div class="h2">' + K.ic("vial") + "سرم‌ها</div>" + (d.serums.length
            ? '<button class="panel pad bp-serums" data-act="lab">' + d.serums.map(function (s) { return '<span class="bp-s"><img src="' + K.asset(s.img) + '" alt=""><b class="num">×' + K.n(s.count) + "</b><small>" + K.esc(s.label) + "</small></span>"; }).join("") + "</button>"
            : '<p class="note">سرمی نداری. توی «آزمایشگاه سرم» بساز.</p>');
          html += '<div class="h2">' + K.ic("flask") + "مُهر کیمیاگری</div>" + ((d.alchemy && d.alchemy.length)
            ? '<button class="panel pad bp-serums" data-act="alchemy">' + d.alchemy.map(function (a) {
                return '<span class="bp-s"><b class="num">×' + K.n(a.count) + "</b><small>" + K.esc(a.label) + "</small></span>";
              }).join("") + "</button>"
            : '<p class="note">مُهری نداری. از باکس حماسی و افسانه‌ای یا جعبه‌ی جادویی و امگا می‌آد.</p>');
          root.innerHTML = html;
        }
        draw();
        K.on(root, "boss", function (el) {
          K.api.post("worldboss/open/", {}, el).then(function (o) {
            var opened = o.opened || {};
            d.boss_chests = o.unopened || 0; draw();
            K.reward({ title: Number(opened.count || 0).toLocaleString("en-US") + " جعبه باز شد!", icon: "chest", coins: opened.coins, dna: opened.dna, diamonds: opened.diamonds, dust: opened.dust, shards: opened.shards,
                       creatures: opened.creatures, text: (opened.lines || []).join(" · "), button: "عالیه" });
          }).catch(function () { ctx.reload(); });
        });
        K.on(root, "cup", function () { K.go("tr_home"); });
        K.on(root, "offer", openBoxes("offer"));
        K.on(root, "passbox", openBoxes("pass"));
        function openBoxes(source) { return function (el) {
          K.api.post("serums/backpack/open/", { source: source }, el).then(function (o) {
            if (source === "pass") d.pass_chests = o.unopened; else d.offer_chests = o.unopened;
            if (o.mythic_picks != null) d.mythic_picks = o.mythic_picks;
            draw();
            return K.reward({ title: Number(o.count).toLocaleString("en-US") + " جعبه باز شد!", icon: "chest", coins: o.coins, dna: o.dna, diamonds: o.diamonds, dust: o.dust, shards: o.shards,
                       creatures: o.creatures, text: o.lines.join(" · "),
                       button: o.mythic_picks ? "انتخاب اساطیری" : "عالیه" }).then(function () {
              if (o.mythic_picks) K.go("cp_pick");
            });
          }).catch(function () {});
        }; }
        K.on(root, "pick", function () { K.go("cp_pick"); });
        K.on(root, "war", function (el) {
          K.api.post("social/alliance/war/open/", {}, el).then(function (o) {
            d.war_chests = o.unopened; draw();
            K.reward({ title: Number(o.count).toLocaleString("en-US") + " جعبه باز شد!", icon: "chest", coins: o.coins, dna: o.dna, diamonds: o.diamonds, dust: o.dust, shards: o.shards,
                       creatures: o.creatures, text: o.lines.join(" · "), button: "عالیه" });
          }).catch(function () {});
        });
        K.on(root, "lab", function () { K.go("sr_lab"); });
        K.on(root, "alchemy", function () { K.go("mk_market"); });
      });
    }
  });

  K.screen("cp_pick", {
    title: "اساطیری دلخواه", tab: "base",
    render: function (root, params, ctx) {
      var el = params.element || "", page = Number(params.page || 0);
      var q = "creature_pick/?page=" + page + (el ? "&element=" + encodeURIComponent(el) : "");
      return K.api.get(q).then(function (d) {
        if (!d.left) {
          root.innerHTML = K.state("spark", "بلیت نداری", "اگه خریدی، از انبار چک کن.") +
            '<div class="btns mt"><button class="btn" data-act="bp">' + K.ic("box") + "انبار</button></div>";
          K.on(root, "bp", function () { K.go("bp_home"); });
          return;
        }
        var html = '<div class="banner sr-ban" style="background-image:url(\'' + K.asset("img/hub_fusion.jpg") + '\')"><div><div class="ttl">اساطیری دلخواه</div>' +
          '<div class="sm">' + K.n(d.left) + " بلیت باقی — گونه رو انتخاب کن</div></div></div>";
        html += '<div class="chips">';
        html += '<button class="chip' + (!el ? " on" : "") + '" data-act="el" data-el="">همه</button>';
        (d.elements || []).forEach(function (e) {
          html += '<button class="chip' + (el === e.key ? " on" : "") + '" data-act="el" data-el="' + e.key + '">' + K.esc(e.label) + "</button>";
        });
        html += '</div><div class="list mt">';
        (d.items || []).forEach(function (it) {
          html += '<button class="panel pad flex" data-act="go" data-idx="' + it.idx + '"><span class="grow"><b>' + K.esc(it.name) +
            '</b><small class="muted">' + K.esc(it.element_label) + "</small></span>" + K.ic("chevron") + "</button>";
        });
        html += "</div>";
        if (d.pages > 1) {
          html += '<div class="btns mt">';
          if (d.page > 0) html += '<button class="btn" data-act="pg" data-p="' + (d.page - 1) + '">‹ قبل</button>';
          if (d.page + 1 < d.pages) html += '<button class="btn" data-act="pg" data-p="' + (d.page + 1) + '">بعد ›</button>';
          html += "</div>";
        }
        html += '<div class="btns mt"><button class="btn ghost" data-act="bp">' + K.ic("box") + "انبار</button></div>";
        root.innerHTML = html;
        K.on(root, "el", function (btn) { K.go("cp_pick", { element: btn.dataset.el || "", page: 0 }); });
        K.on(root, "pg", function (btn) { K.go("cp_pick", { element: el, page: Number(btn.dataset.p || 0) }); });
        K.on(root, "bp", function () { K.go("bp_home"); });
        K.on(root, "go", function (btn) {
          K.api.post("creature_pick/redeem/", { idx: Number(btn.dataset.idx) }, btn).then(function (r) {
            K.haptic("ok");
            return K.reward({
              title: r.name + " اضافه شد", icon: "spark", creatures: r.creature ? [r.creature] : [],
              button: r.left ? "یکی دیگه" : "انبار",
            }).then(function () { if (r.left) ctx.reload(); else K.go("bp_home"); });
          }).catch(function () {});
        });
      });
    }
  });
})(window.K);
