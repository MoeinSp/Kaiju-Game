/* «خرید الماس و طلا» — the real-money store (api/shop.py paid/ → game/purchase.py).
   Owner packs, ready-made packages (diamonds / gold / دی‌ان‌ای, priced by the owner's per-unit prices),
   VIP and a custom amount. Paying is the bot's card-to-card flow: an order shows the card here,
   the bot sends it to the chat too, and the receipt photo is sent in the bot chat for approval. */
(function (K) {
  "use strict";
  var RES = { diamonds: ["الماس", "diamond", "t-diamond"], coins: ["طلا", "coin", "t-coin"], dna: ["دی‌ان‌ای", "dna", "t-dna"] };
  function toman(n) { return K.n(n) + " <small>تومان</small>"; }
  function pn(n) { return Number(n || 0).toLocaleString("en-US"); }

  K.hub("more", { id: "buy", title: "خرید", sub: "پک ویژه، طلا، الماس، VIP", icon: "gem",
                  color: "var(--diamond)", go: "sh_buy", order: 1, art: "buy" });

  function openBot(bot) {
    if (!bot) { K.toast("یوزرنیم ربات پیدا نشد", "bad"); return; }
    var url = "https://t.me/" + String(bot).replace(/^@/, "");
    try { if (K.tg && K.tg.openTelegramLink) { K.tg.openTelegramLink(url); return; } } catch (e) {}
    window.open(url, "_blank");
  }

  /* «کد تخفیف» on the open order: hidden while no code is running (game/discounts.py) */
  function codeRow(p) {
    if (p.code) return '<div class="st-code on">' + K.ic("check") + '<span class="grow">کد <b class="num" dir="ltr">' + K.esc(p.code) + "</b> · " + toman(p.off) + ' تخفیف</span><button class="btn sm ghost" data-codeoff>بردار</button></div>';
    if (!p.codes) return "";
    return '<button class="st-codeq" data-codeopen>' + K.ic("gift") + 'کد تخفیف داری؟</button><form class="st-code" data-codeform hidden>' +
      '<input class="input num" name="code" dir="ltr" maxlength="32" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="کد تخفیف" aria-label="کد تخفیف">' +
      '<button class="btn primary sm" type="submit">اعمال</button></form>';
  }

  /* Pay sheet: gateway first (default), card-to-card second.
     Store credit only appears when balance > 0 (and pay-with-credit when it covers price). */
  /* The bank's page opens outside the app (on some phones only after a second tap), so the app says what
     to do and keeps looking until the money is here. onPaid (or onCancel) then refreshes the screen. */
  function waitPay(p, url, onCancel, onPaid) {
    var asking = false, t0 = Date.now();
    function step(n, html) { return '<div class="st-step"><span class="st-no">' + n + '</span><div class="grow">' + html + "</div></div>"; }
    var box = K.sheet('<div class="grab"></div><div class="pad st-pay st-wait"><i class="st-spin" aria-hidden="true"></i><div class="ttl">منتظر پرداختت هستیم</div>' +
      '<p class="muted sm">' + K.esc(p.summary) + " · " + toman(p.price) + "</p>" +
      step(1, "صفحه‌ی بانک باز نشد؟ دکمه‌ی پایین رو بزن.") + step(2, "پرداخت کن و <b>برگرد همین‌جا</b>؛ خودش به‌روز می‌شه.") +
      (p.bot ? step(3, "نتیجه توی چت ربات هم میاد؛ از اونجا هم می‌تونی ادامه بدی.") : "") +
      '<button class="btn primary block lg mt" data-openpay>' + K.ic("gem") + "باز کردن صفحه‌ی پرداخت</button>" +
      '<button class="btn block mt" data-paid>' + K.ic("check") + "پرداخت کردم</button>" +
      '<div class="btns mt">' + (p.bot ? '<button class="btn ghost" data-bot>' + K.ic("send") + "ادامه از ربات</button>" : "") + '<button class="btn ghost" data-back>روش‌های دیگه</button></div></div>');
    function here() { return box.isConnected && K.sheetOpen(); }
    function stop() { clearInterval(timer); document.removeEventListener("visibilitychange", look); }
    function look(ev, tapped) {
      if (!here() || Date.now() - t0 > 20 * 60000) { stop(); return; }
      if (asking || document.hidden) return;
      asking = true; K.invalidate("shop/paid/status/");
      K.api.get("shop/paid/status/?id=" + p.id).then(function (r) {
        asking = false; if (!here()) return;
        if (r.paid) { stop(); K.closeSheet(); K.haptic("ok"); K.toast("پرداختت رسید", "ok"); K.refreshMe(true).catch(function () {}); if (onPaid || onCancel) (onPaid || onCancel)(); }
        else if (tapped) K.toast("هنوز نرسیده؛ اگه پرداخت کردی، چند ثانیه دیگه خودش میاد.", "ok");
      }, function () { asking = false; });
    }
    var timer = setInterval(look, 4000);
    document.addEventListener("visibilitychange", look);
    box.addEventListener("click", function (ev) {
      if (ev.target.closest("[data-openpay]")) openPay(url);
      else if (ev.target.closest("[data-paid]")) look(null, true);
      else if (ev.target.closest("[data-bot]")) openBot(p.bot);
      else if (ev.target.closest("[data-back]")) { stop(); paySheet(p, onCancel, onPaid); }
    });
  }
  function openPay(url) {
    try { if (K.tg && K.tg.openLink) { K.tg.openLink(url); return; } } catch (e) {}
    window.open(url, "_blank");
  }

  function paySheet(p, onCancel, onPaid) {
    if (!p || (!p.card && !p.zibal && !p.can_pay_credit)) {
      K.toast((p && p.error) || "پرداخت آماده نیست — دوباره امتحان کن", "bad");
      return;
    }
    var methods = "";
    if (p.can_pay_credit) {
      methods += '<button class="btn primary block lg mt" data-credit>' + K.ic("gem") +
        "پرداخت از کیف پول</button>" +
        '<div class="sm muted" style="margin-top:6px;text-align:center">از موجودی کیف پولت کم می‌شه</div>';
    }
    if (p.zibal) {
      methods += '<button class="btn ' + (p.can_pay_credit ? "ghost" : "primary") + ' block ' +
        (p.can_pay_credit ? "mt" : "lg mt") + '" data-zibal>' + K.ic("gem") +
        "درگاه بانکی آنلاین" + (p.can_pay_credit ? "" : " (پیشنهادی)") + "</button>" +
        '<div class="sm muted" style="margin-top:6px;text-align:center">همه‌ی کارت‌های شتاب · شارژ خودکار بعد از پرداخت</div>';
    }
    if (p.card) {
      methods += '<button class="btn ' + ((p.zibal || p.can_pay_credit) ? "ghost" : "primary") + ' block ' +
        ((p.zibal || p.can_pay_credit) ? "mt" : "lg mt") +
        '" data-showcard>' + K.ic("doc") + "کارت‌به‌کارت</button>";
      methods += '<div class="st-cardbox" data-cardbox' + ((p.zibal || p.can_pay_credit) ? " hidden" : "") + ' style="margin-top:12px">' +
        '<div class="st-step"><span class="st-no">۱</span><div class="grow">مبلغ رو به این کارت واریز کن:' +
        '<button class="st-card" data-copy="' + K.esc(p.card) + '"><span class="num">' + K.esc(p.card) +
        '</span><span class="st-copy">' + K.ic("doc") + "کپی</span></button>" +
        (p.holder ? '<div class="sm muted">به نام: <b>' + K.esc(p.holder) + "</b></div>" : "") +
        "</div></div>" +
        '<div class="st-step"><span class="st-no">۲</span><div class="grow">عکس رسید رو توی <b>چت همین ربات</b> بفرست.' +
        '<div class="sm muted">رسید رو تا ' + K.n(p.hours) + " ساعت بفرست.</div></div></div>" +
        '<div class="st-step"><span class="st-no">۳</span><div class="grow">' + (p.topup ? "بعد از تأیید پشتیبانی، کیف پولت شارژ می‌شه." : "بعد از تأیید پشتیبانی، موجودی اضافه می‌شه.") + "</div></div>" +
        (p.bot ? '<button class="btn primary block mt" data-bot>' + K.ic("send") + "ارسال رسید در ربات</button>" : "") +
        "</div>";
    }
    var creditLine = (p.store_credit > 0)
      ? '<div class="sm muted" style="margin-top:8px;text-align:center">کیف پول: <b>' + toman(p.store_credit) + "</b></div>"
      : "";
    var box = K.sheet('<div class="grab"></div><div class="pad st-pay">' +
      '<div class="ttl" style="font-size:20px">پرداخت سفارش</div>' +
      '<div class="panel pad st-order"><span class="muted sm">سفارش تو</span><b>' + K.esc(p.summary) +
      '</b><span class="st-sum">' + (p.code ? '<s class="muted">' + pn(p.price + p.off) + "</s> " : "") + toman(p.price) + "</span></div>" +
      codeRow(p) +
      creditLine +
      '<div class="sm muted" style="margin:10px 0 4px">روش پرداخت رو انتخاب کن:</div>' +
      methods +
      '<button class="btn ghost block mt t-bad" data-cancel>' + K.ic("close") + "لغو سفارش</button></div>");
    function sendCode(code) {
      if (box.dataset.busy) return;
      box.dataset.busy = 1;
      K.api.post("shop/paid/code/", { id: p.id, code: code }, box.querySelector("[data-codeform] button") || box).then(function (n) {
        delete box.dataset.busy;
        K.haptic("ok"); K.toast(n.code ? "کد تخفیف اعمال شد" : "کد برداشته شد", "ok");
        K.closeSheet(); paySheet(n, onCancel, onPaid);
      }, function () { delete box.dataset.busy; });
    }
    var form = box.querySelector("[data-codeform]");
    if (form) form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var v = form.elements.code.value.trim();
      if (v) sendCode(v); else form.elements.code.focus();
    });
    box.addEventListener("click", function (ev) {
      if (ev.target.closest("[data-codeopen]")) { ev.target.closest("[data-codeopen]").hidden = true; form.hidden = false; form.elements.code.focus(); return; }
      if (ev.target.closest("[data-codeoff]")) { sendCode(""); return; }
      var c = ev.target.closest("[data-copy]");
      if (c) {
        var done = function () { K.toast("شماره کارت کپی شد", "ok"); };
        try { navigator.clipboard.writeText(c.dataset.copy).then(done, done); } catch (e) { done(); }
        return;
      }
      if (ev.target.closest("[data-showcard]")) {
        var cardbox = box.querySelector("[data-cardbox]");
        if (cardbox) cardbox.hidden = !cardbox.hidden;
        return;
      }
      if (ev.target.closest("[data-credit]")) {
        var cr = ev.target.closest("[data-credit]");
        if (cr.disabled) return;
        cr.disabled = true;
        K.api.post("shop/paid/credit/", { id: p.id }, box).then(function (r) {
          cr.disabled = false;
          if (!r || !r.ok) { K.toast("پرداخت از کیف پول نشد", "bad"); return; }
          K.closeSheet();
          K.toast("از کیف پول پرداخت شد", "ok");
          if (onPaid || onCancel) (onPaid || onCancel)();
        }, function () { cr.disabled = false; });
        return;
      }
      if (ev.target.closest("[data-zibal]")) {
        var zb = ev.target.closest("[data-zibal]");
        if (zb.disabled) return;
        zb.disabled = true;
        K.api.post("shop/paid/zibal/", { id: p.id }, box).then(function (r) {
          zb.disabled = false;
          if (!r || !r.url) { K.toast("لینک درگاه نیومد", "bad"); return; }
          openPay(r.url);
          waitPay(p, r.url, onCancel, onPaid);
        }, function () { zb.disabled = false; });
        return;
      }
      if (ev.target.closest("[data-bot]")) { openBot(p.bot); return; }
      if (ev.target.closest("[data-cancel]")) {
        K.confirm({ title: "لغو سفارش؟", danger: true, ok: "آره، لغو کن", cancel: "نه",
          text: "سفارش حذف می‌شه و باید دوباره ثبتش کنی." }).then(function (yes) {
          if (!yes) return;
          K.api.post("shop/paid/cancel/", {}, box).then(function () {
            K.closeSheet();
            K.toast("سفارش لغو شد", "ok");
            if (onCancel) onCancel();
          });
        });
      }
    });
  }
  K.paySheet = paySheet;

  K.screen("sh_buy", {
    title: "خرید", tab: "more",
    render: function (root, params, ctx) {
      var busy = false, tab = "diamonds", custom = { coins: 0, dna: 0, diamonds: 0 }, d, resetAt = 0, reloading = false;

      /* The daily / weekly deals change at their reset. A store left open over midnight kept
         yesterday's «خریداری شده» (a disabled card), so it reloads once the reset has passed. */
      function armReset() {
        var all = [].concat((d.deals && d.deals.weekly) || [], (d.deals && d.deals.daily) || []);
        resetAt = all.length ? Date.now() + (Math.min.apply(null, all.map(function (o) { return Math.max(0, +o.ends_in || 0); })) + 2) * 1000 : 0;
      }
      function checkReset() {
        if (!resetAt || reloading || !ctx.alive() || document.hidden || Date.now() < resetAt) return;
        reloading = true;
        resetAt = Date.now() + 30000;   // if this load fails, try again in 30 seconds
        K.invalidate("shop/paid/");
        K.api.get("shop/paid/").then(function (n) { reloading = false; d = n; armReset(); if (ctx.alive()) draw(); },
          function () { reloading = false; });
      }

      function card(img, name, amount, price, act, extra) {
        return '<button class="st-item" data-act="' + act + '"' + extra + ">" +
          '<span class="st-art"><img src="' + K.asset(img) + '" alt="" loading="lazy"></span>' +
          '<span class="st-name">' + K.esc(name) + "</span>" + amount +
          '<span class="st-price">' + toman(price) + "</span></button>";
      }
      function fmtLeft(sec) {
        sec = Math.max(0, Math.round(+sec || 0));
        var d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
        function p(n) { return (n < 10 ? "0" : "") + n; }
        return d ? (d + " روز و " + p(h) + ":" + p(m)) : (p(h) + ":" + p(m) + ":" + p(s));
      }
      function dealCard(o, kick) {
        var bought = !!o.purchased, waiting = +o.waiting > 0, sold = !!(o.sold_out || bought || waiting);
        var status = bought ? "خریداری شده ✅" : (waiting ? "در انتظار تأیید ⏳" : (sold ? "سقف این دوره پر شد" : null));
        var endAt = o.ends_in != null ? (Date.now() + Math.max(0, +o.ends_in) * 1000) : null;
        return '<button class="st-offer' + (sold ? " out" : "") + (bought ? " bought" : "") + '" data-act="deal" data-id="' + o.id + '"' + (sold ? " disabled" : "") + ">" +
          '<img src="' + K.asset(o.art) + '" alt="">' +
          (bought ? '<span class="st-ribbon ok">خریداری شده</span>' : (waiting ? '<span class="st-ribbon wait">در انتظار</span>' : (o.discount ? '<span class="st-ribbon">-' + K.n(o.discount) + "٪</span>" : ""))) +
          '<span class="st-obody"><small class="of-kick">' + K.ic("flame") + K.esc(kick) + "</small>" +
          "<b>" + K.esc(o.title) + '</b><span class="sm muted st-gets">' + K.esc(o.gets || "") + "</span>" +
          (endAt ? '<span class="st-otime">' + K.ic("clock") + "ریست تا <span class=\"num\" data-oend=\"" + endAt + "\">" + fmtLeft(o.ends_in) + "</span></span>" : "") +
          (status ? '<span class="sm ' + (bought ? "t-good" : "muted") + '">' + status + "</span>" :
            (o.left != null ? '<span class="sm muted">باقی‌مونده: ' + K.n(o.left) + "</span>" : "")) +
          '<span class="st-oprice">' + (o.discount ? '<s class="muted">' + K.n(o.original) + "</s> " : "") + toman(o.price) +
          "</span></span></button>";
      }
      function dealsHtml() {
        var deals = d.deals || {}, html = "";
        var weekly = deals.weekly || [], daily = deals.daily || [];
        if (weekly.length) {
          html += '<div class="h2">' + K.ic("calendar") + "افر هفتگی</div>" +
            '<div class="st-offers">' +
            weekly.map(function (o) { return dealCard(o, "افر هفتگی"); }).join("") + "</div>";
        }
        if (daily.length) {
          html += '<div class="h2">' + K.ic("flame") + "افر روزانه</div>" +
            '<div class="st-offers">' +
            daily.map(function (o) { return dealCard(o, "افر روزانه"); }).join("") + "</div>";
        }
        return html;
      }
      function offersHtml() {
        var list = d.offers || [];
        if (!list.length) return "";
        if (K.offers) K.offers.set(list);
        return '<div class="h2">' + K.ic("spark") + "افرای ویژه</div>" +
          '<div class="st-offers">' + list.map(function (o) {
            var left = o.max ? Math.max(0, o.max - (o.bought || 0)) : null;
            var sold = left === 0;
            var endAt = o.ends_in != null ? (Date.now() + Math.max(0, +o.ends_in) * 1000) : null;
            return '<button class="st-offer' + (sold ? " out" : "") + '" data-act="offer" data-id="' + o.id + '"' + (sold ? " disabled" : "") + ">" +
              '<img src="' + K.asset(o.art) + '" alt="">' +
              (sold ? '<span class="st-ribbon ok">خریداری شده</span>' : (o.discount ? '<span class="st-ribbon">-' + K.n(o.discount) + "٪</span>" : "")) +
              '<span class="st-obody"><small class="of-kick">' + K.ic("flame") + "پیشنهاد ویژه</small>" +
              "<b>" + K.esc(o.title) + '</b><span class="sm muted st-gets">' + K.esc(o.gets || "") + "</span>" +
              (endAt ? '<span class="st-otime">' + K.ic("clock") + "تموم تا <span class=\"num\" data-oend=\"" + endAt + "\">" + fmtLeft(o.ends_in) + "</span></span>" : "") +
              (sold ? '<span class="sm t-good">سقفت پر شد ✅</span>' : (left != null ? '<span class="sm muted">باقی‌مونده: ' + K.n(left) + "</span>" : "")) +
              '<span class="st-oprice">' + (K.offers ? K.offers.price(o, true) : toman(o.price_toman || 0)) + "</span></span></button>";
          }).join("") + "</div>";
      }
      function packsHtml() {
        if (!d.packs.length) return "";
        return '<div class="h2">' + K.ic("gift") + "پک‌های ویژه</div>" + '<div class="st-grid">' + d.packs.map(function (p) {
          var badge = p.discount ? '<span class="st-ribbon">' + K.n(p.discount) + "٪ تخفیف</span>" : "";
          var amt = '<span class="st-amt">' + K.amounts({ coins: p.coins, dna: p.dna, diamonds: p.diamonds }, "<br>") + "</span>";
          var price = (p.discount ? '<s class="muted">' + K.n(p.original) + "</s> " : "") + "";
          return card(p.img, p.title, badge + amt, p.price, "pack", ' data-id="' + p.id + '"').replace('<span class="st-price">', '<span class="st-price">' + price);
        }).join("") + "</div>";
      }
      function presetsHtml() {
        var kinds = Object.keys(RES).filter(function (r) { return d.presets.some(function (x) { return x.res === r; }); });
        if (!kinds.length) return "";
        if (kinds.indexOf(tab) < 0) tab = kinds[0];
        return '<div class="h2">' + K.ic("cart") + "بسته‌ها</div>" +
          '<div class="seg st-tabs">' + kinds.map(function (r) {
            return '<button class="' + (r === tab ? "on" : "") + '" data-act="tab" data-res="' + r + '">' + K.ic(RES[r][1]) + RES[r][0] + "</button>";
          }).join("") + "</div>" +
          '<div class="st-grid">' + d.presets.filter(function (x) { return x.res === tab; }).map(function (x) {
            var strike = (x.discount && x.list_price > x.price)
              ? '<s class="muted">' + K.n(x.list_price) + "</s> " : "";
            return card(x.img, x.name, '<span class="st-amt ' + RES[x.res][2] + '">' + K.ic(RES[x.res][1]) + " " + K.n(x.amount) + "</span>", x.price, "preset",
              ' data-res="' + x.res + '" data-amount="' + x.amount + '"').replace('<span class="st-price">', '<span class="st-price">' + strike);
          }).join("") + "</div>";
      }
      function vipHtml() {
        var v = d.vip;
        return '<div class="h2">' + K.ic("crown") + "اشتراک VIP</div>" +
          (v.active ? '<div class="callout good mb">' + K.ic("crown") + "<div>اشتراک فعال: <b>" + K.esc(v.tier_name) + "</b> · " + K.n(v.days_left) + " روز مونده. " + (v.upgrade ? "برای طلایی، ارزش روزهای مونده‌ی نقره‌ای از قیمت کم می‌شه." : "با تمدید، 30 روز بهش اضافه می‌شه.") + "</div></div>" : "") +
          '<div class="st-vips">' + v.tiers.map(function (t) {
            var up = t.key === "gold" ? v.upgrade : null;
            return '<div class="panel st-vip k-' + K.esc(t.key) + '"><img src="' + K.asset("img/vip_" + t.key + ".jpg") + '" alt="">' +
              '<div class="st-vip-b"><b>' + K.esc(t.name) + '</b><span class="sm muted">' + K.n(t.days) + " روزه</span>" +
              '<ul>' + t.perks.slice(0, 4).map(function (p) { return "<li>" + K.ic("check") + K.esc(p) + "</li>"; }).join("") + "</ul>" +
              (t.perks.length > 4 ? '<button class="linkbtn sm" data-act="perks" data-tier="' + t.key + '">همه‌ی ' + K.n(t.perks.length) + " امتیاز</button>" : "") +
              '<button class="btn gold block" data-act="vip" data-tier="' + t.key + '">' +
              (up ? "ارتقا · " + toman(up.price) : (t.discount ? '<s class="muted">' + K.n(t.list_price) + "</s> " : "") + toman(t.price_toman)) + "</button></div></div>";
          }).join("") + "</div>";
      }
      function customHtml() {
        if (!d.custom) return "";
        var sellable = Object.keys(RES).filter(function (r) { return d.prices[r] > 0; });
        var listTotal = Math.round(sellable.reduce(function (s, r) { return s + custom[r] * d.prices[r]; }, 0));
        var pct = (d.sale && d.sale.percent) ? d.sale.percent : 0;
        var total = pct ? Math.max(0, Math.round(listTotal * (100 - pct) / 100 / 1000) * 1000) : listTotal;
        return '<div class="h2">' + K.ic("sliders") + "مقدار دلخواه</div>" + '<div class="panel pad st-custom">' +
          sellable.map(function (r) {
            var step = d.steps[r];
            return '<div class="st-row"><span class="' + RES[r][2] + ' b">' + K.ic(RES[r][1]) + RES[r][0] + "</span>" +
              '<button class="btn sm" data-act="dec" data-res="' + r + '">' + K.ic("minus") + "</button>" +
              '<span class="num st-val">' + K.n(custom[r]) + "</span>" +
              '<button class="btn sm" data-act="inc" data-res="' + r + '">' + K.ic("plus") + "</button></div>" +
              '<div class="sm muted st-rate">هر ' + K.n(step) + " " + RES[r][0] + " = " + K.n(Math.round(step * d.prices[r])) + " تومان</div>";
          }).join("") +
          '<div class="st-total"><span class="muted">مبلغ</span><b>' +
          (pct && listTotal > total ? '<s class="muted">' + K.n(listTotal) + "</s> " : "") +
          toman(total) + "</b></div>" +
          (d.min && total > 0 && total < d.min ? '<p class="note">حداقل خرید ' + K.n(d.min) + " تومانه؛ کمی بیشتر انتخاب کن.</p>" : "") +
          '<button class="btn primary block" data-act="custom"' + (total > 0 && total >= (d.min || 0) ? "" : " disabled") + ">ثبت سفارش</button></div>";
      }
      function saleBanner() {
        if (!d.sale || !d.sale.percent) return "";
        var reason = d.sale.reason ? ("به مناسبت «" + K.esc(d.sale.reason) + "» · ") : "";
        return '<div class="callout gold mb">' + K.ic("flame") + "<div><b>" + reason +
          K.n(d.sale.percent) + "٪ تخفیف همگانی روی همهٔ خریدهای تومانی</b>" +
          (d.sale.ends_in != null ? '<div class="sm muted">تا ' + K.n(Math.max(1, Math.round(d.sale.ends_in / 3600))) + " ساعت دیگه</div>" : "") +
          "</div></div>";
      }
      function draw() {
        var payHint = d.zibal && d.card ? "درگاه بانکی یا کارت‌به‌کارت"
          : (d.zibal ? "درگاه بانکی آنلاین" : "پرداخت کارت‌به‌کارت");
        var html = '<div class="banner mb st-ban" style="background-image:url(\'' + K.asset(d.banner) + '\')"><div><div class="ttl">خرید طلا و الماس</div>' +
          '<div class="sm" style="color:#d6f6ff">افر ویژه · پک · VIP · ' + payHint + "</div></div></div>" + saleBanner();
        if (d.pending) html += '<div class="callout gold mb">' + K.ic("hourglass") + '<div class="grow"><b>سفارش باز</b><div class="sm">' +
          K.esc(d.pending.summary) + " · " + toman(d.pending.price) + '</div></div><div class="col gap">' +
          '<button class="btn sm gold" data-act="pay">ادامه پرداخت</button>' +
          '<button class="btn sm ghost t-bad" data-act="cancelpay">لغو</button></div></div>';
        html += dealsHtml() + offersHtml();
        if (d.hall_note) html += '<div class="callout mt">' + K.ic("hall") + '<div class="sm">' + K.esc(d.hall_note) + "</div></div>";
        if (!d.ready) {
          html += K.state("cart", "خرید درون‌برنامه‌ای فعلاً بسته‌ست", d.link ? "از درگاه رسمی خرید کن." : "به‌زودی راه می‌افته.",
            d.link ? '<button class="btn primary" data-act="link">' + K.esc(d.link.title || "ورود به درگاه خرید") + "</button>" : "");
          html += vipHtml();
        } else {
          html += packsHtml() + presetsHtml() + vipHtml() + customHtml();
        }
        var how = '<div class="panel pad st-how"><b>' + K.ic("info") + "خرید چطوریه؟</b><ol><li>بسته رو انتخاب کن و ثبت سفارش بزن.</li>";
        if (d.zibal) how += "<li><b>پیشنهادی:</b> درگاه بانکی آنلاین — پرداخت و شارژ خودکار.</li>";
        if (d.card) how += "<li>یا کارت‌به‌کارت: واریز به کارت و ارسال عکس رسید در چت ربات.</li>";
        how += "</ol></div>";
        html += how;
        root.innerHTML = html;
      }
      function order(body, el, label) {
        if (busy) return; busy = true;
        K.confirm({ title: "ثبت سفارش", text: label, ok: "ثبت و پرداخت", cancel: "بی‌خیال" }).then(function (yes) {
          if (!yes) { busy = false; return; }
          K.api.post("shop/paid/order/", body, el).then(function (p) {
            busy = false; K.haptic("ok");
            function refresh() { K.api.get("shop/paid/").then(function (n) { d = n; if (ctx.alive()) draw(); }).catch(function () {}); }
            paySheet(p, refresh); refresh();
          }, function () { busy = false; });
        });
      }
      function cancelPay(el) {
        K.confirm({ title: "لغو سفارش؟", danger: true, ok: "آره، لغو کن", cancel: "نه",
          text: "سفارش حذف می‌شه و باید دوباره ثبتش کنی." }).then(function (yes) {
          if (!yes) return;
          K.api.post("shop/paid/cancel/", {}, el).then(function () {
            K.toast("سفارش لغو شد", "ok");
            K.api.get("shop/paid/").then(function (n) { d = n; if (ctx.alive()) draw(); });
          });
        });
      }
      return K.api.get("shop/paid/").then(function (data) {
        d = data; armReset(); draw();
        K.every(5000, checkReset);
        K.on(root, "tab", function (el) { tab = el.dataset.res; draw(); });
        K.on(root, "deal", function (el) {
          var all = [].concat((d.deals && d.deals.weekly) || [], (d.deals && d.deals.daily) || []);
          var o = all.filter(function (x) { return String(x.id) === el.dataset.id; })[0];
          if (!o || o.sold_out || o.purchased || +o.waiting > 0) {
            if (o && o.purchased) K.toast("این افر رو قبلاً خریدی ✅", "ok");
            else if (o && +o.waiting > 0) K.toast("سفارشت در انتظار تأییده ⏳", "ok");
            else if (o && o.sold_out) K.toast("سقف این افر پر شده.", "ok");
            return;
          }
          order({ kind: "item", id: o.id }, el, o.title + " · " + pn(o.price) + " تومان");
        });
        K.on(root, "offer", function (el) {
          var o = (d.offers || []).filter(function (x) { return String(x.id) === el.dataset.id; })[0];
          if (!o) return;
          if (o.max && (o.bought || 0) >= o.max) {
            K.toast("این پیشنهاد رو قبلاً خریدی ✅", "ok");
            return;
          }
          if (o.price_toman) {
            order({ kind: "item", id: o.id }, el, o.title + " · " + pn(o.price_toman) + " تومان");
            return;
          }
          if (K.offers) K.offers.open(o);
        });
        K.on(root, "pack", function (el) {
          var p = d.packs.filter(function (x) { return String(x.id) === el.dataset.id; })[0]; if (!p) return;
          order({ kind: "pack", id: p.id }, el, p.title + " · " + pn(p.price) + " تومان");
        });
        K.on(root, "preset", function (el) {
          var x = d.presets.filter(function (q) { return q.res === el.dataset.res && String(q.amount) === el.dataset.amount; })[0]; if (!x) return;
          order({ kind: "preset", res: x.res, amount: x.amount }, el, pn(x.amount) + " " + RES[x.res][0] + " · " + pn(x.price) + " تومان");
        });
        K.on(root, "vip", function (el) {
          var t = d.vip.tiers.filter(function (q) { return q.key === el.dataset.tier; })[0]; if (!t) return;
          var up = t.key === "gold" ? d.vip.upgrade : null;
          order({ kind: "vip", tier: t.key }, el, up ? "ارتقا به طلایی · " + pn(up.price) + " تومان · از لحظه‌ی پرداخت " + pn(up.days) + " روز طلایی"
            : t.name + " (" + pn(t.days) + " روزه) · " + pn(t.price_toman) + " تومان");
        });
        K.on(root, "perks", function (el) {
          var t = d.vip.tiers.filter(function (q) { return q.key === el.dataset.tier; })[0]; if (!t) return;
          K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:20px">' + K.esc(t.name) + '</div><div class="panel list mt">' +
            t.perks.map(function (p) { return '<div><span class="ic">' + K.ic("check") + '</span><span class="t">' + K.esc(p) + "</span></div>"; }).join("") + "</div></div>");
        });
        K.on(root, "inc", function (el) { var r = el.dataset.res; custom[r] = Math.min(d.max[r], custom[r] + d.steps[r]); draw(); });
        K.on(root, "dec", function (el) { var r = el.dataset.res; custom[r] = Math.max(0, custom[r] - d.steps[r]); draw(); });
        K.on(root, "custom", function (el) {
          var parts = Object.keys(RES).filter(function (r) { return custom[r] > 0; }).map(function (r) { return pn(custom[r]) + " " + RES[r][0]; });
          order({ kind: "custom", coins: custom.coins, dna: custom.dna, diamonds: custom.diamonds }, el, parts.join(" + "));
        });
        K.on(root, "pay", function (el) {
          K.api.get("shop/paid/card/").then(function (p) {
            paySheet(p, function () {
              K.api.get("shop/paid/").then(function (n) { d = n; if (ctx.alive()) draw(); });
            });
          }).catch(function () {});
        });
        K.on(root, "cancelpay", function (el) { cancelPay(el); });
        K.on(root, "link", function () { if (d.link) { try { K.tg.openLink(d.link.url); } catch (e) { window.open(d.link.url, "_blank"); } } });
      });
    }
  });
})(window.K);
