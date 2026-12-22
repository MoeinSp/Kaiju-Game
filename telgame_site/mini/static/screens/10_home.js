/* Home: a game «lobby». Top: the player's card (avatar with level, name, XP bar, league and cups).
   Middle: the active kaiju big and frameless, with picture tiles down both sides (daily rewards,
   missions, wheel, events | shop, chests, dungeon, alliance) and the season pass above it.
   Bottom: the next story goal, how many players are around, the mode tabs (hunt / arena /
   dungeon) and one big «نبرد» button for the chosen mode.
   Light on purpose: no endless blur/particle animations, small thumbnails for every tile, and
   only the few most-opened screens are fetched ahead, once the phone is idle. */
(function (K) {
  "use strict";

  /* Fetched quietly once per visit when the phone is idle, so these open at once (the most-opened
     screens, web log 2026-10-29). Everything else loads when it is opened — 39 requests at start
     made the app feel slow on weak phones. */
  var PREFETCH = ["profile/creatures/", "hunt/", "arena/", "daily/today/", "daily/missions/", "shop/store/"];
  var PREFETCH_CACHED = ["profile/creatures/"];   // read through K.api.cached
  var prefetched = false;
  function slowNet() {
    var c = navigator.connection || {};
    return K.quality.level === "low" || !!c.saveData || /(^|-)2g$/.test(c.effectiveType || "");
  }
  function idle(fn) { if (window.requestIdleCallback) requestIdleCallback(fn, { timeout: 4000 }); else setTimeout(fn, 2500); }

  /* the three fight modes under the big button: [tile id, tab label, subtitle] */
  var MODES = [["hunt", "شکار", "حریف هم‌قدرت پیدا کن"], ["arena", "آرنا", "کاپ بگیر و بالا برو"], ["dungeon", "سیاه‌چال", "طبقه به طبقه پایین برو"]];
  function modeNow() { try { var m = localStorage.getItem("kmode"); for (var i = 0; i < MODES.length; i++) if (MODES[i][0] === m) return m; } catch (e) {} return "hunt"; }
  function setMode(m) { try { localStorage.setItem("kmode", m); } catch (e) {} }

  function badgeOf(id) { var v = K.badges && K.badges[id]; return v === "live" ? "live" : Number(v) || 0; }
  function tileGo(id) { var t = K.hubTile(id); return t ? t.go : null; }
  function dot(n) { return n === "live" ? '<i class="lb-dot live"></i>' : n ? '<i class="lb-dot num">' + (n > 99 ? "99+" : n) + "</i>" : ""; }
  var LOCK = '<svg class="lb-lock" viewBox="0 0 12 13" aria-hidden="true"><rect x="1" y="5.5" width="10" height="7" rx="2" fill="currentColor"/><path d="M3.3 5.5V4a2.7 2.7 0 0 1 5.4 0v1.5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>';
  var ARROW = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 5 7.5 12l7 7" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  /* the player's card: avatar (the active kaiju) with the lab level, name + VIP, the XP bar with
     its numbers, and the league with the cups */
  function card(me, d) {
    var lp = me.lab_progress || {}, ratio = Math.max(0, Math.min(1, lp.ratio || 0));
    var league = me.league || {}, cups = me.res && me.res.cup != null ? me.res.cup : (K.res && K.res.cup);
    var ava = me.active && me.active.img ? K.sized(me.active.home_art || me.active.img, "s") : "";
    var lgArt = K.hubArt({ id: "league", art: "league" }, "s");
    return '<div class="lb-card">' +
      '<button class="lb-ava" data-act="profile"' + (ava ? ' style="background-image:url(' + ava + ')"' : "") + '><b class="num">' + me.lab_level + "</b></button>" +
      '<button class="lb-who" data-act="profile"><span class="lb-nm"><span class="cut">' + K.esc(me.lab_name) + "</span>" +
        (me.subscription ? '<i class="lb-vip">VIP</i>' : "") +
        (d && d.players > 0 ? '<span class="lb-on" title="بازیکن‌های این ساعت"><i></i><b class="num">' + K.n(d.players) + "</b> فعال</span>" : "") + "</span>" +
        '<span class="lb-xp"><i style="width:' + (ratio * 100).toFixed(1) + '%"></i><span class="num">' +
          (lp.span ? K.short(lp.into || 0) + " / " + K.short(lp.span) : Math.round(ratio * 100) + "%") + "</span></span></button>" +
      '<button class="lb-lg" data-act="go" data-go="' + (tileGo("league") || tileGo("leaderboard") || "") + '">' +
        '<span class="lb-lg-t"><small class="cut">' + K.esc(league.name || "لیگ") + '</small><b class="num">' + K.n(cups || 0) + "</b></span>" +
        (lgArt ? '<img src="' + lgArt + '" alt="" decoding="async">' : "") + "</button></div>";
  }

  /* a picture tile at the side of the stage */
  function tile(id, label, badge, go, act) {
    var t = K.hubTile(id) || { id: id, art: id === "today" ? "cat_rewards" : id }, art = K.hubArt(t, "s"), need = K.hubTile(id) ? K.hallNeed(t, K.me || {}) : 0;
    return '<button class="lb-tile' + (need ? " locked" : "") + '" data-act="' + (act || "go") + '"' + (go ? ' data-go="' + go + '"' : "") + ' data-tile="' + id + '">' +
      '<span class="lb-art">' + (art ? '<img src="' + art + '" alt="" decoding="async">' : "") + (need ? LOCK : "") + "</span>" +
      (need ? "" : dot(badge)) + '<small class="cut">' + label + "</small></button>";
  }

  /* the season pass as a strip above the kaiju (from hall 2) */
  function passStrip(p) {
    if (!p) return "";
    var r = p.span ? Math.max(0, Math.min(1, p.into / p.span)) : 1, art = K.hubArt({ id: "pass", art: "battlepass" }, "m");
    return '<button class="lb-pass" data-act="go" data-go="' + (tileGo("pass") || "") + '">' + (art ? '<img src="' + art + '" alt="" decoding="async">' : "") +
      '<b class="lb-pass-t cut">پاس فصلی</b>' + (p.claim ? '<i class="lb-dot num">' + p.claim + "</i>" : "") +
      '<span class="lb-pass-row"><i class="lb-lv num">' + p.tier + '</i><span class="lb-pass-bar"><i style="width:' + (r * 100).toFixed(1) + '%"></i>' +
      '<span class="num">' + (p.tier >= p.max ? "کامل" : K.frac(p.into, p.span)) + "</span></span>" +
      '<i class="lb-lv next num">' + Math.min(p.max, p.tier + 1) + "</i></span></button>";
  }

  /* The active kaiju standing on a rift pedestal, its name in Nastaliq on a dark plaque.
     Every kaiju card is the same 4:3 picture with the kaiju in the middle and an English caption
     strip from 86% of its height down: .lb-pic shows the middle 80% × 1–86% of it, so the whole
     body is in (wide wings too), the caption never is, and the feet land on the plate. */
  var PED = '<svg viewBox="0 0 180 46" aria-hidden="true">' +
    '<defs><linearGradient id="pedMetal"><stop stop-color="#55300e"/><stop offset=".18" stop-color="#fff3ae"/><stop offset=".38" stop-color="#b66921"/><stop offset=".5" stop-color="#fff6ca"/><stop offset=".8" stop-color="#cd832d"/><stop offset="1" stop-color="#ffe799"/></linearGradient>' +
    '<radialGradient id="pedPool"><stop stop-color="white"/><stop offset=".22" stop-color="#86fbff"/><stop offset=".62" stop-color="#168aab"/><stop offset=".9" stop-color="#061125"/><stop offset="1" stop-color="#298ba1"/></radialGradient></defs>' +
    '<ellipse cx="90" cy="33" rx="83" ry="12" fill="#020815" opacity=".8"/>' +
    '<path d="M3 16v9Q10 42 90 43Q170 42 177 25v-9" fill="#0a1425" stroke="url(#pedMetal)" stroke-width="2"/>' +
    '<ellipse cx="90" cy="21" rx="86" ry="17" stroke="#55edff" stroke-width="2"/>' +
    '<ellipse cx="90" cy="16" rx="87" ry="17" fill="url(#pedPool)" stroke="url(#pedMetal)" stroke-width="3"/>' +
    '<ellipse class="ped-orbit" cx="90" cy="16" rx="80" ry="14" fill="none" stroke="#ffedac" stroke-width="2" stroke-dasharray="9 3 2 3"/>' +
    '<ellipse cx="90" cy="16" rx="65" ry="10" stroke="#98ffff" fill="none"/>' +
    '<path fill="#142039" stroke="url(#pedMetal)" stroke-width="2" d="M9 20L30 28L57 33L76 35L90 30L104 35L123 33L150 28L171 20L160 33L106 41L90 46L74 41L20 33Z"/>' +
    '<path d="M78 36L90 29L102 36L90 46Z" fill="#0086b5" stroke="#ffe294" stroke-width="2"/><path d="M81 36L90 31L99 36L90 38Z" fill="white"/></svg>';
  function stage(a) {
    if (!a) return '<div class="lb-hero empty"><span class="muted">هنوز هیولای فعال نداری</span></div>';
    return '<button class="lb-hero ' + a.rarity + '" data-act="creature" data-id="' + a.id + '" style="--elc:var(--' + a.element + ')">' +
      '<span class="lb-pic' + (a.home_art ? " lb-skin" : "") + '"><img src="' + K.sized(a.home_art || a.img, "l") + '" alt="" decoding="async">' + K.shadowFx(a) + (a.home_art ? K.skinFx(a.home_skin || "") + (K.isExclusive(a.home_skin) ? K.serialTag(a.serial) : "") : "") + "</span>" + (K.motes ? K.motes(a.element) : "") +
      '<span class="lb-ped">' + PED + "</span>" +
      '<span class="lb-plate"><b class="lb-kn">' + K.esc(a.name) + "</b></span>" +
      '<span class="lb-st">' + K.elTag(a.element) + '<span class="lb-chip">' + K.stars(a.star) + '</span><span class="lb-chip">' + K.ic("power") + '<b class="num">' + K.n(a.power) + "</b></span></span></button>";
  }

  /* what's live right now: small chips over the stage */
  function liveStrip(d) {
    var out = [];
    if (d.boss) out.push('<button class="lb-live" style="--c:var(--bad)" data-act="go" data-go="' + (tileGo("boss") || "") + '">' + K.ic("skull") + '<span class="cut">غول سرگردان · ' + K.n(d.boss.hits_left) + " ضربه</span></button>");
    if (d.tournament_open) out.push('<button class="lb-live" style="--c:var(--gold)" data-act="go" data-go="' + (tileGo("tournament") || "") + '">' + K.ic("trophy") + '<span class="cut">ثبت‌نام جام بازه</span></button>');
    if (d.festival) out.push('<button class="lb-live" style="--c:var(--accent-2)" data-act="go" data-go="' + (tileGo("festival") || "") + '">' + K.ic("spark") + '<span class="cut">' + K.esc(d.festival.title) + "</span></button>");
    var al = d.alchemy;
    if (al) out.push('<button class="lb-live" style="--c:#c77bff" data-act="go" data-go="' + (al.picks ? "cp_pick" : "mk_market") + '">' + K.ic(al.picks ? "star" : "flask") +
      '<span class="cut">' + (al.picks ? "اساطیریت رو انتخاب کن" : K.esc(al.full) + " پر شده") + "</span></button>");
    return out.length ? '<div class="lb-strip">' + out.join("") + "</div>" : "";
  }

  function rewardChip(rw) {
    rw = rw || {};
    if (rw.diamonds) return '<span class="lb-rw gem">+' + K.n(rw.diamonds) + " الماس</span>";
    if (rw.coins) return '<span class="lb-rw">+' + K.short(rw.coins) + " طلا</span>";
    if (rw.dna) return '<span class="lb-rw dna">+' + K.short(rw.dna) + " DNA</span>";
    return "";
  }
  /* «هدف بعدی»: the story quest as one card with its step, progress and reward */
  function goal(q, me) {
    if (!q) return levelGoal(me);
    var ratio = q.target ? Math.min(1, q.cur / q.target) : 0;
    return '<button class="lb-goal' + (q.done ? " done" : "") + '" data-act="quest">' +
      '<span class="grow"><small class="cut">' + (q.done ? "پاداشت آماده‌ست!" : "هدف بعدی" + (q.total ? " · مرحله " + q.step + " از " + q.total : "")) + "</small>" +
      '<b class="cut">' + K.esc(q.title) + "</b>" +
      '<span class="lb-g-row"><span class="lb-g-bar"><i style="width:' + (ratio * 100).toFixed(1) + '%"></i></span>' +
      '<span class="lb-g-n num">' + K.short(Math.min(q.cur, q.target)) + "/" + K.short(q.target) + "</span>" + rewardChip(q.reward) + "</span></span>" +
      '<span class="lb-g-go">' + (q.done ? K.ic("gift") : ARROW) + "</span></button>";
  }

  /* no story step left: the next lab level is the goal (from the profile's XP numbers) */
  function levelGoal(me) {
    var lp = me && me.lab_progress; if (!lp || !lp.span) return "";
    var ratio = Math.max(0, Math.min(1, lp.ratio || 0));
    return '<button class="lb-goal" data-act="profile"><span class="grow"><small class="cut">هدف بعدی · سطح آزمایشگاه</small>' +
      "<b class=\"cut\">به سطح " + (Number(me.lab_level) + 1) + " برس</b>" +
      '<span class="lb-g-row"><span class="lb-g-bar"><i style="width:' + (ratio * 100).toFixed(1) + '%"></i></span>' +
      '<span class="lb-g-n num">' + K.short(lp.into || 0) + "/" + K.short(lp.span) + " XP</span></span></span>" +
      '<span class="lb-g-go">' + ARROW + "</span></button>";
  }

  /* «دریافت همه», beside the mode tabs whenever something is waiting */
  function infoRow(d) {
    var col = d.collectable > 0 ? '<button class="lb-collect" data-act="collect">' + K.ic("gift") + '<span class="cut">دریافت همه</span><b class="num">' + K.n(d.collectable) + "</b></button>" : "";
    return col ? '<div class="lb-info">' + col + "</div>" : "";
  }

  /* «نبرد»: a neon glass bar with a big medal on its start edge; colour, icon and the small number
     (a hunt's energy, the cups, this week's deepest floor) follow the chosen mode */
  var FIGHT_IC = {
    hunt: '<circle cx="5.6" cy="10" r="2.3"/><circle cx="9.4" cy="5.6" r="2.4"/><circle cx="14.6" cy="5.6" r="2.4"/><circle cx="18.4" cy="10" r="2.3"/><path d="M12 10.8c-3.4 0-6.4 4.6-6.4 7.2 0 2 1.6 2.9 3.3 2.9 1.3 0 2-.6 3.1-.6s1.8.6 3.1.6c1.7 0 3.3-.9 3.3-2.9 0-2.6-3-7.2-6.4-7.2z"/>',
    arena: '<path d="M7 3.5h10v5a5 5 0 0 1-10 0z"/><path d="M7 5.5H4.2a3.2 3.2 0 0 0 3.6 4.4M17 5.5h2.8a3.2 3.2 0 0 1-3.6 4.4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M12 13.5v3.5M8 20.5h8l-1-3.5h-6z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    dungeon: '<path d="M4.5 21V10.5a7.5 7.5 0 0 1 15 0V21z" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"/><path d="M9 21v-9.5M12 21V8M15 21v-9.5M7 15h10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
  };
  var CHIP_IC = {
    hunt: '<path d="M13.4 2.8 6.4 13h4.6l-1.4 8.2 7.6-10.4h-4.7z" fill="#ffd84a"/>',
    arena: '<path d="M7 3.5h10v5a5 5 0 0 1-10 0zM12 13.5v4M8 20.5h8" fill="#ffc857" stroke="#ffc857" stroke-width="1.8"/>',
    dungeon: '<path d="M3 20h5v-4h4v-4h4V8h5" fill="none" stroke="#c9b3ff" stroke-width="2.4" stroke-linejoin="round"/>'
  };
  function fightChip(mode, me, d) {
    var f = (d && d.fight) || {}, v = null;
    if (mode === "hunt") v = K.n(f.hunt_cost || 1);
    else if (mode === "arena") { var c = me.res && me.res.cup != null ? me.res.cup : (K.res && K.res.cup); v = c != null ? K.n(c) : null; }
    else if (f.dungeon_floor) v = "طبقه " + K.n(f.dungeon_floor);
    return v == null ? "" : '<span class="lb-fchip"><svg viewBox="0 0 24 24" aria-hidden="true">' + CHIP_IC[mode] + "</svg><b><bdi>" + v + "</bdi></b></span>";
  }

  function modes(me, d) {
    d = d || {};
    var cur = modeNow(), m = MODES.filter(function (x) { return x[0] === cur; })[0];
    var t = K.hubTile(cur), need = t ? K.hallNeed(t, me) : 0;
    if (need || !t || !K.unlocked("modes")) { cur = "hunt"; m = MODES[0]; }
    return (!K.unlocked("modes") ? "" : '<div class="lb-modes fm-' + cur + '">' + MODES.map(function (x) {
      var tt = K.hubTile(x[0]), lk = tt ? K.hallNeed(tt, me) : 0;
      return '<button class="lb-mode' + (x[0] === cur ? " on" : "") + (lk ? " locked" : "") + '" data-act="mode" data-mode="' + x[0] + '"><span class="cut">' + x[1] + "</span>" + (lk ? LOCK : "") + dot(lk ? 0 : badgeOf(x[0])) + "</button>";
    }).join("") + "</div>") +
      '<button class="lb-fight fm-' + cur + '" style="--war-art:url(' + K.asset("img/bg_battle.jpg") + ')" data-act="fight" data-mode="' + cur + '" aria-label="نبرد · ' + m[1] + '">' +
        '<span class="lb-sheen" aria-hidden="true"></span><span class="lb-med"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">' + FIGHT_IC[cur] + "</svg></span>" +
        '<span class="lb-ft"><b class="cut">نبرد</b><small class="cut">' + m[2] + "</small></span>" + fightChip(cur, me, d) + "</button>";
  }

  /* «حالت تازه‌کار»: a tile not reached yet is left out (K.GUIDE in core.js) */
  function only(list) { return list.filter(function (h) { var m = /data-tile="([^"]+)"/.exec(h); return !m || K.unlocked(m[1]); }); }
  function lobby(me, d) {
    d = d || {};
    var guided = K.guided();
    var right = [
      tile("missions", "مأموریت‌ها", badgeOf("missions"), tileGo("missions")),
      tile("today", "پاداش امروز", d.collectable ? d.collectable : (d.waiting ? "live" : 0), "", "today"),
      tile("wheel", "گردونه", d.wheel ? "live" : badgeOf("wheel"), tileGo("wheel")),
      tile(d.festival ? "festival" : "week", "رویدادها", badgeOf("week") || badgeOf("festival"), tileGo(d.festival ? "festival" : "week")),
    ];
    var left = [
      tile("shop", "فروشگاه", badgeOf("shop") || badgeOf("boxes") || (d.free_boxes || 0), tileGo("shop")),
      tile("chests", "جعبه‌ها", badgeOf("chests"), tileGo("chests")),
      tile("dungeon", "سیاه‌چال", badgeOf("dungeon"), tileGo("dungeon")),
      tile("alliance", "اتحاد", badgeOf("alliance"), tileGo("alliance")),
    ];
    right = only(right); left = only(left);
    return '<div class="lobby' + (guided ? " guided" : "") + '">' +
      '<div class="lb-bg" style="background-image:url(' + K.asset("img/bg_home.jpg") + ')">' + (K.seasonFx ? K.seasonFx() : "") + "</div>" +
      card(me, d) +
      '<div class="lb-stage"><div class="lb-side">' + right.join("") + '</div><div class="lb-mid' + (d.pass ? " has-pass" : "") + '">' + (guided ? "" : passStrip(d.pass) + liveStrip(d)) + stage(me.active) +
      // the «پیشنهاد ویژه» bubble (08_offers.js) floats at the corner of the stage
      '<div class="lb-tl">' + (K.offers && K.unlocked("shop") ? K.offers.bubble() : "") + "</div></div>" +
      '<div class="lb-side">' + left.join("") + "</div></div>" +
      '<div class="lb-bottom">' + goal(d.quest, me) + (K.unlocked("today") ? infoRow(d) : "") + modes(me, d) + "</div>" +
      "</div>";
  }

  /* opened from the bot's «آموزش در مینی‌اپ» (?go=tour): links run right after the app opened on
     the home tab, before the lobby's first draw — the flag alone makes that draw replay the tour */
  K.onLink.push(function (go) { if (go === "tour") K.tourAgain = true; });
  /* «اولین ورود» (owner 2026-12-11): a newcomer's first Mini App visit starts with a moment — their
     kaiju waits as a dark shape in a glass capsule; one tap and light bursts in its element colour,
     the colours flood in, the name appears and three lines say why the app is the better way to play.
     «بزن بریم» hands over to the lobby tour. Shown while the tour is unseen (it saves the seen key). */
  function welcome(a, awake, offerHunt, cue, reveal, drop) {
    return new Promise(function (resolve) {
      var ov = document.createElement("div"), woke = false;
      ov.className = "hello " + (a.rarity || "") + "";
      ov.style.setProperty("--elc", "var(--" + (a.element || "accent") + ")");
      var sparks = ""; for (var i = 0; i < 16; i++) sparks += '<i style="--x:' + (Math.random() * 100).toFixed(0) + "%;--d:" + (4 + Math.random() * 4).toFixed(1) + "s;--w:-" + (Math.random() * 6).toFixed(1) + 's"></i>';
      ov.innerHTML = '<div class="hl-bg" style="background-image:url(' + K.asset("img/bg_home.jpg") + ')"></div><div class="hl-rays"></div><div class="hl-sparks">' + sparks + "</div>" +
        '<div class="hl-top"><small>به مینی‌اپ Kaiju Legends خوش اومدی</small><b class="hl-q">یه چیزی توی کپسول منتظرته…</b></div>' +
        '<button class="hl-cap" aria-label="بیدارش کن"><span class="hl-glass"></span><img src="' + K.esc(K.sized(a.img, "m")) + '" alt=""><span class="hl-flash"></span></button>' +
        '<div class="hl-tap">' + K.ic("spark") + "بزن تا بیدارش کنی</div>" +
        '<div class="hl-after"><div class="hl-name">' + K.esc(a.name) + "</div>" +
        '<div class="hl-tags">' + (K.rarTag && a.rarity ? K.rarTag(a.rarity) : "") + (K.elTag && a.element ? K.elTag(a.element) : "") + "</div>" +
        '<div class="hl-lines"><p>' + K.ic("swords") + "<span><b>نبردها رو زنده ببین</b>ضربه‌ها، قدرت‌ها و جایزه‌ها جلوی چشمت</span></p>" +
        "<p>" + K.ic("gift") + "<span><b>همه‌ی جایزه‌ها با یه لمس</b>معدن‌ها، گردونه و جعبه‌ها همه یه‌جا</span></p>" +
        "<p>" + K.ic("target") + "<span><b>همیشه بدونی چیکار کنی</b>هدف بعدی و مسیر یادگیری همیشه جلوته</span></p></div>" +
        '<button class="btn gold lg block hl-go">' + K.ic("play") + "بزن بریم!</button><small class=\"hl-same\">همون حساب ربات؛ هر کاری اینجا بکنی اونجا هم هست.</small></div>";
      document.body.appendChild(ov);
      requestAnimationFrame(function () { ov.classList.add("on"); });
      if (awake) {
        woke = true;
        ov.classList.add("woke", "hl-born");
        if (reveal) {
          ov.classList.add("hl-awaken");
          ov.querySelector(".hl-bg").style.backgroundImage = "url(" + JSON.stringify(K.sized(a.img, "m")) + ")";
          setTimeout(function () { if (ov.isConnected && !document.hidden && !ov.classList.contains("out")) K.haptic("ok"); },520);
        }
        if (drop) {
          var more = drop.index < drop.total;
          ov.style.setProperty("--elc",drop.color);
          ov.querySelector(".hl-top small").textContent = "جایزه " + drop.index + " از " + drop.total;
          ov.querySelector(".hl-q").textContent = drop.skin ? "اسکین جدید باز شد!" : "کایجو به کلکسیونت اضافه شد!";
          ov.querySelector(".hl-cap").disabled = true;
          ov.querySelector(".hl-cap").setAttribute("aria-label", a.name);
          ov.querySelector(".hl-lines").remove();
          ov.querySelector(".hl-same").textContent = drop.skin ? (a.species || "") + (a.serial ? " · شماره " + a.serial : "") : "";
          ov.querySelector(".hl-go").textContent = more ? "جایزه بعدی" : "ادامه";
          if (drop.birth) {
            ov.classList.add("cave-born","cave-"+drop.birth.rarity);
            ov.querySelector(".hl-top small").textContent = "غار هیولا";
            ov.querySelector(".hl-q").textContent = "بچه‌کایجوی " + K.rarLabel(drop.birth.rarity) + " به دنیا اومد!";
            ov.querySelector(".hl-go").textContent = "مشخصات و جایزه‌ها";
          }
          if (more) {
            var skip = document.createElement("button");
            skip.className = "hl-explore"; skip.textContent = "رد کردن بقیه";
            skip.onclick = function () { close(true); };
            ov.querySelector(".hl-after").appendChild(skip);
          }
        } else {
          ov.querySelector(".hl-top small").textContent = "اولین کایجوت به دنیا اومد!";
          ov.querySelector(".hl-q").textContent = "از پشت درخت‌ها صدای غرش میاد…";
          ov.querySelector(".hl-cap").disabled = true;
          ov.querySelector(".hl-lines").innerHTML = "<p>" + K.ic("swords") +
            "<span><b>اولین شکار</b>قدرت حریف رو ببین، بعد تصمیم بگیر حمله کنی یا نه.</span></p>";
          ov.querySelector(".hl-go").innerHTML = K.ic(offerHunt ? "swords" : "play") +
            (offerHunt ? "بریم شکار" : "ادامه");
          ov.querySelector(".hl-same").textContent = "با تالار مِهر سطح 2 می‌تونی غار هیولا رو بسازی.";
          if (offerHunt) {
            var home = document.createElement("button");
            home.className = "hl-explore"; home.textContent = "اول پایگاهم رو ببینم";
            ov.querySelector(".hl-after").appendChild(home);
            home.onclick = function () { close(false); };
          }
        }
      }
      function wake() {
        if (woke) return; woke = true;
        K.haptic("ok"); K.sfx("levelup");
        ov.classList.add("woke");
        ov.querySelector(".hl-q").textContent = "اولین کایجوت بیدار شد!";
      }
      ov.querySelector(".hl-cap").onclick = wake;
      ov.querySelector(".hl-tap").onclick = wake;
      function close(hunt) {
        if (ov.classList.contains("out")) return;
        if (cue) { cue.closed=true; if(cue.fade) cue.fade(); }
        K.haptic(); ov.classList.add("out");
        setTimeout(function () { ov.remove(); resolve(hunt); }, 320);
      }
      ov.querySelector(".hl-go").onclick = function () { close(!!offerHunt); };
    });
  }
  /* «آموزش قدم‌به‌قدم» of the lobby (owner 2026-12-04) — once per player, on the server. */
  var welcomed = false;   // once per app load: a re-draw of the lobby must not bring it back
  var EL_WORD = { fire: "آتشین", water: "آبی", earth: "خاکی", electric: "زرد برقی", crystal: "بنفش کریستالی", plasma: "سرخابی" };
  /* «اولین تخم» (owner 2026-12-11): core.js calls this when the player has no kaiju yet (they chose
     the Mini App right after /start). The kaiju is hatched on the server first, then the egg is
     cracked in three taps in its element's light, then the «اولین ورود» card shows it awake. */
  // Only present rewards already granted by the server. Skipping never requests another roll.
  var dropQueue = Promise.resolve();
  K.revealDrops = function (items, birth) {
    var list = items.filter(function (a) { return a && a.img; });
    function play(i) {
      if (i >= list.length || !K.crackEgg) return;
      var a = list[i], cue = {}, skin = !!a.key;
      var info = { skin:skin, index:i+1, total:list.length, color:skin && K.skinGlow ? K.skinGlow(a.key) : "var(--" + (a.element || "accent") + ")" };
      if (birth) {
        info.birth = birth;
        info.color = "var(--" + birth.rarity + ")";
      }
      var art = new Image();
      art.src = K.sized(a.img,"m");
      return K.crackEgg({first:true, birth:birth, cue:cue, color:info.color, word:birth ? birth.word : skin?"درخشان":EL_WORD[a.element] || "طلایی", wordCls:"b",
        intro:birth ? "از توی لونه صدا میاد… 3 ضربه بزن" : (skin?"اسکین":"کایجو")+" "+info.index+" از "+info.total+" · 3 ضربه بزن", batch:list.length>1
      }).then(function (reveal) {
        if (!reveal) {
          cue.closed=true;
          if(cue.fade) cue.fade();
          if (birth) return;
          if (list.length === 1) return welcome(a,true,false,null,false,info);
          return;
        }
        return welcome(a,true,false,cue,true,info).then(function (skip) {
          if (!skip) return play(i+1);
        });
      });
    }
    dropQueue = dropQueue.then(function () { return play(0); }).catch(function (err) { console.error(err); });
    return dropQueue;
  };
  K.firstEgg = function (offerHunt) {
    return K.api.post("profile/first_egg/", {}).then(function (r) {
      var c = r.creature, cue = {};
      if (c.img) { var art = new Image(); art.src=K.sized(c.img,"m"); }
      return (K.crackEgg ? K.crackEgg({ first: true, cue:cue, color: "var(--" + c.element + ")", word: EL_WORD[c.element] || "", wordCls: "b",
        intro: "صدا از توی تخمه… 3 بار بزن تا بشکنه" }) : Promise.resolve()).then(function (reveal) {
        K.justHatched = true;
        return welcome(c, true, offerHunt, cue, reveal);
      });
    });
  };
  /* «باز شد!»: a part of the app the beginner just reached is pointed at, once each */
  function unlockHint(root) {
    if (!K.guided() || !K.coach) return false;
    var me = K.me || {}, coach = me.coach || [];
    return Object.keys(K.GUIDE).some(function (id) {
      var g = K.GUIDE[id];
      if (!g[2] || !g[0] || !K.unlocked(id) || coach.indexOf("ul_" + id) >= 0) return false;
      var el = id === "modes" ? root.querySelector(".lb-modes") : root.querySelector('.lb-tile[data-tile="' + id + '"]') || document.querySelector('nav.tabs button[data-tab="' + id + '"]');
      if (!el) return false;
      el.classList.add("lb-new");
      return K.coach(el, "باز شد: «" + g[1] + "»! " + g[2], "ul_" + id);
    });
  }
  function homeTour(root, again) {
    var after = function () { setTimeout(function () { if (root.isConnected && K.qualityIntro) K.qualityIntro(); }, 450); };
    var q = function (s) { return root.querySelector(s) || document.querySelector(s); };
    if (K.guided()) {
      var short = [
        { title: "خوش اومدی فرمانده!", text: "اول فقط چیزهای اصلی رو می‌بینی تا گیج نشی. هر بخش تازه‌ی بازی وقتش که برسه همین‌جا باز می‌شه و نشونت می‌دم." },
        { el: q(".hud"), title: "منابع تو", text: "طلا، دی‌ان‌ای، الماس و انرژی. هر نبرد انرژی می‌خواد و انرژی کم‌کم خودش پر می‌شه." },
        { el: q(".lb-hero"), title: "کایجوی تو", text: "این هیولای توئه. هر چی قوی‌ترش کنی، نبردهای سخت‌تری رو می‌بره." },
        { el: q(".lb-goal"), title: "هدف بعدی", text: "مهم‌ترین دکمه! همیشه می‌گه الان چیکار کنی. انجامش بدی جایزه می‌گیری و یه بخش تازه از بازی باز می‌شه." },
        { el: q(".lb-fight"), title: "نبرد!", text: "با این دکمه می‌ری شکار: هیولای وحشی رو شکست می‌دی و طلا و دی‌ان‌ای می‌گیری." },
        { title: "شروع کنیم!", text: "اول هدف بعدی رو بزن. هر وقت چیزی رو نفهمیدی، «راهنما» هم همیشه هست." },
      ];
      short.alsoSeen = ["lb_goal", "lb_collect"];
      return K.tour(short, again ? null : "tour_home", after);
    }
    var sides = root.querySelectorAll(".lb-side");
    var steps = [
      { title: "خوش اومدی فرمانده!", text: "اینجا هیولات رو قوی می‌کنی، می‌جنگی و آزمایشگاهت رو بزرگ می‌کنی. چند قدم کوتاه نشونت می‌دم هر چیزی کجاست." },
      { el: q(".hud"), title: "منابع تو", text: "طلا، دی‌ان‌ای، الماس و انرژی اینجان. هر نبرد انرژی می‌خواد و انرژی کم‌کم خودش پر می‌شه. با + کنار هر کدوم بیشترش رو می‌گیری." },
      { el: q(".lb-card"), title: "کارت تو", text: "سطح آزمایشگاه، لیگ و کاپ‌هات. با بالا رفتن سطح آزمایشگاه بخش‌های تازه‌ی بازی باز می‌شن." },
      { el: q(".lb-goal"), title: "هدف بعدی", text: "همیشه می‌گه الان چیکار کنی. بزنش تا مستقیم بری سراغش؛ انجامش بدی جایزه می‌گیری. اگه نمی‌دونی چیکار کنی، فقط همین رو دنبال کن." },
      { el: sides[0], title: "جایزه‌های روزانه", text: "مأموریت‌ها، پاداش امروز، گردونه و رویدادها. عدد روی هر کدوم یعنی یه چیز آماده‌ی گرفتنه؛ هر روز سر بزن." },
      { el: sides[1], title: "فروشگاه و ماجراجویی", text: "فروشگاه و باکس‌ها، جعبه‌های آرنا، سیاه‌چال و اتحاد. بعضی‌ها با بالا رفتن سطحت باز می‌شن." },
      { el: q(".lb-modes"), title: "نوع نبرد", text: "شکار برای طلا و دی‌ان‌ای و تجربه، آرنا برای کاپ و جنگ با بازیکن‌ها، سیاه‌چال برای غنیمت‌های بزرگ." },
      { el: q(".lb-fight"), title: "نبرد!", text: "با این دکمه نبرد حالتی که انتخاب کردی شروع می‌شه. بیشترین طلا و تجربه‌ی اول بازی از شکاره." },
      { el: document.querySelector("nav.tabs"), title: "بقیه‌ی بازی", text: "هیولاها: ارتقا، تجهیزات و کلکسیون. نبرد: همه‌ی میدان‌ها. پایگاه: ساختمان‌ها و معدن‌ها. بیشتر: فروشگاه، مأموریت‌ها، لیگ و تنظیمات." },
      { title: "آماده‌ای!", text: "هدف بعدی رو دنبال کن و هر روز جایزه‌هات رو بگیر. توی «بیشتر ← راهنما» یه «مسیر یادگیری» هست که قدم‌به‌قدم کل بازی رو نشونت می‌ده و سر هر قدم جایزه می‌ده." },
    ];
    steps.alsoSeen = ["lb_goal", "lb_collect"];   // the tour already showed what these hints say
    return K.tour(steps, again ? null : "tour_home", after);
  }

  /* The lobby must fit between the top bar and the tab bar on every phone — «نبرد» may never need a
     scroll. Its height is the real window (Telegram's viewport, not 100dvh, which counts the bars
     of some webviews); the kaiju picture is sized to what is left in the middle column, and when
     the side tiles themselves don't fit, the fit levels make everything smaller step by step. */
  /* The name on the plaque: shrunk until it fits the column, then moved so its INK (not the line
     box: Nastaliq sits low in its tall line) is centred on the plaque. Measured with a canvas,
     so it works for every name; run again when the font arrives and on every refit. */
  var nameCanvas = null;
  function fitName(root) {
    var el = root.querySelector(".lb-kn"); if (!el || !el.offsetParent) return;
    var plate = el.parentNode, col = plate.parentNode, txt = el.textContent;
    el.style.fontSize = ""; el.style.transform = "";
    var cs = getComputedStyle(el), size = parseFloat(cs.fontSize), lh = parseFloat(cs.lineHeight) || el.clientHeight;
    var ctx = nameCanvas || (nameCanvas = document.createElement("canvas").getContext("2d"));
    var font = function (sz) { ctx.font = "700 " + sz + "px " + cs.fontFamily; return ctx.measureText(txt); };
    var m = font(size), pad = parseFloat(getComputedStyle(plate).paddingLeft) * 2 + parseFloat(cs.paddingLeft) * 2 + 4;
    var ink = function (mm) { return Math.max(mm.width, (mm.actualBoundingBoxLeft || 0) + (mm.actualBoundingBoxRight || 0)); };
    var room = col.clientWidth - pad - 2 * (parseFloat(getComputedStyle(col).getPropertyValue("--rail")) || 0) - 12;   // the side tiles stand over the stage
    if (room > 40 && ink(m) > room) { size = Math.max(11, Math.floor(size * room / ink(m))); el.style.fontSize = size + "px"; m = font(size); }
    if (m.fontBoundingBoxAscent == null || m.actualBoundingBoxAscent == null) return;
    var inkH = m.actualBoundingBoxAscent + m.actualBoundingBoxDescent, tall = plate.clientHeight - 3;   // the whole stroke inside the gold frame
    if (inkH > tall) { size = Math.max(11, Math.floor(size * tall / inkH)); el.style.fontSize = size + "px"; m = font(size); }   // tall Nastaliq ک/گ strokes, big phone font
    var base = (lh - (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent)) / 2 + m.fontBoundingBoxAscent;
    var mid = base + (m.actualBoundingBoxDescent - m.actualBoundingBoxAscent) / 2;
    el.style.transform = "translateY(" + (lh / 2 - mid).toFixed(1) + "px)";
  }
  function fitNameWhenReady(root) {
    var el = root.querySelector(".lb-kn");
    if (el && K.quality.level !== "low" && document.fonts && document.fonts.load) document.fonts.load("700 22px KNastaliq", el.textContent).then(function () { fitName(root); }, function () {});
  }

  var MIN_PIC = 118, PIC_AR = 0.8;   // .lb-pic is var(--pic) wide and PIC_AR × that tall
  function fitPic(lb, minPic) {
    var stage = lb.querySelector(".lb-stage"); if (!stage) return true;
    var avail = stage.clientHeight, ok = true;
    [].forEach.call(lb.querySelectorAll(".lb-side"), function (sd) { if (sd.offsetHeight > avail + 1) ok = false; });
    var mid = lb.querySelector(".lb-mid"), hero = mid && mid.querySelector(".lb-hero"), pic = hero && hero.querySelector(".lb-pic");
    if (!pic) return ok;
    var gap = parseFloat(getComputedStyle(mid).rowGap) || 0, used = 0, n = 0;
    [].forEach.call(mid.children, function (c) {
      if (c.classList.contains("lb-tl")) return;
      n++; if (c !== hero) used += c.offsetHeight + (parseFloat(getComputedStyle(c).marginBottom) || 0);   // the live chips lie over the picture's faded top
    });
    used += gap * Math.max(0, n - 1);
    [].forEach.call(hero.children, function (c) {
      if (c === pic || c.classList.contains("lb-glow") || c.classList.contains("lb-motes")) return;
      var cs = getComputedStyle(c); used += c.offsetHeight + (parseFloat(cs.marginTop) || 0) + (parseFloat(cs.marginBottom) || 0);
    });
    var size = Math.floor(Math.min((avail - used - 2) / PIC_AR, mid.clientWidth, 340));
    lb.style.setProperty("--pic", Math.max(size, 72) + "px");
    return ok && size >= minPic;
  }
  function fit(root) {
    var lb = root.querySelector(".lobby"); if (!lb || !lb.offsetParent) return;
    if (K.fit) K.fit(lb);
    var tg = window.Telegram && Telegram.WebApp, vh = window.innerHeight;
    if (tg && tg.viewportStableHeight > 300) vh = Math.min(vh, tg.viewportStableHeight);
    var top = lb.getBoundingClientRect().top + (window.scrollY || 0);
    /* the lobby runs down to the tab bar (no dark strip under «نبرد»); the body's extra bottom
       padding past the bar is taken back with a negative margin so the page does not scroll */
    var pad = parseFloat(getComputedStyle(document.body).paddingBottom) || 0;
    var nav = document.querySelector("nav.tabs"), bar = nav && nav.offsetHeight ? nav.offsetHeight : pad;
    lb.classList.remove("fit-1", "fit-2", "fit-3", "fit-x");
    lb.style.height = Math.floor(vh - top - bar) + "px";
    lb.style.marginBottom = -Math.max(0, pad - bar) + "px";
    for (var lv = 0; lv <= 3; lv++) {
      if (lv) lb.classList.add("fit-" + lv);
      if (fitPic(lb, lv >= 3 ? 96 : MIN_PIC)) { fitName(lb); return; }
    }
    lb.classList.add("fit-x"); lb.style.marginBottom = ""; lb.style.setProperty("--pic", MIN_PIC + "px"); fitName(lb);
  }

  var curRefit = null, listening = false;
  function listenResize() {
    if (listening) return; listening = true;
    var run = function () { if (curRefit) curRefit(); };
    window.addEventListener("resize", run);
    try { var tg = window.Telegram && Telegram.WebApp; if (tg && tg.onEvent) tg.onEvent("viewportChanged", function (e) { if (!e || e.isStateStable) run(); }); } catch (e) {}
  }

  K.screen("home", {
    tab: "home",
    render: function (root, params, ctx) {
      var me0 = null, daily = null;
      /* The lobby is drawn once the home summary is here (or after a short wait), and re-drawn only
         when its HTML really changed: every re-draw rebuilt the whole scene and the parts that
         arrived late pushed the screen down — it «jumped». */
      var shown = "", ready = false, painted, firstDraw = new Promise(function (ok) { painted = ok; });
      function draw() {
        if (!me0 || !ctx.alive() || !ready) return;
        var html = lobby(me0, daily);
        if (html === shown) return;
        shown = html; root.innerHTML = html; fit(root); fitNameWhenReady(root); painted();
        if (K.liveStage) K.liveStage(ctx.alive);   // 97_live.js: depth by the phone's tilt
        if (K.overflowCheck) K.overflowCheck(root, "home");   // the screen shows its skeleton until this first draw
        // The root may stay detached until the soft reload has decoded its images.
        if (!root.isConnected) ctx.afterMount = function () { fit(root); };
        if (K.coach) setTimeout(function () {
          if (!ctx.alive()) return;
          // first visit (or «آموزش» in settings): the step-by-step tour; afterwards the single hints
          var again = K.tourAgain; K.tourAgain = false;
          if (K.tour && !K.tourSeen("tour_home") && me0.active && me0.active.img && !welcomed) {
            welcomed = true;
            if (K.justHatched && !again) {
              K.justHatched = false;
              K.coach(root.querySelector(".lb-goal"), "هدف بعدی و جایزه‌ت اینجاست.", "lb_goal");
              return;
            }
            welcome(me0.active).then(function () { if (ctx.alive()) setTimeout(function () { homeTour(root, again); }, 250); });
            return;
          }
          if (K.tour && (again || (!welcomed && !K.tourSeen("tour_home"))) && homeTour(root, again)) return;
          if (K.qualityIntro && K.qualityIntro()) return;
          if (unlockHint(root)) return;
          K.coach(root.querySelector(".lb-goal"), "هدف بعدیت همیشه اینجاست؛ بزنش تا بری سراغش", "lb_goal") ||
            K.coach(root.querySelector(".lb-collect"), "همه‌ی جایزه‌هات رو با یه لمس بگیر", "lb_collect");
        }, 900);
      }
      var fitPending = false;
      var refit = function () {
        if (fitPending) return;
        if (ctx.alive()) {
          fitPending = true;
          requestAnimationFrame(function () { fitPending = false; if (ctx.alive()) fit(root); });
        } else if (curRefit === refit) curRefit = null;
      };
      curRefit = refit; listenResize();
      if (document.fonts && document.fonts.status === "loading") document.fonts.ready.then(refit);
      K.after(200, function () { if (!ready) { ready = true; draw(); } });   // a slow summary must not leave the screen empty
      (K.dy && K.dy.home ? K.dy.home() : K.api.get("daily/home/")).then(function (d) {
        daily = d; ready = true; if (K.setFestival) K.setFestival(d.festival && d.festival.element); draw();
        // once the lobby is up and the phone is idle, the few most-opened screens are fetched quietly
        if (!ctx.alive()) return;
        if (K.prefetch && !prefetched && !slowNet()) {
          K.after(2000, function () {
            idle(function () {
              if (!ctx.alive() || prefetched || slowNet() || document.visibilityState === "hidden") return;
              prefetched = true;
              K.prefetch(PREFETCH, PREFETCH_CACHED, ctx.alive);
            });
          });
        }
        // the offers come after the summary: the bubble is slotted in place (no re-draw), and once a day the card
        if (K.offers) K.offers.list().then(function () {
          if (!ctx.alive()) return;
          var slot = root.querySelector(".lb-tl");
          if (slot && !slot.querySelector(".of-bubble")) { slot.insertAdjacentHTML("beforeend", K.offers.bubble()); shown = lobby(me0, daily); }
          setTimeout(function () { if (ctx.alive()) K.offers.maybePopup(); }, 1400);
        });
      }).catch(function () { ready = true; draw(); });
      return K.meFast(function (me) { me0 = me; draw(); }).then(function (me) {
        me0 = me; draw();
        K.on(root, "profile", function () { K.go("profile"); });
        K.on(root, "creature", function (el) { K.go("creature", { id: +el.dataset.id }); });
        K.on(root, "today", function () { K.go("dy_today"); });
        K.on(root, "quest", function () { K.go("dy_story"); });
        K.on(root, "offer", function () { if (K.offers) K.offers.open(K.offers.top()); });
        K.on(root, "mode", function (el) {
          var id = el.dataset.mode, t = K.hubTile(id), need = t ? K.hallNeed(t, K.me || me0) : 0;
          if (need) { K.locked(t, need); return; }
          if (id === modeNow()) return;
          K.haptic(); setMode(id);
          // Keep the stage, offers and image animations mounted. Actions delegate to root.
          var tabs = root.querySelector(".lb-modes"), fight = root.querySelector(".lb-fight");
          if (!tabs || !fight || !K.unlocked("modes")) { draw(); return; }
          var fragment = document.createElement("template");
          fragment.innerHTML = modes(me0, daily);
          var nextTabs = fragment.content.firstElementChild, nextFight = fragment.content.lastElementChild;
          if (!nextTabs || nextTabs === nextFight) { draw(); return; }
          tabs.parentNode.replaceChild(nextTabs, tabs);
          fight.parentNode.replaceChild(nextFight, fight);
          shown = ""; // the next server update must compare against the new mode
          if (K.fit) K.fit(nextFight.parentNode);
        });
        K.on(root, "fight", function (el) {
          var t = K.hubTile(el.dataset.mode), need = t ? K.hallNeed(t, K.me || me0) : 0;
          if (need) { K.locked(t, need); return; }
          if (t && t.go) K.go(t.go, t.params); else K.tab("battle");
        });
        var collecting = false;
        K.on(root, "collect", function (el) {
          if (collecting || !K.dy || !K.dy.collectAll) return; collecting = true;
          K.dy.collectAll(el).then(function () { return K.dy.home(); }).then(function (d) { collecting = false; daily = d; draw(); },
            function () { collecting = false; });
        });
        K.on(root, "go", function (el) {
          var id = el.dataset.tile, t = id && K.hubTile(id), need = t ? K.hallNeed(t, K.me || me0) : 0;
          if (need) { K.locked(t, need); return; }
          if (el.dataset.go) K.go(el.dataset.go, t && t.go === el.dataset.go ? t.params : undefined);
        });
        return firstDraw;
      });
    }
  });
})(window.K);
