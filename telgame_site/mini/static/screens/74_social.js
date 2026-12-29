/* Alliance (info, deposit, leave, joining the one-day war), the alliance rankings, the
   guide and the settings. Data: /app/api/social/… (game.alliance / game.raid / game.guide).
   Creating and managing an alliance, its buildings, heists and starting a war stay in the bot. */
(function (K) {
  "use strict";

  K.addIcons({
    sliders: '<path d="M4 7h8M16 7h4M4 12h2M10 12h10M4 17h10M18 17h2"/><circle cx="14" cy="7" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="16" cy="17" r="2"/>',
    bank: '<path d="M3.500 9.500 12 4.500l8.500 5zM5.500 9.500V17M10 9.500V17M14 9.500V17M18.500 9.500V17M3.500 20h17M4.500 17h15"/>',
    logout: '<path d="M10 4.500H5.500v15H10M14.500 8l4 4-4 4M18.500 12H9.500"/>',
    edit: '<path d="M4 20h4L19 9l-4-4L4 16zM13 7l4 4"/>'
  });

  function banner(img, title, subHtml) {
    return '<div class="banner so-banner"' + (img ? ' style="background-image:url(\'' + img + '&s=l\')"' : "") + '><div class="grow"><div class="ttl">' + K.esc(title) + "</div>" + (subHtml ? '<div class="so-bsub">' + subHtml + "</div>" : "") + "</div></div>";
  }
  function stat(icon, cls, label, valueHtml) {
    return '<div class="panel info ' + cls + '"><span class="ic">' + K.ic(icon) + "</span><div><small>" + label + "</small><b>" + valueHtml + "</b></div></div>";
  }
  function seg(items, cur, attr) {
    return '<div class="seg">' + items.map(function (s) { return '<button class="' + (s[0] === cur ? "on" : "") + '" data-' + attr + '="' + s[0] + '">' + (s[2] ? K.ic(s[2]) : "") + s[1] + "</button>"; }).join("") + "</div>";
  }
  function openBot(bot) {
    var url = "https://t.me/" + bot;
    try { if (K.tg && K.tg.openTelegramLink) { K.tg.openTelegramLink(url); return; } } catch (e) {}
    window.open(url, "_blank");
  }
  var BOT_NOTE = "ساخت اتحاد، اخراج، قائم‌مقام (چندنفره)، انتقال رهبری، ارتقای ساختمان‌ها، شبیخون، رید و شروع جنگ از داخل ربات انجام می‌شه. بوست‌ها و شرکت در جنگ یک‌روزه همین‌جاست.";

  // ───────────────────────── alliance ─────────────────────────
  var ROLE = { leader: ["رهبر", "crown", "var(--gold)"], deputy: ["قائم‌مقام", "shieldcheck", "var(--accent)"], member: ["عضو", "user", "var(--muted)"] };
  var BLD_ICON = { hall: "hall", xp: "flask", pass: "ticket", fortress: "tower", barracks: "swords", vault: "bank" };
  var allyTab = "members";

  function membersHtml(a) {
    return '<div class="panel list">' + a.members.map(function (m) {
      var r = ROLE[m.role] || ROLE.member;
      return '<div class="' + (m.me ? "so-me" : "") + '"><span class="ic" style="color:' + r[2] + '">' + K.ic(r[1]) + '</span><span class="t"><span class="cut" style="display:block">' + K.esc(m.name) + (m.me ? ' <span class="faint sm">(تو)</span>' : "") + "</span>" +
        "<small>" + r[0] + '</small></span><span class="so-mstat"><span class="t-accent b">' + K.ic("power") + " " + K.n(m.power) + '</span><small class="t-cup">' + K.ic("trophy") + " " + K.n(m.cup) + "</small></span></div>";
    }).join("") + "</div>";
  }
  function buildingsHtml(a) {
    return '<div class="panel list">' + a.buildings.map(function (b) {
      return '<div><span class="ic t-accent">' + K.ic(BLD_ICON[b.key] || "building") + '</span><span class="t">' + K.esc(b.title) + ' <span class="faint sm">سطح ' + K.n(b.level) + " از " + K.n(b.max_level) + "</span>" +
        "<small>" + K.esc(b.desc) + "</small><small>" + (b.level ? "الان: " + K.esc(b.effect) : "هنوز ساخته نشده") + (b.maxed ? " · تکمیل شده" : " · سطح بعد: " + K.esc(b.next_effect)) + "</small></span>" +
        (b.maxed ? '<span class="tag" style="color:var(--good)">' + K.ic("check") + "کامل</span>" : '<span class="v sm t-coin">' + K.ic("coin") + " " + K.short(b.cost) + "</span>") + "</div>";
    }).join("") + "</div>" +
      '<p class="note">هزینه‌ی ارتقا از خزانه‌ی اتحاد کم می‌شه و فقط رهبر و قائم‌مقام می‌تونن از داخل ربات ارتقا بدن.' + (a.vault_income ? " درآمد روزانه‌ی خزانه: " + Number(a.vault_income).toLocaleString("en-US") + " طلا." : "") + "</p>";
  }
  function boostsHtml(a) {
    var h = "";
    if (a.boost_joined_today) {
      h += '<div class="callout warn mb">' + K.ic("clock") +
        "<div>شما تازه به اتحاد ملحق شدید؛ بوست‌ها فردا (بعد از ساعت ۱۲) برای شما فعال می‌شن.</div></div>";
    }
    h += '<div class="panel list">' + (a.boosts || []).map(function (b) {
      var status = b.active
        ? ('<span class="tag" style="color:var(--good)">' + K.ic("check") + "فعال" +
          (b.seconds_left ? ' · <span class="timer" data-fmt="short" data-left="' + Number(b.seconds_left) + '"></span>' : "") + "</span>")
        : '<span class="v sm t-coin">' + K.ic("coin") + " " + K.short(b.cost || a.boost_cost) + "</span>";
      var note = b.active && !b.active_for_me ? "<small>برای اتحاد فعاله؛ برای تو از فردا</small>" : "";
      var buy = a.can_buy_boost
        ? '<button class="btn sm gold" data-act="boost-buy" data-key="' + K.esc(b.key) + '">' + K.ic("spark") +
          (b.active ? "تمدید" : "خرید") + "</button>"
        : "";
      return '<div><span class="ic t-accent">' + K.ic("spark") + '</span><span class="t"><span class="b">' + K.esc(b.title) +
        "</span><small>" + K.esc(b.desc) + "</small>" + note + "</span>" + status + buy + "</div>";
    }).join("") + "</div>" +
      '<p class="note">با ' + K.n(a.boost_members || a.member_count || 0) + " عضو، هر خرید " + K.short(a.boost_cost) +
      " طلا از خزانه و +" + K.n(a.boost_hours || 24) +
      " ساعت به تایمر اضافه می‌کنه (حتی روی بوست فعال، تا سقف " + K.n(a.boost_max_days || 365) +
      " روز). فقط رهبر و قائم‌مقام می‌خرن؛ تموم شدنش اثرش رو همون لحظه قطع می‌کنه.</p>" +
      tiersHtml(a);
    return h;
  }
  function tiersHtml(a) {
    var t = a.boost_tiers || [];
    if (!t.length) return "";
    var from = 1, cur = a.boost_members || a.member_count || 0;
    var rows = t.map(function (x) {
      var on = cur >= from && cur <= x.upto;
      var r = '<span class="tag"' + (on ? ' style="color:var(--gold);border-color:var(--gold)"' : "") + ">" +
        K.n(from) + "-" + K.n(x.upto) + " عضو: " + (x.cost % 1e6 ? K.short(x.cost) : '<span class="num">' + x.cost / 1e6 + "M</span>") + "</span>";
      from = x.upto + 1;
      return r;
    }).join(" ");
    return '<div class="panel mb" style="padding:10px 12px"><div class="b mb">' + K.ic("coin") + " قیمت بر اساس تعداد اعضا</div>" +
      '<div style="display:flex;flex-wrap:wrap;gap:6px">' + rows + "</div>" +
      '<p class="note" style="margin:8px 0 0">اگه بعد از خرید اعضا زیاد بشن و قیمت بره بالا، زمان باقی‌مونده‌ی بوست‌ها به همون نسبت کم می‌شه ' +
      "و به رهبر و قائم‌مقام خبر داده می‌شه. کم شدن اعضا زمانی اضافه نمی‌کنه.</p></div>";
  }
  function warHtml(a) {
    var w = a.war, h = '<div class="h2">' + K.ic("swords") + "جنگ یک‌روزه</div>";
    if (a.war_chests) h += '<div class="callout good mb">' + K.ic("gift") + '<div class="grow"><b>' + K.n(a.war_chests) +
      ' جعبه‌ی جنگ منتظر باز شدنه!</b></div><button class="btn sm gold" data-act="war-open">' + K.ic("chest") + "باز کن</button></div>";
    if (w) {
      var total = Math.max(1, w.my_score + w.foe_score);
      h += '<div class="panel pad"><div class="so-war"><div><div class="b cut">' + K.esc(w.my_name) + '</div><div class="so-score t-accent">' + K.n(w.my_score) + '</div><small class="muted">' + K.n(w.my_participants) + " نفر</small></div>" +
        '<span class="so-vs">VS</span><div><div class="b cut">' + K.esc(w.foe_name) + '</div><div class="so-score t-bad">' + K.n(w.foe_score) + '</div><small class="muted">' + K.n(w.foe_participants) + " نفر</small></div></div>" +
        '<div style="margin:12px 0 8px">' + K.bar(w.my_score / total, "", "thick") + "</div>" +
        '<div class="flex between sm"><span>' + (w.ended ? '<span class="muted">جنگ تموم شده؛ نتیجه به‌زودی اعلام می‌شه</span>' : '<span class="timer" data-fmt="long" data-left="' + Number(w.seconds_left) + '" data-done="تموم شد"></span>') + "</span>" +
        (w.rallied ? '<span class="t-good b">' + K.ic("check") + " سهم تو: " + K.n(w.my_contribution) + "</span>" : '<span class="muted">هنوز توی این جنگ شرکت نکردی</span>') + "</div></div>" +
        (!w.ended && !w.rallied && !a.joined_today ? '<button class="btn danger lg block mt" data-act="rally">' + K.ic("swords") + "شرکت در جنگ</button>" : "");
      if (w.contributors.length) {
        h += '<div class="panel list mt">' + w.contributors.map(function (c, i) {
          return '<div class="' + (c.me ? "so-me" : "") + '"><span class="so-rk num">' + (i + 1) + '</span><span class="t cut">' + K.esc(c.name) + '</span><span class="v t-accent">' + K.ic("power") + " " + K.n(c.power) + "</span></div>";
        }).join("") + "</div>";
      }
      var ro = w.roster;
      if (ro && ro.total) {
        h += '<div class="h3 mt">' + K.ic("users") + 'کی شرکت کرد؟ <span class="faint sm">(' + K.n(ro.participants.length) + " از " + K.n(ro.total) + ")</span></div>";
        h += ro.participants.length
          ? '<div class="panel list">' + ro.participants.map(function (m) {
              return '<div class="' + (m.me ? "so-me" : "") + '"><span class="so-rk t-good">' + K.ic("check") + '</span><span class="t cut">' + K.esc(m.name) + '</span><span class="v t-good">' + K.n(m.power) + "</span></div>";
            }).join("") + "</div>"
          : '<p class="note">هنوز کسی از اتحادت شرکت نکرده.</p>';
        if (ro.non_participants.length) {
          h += '<div class="h3 mt">' + K.ic("clock") + 'شرکت نکردن <span class="faint sm">(' + K.n(ro.non_participants.length) + ")</span></div>" +
            '<div class="panel list">' + ro.non_participants.map(function (m) {
              return '<div class="' + (m.me ? "so-me" : "") + '"><span class="so-rk muted">' + K.ic("minus") + '</span><span class="t cut muted">' + K.esc(m.name) + '</span></div>';
            }).join("") + "</div>";
        }
      }
    } else h += '<div class="panel pad muted sm">الان جنگ فعالی نیست. رهبر یا قائم‌مقام می‌تونه از داخل ربات جنگ یک‌روزه رو شروع کنه.</div>';
    var cr = a.war_chest_rule;
    h += '<div class="panel kv mt"><div><span>جعبه‌ی برنده‌ها</span><span>' + K.esc(cr.win) + "</span></div><div><span>جعبه‌ی مساوی</span><span>" + K.esc(cr.draw) +
      "</span></div><div><span>جعبه‌ی بازنده‌ها</span><span>" + K.esc(cr.lose) + '</span></div></div><p class="note">جعبه فقط به کسایی می‌رسه که توی جنگ شرکت کردن.</p>';
    h += '<div class="h2">' + K.ic("flag") + 'جنگ هفتگی</div><div class="panel kv"><div><span>امتیاز جنگ این هفته</span><span>' + K.n(a.war_points) + "</span></div>" +
      "<div><span>جایزه‌ی اتحاد اول هفته</span><span>" + K.amounts({ coins: a.war_week_bonus }) + " به خزانه</span></div>" +
      "<div><span>سهم تو اگه عضو فعال باشی</span><span>" + K.amounts({ coins: a.war_member_gold }) + '</span></div></div>' +
      '<p class="note">عضو فعال: کسی که اون هفته حداقل ' + K.n(a.war_active_min) + " امتیاز جنگ آورده یا توی یه جنگ یک‌روزه شرکت کرده.</p>";
    var rd = a.raid, b = rd.boss;
    h += '<div class="h2">' + K.ic("skull") + 'رید اتحاد</div><div class="panel pad"><div class="flex between"><span class="b">سطح رید اتحاد: ' + K.n(rd.level) + "</span>" + (b ? K.elTag(b.element) : "") + "</div>" +
      (b ? '<div class="sm" style="margin-top:8px">باس فعال: <b>' + K.esc(b.name) + "</b> · سطح " + K.n(b.level) + '</div><div style="margin:8px 0 5px">' + K.bar(b.hp / Math.max(1, b.max_hp), "bad", "thick") + '</div><div class="sm muted num" style="text-align:left">' + Number(b.hp).toLocaleString("en-US") + " / " + Number(b.max_hp).toLocaleString("en-US") + " HP</div>"
         : '<div class="sm muted" style="margin-top:6px">الان باس فعالی نیست — یکی از اعضا توی گروه «احضار» بزنه.</div>') + "</div>";
    h += rd.top.length ? '<div class="panel list mt">' + rd.top.map(function (m) {
      return '<div class="' + (m.me ? "so-me" : "") + '"><span class="so-rk num">' + m.rank + '</span><span class="t cut">' + K.esc(m.name) + '</span><span class="v t-bad">' + K.ic("sword") + " " + K.n(m.damage) + "</span></div>";
    }).join("") + "</div>" : '<p class="note">این هفته هنوز کسی اتک رید نزده.</p>';
    return h;
  }

  var depositing = false;
  function depositSheet(d, onDone) {
    var a = d.alliance, have = K.res ? K.res.coins : d.coins;
    var quick = [1000, 10000, 100000, 1000000].filter(function (v) { return v <= have; });
    var box = K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">واریز به خزانه</div>' +
      '<p class="lead" style="margin:4px 0 12px">طلای تو: ' + K.n(have) + " · خزانه‌ی «" + K.esc(a.name) + "»: " + K.n(a.treasury) + "</p>" +
      '<input class="input num" id="so-amount" type="text" inputmode="numeric" maxlength="12" placeholder="مقدار طلا" autocomplete="off">' +
      (quick.length ? '<div class="row" style="margin-top:10px">' + quick.map(function (v) { return '<button class="chip" data-q="' + v + '">' + K.ic("coin") + Number(v).toLocaleString("en-US") + "</button>"; }).join("") + "</div>" : "") +
      '<div class="callout warn" style="margin-top:6px">' + K.ic("warn") + "<div>طلایی که به خزانه واریز می‌کنی برنمی‌گرده.</div></div>" +
      '<button class="btn gold block" id="so-dep" style="margin-top:14px">' + K.ic("bank") + "واریز</button></div>");
    var input = box.querySelector("#so-amount");
    function value() { return parseInt(String(input.value).replace(/[^\d]/g, ""), 10) || 0; }
    input.oninput = function () { var v = value(); input.value = v ? v.toLocaleString("en-US") : ""; };
    box.addEventListener("click", function (ev) { var q = ev.target.closest("[data-q]"); if (q) { K.haptic(); input.value = Number(q.dataset.q).toLocaleString("en-US"); } });
    box.querySelector("#so-dep").onclick = function () {
      var amount = value();
      if (amount <= 0) { K.toast("مقدار باید بیشتر از صفر باشه.", "err"); return; }
      if (amount > have) { K.toast("طلا کافی نداری.", "err"); return; }
      K.confirm({ title: "واریز به خزانه", icon: "bank", ok: "واریز کن", cancel: "بی‌خیال",
        html: "<p><b>" + K.n(amount) + "</b> طلا به خزانه‌ی «" + K.esc(a.name) + "» واریز بشه؟<br>این طلا دیگه برنمی‌گرده.</p>" }).then(function (yes) {
        if (!yes) return;
        if (depositing) return; depositing = true;
        K.api.post("social/alliance/deposit/", { amount: amount }).then(function (r) {
          depositing = false;
          K.haptic("ok"); K.toast("واریز شد! خزانه‌ی فعلی: " + Number(r.treasury).toLocaleString("en-US") + " طلا", "ok");
          a.treasury = r.treasury; if (r.res) d.coins = r.res.coins;
          if (onDone) onDone();
        }, function () { depositing = false; });
      });
    };
  }
  // «تغییر اسم اتحاد» — 1,000 diamonds, leader-only. Two steps like the bot: a dry run validates the
  // name and quotes the price (the sheet), then the real call carries back the price we showed.
  var renaming = false;
  function renameSheet(d, ctx, onDone) {
    var a = d.alliance, cost = a.rename_cost, have = K.res ? K.res.diamonds : null;
    var box = K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">تغییر اسم اتحاد</div>' +
      '<p class="lead" style="margin:4px 0 12px">اسم فعلی: <b>' + K.esc(a.name) + "</b><br>هزینه: " + K.amounts({ diamonds: cost }) +
      (have == null ? "" : " · الماس تو: " + K.n(have)) + "</p>" +
      '<input class="input" id="so-allyname" maxlength="32" placeholder="اسم جدید اتحاد" autocomplete="off">' +
      '<div class="callout warn" style="margin-top:10px">' + K.ic("warn") + "<div>اسم اتحاد باید یکتا و بین ۱ تا ۳۲ کاراکتر باشه. " + K.n(cost) + " الماس بابتش کم می‌شه.</div></div>" +
      '<button class="btn primary block" id="so-allyren" style="margin-top:14px">' + K.ic("edit") + "تغییر اسم</button></div>");
    var input = box.querySelector("#so-allyname");
    K.after(60, function () { try { input.focus(); } catch (e) {} });
    box.querySelector("#so-allyren").onclick = function () {
      var name = String(input.value || "").trim();
      if (!name) { K.toast("اسم جدید رو بنویس.", "err"); input.focus(); return; }
      K.api.post("social/alliance/rename/", { name: name, dry: true }).then(function (chk) {
        K.confirm({ title: "تغییر اسم اتحاد", icon: "edit", ok: "تأیید و پرداخت", cancel: "انصراف",
          html: "<p>اسم اتحادت از «<b>" + K.esc(chk.old_name) + "</b>» می‌شه «<b>" + K.esc(chk.name) + "</b>».<br>هزینه: <b>" + K.n(chk.cost) + "</b> الماس</p>" }).then(function (yes) {
            if (!yes) return;
            if (renaming) return; renaming = true;
            K.api.post("social/alliance/rename/", { name: name, cost: chk.cost }).then(function (r) {
              renaming = false;
              K.haptic("ok"); K.toast("اسم اتحاد شد «" + r.name + "»", "ok");
              try { box.remove(); } catch (e) {}
              if (onDone) onDone();
              if (ctx.alive()) ctx.reload();          // the banner, flag card and treasury all carry the name
            }, function () { renaming = false; });
          });
      }, function (err) { K.toast(err.message, "err"); });
    };
  }
  function leaveFlow(d, ctx, el) {
    var a = d.alliance, lv = a.leave;
    var note = lv.last_member ? "تو آخرین عضوی: با خروجت <b>اتحاد و خزانه‌ش (" + K.n(a.treasury) + " طلا) برای همیشه حذف می‌شه</b>."
      : lv.is_leader ? "تو رهبری: با خروجت <b>رهبری به " + (lv.heir === "deputy" ? "قائم‌مقام" : "یکی از اعضا") + " می‌رسه</b> و طلایی که به خزانه دادی برنمی‌گرده."
      : "طلایی که به خزانه واریز کردی برنمی‌گرده.";
    K.confirm({ title: "خروج از اتحاد", danger: true, ok: "بله، خارج شو", cancel: "بی‌خیال", html: "<p>" + note + "<br>مطمئنی می‌خوای از «" + K.esc(a.name) + "» خارج بشی؟</p>" }).then(function (yes) {
      if (!yes) return;
      K.api.post("social/alliance/leave/", {}, el).then(function () { rankCache = {}; K.haptic("ok"); K.toast("از اتحاد خارج شدی.", "ok"); ctx.reload(); }, function () {});
    });
  }

  K.screen("so_alliance", {
    title: "اتحاد", tab: "more",
    render: function (root, params, ctx) {
      return K.api.get("social/alliance/").then(function (d) {
        var a = d.alliance;
        if (!a) {
          // no alliance: the finder (75_recruit.js) — suggestions, filters, search, join in place
          return K.recruit.browse(root, ctx, banner(d.banner, "پیدا کردن اتحاد", '<span class="sm" style="color:#c5cee2">توی هیچ اتحادی نیستی</span>'));
        }
        var role = ROLE[a.role] || ROLE.member;
        var flagCard = a.flag_img
          ? '<div class="panel pad flex mt" style="gap:12px;align-items:center"><img src="' + K.esc(a.flag_img) + '" alt="" style="width:72px;height:108px;object-fit:cover;border-radius:8px"><div class="grow"><div class="b">پرچم اتحاد</div><div class="sm muted">' + K.esc(a.name) + "</div></div></div>"
          : "";
        root.innerHTML = banner(d.banner, "اتحاد " + a.name, K.tag(role[0], role[2], role[1]) + (a.leader ? '<span class="sm" style="color:#c5cee2">رهبر: ' + K.esc(a.leader) + "</span>" : "")) +
          flagCard +
          '<div class="tiles mt" id="so-astats"></div>' +
          ((a.deputies && a.deputies.length)
            ? '<p class="note" style="margin-top:8px">قائم‌مقام' + (a.deputies.length > 1 ? "‌ها" : "") + ": " + a.deputies.map(K.esc).join(" · ") + "</p>"
            : (a.deputy ? '<p class="note" style="margin-top:8px">قائم‌مقام: ' + K.esc(a.deputy) + "</p>" : "")) +
          (a.joined_today ? '<div class="callout warn mt">' + K.ic("clock") + "<div>تازه عضو شدی؛ تا نیمه‌شب امشب نمی‌تونی توی رید و جنگ اتحاد شرکت کنی.</div></div>" : "") +
          '<div class="btns mt mb"><button class="btn gold" data-act="deposit">' + K.ic("bank") + 'واریز به خزانه</button><button class="btn" data-act="ranks">' + K.ic("podium") + "جدول اتحادها</button></div>" +
          (a.can_edit_flag ? '<button class="btn block mb" data-act="flag">' + K.ic("flag") + (a.flag_img ? "عوض کردن پرچم" : "ساختن پرچم") + "</button>" : "") +
          // leader-only, like the bot's «تغییر اسم اتحاد» button (game.alliance.rename_alliance charges the diamonds)
          (a.can_rename ? '<button class="btn block mb" data-act="rename">' + K.ic("edit") + "تغییر اسم اتحاد" +
            (a.rename_cost ? ' <span class="faint sm">' + K.amounts({ diamonds: a.rename_cost }) + "</span>" : "") + "</button>" : "") +
          (a.role === "leader" || a.role === "deputy" ? '<button class="btn primary block mb" data-act="recruit">' + K.ic("users") + "جذب و دعوت (آگهی، دعوت، لینک)</button>" : "") +
          '<div id="so-aseg"></div><div id="so-abody"></div>' +
          '<div class="callout mt">' + K.ic("info") + "<div>" + BOT_NOTE + "</div></div>" +
          '<button class="btn ghost block mt so-leave" data-act="leave">' + K.ic("logout") + "خروج از اتحاد</button>";
        var segEl = root.querySelector("#so-aseg"), body = root.querySelector("#so-abody"), statsEl = root.querySelector("#so-astats");
        function stats() {
          statsEl.innerHTML = stat("users", "t-accent", "اعضا", K.n(a.member_count) + '<span class="faint sm"> / ' + Number(a.capacity) + "</span>") + stat("power", "t-accent", "قدرت کل", K.short(a.power)) +
            stat("bank", "t-coin", "خزانه", K.short(a.treasury)) + stat("flag", "t-cup", "امتیاز جنگ هفته", K.n(a.war_points));
        }
        stats();
        segEl.innerHTML = seg([["members", "اعضا", "users"], ["buildings", "ساختمان‌ها", "building"], ["boosts", "بوست‌ها", "spark"], ["war", "جنگ و رید", "swords"]], allyTab, "atab");
        function draw() {
          Array.prototype.forEach.call(segEl.querySelectorAll("button"), function (b) { b.classList.toggle("on", b.dataset.atab === allyTab); });
          body.innerHTML = allyTab === "buildings" ? buildingsHtml(a)
            : allyTab === "boosts" ? boostsHtml(a)
            : allyTab === "war" ? warHtml(a)
            : membersHtml(a);
        }
        // the war / boost tabs carry live countdowns; ONE interval refreshes whichever
        // timer elements are currently on screen after a tab switch
        var until = Date.now() / 1000 + (a.war ? a.war.seconds_left : 0), fired = false;
        function tick() {
          Array.prototype.forEach.call(body.querySelectorAll(".timer[data-left]"), function (el) {
            var left = Number(el.dataset.left || 0) - (Date.now() / 1000 - (el._t0 || (el._t0 = Date.now() / 1000)));
            if (left > 0) { el.innerHTML = '<span class="num">' + K.dur(left) + "</span>"; return; }
            el.classList.add("done"); el.textContent = "تموم شد";
          });
          var el = a.war && !a.war.ended ? body.querySelector(".timer:not([data-left])") : null; if (!el) return;
          var s = until - Date.now() / 1000;
          if (s > 0) { el.innerHTML = K.ic("clock") + '<span class="num">' + K.dur(s) + "</span>"; return; }
          el.classList.add("done"); el.innerHTML = K.ic("check") + "تموم شد";
          if (!fired) { fired = true; K.after(1500, ctx.reload); }
        }
        function show() { draw(); tick(); }
        if ((a.war && !a.war.ended && a.war.seconds_left > 0) || (a.boosts || []).some(function (b) { return b.active; })) K.every(1000, tick);
        show();
        segEl.addEventListener("click", function (ev) { var b = ev.target.closest("[data-atab]"); if (!b) return; K.haptic(); allyTab = b.dataset.atab; show(); });
        K.on(root, "recruit", function () { K.go("so_recruit"); });
        K.on(root, "deposit", function () { depositSheet(d, function () { if (ctx.alive()) stats(); }); });
        K.on(root, "ranks", function () { K.go("so_ranks"); });
        K.on(root, "flag", function () { K.go("so_flag"); });
        K.on(root, "rename", function () { renameSheet(d, ctx, stats); });
        K.on(root, "leave", function (el) { leaveFlow(d, ctx, el); });
        K.on(root, "boost-buy", function (el) {
          var key = el.dataset.key, b = (a.boosts || []).find(function (x) { return x.key === key; });
          if (!b || !a.can_buy_boost) return;
          var extend = !!b.active;
          K.confirm({
            title: (extend ? "تمدید بوست " : "خرید بوست ") + b.title,
            icon: "spark", ok: extend ? "تمدید از خزانه" : "بخر از خزانه", cancel: "بی‌خیال",
            html: "<p>" + K.esc(b.desc) + "<br>" +
              (extend
                ? ("الان حدود <b>" + K.dur(b.seconds_left || 0) + "</b> مونده؛ <b>+" + K.n(a.boost_hours || 24) + " ساعت</b> اضافه می‌شه.")
                : ("مدت: <b>" + K.n(a.boost_hours || 24) + " ساعت</b>")) +
              "<br>هزینه از خزانه: <b>" + K.n(b.cost || a.boost_cost) + "</b> طلا<br>خزانه‌ی فعلی: " + K.n(a.treasury) + "</p>"
          }).then(function (yes) {
            if (!yes) return;
            K.api.post("social/alliance/boost/", { key: key }, el).then(function (r) {
              K.haptic("ok");
              K.toast(r.extended ? ("بوست «" + r.title + "» تمدید شد!") : ("بوست «" + r.title + "» فعال شد!"), "ok");
              a.treasury = r.treasury; a.boosts = r.boosts; stats(); if (allyTab === "boosts") draw();
            });
          });
        });
        K.on(root, "rally", function (el) {
          K.api.post("social/alliance/war/preview/", {}, el).then(function (p) {
            var html = p.cave
              ? "<p>قوی‌ترین هیولات «<b>" + K.esc(p.strongest_name) + "</b>» (قدرت " + K.n(p.strongest_power) + ") الان توی غار هیولاست و نمی‌تونه بجنگه.</p><p>الان با «<b>" + K.esc(p.name) + "</b>» شرکت می‌کنی — قدرت " + K.n(p.power) + ".</p>"
              : "<p>با قوی‌ترین هیولات شرکت می‌کنی: «<b>" + K.esc(p.name) + "</b>» — قدرت " + K.n(p.power) + ".</p>";
            K.confirm({ title: "شرکت در جنگ یک‌روزه", icon: "swords", ok: "تأیید و شرکت", cancel: "بی‌خیال", html: html }).then(function (yes) {
              if (!yes) return;
              K.api.post("social/alliance/war/rally/", {}).then(function (r) {
                K.haptic("ok");
                K.toast("شرکت کردی. +" + K.n(r.contribution) + " امتیاز با «" + r.creature_name + "»", "ok");
                ctx.reload();
              });
            });
          });
        });
        K.on(root, "war-open", function (el) {
          K.api.post("social/alliance/war/open/", {}, el).then(function (o) {
            a.war_chests = o.unopened; if (ctx.alive()) draw();
            K.reward({ title: Number(o.count).toLocaleString("en-US") + " جعبه باز شد!", icon: "chest", coins: o.coins, dna: o.dna, diamonds: o.diamonds,
                       creatures: o.creatures, text: o.lines.join(" · "), button: "عالیه" });
          }).catch(function () {});
        });
      });
    }
  });

  // ───────────────────────── flag builder ─────────────────────────
  K.screen("so_flag", {
    title: "پرچم اتحاد", tab: "more",
    render: function (root, params, ctx) {
      return K.api.get("social/alliance/").then(function (d) {
        var a = d.alliance, opt = d.flag_options;
        if (!a || !a.can_edit_flag || !opt) { K.toast("فقط رهبر و قائم‌مقام پرچم را می‌سازند.", "err"); K.back(); return; }
        var spec = { style: "hall", cloth: "purple", metal: "gold", emblem: "dragon", pattern: "rays" };
        if (a.flag) Object.keys(spec).forEach(function (k) { if (a.flag[k]) spec[k] = a.flag[k]; });
        var timer = 0;
        function chips(key, items, color) {
          return '<div class="flag-scroll mb">' + items.map(function (it) {
            var mark = color ? '<i style="display:inline-block;width:12px;height:12px;border-radius:50%;background:' + it.color + ';vertical-align:middle;margin-left:6px"></i>' : "";
            return '<button type="button" class="btn sm' + (spec[key] === it.id ? " primary" : "") + '" data-pick="' + key + '" data-id="' + it.id + '">' + mark + K.esc(it.label) + "</button>";
          }).join("") + "</div>";
        }
        function paint() {
          root.innerHTML =
            '<div class="panel pad" style="text-align:center"><img id="so-flag-img" alt="" style="width:180px;height:270px;object-fit:cover;border-radius:12px;background:#12141c"></div>' +
            '<p class="note">دو قالب. هر بخش را جدا انتخاب کن؛ عکس دلخواه قبول نمی‌شود.</p>' +
            '<div class="b mb">قالب</div>' + chips("style", opt.styles) +
            '<div class="b mb">رنگ پارچه</div>' + chips("cloth", opt.cloths, true) +
            '<div class="b mb">رنگ فلز</div>' + chips("metal", opt.metals, true) +
            '<div class="b mb">نشان</div>' + chips("emblem", opt.emblems) +
            '<div class="b mb">نقش زمینه</div>' + chips("pattern", opt.patterns) +
            '<p class="note mb">روی پرچم فقط اسم اتحاد نوشته می‌شود: ' + K.esc(a.name) + "</p>" +
            '<button class="btn gold block" data-act="save">' + K.ic("check") + "ذخیره پرچم</button>";
          preview();
        }
        function preview() {
          K.api.post("social/alliance/flag/preview/", spec).then(function (r) {
            if (!ctx.alive()) return;
            var img = root.querySelector("#so-flag-img");
            if (img && r.img) img.src = r.img;
          }, function () {});
        }
        paint();
        root.addEventListener("click", function (ev) {
          var b = ev.target.closest("[data-pick]"); if (!b) return;
          spec[b.dataset.pick] = b.dataset.id;
          K.haptic();
          Array.prototype.forEach.call(root.querySelectorAll('[data-pick="' + b.dataset.pick + '"]'), function (x) {
            x.classList.toggle("primary", x === b);
          });
          clearTimeout(timer); timer = setTimeout(preview, 180);
        });
        K.on(root, "save", function (el) {
          K.api.post("social/alliance/flag/", spec, el).then(function () {
            K.toast("پرچم ذخیره شد.");
            if (ctx.alive()) K.back();
          }, function (err) { K.toast(err.message, "err"); });
        });
      });
    }
  });

  // ───────────────────────── alliance rankings ─────────────────────────
  var BOARDS = { power: ["قدرت", "power", "قدرت کل", "t-accent"], treasury: ["خزانه", "bank", "خزانه", "t-coin"], raid: ["رید", "skull", "سطح رید", "t-bad"], war: ["جنگ هفتگی", "flag", "امتیاز جنگ", "t-cup"] };

  var rankCache = {}, RANK_TTL = 60000;
  function loadBoard(board) {
    var hit = rankCache[board];
    if (hit && Date.now() - hit.at < RANK_TTL) return Promise.resolve(hit.d);
    return K.api.get("social/ranks/?board=" + board).then(function (d) { rankCache[board] = { d: d, at: Date.now() }; return d; });
  }

  K.screen("so_ranks", {
    title: "جدول اتحادها", tab: "more",
    render: function (root, params) {
      var board = BOARDS[params.board] ? params.board : "power", wanted = board;
      root.addEventListener("click", function (ev) {
        var b = ev.target.closest("[data-board]"); if (!b || b.dataset.board === wanted) return;
        K.haptic(); wanted = b.dataset.board; params.board = wanted;
        Array.prototype.forEach.call(root.querySelectorAll("[data-board]"), function (x) { x.classList.toggle("on", x === b); });
        var w = wanted;
        loadBoard(w).then(function (d) { if (w === wanted) paint(d); }, function (err) { K.toast(err.message, "err"); });
      });
      return loadBoard(board).then(paint);
      function paint(d) {
        var meta = BOARDS[d.board];
        var html = banner(d.banner, "برترین اتحادها", "") + '<div class="mt"></div>' +
          seg(d.boards.filter(function (b) { return BOARDS[b]; }).map(function (b) { return [b, BOARDS[b][0], BOARDS[b][1]]; }), d.board, "board");
        if (d.locked) {
          html += '<div class="panel">' + K.state("lock", "هنوز باز نشده", "این جدول از سطح " + d.hall + " تالار مِهر باز می‌شه.") + "</div>";
        } else {
          if (d.board === "treasury" && d.my_rank) html += '<div class="panel pad glow mb flex between"><span>رتبه‌ی اتحاد تو</span><span class="b">' + K.n(d.my_rank) + '<span class="faint sm"> از ' + Number(d.total) + "</span></span></div>";
          html += d.rows.length ? '<div class="panel so-board">' + d.rows.map(function (r) {
            var rw = r.reward ? K.amounts(r.reward) : "";
            return '<div class="' + (r.me ? "so-me" : "") + '"><span class="so-rk r' + r.rank + ' num">' + r.rank + "</span>" +
              (r.flag ? '<img src="' + K.esc(r.flag) + '" alt="" style="width:36px;height:54px;object-fit:cover;border-radius:4px">' : "") +
              '<div class="grow"><div class="b cut">' + K.esc(r.name) + (r.me ? ' <span class="faint sm">(اتحاد تو)</span>' : "") + "</div>" +
              '<div class="sm muted">' + (r.members != null ? K.ic("users") + " " + K.n(r.members) + " عضو" : "") + "</div>" + (rw ? '<div class="sm so-rw">' + K.ic("gift") + " " + rw + "</div>" : "") + "</div>" +
              '<span class="so-val ' + meta[3] + '"><b>' + (d.board === "raid" || d.board === "war" ? K.n(r.value) : K.short(r.value)) + "</b><small>" + meta[2] + "</small></span></div>";
          }).join("") + "</div>" : '<div class="panel">' + K.state("podium", "هنوز خالیه", d.board === "war" ? "این هفته هنوز هیچ اتحادی امتیاز جنگ نگرفته." : "هنوز اتحادی توی این جدول نیست.") + "</div>";
          var note = d.board === "power" ? (d.league_open ? "جایزه‌ی «لیگ اتحادها» آخر هفته به هر عضوِ ۱۰ اتحاد اول داده می‌شه." : "جایزه‌های «لیگ اتحادها» از سطح " + d.league_hall + " تالار مِهر نمایش داده می‌شه.")
            : d.board === "treasury" ? "جدول بر اساس میانگین خزانه‌ی امروزه؛ هر روز به خزانه‌ی ۳ اتحاد اول طلا واریز می‌شه."
            : d.board === "raid" ? "جایزه‌ی هفتگی رید بین ریدرهای برترِ اتحادهای بالای جدول تقسیم می‌شه."
            : "به خزانه‌ی اتحاد اولِ هر هفته " + Number(d.bonus).toLocaleString("en-US") + " طلا واریز می‌شه و هر عضو فعالش به اندازه‌ی قدرت خودش طلا می‌گیره (سهم تو: " + Number(d.member_gold).toLocaleString("en-US") + ").";
          html += '<p class="note">' + note + "</p>";
        }
        if (!d.in_alliance) html += '<div class="callout mt">' + K.ic("info") + "<div>هنوز عضو هیچ اتحادی نیستی. از «اتحاد» ببین چطور عضو بشی.</div></div>";
        root.innerHTML = html;
      }
    }
  });

  // ───────────────────────── guide ─────────────────────────
  var TOPIC_ICON = { beginner: "play", creatures: "claw", elements: "atom", energy: "bolt", missions: "calcheck", dispatch: "compass", worldboss: "skull", tournament: "trophy",
                     festival: "flag", league: "podium", events: "calendar", mugen: "tower", blackmarket: "cart", blacksmith: "hammer", expeditions: "map", alliance: "users",
                     trading: "swap", vip: "crown", fight: "swords", creature: "egg", build: "building", market: "chest", social: "globe" };
  var TOPIC_TINT = { book: "var(--accent)", creature: "var(--dna)", battle: "var(--fire)", energy: "var(--energy)", mission: "var(--good)", trophy: "var(--gold)", gift: "var(--plasma)",
                     shop: "var(--coin)", building: "var(--earth)", alliance: "var(--water)", diamond: "var(--diamond)" };
  var GROUPS = [["concepts", "مفاهیم بازی", "doc"], ["dm", "بخش‌های بازی", "grid"]];
  var guideQ = "";
  function topicIcon(t) { return TOPIC_ICON[t.key] || "doc"; }
  function topicTint(t) { return TOPIC_TINT[t.kind] || "var(--accent)"; }
  function norm(s) { return String(s || "").toLowerCase().replace(/[‌ً-ْ]/g, "").replace(/ي/g, "ی").replace(/ك/g, "ک"); }

  /* «مسیر یادگیری» (owner 2026-12-11): the story steps as a road, chapter by chapter — done ones ticked,
     the current one glowing with its progress and «برو», the rest waiting. The chapter in play is open;
     the others open on a tap. Learning the game = walking this road. */
  var CH_ICON = { 1: "egg", 2: "swords", 3: "shield", 4: "crown" };
  function pathHtml(p) {
    var done = Math.min(p.step, p.total), pct = p.total ? done / p.total : 1;
    var h = '<div class="lp"><div class="lp-head"><span class="lp-hic">' + K.ic("map") + '</span><span class="grow"><b>مسیر یادگیری</b>' +
      "<small>" + (done >= p.total ? "همه‌ی قدم‌ها رو رفتی؛ حالا یه فرمانده‌ی کاملی!" : "قدم‌به‌قدم کل بازی رو یاد بگیر و سر هر قدم جایزه بگیر") + "</small></span>" +
      '<span class="lp-n num">' + K.n(done) + "/" + K.n(p.total) + "</span></div>" + K.bar(pct, "gold", "thick") + '<div class="lp-road">';
    p.chapters.forEach(function (ch) {
      var n = ch.steps.length, d = ch.steps.filter(function (x) { return x.state === "done"; }).length;
      var now = ch.steps.some(function (x) { return x.state === "now"; }), all = d === n;
      var cls = all ? "done" : now ? "now open" : d ? "" : "next";
      h += '<div class="lp-ch ' + cls + '"><button class="lp-chh" data-act="lp-ch"><span class="lp-node">' + K.ic(all ? "check" : CH_ICON[ch.n] || "flag") + "</span>" +
        '<span class="grow"><small>فصل ' + K.n(ch.n) + "</small><b>" + K.esc(ch.name) + "</b></span>" +
        '<span class="lp-pips">' + ch.steps.map(function (x) { return '<i class="' + x.state + '"></i>'; }).join("") + "</span>" +
        '<span class="chev">' + K.ic("chevron") + '</span></button><div class="lp-steps">' +
        ch.steps.map(function (x) {
          var body = '<span class="lp-dot">' + (x.state === "done" ? K.ic("check") : "") + '</span><span class="grow"><b>' + K.esc(x.title) + "</b><small>" + K.esc(x.desc) + "</small>";
          if (x.state === "now") {
            if (x.target > 1) body += '<span class="lp-prog">' + K.bar(x.cur / x.target, "gold") + '<span class="num">' + K.n(x.cur) + "/" + K.n(x.target) + "</span></span>";
            body += '<span class="lp-rw">' + K.ic("gift") + (K.dy ? K.dy.rewardLine(x.reward) : K.amounts(x.reward)) + "</span>";
          }
          body += "</span>";
          if (x.state === "now") body += x.ready ? '<button class="btn gold sm" data-act="lp-claim">' + K.ic("gift") + "جایزه</button>"
            : x.cta ? '<button class="btn primary sm" data-act="lp-go" data-go="' + K.esc(x.cta) + '">برو' + K.ic("chevron") + "</button>" : "";
          return '<div class="lp-st ' + x.state + '">' + body + "</div>";
        }).join("") + "</div></div>";
    });
    return h + "</div></div>";
  }

  K.screen("so_guide", {
    title: "راهنما", tab: "more",
    render: function (root, params, ctx) {
      return K.api.cached("social/guide/").then(function (d) {
        root.innerHTML = banner(d.banner, "راهنمای بازی", '<span class="sm" style="color:#c5cee2">' + K.n(d.topics.length) + " موضوع</span>") +
          '<div id="so-path"></div>' +
          (K.tour ? '<button class="btn block mt" data-act="tour">' + K.ic("info") + "آموزش صفحه‌ی اصلی (نور روی هر بخش)</button>" : "") +
          '<div class="search mt">' + K.ic("search") + '<input id="so-q" placeholder="جستجو توی راهنما" value="' + K.esc(guideQ) + '" autocomplete="off"></div><div id="so-glist"></div>';
        var list = root.querySelector("#so-glist"), q = root.querySelector("#so-q"), seq = 0, timer = null;
        K.on(root, "tour", function () { K.tourAgain = true; K.go("home"); });
        var pathBox = root.querySelector("#so-path");
        function loadPath() {
          return K.api.get("daily/story/path/").then(function (p) { if (ctx.alive()) pathBox.innerHTML = pathHtml(p); }, function () {});
        }
        loadPath();
        K.on(root, "lp-ch", function (el) { K.haptic(); el.parentNode.classList.toggle("open"); });
        K.on(root, "lp-go", function (el) { if (K.dy) K.dy.go(el.dataset.go); });
        K.on(root, "lp-claim", function (el) {
          K.api.post("daily/story/claim/", {}, el).then(function (r) {
            K.haptic("ok"); K.sfx("levelup"); K.invalidate("profile/creatures/");
            K.toast("«" + r.title + "» تموم شد! جایزه‌ت رسید.");
            loadPath();
          }).catch(function () {});
        });
        function row(t, hit) {
          return '<button data-topic="' + K.esc(t.id) + '"><span class="ic" style="color:' + topicTint(t) + '">' + K.ic(topicIcon(t)) + '</span><span class="t">' + K.esc(t.title) + "<small>" + K.esc(hit || t.blurb) + '</small></span><span class="chev">' + K.ic("chevron") + "</span></button>";
        }
        /* titles, blurbs and section headings are searched here; `more` = topics the server found in the text */
        function results(needle, more) {
          var found = [], seen = {};
          d.topics.forEach(function (t) {
            var hit = null;
            if (norm(t.title).indexOf(needle) < 0 && norm(t.blurb).indexOf(needle) < 0) {
              hit = t.heads.filter(function (h) { return norm(h).indexOf(needle) >= 0; })[0];
              if (!hit) return;
            }
            seen[t.id] = 1; found.push(row(t, hit));
          });
          (more || []).forEach(function (m) {
            var t = d.topics.filter(function (x) { return x.id === m.id; })[0];
            if (t && !seen[t.id]) { seen[t.id] = 1; found.push(row(t, m.h)); }
          });
          return found;
        }
        function draw(more, pending) {
          var needle = norm(guideQ.trim()), html = "";
          if (!needle) {
            GROUPS.forEach(function (g) {
              var rows = d.topics.filter(function (t) { return t.group === g[0]; });
              if (rows.length) html += '<div class="h2">' + K.ic(g[2]) + g[1] + '</div><div class="panel list">' + rows.map(function (t) { return row(t); }).join("") + "</div>";
            });
          } else {
            var found = results(needle, more);
            html = '<div class="count"><span>' + (pending && !found.length ? "در حال جستجو…" : K.n(found.length) + " نتیجه") + "</span></div>" +
              (found.length ? '<div class="panel list">' + found.join("") + "</div>" : pending ? "" : K.state("search", "چیزی پیدا نشد", "یه کلمه‌ی دیگه رو امتحان کن."));
          }
          list.innerHTML = html;
        }
        function search() {
          var text = guideQ.trim(), mine = ++seq;
          clearTimeout(timer);
          if (text.length < 2) { draw(); return; }
          draw(null, true);   // what the index already knows, at once
          timer = setTimeout(function () {
            if (mine !== seq || !ctx.alive()) return;
            K.api.cached("social/guide/search/?q=" + encodeURIComponent(text)).then(function (r) { if (mine === seq && ctx.alive()) draw(r.hits); }, function () { if (mine === seq && ctx.alive()) draw(); });
          }, 350);
        }
        if (guideQ.trim().length >= 2) search(); else draw();
        q.oninput = function () { guideQ = q.value; search(); };
        list.addEventListener("click", function (ev) { var b = ev.target.closest("[data-topic]"); if (b) K.go("so_topic", { id: b.dataset.topic, q: guideQ.trim() }); });
      });
    }
  });

  /* a paragraph of guide text: one block per line, «a ← b» lines as a two-column row */
  function guideBody(text) {
    return String(text || "").split("\n").map(function (line) {
      line = line.replace(/^\s*[•·]\s*/, "");
      if (!line.trim()) return "";
      var parts = line.split(" ← ");
      if (parts.length === 2 && parts[0].length <= 34) return '<div class="so-pair"><span>' + K.esc(parts[0]) + "</span><b>" + K.esc(parts[1]) + "</b></div>";
      return "<p>" + K.esc(line) + "</p>";
    }).join("");
  }

  K.screen("so_topic", {
    title: "راهنما", tab: "more",
    render: function (root, params, ctx) {
      return Promise.all([K.api.cached("social/guide/"), K.api.cached("social/guide/topic/?id=" + encodeURIComponent(params.id || ""))]).then(function (res) {
        var d = res[0], t = res[1].topic, meta = d.topics.filter(function (x) { return x.id === t.id; })[0] || t;
        ctx.setTitle(t.title);
        var needle = norm(params.q);
        var same = d.topics.filter(function (x) { return x.group === t.group; }), i = same.indexOf(meta), next = i >= 0 ? same[i + 1] : null;
        root.innerHTML = '<div class="panel pad so-thead"><span class="ico-box lg" style="color:' + topicTint(t) + '">' + K.ic(topicIcon(t)) + '</span><div class="grow"><div class="so-ttl">' + K.esc(t.title) + '</div><div class="sm muted">' + K.esc(t.blurb) + "</div></div></div>" +
          (t.rows.length > 3 ? '<div class="row so-toc">' + t.rows.map(function (r, n) { return '<button class="chip" data-sec="' + n + '">' + K.esc(r.h) + "</button>"; }).join("") + "</div>" : "") +
          t.rows.map(function (r, n) {
            var hit = needle && (norm(r.h).indexOf(needle) >= 0 || norm(r.b).indexOf(needle) >= 0);
            return '<div class="panel pad so-sec' + (hit ? " hit" : "") + '" id="so-sec' + n + '"><div class="so-sech"><span class="num">' + (n + 1) + "</span>" + K.esc(r.h) + '</div><div class="so-secb">' + guideBody(r.b) + "</div></div>";
          }).join("") +
          (next ? '<button class="panel so-next" data-act="next"><span class="ic" style="color:' + topicTint(next) + '">' + K.ic(topicIcon(next)) + '</span><span class="grow"><small class="muted">موضوع بعدی</small><b>' + K.esc(next.title) + '</b></span><span class="faint">' + K.ic("chevron") + "</span></button>" : "");
        if (next) K.on(root, "next", function () { K.replace("so_topic", { id: next.id }); });
        root.addEventListener("click", function (ev) {
          var b = ev.target.closest("[data-sec]"), el = b && root.querySelector("#so-sec" + b.dataset.sec);
          if (el) { K.haptic(); window.scrollTo(0, Math.max(0, el.getBoundingClientRect().top + window.scrollY - 110)); }
        });
        // opened from a search: go to the first section that mentions it
        var first = needle && root.querySelector(".so-sec.hit");
        if (first) K.after(60, function () { window.scrollTo(0, Math.max(0, first.getBoundingClientRect().top + window.scrollY - 110)); });
      });
    }
  });

  // ───────────────────────── settings ─────────────────────────
  var CAT_ICON = { timers: "clock", attacks: "swords", events: "flag", reminders: "gift" };
  var FX_ICON = { hunt: "claw", arena: "swords", ability: "bolt", tower: "podium", boss: "skull", log: "doc", box: "chest", hatch: "egg", fusion: "dna",
                  wheel: "wheel", feed: "heart", forge: "furnace", timer: "clock", fly: "star" };
  function sw(key, on, disabled) {
    return '<button class="so-switch' + (on ? " on" : "") + '" role="switch" aria-checked="' + (on ? "true" : "false") + '" data-act="notify" data-key="' + K.esc(key) + '"' + (disabled ? " disabled" : "") + "><i></i></button>";
  }

  var LEVELS = {
    low: ["Low", "خیلی سبک و سریع. بدون انیمیشن، با عکس‌های کوچیک"],
    medium: ["Medium", "سبک. انیمیشن‌های کوتاه و عکس‌های بهتر"],
    high: ["High", "کیفیت خوب. عکس‌های کامل و افکت‌های اصلی"],
    ultra: ["Ultra", "کیفیت خیلی خوب. همه‌ی افکت‌ها و صحنه‌ی زنده"]
  };
  function levelCards() {
    var q = K.quality;
    return '<div class="so-q" role="radiogroup" aria-label="کیفیت بازی">' + q.levels.map(function (l) {
      return '<button role="radio" aria-checked="' + (l === q.level) + '" data-act="quality" data-q="' + l + '" class="' + (l === q.level ? "on" : "") + '"><b><bdi>' + LEVELS[l][0] + "</bdi>" +
        (l === q.best ? "<em>پیشنهادی</em>" : "") + "</b><small>" + LEVELS[l][1] + "</small></button>"; }).join("") + "</div>";
  }
  // the page started again for a new quality level: back to where the player was
  K.comeBack = function () {
    var to = ""; try { to = sessionStorage.getItem("klBack") || ""; sessionStorage.removeItem("klBack"); } catch (e) {}
    if (to !== "so_settings" && to !== "home") return null;
    return function () {
      K.toast("کیفیت بازی: " + LEVELS[K.quality.level][0], "ok");
      if (to === "home") gearNext = true; else K.go(to);   // the lobby's first draw shows it (K.qualityIntro)
    };
  };
  /* Everybody plays at Ultra (owner 2026-12-22), so the lobby says that it can be lowered, lets the player
     do it on the spot, and then points at the gear where it lives. A beginner hears it only after some
     steps of the story: at the start it was one thing too many. Closed without an answer it comes back
     every 3 days; an answer or the «دیگه نشون نده» tick ends it. */
  function settled() { if (K.lead && K.lead.on()) return false; var me = K.me || {}; return me.guided != null ? me.guided >= 11 : (me.lab_level || 0) >= 3; }
  var gearNext = false;   // the lobby still owes the player this lesson
  function showGear() {
    gearNext = true;
    var gear = document.querySelector(".hud-gear");
    if (!gear || K.sheetOpen()) return false;
    var shown = K.tour([{ el: gear, title: "کیفیت بازی اینجاست", text: "هر وقت خواستی کیفیت رو کم یا زیاد کنی، این چرخ‌دنده رو بزن. «کیفیت بازی» همون بالای تنظیماته." }], null);
    if (shown) gearNext = false;
    return shown;
  }
  K.qualityIntro = function () {
    var q = K.quality;
    if (gearNext) return showGear();
    if (q.own || !settled() || K.off("quality") || K.sheetOpen() || document.querySelector(".rs, .coach, .hello, .of-modal")) return false;
    K.later("quality", 3);
    var left = false, answered = false;
    var box = K.sheet('<div class="grab"></div><div class="pad so-qi"><div class="ttl">کیفیت بازی رو انتخاب کن</div>' +
      '<p class="lead">الان روی <bdi><b>Ultra</b></bdi> هستی و همه‌ی افکت‌ها روشنه. اگه گوشیت کند یا داغ می‌شه، یا اینترنتت ضعیفه، کمترش کن تا روون‌تر بشه.</p>' + levelCards() +
      '<button class="btn primary lg block mt" data-close data-keep>همین <bdi>Ultra</bdi> خوبه</button>' + K.muteRow() + "</div>",
      { onClose: function () { if (left) return; if (answered || K.muted(box)) K.later("quality", K.NEVER); setTimeout(showGear, 350); } });
    box.addEventListener("click", function (ev) {
      if (ev.target.closest("[data-keep]")) answered = true;   // (this listener runs before the sheet's own close)
      var b = ev.target.closest("[data-q]"); if (!b) return;
      if (b.dataset.q === q.level) { answered = true; return K.closeSheet(); }
      K.haptic();
      if (!K.setQuality(b.dataset.q, "home")) { K.toast("گوشیت اجازه‌ی ذخیره‌ی این تنظیم رو نداد", "bad"); return; }
      left = true; K.closeSheet();
    });
    return true;
  };
  K.screen("so_settings", {
    title: "تنظیمات", tab: "more",
    render: function (root, params, ctx) {
      return K.api.get("social/settings/").then(function (d) {
        root.innerHTML = '<div class="h2" style="margin-top:6px">' + K.ic("star") + 'کیفیت بازی</div><p class="note so-qn">برای گوشی تو <bdi><b>' + LEVELS[K.quality.best][0] + "</b></bdi> پیشنهاد می‌شه.</p>" + levelCards() +
          '<div class="h2">' + K.ic("sliders") + 'انیمیشن‌ها</div><div id="so-fx"></div>' +
          '<div class="h2">' + K.ic("bell") + 'اعلان‌ها</div><div id="so-notif"></div>' +
          '<div class="h2">' + K.ic("flask") + 'اسم آزمایشگاه</div><div id="so-name"></div>' +
          // sound lives on this phone only (05_fx.js K.sfx), so it needs no request
          (K.setSound ? '<div class="h2">' + K.ic("bolt") + 'صدا</div><div class="panel list"><div><span class="ic t-accent">' + K.ic("bolt") +
            '</span><span class="t">افکت‌های صوتی<small>صدای دکمه‌ها، جایزه‌ها، برد و باخت</small></span><button class="so-switch' + (K.soundOn() ? " on" : "") +
            '" role="switch" aria-checked="' + (K.soundOn() ? "true" : "false") + '" data-act="sound"><i></i></button></div></div>' : "") +
          (K.tour ? '<div class="h2">' + K.ic("info") + 'آموزش</div><div class="panel list"><div><span class="ic t-accent">' + K.ic("info") +
            '</span><span class="t">آموزش قدم‌به‌قدم<small>دوباره ببین هر بخش صفحه‌ی اصلی چیکار می‌کنه</small></span><button class="btn sm" data-act="tour">نمایش</button></div></div>' : "") +
          '<div class="panel list mt"><div><span class="t">نمایش عملکرد<small>فریم، زمان پاسخ درخواست و افت تقریبی فریم در ثانیه</small></span>' +
          '<button role="switch" aria-label="نمایش عملکرد" data-act="perf" aria-checked="' + K.perfOn() + '" class="so-switch' + (K.perfOn() ? ' on' : '') + '"><i></i></button></div></div>' +
          (K.mutedNames().length ? '<div class="panel list mt"><div><span class="t">پنجره‌های مخفی‌شده<small>اونایی که تیک «نشون نده» زدی</small></span>' +
            '<button class="btn sm" data-act="unmute">دوباره نشون بده</button></div></div>' : "") +
          '<p class="note">بقیه‌ی تنظیمات حساب از داخل ربات در «پروفایل» در دسترسه.</p>';
        K.on(root, "unmute", function (el) {
          K.mutedNames().forEach(function (n) { K.later(n, 0); });
          el.closest(".panel").remove(); K.toast("پنجره‌های مخفی‌شده دوباره نشون داده می‌شن", "ok");
        });
        K.on(root, "quality", function (el) {
          if (el.dataset.q === K.quality.level && K.quality.own) return;
          K.haptic();
          if (!K.setQuality(el.dataset.q)) { K.toast("گوشیت اجازه‌ی ذخیره‌ی این تنظیم رو نداد", "bad"); return; }
          root.querySelectorAll("[data-q]").forEach(function (b) { b.classList.toggle("on", b === el); b.setAttribute("aria-checked", String(b === el)); });
        });
        K.on(root, "perf", function (el) {
          K.setPerf(!K.perfOn());
          el.classList.toggle("on", K.perfOn());
          el.setAttribute("aria-checked", String(K.perfOn()));
        });
        var fxEl = root.querySelector("#so-fx"), fxTab = "app";
        function fxSwitch(key, on, label) {
          return '<button class="so-switch' + (on ? " on" : "") + '" role="switch" aria-label="' + K.esc(label) + '" aria-checked="' + !!on + '" data-act="fx" data-key="' + key + '"><i></i></button>';
        }
        function drawFx() {
          var p = d.fx.filter(function (x) { return x.key === fxTab; })[0];
          fxEl.innerHTML = '<div class="seg">' + d.fx.slice().reverse().map(function (x) {
              return '<button data-act="fxtab" data-t="' + x.key + '" class="' + (x.key === fxTab ? "on" : "") + '">' + K.esc(x.title) + "</button>"; }).join("") + "</div>" +
            '<div class="panel list mt"><div><span class="ic" style="color:' + (p.on ? "var(--good)" : "var(--bad)") + '">' + K.ic("sliders") + '</span><span class="t">همه با هم<small>' + K.n(p.on) + " از " + K.n(p.of) + " روشنه</small></span>" + fxSwitch(p.key, p.on === p.of, "همه") + "</div></div>" +
            '<div class="panel list mt">' + p.items.map(function (i) {
              if (i.key === "a_ability") i = {...i, title:"نشانه‌گیری", desc:"بعد از نبرد برای پاداش اضافه شلیک کن."};
              return '<div><span class="ic t-accent">' + K.ic(FX_ICON[i.key.replace(/^a_/, "")] || "star") + '</span><span class="t">' + K.esc(i.title) + "<small>" + K.esc(i.desc) + "</small></span>" + fxSwitch(i.key, i.on, i.title) + "</div>";
            }).join("") + '</div><p class="note">خاموش که باشه، نتیجه همون لحظه می‌آد و هیچ جایزه‌ای کم نمی‌شه' + (fxTab === "app" ? "؛ فقط نشانه‌گیری جایزه‌ی اضافه داره" : "") + ".</p>";
        }
        K.on(root, "fxtab", function (el) { fxTab = el.dataset.t; K.haptic(); drawFx(); });
        K.on(root, "fx", function (el) {
          if (saving) return; saving = true;
          var on = !el.classList.contains("on");
          el.classList.toggle("on", on); K.haptic();
          K.api.post("social/settings/fx/", { key: el.dataset.key, on: on }).then(function (r) {
            saving = false; d.fx = r.fx; if (K.me) K.me.fx_off = r.fx_off; if (ctx.alive()) drawFx();
          }, function () { saving = false; if (ctx.alive()) drawFx(); });
        });
        var notif = root.querySelector("#so-notif"), nameEl = root.querySelector("#so-name"), saving = false;

        function drawNotif() {
          notif.innerHTML = '<div class="panel list"><div><span class="ic" style="color:' + (d.notifications_on ? "var(--good)" : "var(--bad)") + '">' + K.ic("bell") + '</span><span class="t">همه‌ی اعلان‌ها<small>' + (d.notifications_on ? "ربات برای موارد روشنِ پایین بهت پیام می‌ده" : "همه‌ی اعلان‌ها خاموشه؛ هیچ پیامی از ربات نمی‌گیری") + "</small></span>" + sw("all", d.notifications_on) + "</div></div>" +
            '<div class="panel list mt' + (d.notifications_on ? "" : " so-off") + '">' + d.categories.map(function (c) {
              return '<div><span class="ic t-accent">' + K.ic(CAT_ICON[c.key] || "bell") + '</span><span class="t">' + K.esc(c.title) + "<small>" + K.esc(c.desc) + "</small></span>" + sw(c.key, c.on, !d.notifications_on) + "</div>";
            }).join("") + "</div>" +
            '<p class="note">اعلان‌های هم‌زمان توی یک پیام می‌آن و رویدادها و یادآوری‌ها روزی حداکثر ۴ تا هستن.</p>';
        }
        function drawName() {
          nameEl.innerHTML = '<div class="panel pad"><div class="sm muted">اسم فعلی</div><div class="so-labname">' + K.esc(d.lab_name || "—") + "</div>" +
            '<input class="input" id="so-newname" maxlength="' + Number(d.name_max) + '" placeholder="اسم جدید (حداکثر ' + Number(d.name_max) + ' کاراکتر)" autocomplete="off">' +
            '<div class="flex between mt"><span class="sm">' + (d.rename_free ? '<span class="t-good b">اولین تغییر اسم رایگانه</span>' : "هزینه: " + K.amounts({ diamonds: d.rename_cost })) + "</span>" +
            '<button class="btn primary" data-act="rename">' + K.ic("edit") + "تغییر اسم</button></div></div>" +
            '<p class="note">اسم آزمایشگاه باید یکتا باشه. هزینه‌ی تغییر اسم هر بار بیشتر می‌شه.</p>';
        }
        drawFx(); drawNotif(); drawName();

        K.on(root, "tour", function () { K.tourAgain = true; K.go("home"); });
        K.on(root, "sound", function (el) {
          var on = !el.classList.contains("on");
          el.classList.toggle("on", on); el.setAttribute("aria-checked", on ? "true" : "false");
          K.setSound(on); K.haptic(); if (on) setTimeout(function () { K.sfx("collect"); }, 250);
        });
        K.on(root, "notify", function (el) {
          if (saving) return; saving = true;   // one switch at a time: each answer redraws all of them
          var key = el.dataset.key, on = !el.classList.contains("on");
          el.classList.toggle("on", on); K.haptic();
          K.api.post("social/settings/notify/", { key: key, on: on }).then(function (r) {
            saving = false; d.notifications_on = r.notifications_on; d.categories = r.categories; drawNotif();
          }, function () { saving = false; drawNotif(); });
        });
        K.on(root, "rename", function (el) {
          var input = root.querySelector("#so-newname"), name = input.value;
          if (!name.trim()) { K.toast("اسم جدید رو بنویس.", "err"); input.focus(); return; }
          K.api.post("social/settings/rename/", { name: name, dry: true }, el).then(function (chk) {
            return K.confirm({ title: "تغییر اسم آزمایشگاه", icon: "edit", ok: chk.cost ? "تأیید و پرداخت" : "تأیید", cancel: "انصراف",
              html: "<p>اسم آزمایشگاهت می‌شه «<b>" + K.esc(chk.name) + "</b>».<br>" + (chk.cost ? "هزینه: <b>" + K.n(chk.cost) + "</b> الماس" : "این بار رایگانه.") + "</p>" }).then(function (yes) {
              if (!yes) return;
              return K.api.post("social/settings/rename/", { name: name, cost: chk.cost }, el).then(function (r) {
                K.haptic("ok"); K.toast("اسم آزمایشگاهت شد «" + r.name + "»", "ok");
                d = r; if (ctx.alive()) drawName();          // the new name and the next price came with the answer
                K.refreshMe().catch(function () {});       // the home screen shows the lab name
              });
            });
          }).catch(function () {});
        });
      });
    }
  });

  // ───────────────────────── entry points ─────────────────────────
  K.hub("more", { id: "alliance", title: "اتحاد", sub: "اعضا، خزانه، جنگ و جدول‌ها", icon: "users", color: "var(--water)", go: "so_alliance", order: 40 });
  K.hub("more", { id: "guide", title: "راهنما", sub: "همه‌چیز درباره‌ی بازی", icon: "doc", color: "var(--good)", go: "so_guide", order: 90 });
  K.hub("more", { id: "settings", title: "تنظیمات", sub: "انیمیشن‌ها، کیفیت بازی، اعلان‌ها و صدا", icon: "sliders", color: "var(--muted)", go: "so_settings", order: 95 });
})(window.K);
