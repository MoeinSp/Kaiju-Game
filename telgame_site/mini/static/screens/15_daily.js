/* The daily loop: «پاداش امروز» (dy_today), the missions and their weekly box track
   (dy_missions), the story quest «قدم بعدی» (dy_story) and the daily wheel (dy_wheel).
   Two blocks on the home screen (the story card, the «پاداش امروز» card) and two tiles in
   the «بیشتر» hub. API: daily/…
   A few helpers are shared with 43_dispatch.js through K.dy. */
(function (K) {
  "use strict";

  K.addIcons({
    dy_fast: '<path d="m4 6.500 7 5.500-7 5.500zM13 6.500l7 5.500-7 5.500z"/>'
  });

  var DOT = ' <span class="faint">·</span> ';
  function num(x) { return Number(x || 0).toLocaleString("en-US"); }
  function reduced() { return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches); }

  // ───────────────────────── rewards ─────────────────────────
  function speedupText(s) { var m = Number(s.minutes); return "کارت سرعت " + (m % 60 === 0 ? (m / 60) + " ساعته" : m + " دقیقه‌ای"); }
  function capsuleText(c) { return num(c.count) + " غذای " + c.label; }
  /* the parts of a reward that are not a currency (food, speed-up card, box tickets) → [html] */
  function extras(o) {
    var out = [];
    if (!o) return out;
    if (o.capsule) out.push(K.ic("food") + "<span>" + K.esc(capsuleText(o.capsule)) + "</span>");
    if (o.speedup) out.push(K.ic("dy_fast") + "<span>" + K.esc(speedupText(o.speedup)) + "</span>");
    if (o.tickets) out.push(K.ic("ticket") + "<span>" + num(o.tickets) + " بلیط باکس</span>");
    return out;
  }
  /* a whole reward on one (wrapping) line */
  function rewardLine(o) {
    var parts = [], a = K.amounts(o || {});
    if (a) parts.push(a);
    extras(o).forEach(function (h) { parts.push('<span class="b dy-x">' + h + "</span>"); });
    return parts.join(DOT);
  }
  function doneMissions(list) {
    if (!list || !list.length) return "";
    return '<div class="pad"><div class="dy-done"><div class="dy-done-h">' + K.ic("target") + (list.length > 1 ? num(list.length) + " مأموریت تکمیل شد" : "یه مأموریت تکمیل شد") + "</div>" +
      list.map(function (m) {
        return '<div class="dy-done-r"><b>' + K.esc(m.label) + "</b>" + (m.weekly ? ' <span class="xs muted">هفتگی</span>' : "") +
          '<div class="sm">' + rewardLine(m) + (m.points ? DOT + '<span class="t-gold b">' + K.ic("star") + " " + K.n(m.points) + " امتیاز</span>" : "") + "</div></div>";
      }).join("") + "</div></div>";
  }
  /* Reward reveal — K.reward plus: a block of extra html (o.html), the missions the action
     completed (o.missions) and a «جدید» flag on the creatures won (o.fresh). → Promise */
  function reveal(o) {
    return new Promise(function (resolve) {
      var chips = [], box = null;
      if (K.fxHold) K.fxHold();   // 05_fx.js: the bar's numbers wait, then the loot flies into it on close
      [["coins", "coin", "t-coin"], ["dna", "dna", "t-dna"], ["diamonds", "diamond", "t-diamond"],
       ["dust", "mdust", "t-coin"], ["shards", "mshard", "t-gold"], ["skin_shards", "skin_shard", "t-dna"], ["xp", "xp", "t-xp"]].forEach(function (c) {
        if (o[c[0]]) chips.push('<span class="it ' + c[2] + '">' + K.ic(c[1]) + '<span class="num" style="color:var(--text)">+' + num(o[c[0]]) + (c[0] === "xp" ? " XP" : "") + "</span></span>");
      });
      (o.extra || []).forEach(function (h) { chips.push('<span class="it">' + h + "</span>"); });
      var cards = (o.creatures || []).map(function (c) { return K.creatureTile(c, { tag: "div", flag: o.fresh ? "جدید" : "" }); })
        .concat((o.items || []).map(function (e) { return K.itemTile(e, { tag: "div" }); })).join("");
      box = K.sheet('<div class="grab"></div><div class="loot"><div class="burst">' + K.ic(o.icon || "gift") + "</div><h3>" + K.esc(o.title || "جایزه گرفتی!") + "</h3>" +
        (o.text ? "<p>" + K.esc(o.text) + "</p>" : "") + (chips.length ? '<div class="items">' + chips.join("") + "</div>" : "") + (cards ? '<div class="cards">' + cards + "</div>" : "") + "</div>" +
        (o.html || "") + doneMissions(o.missions) +
        '<div class="pad" style="margin-top:16px"><button class="btn primary block" data-close>' + K.esc(o.button || "عالیه") + "</button></div>",
        { onClose: function () { if (K.fxRelease) K.fxRelease(box && box.querySelector(".loot"), o); resolve(); } });
      K.haptic("ok");
    });
  }

  // ───────────────────────── navigation to other areas ─────────────────────────
  /* The bot's menu actions (a story quest's «menu:hunt», the quick buttons of «پاداش امروز»)
     → app screens. Other areas are written by other modules; the first registered name wins
     and an unregistered one gets the router's «هنوز آماده نیست» toast. */
  var ROUTES = {
    hunt: ["hunt", "hu_home", "hu_hunt", "hunt_home"],
    arena: ["arena", "ar_home", "ar_arena", "arena_home"],
    mugen_tower: ["tower", "hu_tower", "tw_home", "mugen_tower", "mugen"],
    biocrate: ["sh_boxes", "boxes", "sh_box", "sh_home", "biocrate"],
    alliance_info: ["alliance", "so_alliance", "al_home", "sc_alliance"],
    worldboss: ["wb_boss"], tournament: ["tr_home"], festival: ["ev_festival"], events: ["ev_week", "ev_home", "ev_events"],
    chests: ["ar_chests", "chests", "arena_chests"],
    missions: ["dy_missions"], wheel: ["dy_wheel"], dispatch: ["dp_home"], breeding: ["br_cave"], today: ["dy_today"], story: ["dy_story"]
  };
  var HUB_ID = { mugen_tower: "tower", biocrate: "boxes", alliance_info: "alliance", worldboss: "boss", events: "week" };
  function goAction(action, params) {
    if (action === "buildings") { if (K.hasScreen("bs_buildings")) K.go("bs_buildings"); else K.tab("base"); return; }
    if (action === "feed") { if (K.me && K.me.active) K.go("cr_feed", { id: K.me.active.id }); else K.tab("creatures"); return; }
    if (action === "upgrade") { if (K.me && K.me.active) K.go("creature", { id: K.me.active.id }); else K.tab("creatures"); return; }
    var names = ROUTES[action] || [action];
    for (var i = 0; i < names.length; i++) if (K.hasScreen(names[i])) { K.go(names[i], params); return; }
    var tile = K.hubTile && K.hubTile(HUB_ID[action] || action);   // whatever screen that module registered its tile with
    if (tile && tile.go && K.hasScreen(tile.go)) { K.go(tile.go, tile.params); return; }
    K.go(names[0], params);
  }

  /* Countdowns: <span class="timer" data-until="<unix seconds>">. ONE interval per screen that
     re-reads the timers on every tick, so redrawing part of a screen never stacks intervals
     (and the text is there on the first paint). Returns the tick function. */
  function ticker(root, onDone) {
    function tick() {
      var now = Date.now() / 1000;
      Array.prototype.forEach.call(root.querySelectorAll("[data-until]"), function (el) {
        if (el._done) return;
        var left = Number(el.dataset.until) - now;
        if (left <= 0) { el._done = true; el.classList.add("done"); el.innerHTML = K.ic("check") + K.esc(el.dataset.done || "آماده"); if (onDone) onDone(el); }
        else el.innerHTML = K.ic("clock") + '<span class="num">' + (el.dataset.fmt === "long" ? K.dur(left) : K.clock(left)) + "</span>";
      });
    }
    tick(); K.every(1000, tick);
    return tick;
  }
  function untilOf(seconds) { return Math.round(Date.now() / 1000 + Number(seconds || 0)); }

  K.dy = { reveal: reveal, extras: extras, rewardLine: rewardLine, speedupText: speedupText, capsuleText: capsuleText, go: goAction, num: num, ticker: ticker };

  // ───────────────────────── home summary (the lobby's data; also feeds the shop / event tile badges) ─────────────────────────
  var last = null, homeP = null;
  function homeData() {
    if (!homeP) {
      var p = homeP = K.api.get("daily/home/").then(function (d) { last = d; return d; });
      setTimeout(function () { if (homeP === p) homeP = null; }, 1500);
    }
    return homeP;
  }
  function touch(key, value) { if (last) last[key] = value; }
  K.dy.last = function () { return last; };
  K.dy.touch = touch;
  K.dy.home = homeData;   // 10_home.js (the lobby)
  /* «دریافت همه» from anywhere (the lobby's banner): collect, show what came, forget the cached summary */
  K.dy.collectAll = function (btn) {
    return K.api.post("daily/today/collect/", {}, btn).then(function (r) {
      K.invalidate("profile/creatures/", "profile/equipment/"); homeP = null;
      if (r.empty) { K.toast("چیزی برای دریافت نبود."); return r; }
      return collectSheet(r).then(function () { return r; });
    });
  };

  // ───────────────────────── story quest ─────────────────────────
  function questCard(q, big) {
    var ratio = q.target ? q.cur / q.target : 0;
    return '<div class="panel pad dy-quest' + (q.done ? " done" : "") + '">' +
      "<" + (big ? "div" : 'button data-act="dy-story"') + ' class="dy-quest-top"><span class="ico-box lg" style="color:' + (q.done ? "var(--good)" : "var(--accent)") + '">' + K.ic(q.done ? "check" : "flag") + "</span>" +
      '<span class="grow"><span class="xs muted dy-block">' + K.esc(q.chapter_name) + DOT + "قدم " + K.n(q.step) + " از " + K.n(q.total) + "</span>" +
      '<b class="dy-quest-t">' + K.esc(q.title) + "</b></span>" + (big ? "" : '<span class="faint">' + K.ic("chevron") + "</span>") + "</" + (big ? "div" : "button") + ">" +
      (big ? '<p class="dy-quest-d">' + K.esc(q.desc) + "</p>" : "") +
      '<div class="dy-quest-p">' + K.bar(ratio, q.done ? "good" : "") + '<span class="num xs b">' + num(q.cur) + " / " + num(q.target) + "</span></div>" +
      '<div class="dy-quest-r sm"><span class="muted">' + K.ic("gift") + " پاداش:</span> " + rewardLine(q.reward) + "</div>" +
      (q.done ? '<button class="btn gold block" data-act="dy-claim">' + K.ic("gift") + "دریافت پاداش</button>"
              : q.cta ? '<button class="btn primary block" data-act="dy-cta" data-go="' + K.esc(q.cta) + '">' + K.esc(q.cta_label || "بزن بریم") + K.ic("chevron") + "</button>" : "") +
      "</div>";
  }
  function bindQuest(root, after) {
    var busy = false;
    K.on(root, "dy-story", function () { K.go("dy_story"); });
    K.on(root, "dy-cta", function (el) { goAction(el.dataset.go); });
    K.on(root, "dy-claim", function (el) {
      if (busy) return; busy = true;
      K.api.post("daily/story/claim/", {}, el).then(function (r) {
        busy = false;
        if (last) last.quest = r.next;
        after(r);   // the screen shows the next step behind the reward sheet
        var freed = r.creatures || [];
        if (freed.length) K.invalidate("profile/creatures/");
        var gear = r.items || [];
        if (gear.length) K.invalidate("profile/equipment/");
        reveal({ icon: "flag", title: r.chapter_done ? "فصل " + r.chapter_done.n + " تموم شد!" : "مأموریت انجام شد!", text: r.title + (r.chapter_done ? " · " + r.chapter_done.text : "") + (freed.length > 1 ? " · " + freed.length + " کایجوی زندانی آزاد شدن و به تیمت پیوستن" : freed.length ? " · یه کایجوی تازه بهت پیوست" : "") +
                   (gear.length ? " · برای قدم بعدی هم تجهیزات هدیه گرفتی" : ""),
                 creatures: freed, items: gear, fresh: true, coins: r.reward.coins, dna: r.reward.dna, diamonds: r.reward.diamonds,
                 extra: extras(r.reward), button: r.chapter_done && r.next ? "ادامه" : r.next ? "قدم بعدی" : "عالیه" });
      }, function () { busy = false; });
    });
  }

  K.screen("dy_story", {
    title: "قدم بعدی", tab: "home",
    render: function (root, params, ctx) {
      return K.api.get("daily/story/").then(function (d) {
        function draw(q) {
          if (!q) { root.innerHTML = K.state("flag", "داستان رو تموم کردی", "همه‌ی مأموریت‌های داستانی انجام شدن. از مأموریت‌های روزانه و هفتگی جا نمونی!", '<button class="btn primary" data-act="dy-missions" style="margin-top:16px">' + K.ic("target") + "مأموریت‌ها</button>"); return; }
          root.innerHTML = '<div class="panel pad dy-chapter"><div class="flex between"><b>' + K.esc(q.chapter_name) + '</b><span class="sm muted">قدم ' + K.n(q.step) + " از " + K.n(q.total) + "</span></div>" +
            K.bar((q.step - 1) / Math.max(1, q.total), "gold", "thick") + "</div>" +
            '<div class="mt"></div>' + questCard(q, true) +
            '<div class="callout mt">' + K.ic("info") + "<span>" + (!q.done && q.chapter > 1 && q.step === 1 ? "این شروع یه فصل تازه‌ست. هر وقت خواستی شروعش کن؛ همین‌جا منتظرت می‌مونه." : q.done ? "این قدم رو انجام دادی؛ پاداشت رو بگیر تا قدم بعدی باز بشه." : "هر قدم که تموم بشه پاداشش رو می‌گیری و قدم بعدی باز می‌شه.") + "</span></div>";
        }
        draw(d.quest);
        K.on(root, "dy-missions", function () { K.replace("dy_missions"); });
        bindQuest(root, function (r) { if (ctx.alive()) { draw(r.next); window.scrollTo(0, 0); } });
      });
    }
  });

  // ───────────────────────── «پاداش امروز» ─────────────────────────
  var RES = {
    coins: ["coin", "var(--coin)"], dna: ["dna", "var(--dna)"], diamonds: ["gem", "var(--diamond)"],
    dust: ["mdust", "var(--coin)"], metal_dust: ["mdust", "var(--coin)"]
  };
  var SEC_ICON = { building: "building", dispatch: "compass", gift: "gift", wheel: "wheel", box: "box" };
  var BOX_TIER = { bronze: "برنزی", silver: "نقره‌ای" };

  function row(icon, color, title, small, value, go) {
    return "<" + (go ? 'button data-act="dy-go" data-go="' + go + '"' : "div") + '><span class="ic" style="color:' + color + '">' + K.ic(icon) + "</span>" +
      '<span class="t">' + title + (small ? "<small>" + small + "</small>" : "") + "</span>" + (value ? '<span class="v">' + value + "</span>" : "") +
      (go ? '<span class="chev">' + K.ic("chevron") + "</span>" : "") + "</" + (go ? "button" : "div") + ">";
  }
  function readyRow(r) {
    if (r.kind === "building") { var s = RES[r.resource] || RES.coins; return row(s[0], s[1], K.esc(r.label), "", '<span class="num" style="color:' + s[1] + '">+' + num(r.amount) + "</span>"); }
    if (r.kind === "dispatch") return row("compass", "var(--accent)", K.n(r.count) + " هیولا از مأموریت برگشته", "جایزه‌شون آماده‌ست", "", "dispatch");
    if (r.kind === "event") return row("calendar", "var(--accent-2)", "جایزه‌ی روزانه‌ی رویداد", rewardLine(r.reward));
    if (r.kind === "story") return row("flag", "var(--good)", "پاداش مأموریت داستانی", K.esc(r.label) + (rewardLine(r.reward) ? "<br>" + rewardLine(r.reward) : ""), "", "story");
    if (r.kind === "wheel" && r.gold) return row("crown", "var(--gold)", "گردونه‌ی طلایی امروز", "می‌تونی خودت هم بچرخونیش", "", "wheel");
    if (r.kind === "wheel") return row("wheel", "var(--accent-2)", "گردونه‌ی رایگان امروز", "می‌تونی خودت هم بچرخونیش", "", "wheel");
    if (r.kind === "free_box") return row("box", "var(--rare)", K.n(r.count) + " باکس رایگان", K.esc((r.tiers || []).map(function (t) { return BOX_TIER[t] || t; }).join(" و ")));
    if (r.kind === "chest") return row("chest", "var(--gold)", K.n(r.count) + " جعبه‌ی آرنا", "آماده‌ی باز شدن");
    if (r.kind === "mission_box") return row("gift", "var(--gold)", K.n(r.count) + " باکس مأموریت", "از مسیر باکس‌های هفته", "", "boxes");
    return "";
  }
  function collectSheet(r) {
    var html = r.sections.map(function (s) {
      return '<div class="dy-sec"><div class="dy-sec-h">' + K.ic(SEC_ICON[s.kind] || "gift") + K.esc(s.title) + "</div>" +
        s.lines.map(function (l) { return '<div class="dy-ln' + (l.sub ? " sub" : "") + (l.tone ? " " + l.tone : "") + '">' + (l.tone === "bonus" ? K.ic("spark") : l.tone === "level" ? K.ic("up") : "") + K.esc(l.text) + "</div>"; }).join("") + "</div>";
    }).join("");
    return reveal({ title: "همه رو گرفتی!", coins: r.totals.coins, dna: r.totals.dna, diamonds: r.totals.diamonds,
                    dust: r.totals.dust, shards: r.totals.shards, creatures: r.creatures, items: r.items, fresh: true,
                    html: html ? '<div class="pad dy-secs">' + html + "</div>" : "", missions: r.missions });
  }
  function todayHtml(d) {
    var art = (K.meta && K.meta.art && K.meta.art.missions) || "", has = d.ready.length > 0, html = "", live = "";
    var auto = d.ready.some(function (r) { return r.kind === "wheel" || r.kind === "free_box" || r.kind === "chest" || r.kind === "mission_box"; });
    html += '<div class="banner dy-hero' + (has ? " has" : "") + '"' + (art ? ' style="background-image:url(\'' + art + '\')"' : "") + '><div class="grow">' +
      '<div class="dy-hero-k">' + K.ic(has ? "gift" : "calcheck") + "پاداش امروز</div>" +
      '<div class="ttl">' + (has ? K.n(d.collectable) + " جایزه منتظرته" : "همه رو گرفتی") + "</div>" +
      '<div class="sm dy-hero-s">' + (has ? "یک‌جا همه رو بگیر" : "ساختمون‌ها که پر شدن یا هیولایی که برگشت، همین‌جا پیداش می‌شه.") + "</div>" +
      (has ? '<button class="btn gold lg block dy-hero-b" data-act="dy-collect">' + K.ic("gift") + 'دریافت همه<span class="cost num">' + num(d.collectable) + "</span></button>" : "") + "</div></div>";
    if (has) {
      html += '<div class="h2">' + K.ic("gift") + 'آماده‌ی دریافت</div><div class="panel list">' + d.ready.map(readyRow).join("") + "</div>" +
        (auto ? '<p class="note" style="margin-top:8px">«دریافت همه» گردونه رو هم می‌چرخونه و باکس‌ها و جعبه‌های آماده رو باز می‌کنه.</p>' : "");
    }
    if (d.boss) live += row("skull", "var(--bad)", "غول سرگردان اینجاست!", K.esc(d.boss.name) + DOT + K.n(d.boss.hits_left) + " ضربه داری", "", "worldboss");
    if (d.tournament_open) live += row("trophy", "var(--gold)", "ثبت‌نام جام آخر هفته بازه", "رایگانه", "", "tournament");
    if (d.festival) live += row("spark", "var(--" + (K.EL_ICON[d.festival.element] ? d.festival.element : "accent") + ")", "جشنواره‌ی «" + K.esc(d.festival.title) + "» در جریانه", "از همه‌ی کارهات سکه‌ی جشنواره می‌افته", "", "festival");
    if (d.rule) live += row("calendar", "var(--accent-2)", "قانون این هفته", K.esc(d.rule), "", "events");
    if (live) html += '<div class="h2">' + K.ic("bolt") + 'الان فعاله</div><div class="panel list glow">' + live + "</div>";

    var left = d.missions_total - d.missions_done, todo = "";
    todo += row("target", "var(--accent)", "مأموریت‌های امروز", left > 0 ? (d.next_box ? "تا باکس بعدی " + K.n(d.next_box.left) + " امتیاز" : "") : "همه رو انجام دادی",
                '<span class="num">' + num(d.missions_done) + " / " + num(d.missions_total) + "</span>", "missions");
    if (d.can_dispatch) todo += row("compass", "var(--accent)", "می‌تونی یه هیولا بفرستی مأموریت", "جایگاه خالی و مأموریت باز داری", "", "dispatch");
    todo += row("bolt", "var(--energy)", "انرژی", "", '<span class="num">' + num(d.energy) + " / " + num(d.max_energy) + "</span>");
    return html + '<div class="h2">' + K.ic("list") + 'کارهای امروز</div><div class="panel list">' + todo + "</div>" +
      '<div class="btns mt"><button class="btn" data-act="dy-go" data-go="hunt">' + K.ic("target") + 'شکار</button><button class="btn" data-act="dy-go" data-go="arena">' + K.ic("swords") + "آرنا</button></div>";
  }
  /* keep the home card / hub badges in step with what the screen just learned */
  function syncHome(d) {
    if (!last) return;
    last.collectable = d.collectable; last.waiting = d.waiting; last.wheel = d.ready.some(function (r) { return r.kind === "wheel"; });
    var mb = d.ready.filter(function (r) { return r.kind === "mission_box"; })[0], fb = d.ready.filter(function (r) { return r.kind === "free_box"; })[0];
    last.boxes_ready = mb ? mb.count : 0; last.free_boxes = fb ? fb.count : 0;
  }

  K.screen("dy_today", {
    title: "پاداش امروز", tab: "home",
    render: function (root, params, ctx) {
      return K.api.get("daily/today/").then(function (d) {
        var busy = false;
        function draw() { root.innerHTML = todayHtml(d); syncHome(d); }
        draw();
        K.on(root, "dy-go", function (el) {
          if (el.dataset.go === "boxes") K.go("dy_missions", { tab: "b" }); else goAction(el.dataset.go);
        });
        K.on(root, "dy-collect", function (el) {
          if (busy) return; busy = true;
          K.api.post("daily/today/collect/", {}, el).then(function (r) {
            busy = false;
            K.invalidate("profile/creatures/", "profile/equipment/");
            if (r.today) { d = r.today; if (ctx.alive()) { draw(); window.scrollTo(0, 0); } }   // the new screen came with the answer
            else ctx.reload();
            if (r.empty) { K.toast("چیزی برای دریافت نبود."); return; }
            collectSheet(r);
          }, function () { busy = false; ctx.reload(); });
        });
      });
    }
  });

  // ───────────────────────── missions ─────────────────────────
  var mTab = "d";
  var TIER = { silver: ["chest", "#c9d3e6"], golden: ["chest", "var(--gold)"], magical: ["crystal", "var(--epic)"], mega: ["crown", "var(--mythic)"] };

  /* one card per mission, all the same shape: icon, title, a bar with the numbers on it, the
     reward and its points. A finished one turns green and moves to the end. */
  function ratioOf(m) { return m.done ? 1 : m.target ? Math.max(0, Math.min(1, (m.progress || 0) / m.target)) : 0; }
  function missionRow(m) {
    var r = ratioOf(m);
    return '<div class="dy-mc' + (m.done ? " done" : r >= 0.75 ? " near" : "") + '"><span class="dy-mc-ic">' + K.ic(m.done ? "check" : "target") + "</span>" +
      '<div class="grow"><b class="dy-mc-t">' + K.esc(m.label) + "</b>" +
      '<div class="dy-mc-bar"><i style="width:' + (r * 100).toFixed(1) + '%"></i><span class="num">' + (m.done ? "انجام شد" : num(m.progress) + " / " + num(m.target)) + "</span></div>" +
      '<div class="dy-mc-rw">' + rewardLine(m) + '<span class="dy-mc-pt">' + K.ic("star") + K.n(m.points) + "</span></div></div></div>";
  }
  /* filter chips over the list: all / ready to take (the boxes) / in progress / finished */
  var mFilter = "all";
  var FILTERS = [["all", "همه"], ["ready", "آماده‌ی دریافت"], ["doing", "در جریان"], ["done", "تمام‌شده"]];
  function filterChips(list, readyBoxes) {
    var n = { all: list.length, ready: readyBoxes, doing: list.filter(function (m) { return !m.done; }).length, done: list.filter(function (m) { return m.done; }).length };
    return '<div class="dy-flt">' + FILTERS.map(function (f) {
      return '<button class="dy-chip' + (f[0] === mFilter ? " on" : "") + (f[0] === "ready" && n.ready ? " hot" : "") + '" data-act="dy-flt" data-f="' + f[0] + '">' + f[1] +
        '<span class="num">' + n[f[0]] + "</span></button>";
    }).join("") + "</div>";
  }
  function missionList(list, readyBoxes) {
    var todo = list.filter(function (m) { return !m.done; }).sort(function (a, b) { return ratioOf(b) - ratioOf(a); });   // the closest to done first
    var done = list.filter(function (m) { return m.done; });
    var shown = mFilter === "doing" ? todo : mFilter === "done" ? done : todo.concat(done);
    var empty = mFilter === "done" ? "هنوز هیچ‌کدوم تموم نشده" : mFilter === "doing" ? "همه رو انجام دادی!" : "";
    return filterChips(list, readyBoxes) + (!todo.length && mFilter === "all" ? '<div class="callout good mb">' + K.ic("check") + "<span>همه رو انجام دادی!</span></div>" : "") +
      (shown.length ? '<div class="dy-ms">' + shown.map(missionRow).join("") + "</div>" : '<div class="dy-empty muted">' + empty + "</div>");
  }
  function boxRow(b, points) {
    var t = TIER[b.tier] || TIER.silver, ready = b.reached && !b.opened;
    return '<div class="dy-box' + (b.opened ? " opened" : ready ? " ready" : " locked") + (b.tier === "mega" ? " mega" : "") + '" style="--bc:' + t[1] + '">' +
      '<span class="dy-box-ic">' + K.ic(b.opened ? "check" : b.reached ? t[0] : "lock") + "</span>" +
      '<div class="grow"><b>' + K.esc(b.name || "باکس") + '</b><small class="dy-block muted">پله‌ی ' + K.n(b.index) + DOT + K.n(b.need) + " امتیاز</small></div>" +
      (b.opened ? '<span class="tag" style="color:var(--good)">' + K.ic("check") + "باز شد</span>"
        : ready ? '<button class="btn gold sm" data-act="dy-box" data-i="' + b.index + '">' + K.ic("gift") + "باز کن</button>"
        : '<span class="sm muted">' + K.n(b.need - points) + " امتیاز مونده</span>") + "</div>";
  }

  K.screen("dy_missions", {
    title: "مأموریت‌ها", tab: "more",
    render: function (root, params, ctx) {
      if (params.tab) { mTab = params.tab; params.tab = ""; }
      return K.api.get("daily/missions/").then(function (d) {
        var weekEnd = untilOf(d.reset_in), dayEnd = untilOf(d.day_reset_in), busy = false;
        function draw() {
          var ready = d.boxes.filter(function (b) { return b.reached && !b.opened; });
          var next = d.boxes.filter(function (b) { return !b.reached; })[0];
          var target = next ? next.need : (d.boxes.length ? d.boxes[d.boxes.length - 1].need : 1);
          var dLeft = d.daily.filter(function (m) { return !m.done; }).length, wLeft = d.weekly.filter(function (m) { return !m.done; }).length;
          touch("boxes_ready", ready.length);

          var html = '<div class="panel pad dy-pts"><div class="flex between"><b>' + K.ic("star") + ' امتیاز این هفته</b><span class="b t-gold num">' + num(d.points) + '<small class="muted"> / ' + num(target) + "</small></span></div>" +
            '<div class="dy-rail">' + K.bar(Math.min(d.points, target) / Math.max(1, target), "gold", "thick") + "</div>" +
            '<div class="dy-steps">' + d.boxes.map(function (b) {
              var t = TIER[b.tier] || TIER.silver;
              return '<span class="dy-step' + (b.opened ? " opened" : b.reached ? " ready" : "") + '" style="--bc:' + t[1] + '">' + K.ic(b.opened ? "check" : t[0]) + '<small class="num">' + num(b.need) + "</small></span>";
            }).join("") + "</div>" +
            '<div class="sm muted" style="margin-top:8px">' + (next ? "تا «" + K.esc(next.name) + "»: <b style=\"color:var(--text)\">" + K.n(next.need - d.points) + "</b> امتیاز" : "به همه‌ی باکس‌های این هفته رسیدی") + "</div>" +
            (ready.length ? '<button class="btn gold block mt" data-act="dy-tab" data-t="b">' + K.ic("gift") + K.n(ready.length) + " باکس آماده‌ی باز شدنه</button>" : "") + "</div>" +
            '<div class="seg mt">' + [["d", "روزانه", dLeft], ["w", "هفتگی", wLeft], ["b", "باکس‌ها", ready.length]].map(function (t) {
              return '<button data-act="dy-tab" data-t="' + t[0] + '">' + t[1] + (t[0] === "b" && t[2] ? '<span class="cnt">' + t[2] + "</span>" : "") + "</button>";
            }).join("") + "</div>";

          html += '<div data-pane="d"><div class="dy-ph"><b>مأموریت‌های امروز</b><span class="sm muted">' + K.frac(d.today_points, d.today_max) + " امتیاز</span></div>" + missionList(d.daily, ready.length) +
            '<p class="note">ریست روزانه (نیمه‌شب تهران): <span class="timer" data-until="' + dayEnd + '" data-done="ریست شد"></span></p></div>';
          html += '<div data-pane="w"><div class="dy-ph"><b>مأموریت‌های هفتگی</b><span class="sm muted">کل هفته وقت داری</span></div>' + missionList(d.weekly, ready.length) +
            '<p class="note">ریست هفتگی (دوشنبه، نیمه‌شب تهران): <span class="timer" data-until="' + weekEnd + '" data-fmt="long" data-done="ریست شد"></span></p></div>';
          html += '<div data-pane="b"><div class="callout mb">' + K.ic("info") + "<span>با هر مأموریت امتیاز می‌گیری؛ به هر پله که برسی یه باکس باز می‌کنی. آخرین پله «باکس امگا»ست: برای کسی که تقریباً همه‌ی مأموریت‌های هفته رو انجام بده.</span></div>" +
            '<div class="panel dy-track">' + d.boxes.map(function (b) { return boxRow(b, d.points); }).join("") + "</div>" +
            '<p class="note">سقف امتیاز هفته: ' + K.n(d.max_points) + DOT + 'ریست: <span class="timer" data-until="' + weekEnd + '" data-fmt="long" data-done="ریست شد"></span></p></div>';
          root.innerHTML = html;
          show();
        }
        function show() {
          Array.prototype.forEach.call(root.querySelectorAll("[data-pane]"), function (p) { p.hidden = p.dataset.pane !== mTab; });
          Array.prototype.forEach.call(root.querySelectorAll(".seg button"), function (b) { b.classList.toggle("on", b.dataset.t === mTab); });
        }
        if (mTab !== "d" && mTab !== "w" && mTab !== "b") mTab = "d";
        draw();
        var fired = false, tick = ticker(root, function () { if (fired) return; fired = true; K.after(1500, ctx.reload); });
        K.on(root, "dy-tab", function (el) { K.haptic(); mTab = el.dataset.t; show(); });
        // «آماده‌ی دریافت» is about the boxes: it opens their tab; the others filter the list in place
        K.on(root, "dy-flt", function (el) {
          K.haptic();
          if (el.dataset.f === "ready") { mTab = "b"; show(); return; }
          mFilter = el.dataset.f; draw(); tick();
        });
        K.on(root, "dy-box", function (el) {
          if (busy) return; busy = true;
          K.api.post("daily/missions/box/", { index: +el.dataset.i }, el).then(function (r) {
            busy = false;
            K.invalidate("profile/creatures/", "profile/equipment/");
            // the only thing an opened box changes on this screen is its own «opened» mark
            d.boxes.forEach(function (b) { if (b.index === r.index) b.opened = true; });
            mTab = "b";
            if (ctx.alive()) { draw(); tick(); }
            reveal({ icon: "chest", title: r.name + " باز شد!", coins: r.coins, dna: r.dna, diamonds: r.diamonds, dust: r.dust, shards: r.shards, creatures: r.creatures, items: r.items, fresh: true });
          }, function () { busy = false; ctx.reload(); });
        });
      });
    }
  });

  // ───────────────────────── wheel ─────────────────────────
  /* Two wheels (game/wheel.py): the daily one and the golden one of the gold subscription. The slices, their
     amounts for THIS player and their odds come from the server; the spin answers with the slice it hit. */
  var KIND = { coins: ["coin", "#ffc857"], creature: ["claw", "#ff6b3d"], dna: ["dna", "#5ee6a8"], speedup: ["dy_fast", "#a98bff"], diamonds: ["gem", "#6fd3ff"],
               dust: ["hammer", "#f0c798"], skin_shards: ["mask", "#ff8bd6"], equipment: ["swords", "#8fb4ff"], jackpot: ["crown", "#ff4d6d"], food: ["food", "#ffd08a"] };
  var STEP = 30, wheelTab = "daily";

  function sliceText(s) {
    var n = Number(s.amount || 0);
    if (s.kind === "creature") return "هیولا";
    if (s.kind === "equipment") return "تجهیز";
    if (s.kind === "jackpot") return "جک‌پات";
    if (s.kind === "speedup") return s.amount % 60 ? s.amount * s.count + " دقیقه" : s.count + " ساعت";
    if (s.kind === "food") return s.label;
    return n >= 1e6 ? (Math.floor(n / 1e4) / 100).toFixed(n >= 1e7 ? 1 : 2) + "M" : n >= 1e4 ? Math.floor(n / 1e3) + "K" : n.toLocaleString("en-US");
  }
  function wheelSvg(slices, gold) {
    var R = 90, rim = gold ? "#ffd66b" : "rgba(255,200,87,.8)", s = '<svg viewBox="-100 -100 200 200" aria-hidden="true"><defs><radialGradient id="dy-wg" cx="50%" cy="50%" r="50%"><stop offset="55%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity=".45"/></radialGradient></defs>';
    function pt(deg, r) { var a = deg * Math.PI / 180; return (r * Math.sin(a)).toFixed(2) + " " + (-r * Math.cos(a)).toFixed(2); }
    slices.forEach(function (g, i) {
      var a0 = i * STEP - STEP / 2, off = g.off;
      s += '<path class="dy-slice" data-i="' + i + '" d="M0 0L' + pt(a0, R) + "A" + R + " " + R + " 0 0 1 " + pt(a0 + STEP, R) + 'Z" fill="' + (off ? "#0b0f19" : KIND[g.kind][1]) + '" fill-opacity="' + (off ? ".9" : g.big ? ".5" : i % 2 ? ".16" : ".26") + '" stroke="rgba(255,255,255,.16)" stroke-width=".8"/>';
    });
    s += '<circle r="' + R + '" fill="url(#dy-wg)"/>';
    slices.forEach(function (g, i) {
      var k = KIND[g.kind];
      s += '<g transform="rotate(' + (i * STEP) + ')"' + (g.off ? ' opacity=".28"' : "") + '><g transform="translate(-9 -85) scale(.75)" fill="none" stroke="' + k[1] + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (K.icons[k[0]] || "") + "</g>" +
        '<text class="dy-wlbl" data-i="' + i + '" x="0" y="-58" text-anchor="middle" dominant-baseline="central" font-size="7.6" font-weight="800" fill="#f4f7ff">' + sliceText(g) + "</text></g>";
    });
    return s + '<circle r="' + R + '" fill="none" stroke="' + rim + '" stroke-width="3"/><circle r="21" fill="' + (gold ? "#3a2606" : "#131927") + '" stroke="' + rim + '" stroke-width="2.5"/>' +
      '<g transform="translate(-10 -10) scale(.84)" fill="none" stroke="#ffc857" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + K.icons[gold ? "crown" : "star"] + "</g></svg>";
  }
  /* Persian read upside down is unreadable: every label that sits in the lower half of the wheel
     (at the disc's current turn `deg`) is flipped around its own centre so it reads upright. */
  function orientLabels(root, deg) {
    [].forEach.call(root.querySelectorAll(".dy-wlbl"), function (t) {
      var a = (((+t.getAttribute("data-i") * STEP + deg) % 360) + 360) % 360;
      if (a > 90 && a < 270) t.setAttribute("transform", "rotate(180 0 -58)"); else t.removeAttribute("transform");
    });
  }
  /* the ring of bulbs around the wheel (it does not turn) */
  function bulbs() {
    var out = "", n = 16;
    for (var i = 0; i < n; i++) { var a = i * 2 * Math.PI / n; out += '<i style="left:' + (50 + 48.2 * Math.sin(a)).toFixed(2) + "%;top:" + (50 - 48.2 * Math.cos(a)).toFixed(2) + '%"></i>'; }
    return '<div class="dy-wheel-bulbs">' + out + "</div>";
  }
  function wheelReveal(r) {
    return reveal({
      icon: KIND[r.kind][0],
      title: r.kind === "jackpot" ? "جک‌پات!" : r.kind === "creature" ? "یه هیولای جدید!" : r.kind === "equipment" ? "یه تجهیز جدید!" : r.big ? "جایزه‌ی چرخش بزرگ" : r.wheel === "gold" ? "جایزه‌ی گردونه‌ی طلایی" : "جایزه‌ی گردونه",
      text: r.kind === "jackpot" ? "" : r.label, coins: r.coins, dna: r.dna, diamonds: r.diamonds, dust: r.dust, skin_shards: r.skin_shards, extra: extras(r), creatures: r.creatures, items: r.items, fresh: true, missions: r.missions
    });
  }
  function streakRow(w) {
    var out = "";
    for (var i = 1; i <= w.streak_need; i++) out += '<i class="' + (i <= w.streak ? "on" : "") + (i === w.streak_need ? " last" : "") + '">' + (i === w.streak_need ? K.ic("crown") : i <= w.streak ? K.ic("check") : i) + "</i>";
    return '<div class="panel pad dy-streak' + (w.big ? " big" : "") + '"><div class="flex between"><b>' + (w.big ? "امروز چرخش بزرگه!" : "روزهای پشت‌سرهم") + '</b><span class="xs muted">' +
      (w.big ? "جایزه‌های کوچیک حذف شدن" : "روز 7: فقط جایزه‌های درشت") + '</span></div><div class="dy-days">' + out + "</div></div>";
  }

  K.screen("dy_wheel", {
    title: "گردونه‌ی شانس", tab: "more",
    render: function (root, params, ctx) {
      if (params && params.wheel) wheelTab = params.wheel;
      return K.api.get("daily/wheel/").then(function (d) {
        if (d.gold_hidden) wheelTab = "daily";
        var busy = false, resetAt = untilOf(d.reset_in), wrap, disc, foot, fired = false;
        function waiting() { return Number(d.daily.available) + Number(d.gold.available); }
        function drawFoot() {
          var w = d[wheelTab], locked = wheelTab === "gold" && !w.member;
          wrap.classList.toggle("off", !w.available && !locked);
          foot.innerHTML = (w.available
            ? '<button class="btn gold lg block" data-act="dy-spin">' + K.ic(wheelTab === "gold" ? "crown" : "wheel") + (w.big ? "چرخش بزرگ" : "بچرخون") + "</button>"
            : locked ? '<button class="btn gold lg block" data-act="dy-vip">' + K.ic("crown") + "باز کردن با اشتراک طلایی</button>"
            : '<div class="panel pad center"><b class="dy-block">چرخش امروز این گردونه رو زدی</b><span class="sm muted">چرخش بعدی: </span><span class="timer" data-until="' + resetAt + '" data-done="آماده‌ست"></span></div>') +
            (wheelTab === "daily" ? streakRow(w) : "") +
            (d.newcomer_days ? '<div class="callout good mt">' + K.ic("gift") + '<span>هدیه‌ی تازه‌وارد: الماس‌های گردونه تا <b class="num">' + K.n(d.newcomer_days) + "</b> روز دیگه بیشتره.</span></div>" : "");
        }
        function draw() {
          var w = d[wheelTab], gold = wheelTab === "gold";
          touch("wheel", waiting());
          // in the tutorial there is one wheel; the golden one of the subscription shows up later
          root.innerHTML = (d.gold_hidden ? "" : '<div class="seg"><button data-act="dy-tab" data-w="daily" class="' + (gold ? "" : "on") + '">' + K.ic("wheel") + "روزانه" + (d.daily.available ? '<span class="cnt">1</span>' : "") + "</button>" +
              '<button data-act="dy-tab" data-w="gold" class="' + (gold ? "on" : "") + '">' + K.ic("crown") + "طلایی" + (d.gold.available ? '<span class="cnt">1</span>' : "") + "</button></div>") +
            '<div class="dy-wheel' + (gold ? " gold" : w.big ? " mega" : "") + '">' + bulbs() + '<span class="dy-wheel-pin"></span><button class="dy-wheel-disc" data-act="' + (gold && !w.member ? "dy-vip" : "dy-spin") + '" aria-label="بچرخون">' + wheelSvg(w.slices, gold) + "</button></div>" +
            '<div id="dy-wfoot"></div>' +
            '<div class="h2">' + K.ic("gift") + (gold ? "جایزه‌های گردونه‌ی طلایی" : "جایزه‌های امروز") + '</div><div class="panel dy-odds">' +
            w.slices.filter(function (s) { return !s.off; }).sort(function (a, b) { return Number(b.big) - Number(a.big); }).map(function (s) {
              var k = KIND[s.kind];
              return '<div class="dy-odd"><span style="color:' + k[1] + '">' + K.ic(k[0]) + '</span><span class="t">' + K.esc(s.label) + "</span></div>";
            }).join("") + "</div>" +
            '<p class="note">' + (d.gold_hidden ? "هرچی هیولات قوی‌تر بشه، جایزه‌های گردونه هم بزرگ‌تر می‌شه." : "طلا، دی‌ان‌ای و الماس با قدرت قوی‌ترین هیولات حساب می‌شه، تا سقف واقعی قدرت بازی.") + "</p>";
          wrap = root.querySelector(".dy-wheel"); disc = root.querySelector(".dy-wheel-disc"); foot = root.querySelector("#dy-wfoot");
          drawFoot(); orientLabels(root, 0);
        }
        draw();
        var tick = ticker(root, function () { if (fired) return; fired = true; K.after(1200, ctx.reload); });

        K.on(root, "dy-tab", function (el) {
          if (busy) return;
          K.haptic(); wheelTab = el.getAttribute("data-w"); draw(); tick();
        });
        K.on(root, "dy-vip", function () { if (K.hasScreen("sh_vip")) K.go("sh_vip"); });
        K.on(root, "dy-spin", function () {
          if (busy || !d[wheelTab].available) return;
          busy = true;
          var btn = foot.querySelector(".btn");
          K.api.post("daily/wheel/spin/", { wheel: wheelTab }, btn).then(function (r) {
            touch("wheel", waiting() - 1);
            if (r.creatures.length) K.invalidate("profile/creatures/");
            if (r.items.length) K.invalidate("profile/equipment/");
            var i = r.index, deg = 360 * 6 - i * STEP + (Math.random() - 0.5) * STEP * 0.6, quick = reduced() || K.fxOff("a_wheel"), spinMs = quick ? 300 : 5000;
            if (btn) btn.disabled = true;
            wrap.classList.add("spin");
            disc.style.transform = "rotate(" + deg.toFixed(1) + "deg)";
            K.haptic("hit");
            // a few light ticks while it slows down (cleared by the router if the player leaves)
            if (!quick) [350, 750, 1200, 1750, 2400, 3150, 4000].forEach(function (ms) { K.after(ms, function () { K.haptic(); }); });
            setTimeout(function () {
              if (!ctx.alive()) { K.toast("جایزه‌ی گردونه: " + r.label, "ok"); return; }
              wrap.classList.remove("spin"); wrap.classList.add("won");
              orientLabels(root, deg);
              var slice = root.querySelector('.dy-slice[data-i="' + i + '"]');
              if (slice) slice.classList.add("hit");
              K.after(quick ? 0 : 550, function () {
                // the spin's own answer carries both wheels' new state — no second request
                d = r.state; resetAt = untilOf(d.reset_in); busy = false;
                wrap.classList.remove("won"); drawFoot(); tick();
                var cnt = root.querySelector(".seg .on .cnt"); if (cnt) cnt.remove();
                wheelReveal(r);
              });
            }, spinMs);
          }, function () { busy = false; ctx.reload(); });
        });
      });
    }
  });

  // ───────────────────────── hub tiles ─────────────────────────
  K.hub("more", { id: "missions", title: "مأموریت‌ها", sub: "روزانه، هفتگی و باکس‌ها", icon: "target", color: "var(--accent)", go: "dy_missions", order: 20,
                  badge: function () { return last ? last.boxes_ready : 0; } });
  K.hub("more", { id: "wheel", title: "گردونه", sub: "چرخش رایگان هر روز", icon: "wheel", color: "var(--gold)", go: "dy_wheel", order: 22,
                  badge: function () { return last ? Number(last.wheel) : 0; } });
})(window.K);
