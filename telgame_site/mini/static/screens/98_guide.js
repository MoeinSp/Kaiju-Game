/* «آموزش قدم‌به‌قدم» of the whole tutorial (owner 2026-12-24: «کل آموزش رو توی مینی‌اپ پله‌به‌پله با توضیحات فارسی
   و فلش کن»). K.me.lesson (api: mini/guide.py) is the current story step. For it, in this order:
     a card that explains the step → a hand on the very button to press, wherever the player is, with a line over
     the tab bar saying what to do → once it is done, a card with what was learned and the prize → the next card.
   It leads a newcomer by itself (lesson.auto = «حالت تازه‌کار») and anybody else once they start the chapter from
   «قدم بعدی». It never blocks a tap: the player may leave the way at any time and the line leads back. */
(function (K) {
  "use strict";
  var L = null, off = false, card = null, tapped = 0, calm = 0, claimFails = 0, target = null;
  var told = {}, looked = {}, scrolled = null, mine = false, pulls = 0, freshAt = 0, waiting = false, moves = 0, lost = 0, tries = 0;
  var HAND = '<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M12 3.5a2.2 2.2 0 0 1 4.4 0V14l.6-.1a2.2 2.2 0 0 1 2.6 1.4l.2.5.5-.1a2.2 2.2 0 0 1 2.6 1.5l.1.4.4-.1a2.2 2.2 0 0 1 2.7 2.1v3.6c0 4-3 6.700-7 6.700h-2.300c-2.300 0-4.400-1-5.800-2.800L5.700 20.600a2.200 2.200 0 0 1 3.300-2.900l3 2.800z" fill="#fff" stroke="#1a2138" stroke-width="1.600" stroke-linejoin="round"/></svg>';

  K.addIcons({ kg_down: '<path d="M12 4v15M5.500 12.500 12 19l6.500-6.500"/>' });

  function el(cls, html) { var d = document.createElement("div"); d.className = cls; d.innerHTML = html || ""; document.body.appendChild(d); return d; }
  var bar = el("kgb"), ptr = el("kgp", '<i class="kgp-ring"></i><i class="kgp-hand">' + HAND + '</i><b class="kgp-say"></b>');
  bar.hidden = ptr.hidden = true;

  // which chapter the player asked to be led through (kept on the phone: it may go on tomorrow)
  function chapter(v) {
    var key = "klLead" + (K.me ? K.me.id : "");
    try { if (v === undefined) return localStorage.getItem(key); localStorage.setItem(key, v); } catch (e) {}
    return chapter.mem = v === undefined ? chapter.mem : v;
  }
  function later(v) {      // a new chapter put off with «بعداً»
    var key = "klLater" + (K.me ? K.me.id : "");
    try { if (v === undefined) return localStorage.getItem(key); localStorage.setItem(key, v); } catch (e) {}
    return later.mem = v === undefined ? later.mem : v;
  }
  function toldFree(v) {
    var k = "klFree" + (K.me ? K.me.id : "");
    try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) {}
    return toldFree.mem = v === undefined ? toldFree.mem : v;
  }
  function led() { return !!L && !off && (L.auto || String(chapter()) === String(L.chapter)) && String(later()) !== String(L.chapter); }
  function key() { return L.id + (L.blocked || ""); }
  function done() { return L.done && (!L.visit || !!looked[L.id]); }
  function here() { var h = K.here(); return h ? h.name : ""; }
  function onWay() { var n = here(); return n === L.go || L.path.some(function (p) { return p[0] === n; }); }
  function stepLine(l) { return "فصل " + K.n(l.chapter) + ' <span class="faint">·</span> قدم ' + K.n(l.step) + " از " + K.n(l.total); }

  /* ── fresh facts: every action may finish the step ── */
  function ask() {
    waiting = true; freshAt = Date.now(); var mine = ++moves;
    return K.refreshMe(true).catch(function () {}).then(function () { if (mine === moves) waiting = false; });
  }
  var basePost = K.api.post;
  K.api.post = function (path) {
    var p = basePost.apply(this, arguments);
    if (K.me && K.me.lesson && !/^profile\/(coach|client_error)|seen\/$/.test(path)) {
      p.then(function () { waiting = true; setTimeout(ask, 60); }, function () {});
    }
    return p;
  };

  /* ── going there ── */
  function enter() {
    if (!L) return;
    told[key()] = true; tapped = 0;
    if (L.first && !L.done && K.firstHunt && L.go === "hu_hunt") {
      var lesson = L; busy = true;
      K.firstHunt(lesson).then(function (fought) { busy = false; if (!fought) K.jump("hu_hunt"); else if (here() === "hu_hunt") K.reload(); });
      return;
    }
    if (L.go === "home") { K.tab("home"); return; }
    var p = {}; for (var k in L.params || {}) p[k] = L.params[k] === "active" ? (K.me.active || {}).id : L.params[k];
    if (here() !== L.go) K.jump(L.go, p); else K.reload();   // the page may be older than what this step was just given
  }
  var rush = false;      // «بریم شکار» was pressed on the egg: no card before the fight
  var busy = false;      // the first hunt or a prize is on the screen

  /* ── the cards ── */
  function open(html, cls) {
    hide(); if (card) card.remove();
    card = el("kgc " + (cls || ""), '<div class="kgc-in">' + html + "</div>");
    var mine = card; requestAnimationFrame(function () { mine.classList.add("on"); });
    return card;
  }
  function shut() { var c = card; card = null; calm = 0; if (c) { c.classList.remove("on"); setTimeout(function () { c.remove(); }, 220); } }
  function dots(l, upto) { var h = ""; for (var i = 1; i <= l.total; i++) h += '<i class="' + (i < upto ? "past" : i === upto ? "on" : "") + '"></i>'; return '<div class="kgc-dots">' + h + "</div>"; }
  function prize(l) { var r = K.dy ? K.dy.rewardLine(l.reward) : ""; return r ? '<div class="kgc-prize"><small>' + K.ic("gift") + "جایزه‌ی این قدم</small><div>" + r + "</div></div>" : ""; }

  function intro() {
    var l = L, start = l.new_chapter && !l.blocked;
    told[key()] = true; if (l.free && l.blocked) toldFree(key());
    var c = open((l.img ? '<div class="kgc-pic"><img src="' + K.esc(K.sized(l.img, "m")) + '" alt=""></div>' : "") +
      '<div class="kgc-b"><span class="kgc-step">' + stepLine(l) + "</span><h3>" + K.esc(l.title) + "</h3><p>" + K.esc(l.desc) + "</p>" +
      (start && l.teaches ? '<div class="kgc-open">' + K.ic("spark") + "<span><b>" + K.esc(l.chapter_name) + "</b><br>" + K.esc(l.teaches) + "</span></div>" : "") +
      (l.opens.length ? '<div class="kgc-open">' + K.ic("spark") + "<span><b>باز شد: " + l.opens.map(function (o) { return K.esc(o.name); }).join("، ") + "</b>" + (l.opens.length === 1 ? "<br>" + K.esc(l.opens[0].text) : "") + "</span></div>" : "") +
      (l.how.length ? '<ol class="kgc-how">' + l.how.map(function (h) { return "<li>" + K.esc(h) + "</li>"; }).join("") + "</ol>" : "") + prize(l) + dots(l, l.step) +
      '<button class="btn primary lg block" data-g="go">' + K.ic("play") + (start ? "شروع فصل " + K.n(l.chapter) : "بزن بریم") + "</button>" +
      '<button class="kgc-later" data-g="later">' + (start ? "بعداً" : "خودم بلدم؛ راهنما رو ببند") + "</button></div>");
    c.onclick = function (ev) {
      var b = ev.target.closest("[data-g]"); if (!b) return;
      shut();
      if (b.dataset.g === "go") { chapter(l.chapter); enter(); }
      else if (start) later(l.chapter);
      else { later(l.chapter); K.toast("راهنما بسته شد. از «قدم بعدی» توی خانه دوباره باز می‌شه."); }
    };
  }

  function celebrate() {
    var l = L;
    var c = open('<div class="kgc-b"><div class="kgc-ok"><span></span>' + K.ic("check") + '</div><span class="kgc-step">' + stepLine(l) + "</span><h3>آفرین! این قدم رو یاد گرفتی</h3><p><b>" + K.esc(l.title) + "</b></p>" +
      (l.learned ? '<div class="kgc-open">' + K.ic("info") + "<span>" + K.esc(l.learned) + "</span></div>" : "") + prize(l) + dots(l, l.step + 1) +
      '<button class="btn gold lg block" data-g="claim">' + K.ic("gift") + "جایزه‌م رو بگیر</button></div>", "win");
    K.haptic("ok"); K.sfx("levelup");
    c.querySelector("[data-g]").onclick = function () {
      var btn = this; busy = true;
      K.api.post("daily/story/claim/", {}, btn).then(function (r) {
        claimFails = 0; waiting = true;
        if (K.dy) K.dy.touch("quest", r.next);
        if (r.next && led()) chapter(r.next.chapter);      // whoever finishes a chapter with the guide is offered the next one
        var got = r.creatures || [], gear = r.items || [], end = !r.next;
        if (got.length) K.invalidate("profile/creatures/");
        if (gear.length) K.invalidate("profile/equipment/");
        var big = got.length || gear.length || r.chapter_done || end;
        if (!big && K.fxHold) { K.fxHold(); K.fxRelease(c.querySelector(".kgc-prize"), r.reward); }
        shut();
        if (!big) return;
        return K.dy.reveal({
          icon: "flag", title: end ? "آموزش بازی تموم شد!" : r.chapter_done ? "فصل " + r.chapter_done.n + " تموم شد!" : got.length ? "آزادشون کردی!" : "برای قدم بعدی",
          text: end ? "حالا همه‌ی بازی رو بلدی. از اینجا به بعد راه خودت رو برو!" : r.chapter_done ? r.chapter_done.text
            : got.length > 1 ? got.length + " کایجوی جدید به تیمت اضافه شد." : got.length ? "یه کایجوی جدید به تیمت اضافه شد." : "این تجهیزات هدیه‌ی توئه؛ الان می‌پوشونیمش.",
          creatures: got, items: gear, fresh: true, coins: r.reward.coins, dna: r.reward.dna, diamonds: r.reward.diamonds, extra: K.dy.extras(r.reward), button: end ? "عالیه" : "ادامه"
        });
      }).then(function () { return ask(); }).then(function () {
        busy = false; if (here() === "home" || here() === "dy_story") K.reload();
      }, function () { busy = false; shut(); if (++claimFails > 1) off = true; ask(); });
    };
  }

  /* ── the hand and the line ── */
  function hide() { ptr.hidden = bar.hidden = true; target = null; document.body.classList.remove("kg-on"); }
  function inSheet() { return K.sheetOpen(); }
  /* the first button of the lesson that is on the screen now → [element, row] */
  function find() {
    var name = here(), root = document.getElementById(inSheet() ? "sheet-box" : "view");
    if (!inSheet() && name === "home") { var g = root.querySelector(".lb-goal"); return g ? [g, ["home", "", (L.new_chapter ? "فصل بعدی" : "قدم بعدی") + ": " + L.title]] : null; }
    if (inSheet() && Date.now() - tapped > 60000) return null;   // not a sheet that the shown button opened
    for (var i = 0; i < L.path.length; i++) {
      var p = L.path[i];
      if (p[0] !== (inSheet() ? "sheet" : name)) continue;
      var list = root.querySelectorAll(p[1]);
      for (var j = 0; j < list.length; j++) if (list[j].offsetWidth) return [list[j], p];
    }
    return null;
  }
  function covered() {   // a fight, a prize, an egg … is over the app
    var t = document.elementFromPoint(window.innerWidth / 2, window.innerHeight * .45);
    return !!(t && t !== document.body && t !== document.documentElement && !t.closest("#view, #sheet, .hud, .topbar, nav.tabs, .kgb, .kgp, .toasts"));
  }
  function place() {
    if (!target || ptr.hidden) return;
    var r = target.getBoundingClientRect(), H = window.innerHeight, W = window.innerWidth;
    var floor = inSheet() ? H : bar.hidden ? H - 60 : bar.getBoundingClientRect().top;
    var sig = [r.left, r.top, r.width, r.height, floor].map(Math.round).join();
    var far = r.top + r.height / 2 < 60 || r.bottom - 8 > floor;
    ptr.classList.toggle("away", far); bar.classList.toggle("far", far); bar.classList.toggle("over", far && r.top < 60);
    if (sig === place.sig) return; place.sig = sig;
    var ring = ptr.children[0], hand = ptr.children[1], say = ptr.children[2], below = r.bottom + 96 < floor, x = Math.max(24, Math.min(W - 24, r.left + r.width / 2));
    ring.style.cssText = "left:" + (r.left - 5) + "px;top:" + (r.top - 5) + "px;width:" + (r.width + 10) + "px;height:" + (r.height + 10) + "px;border-radius:" + (parseFloat(getComputedStyle(target).borderRadius) + 5 || 16) + "px";
    ptr.classList.toggle("up", !below);
    hand.style.cssText = "left:" + (x - 18) + "px;top:" + (below ? r.bottom - 6 : r.top - 36) + "px";
    var w = say.offsetWidth;
    say.style.cssText = "left:" + Math.max(8, Math.min(W - w - 8, x - w / 2)) + "px;top:" + (below ? r.bottom + 38 : r.top - 42 - say.offsetHeight) + "px";
  }
  function show(hit) {
    var row = hit && hit[1], wait = row && row[3] === "wait", away = !onWay() && here() !== "home";
    // the line over the tabs (the lobby is a full-height scene: only the hand there)
    var say = row ? row[2] : away ? L.title : L.visit && L.done ? L.how[0] || L.desc : L.how[0] || L.desc;
    var count = L.target > 1 && !/سطح/.test(L.title) ? ' <span class="kgb-n num">' + L.cur + "/" + L.target + "</span>" : "";
    var act = L.visit && L.done && !away ? ["look", "دیدمش"] : row && row[3] === "hunt" ? ["hunt", "برو شکار"] : away || (L.free && here() !== L.go) ? ["go", "ادامه‌ی راه"] : null;
    var html = '<button class="kgb-t" data-g="card"><small>' + stepLine(L) + count + "</small><b>" + K.esc(say) + "</b></button>" + (act ? '<button class="btn sm gold" data-g="' + act[0] + '">' + act[1] + "</button>" : '<button class="kgb-q" data-g="card" aria-label="توضیح">' + K.ic("info") + K.ic("kg_down") + "</button>");
    if (show.html !== html) { show.html = html; bar.innerHTML = html; }
    bar.hidden = here() === "home" || inSheet();
    document.body.classList.toggle("kg-on", !bar.hidden);
    var next = hit && !wait ? hit[0] : null;
    if (next !== target) { target = next; place.sig = ""; }
    ptr.hidden = !target;
    if (!target) { bar.classList.remove("far"); return; }
    if (ptr.children[2].textContent !== row[2]) { ptr.children[2].textContent = row[2]; place.sig = ""; }
    // brought into view, again while the page is still growing under it; from then on the player scrolls as they like
    if (scrolled !== target) { scrolled = target; mine = false; pulls = 0; }
    if (!mine && pulls < 8) {
      pulls++;
      var r = target.getBoundingClientRect();
      if (r.top < 70 || r.bottom > window.innerHeight - 230) target.scrollIntoView({ block: "center" });
    }
    place();
  }

  function tick() {
    L = K.me && K.me.lesson || null;
    if (!L || !led() || document.hidden) { hide(); return; }
    if (card || busy) { ptr.hidden = bar.hidden = true; return; }
    if (document.getElementById("view").classList.contains("reloading") || covered()) { hide(); calm = 0; return; }
    calm++;
    if (waiting) return;                       // an action has just been answered: the step may be done
    if (done()) { ptr.hidden = true; if (!inSheet() && calm > 2) celebrate(); return; }
    // «play freely until the lab is level 7»: said once, then nothing hangs over the game for days
    if (L.free && L.blocked) {
      if (toldFree() !== key() && !told[key()]) { if (!inSheet() && calm > 2) intro(); } else hide();
      if (Date.now() - freshAt > 60000) ask();       // the wait may be over
      return;
    }
    if (!told[key()] && !inSheet()) { if (calm > 2) { if (rush && L.first) enter(); else intro(); rush = rush && !L.first; } return; }
    if (L.quiet && !onWay()) { hide(); return; }      // hours of building: only there, not over the rest of the game
    var hit = find();
    show(hit);
    // on the right page and nothing to point at: the page is old (a gift came, a building finished) — draw it again
    if (hit || !onWay() || !L.path.length || inSheet()) { lost = Date.now(); if (hit) tries = 0; }
    else if (tries < 4 && Date.now() - lost > 2500 + tries * 3000) { tries++; lost = Date.now(); K.reload(); }
    // a building, a chest or energy finishes by itself, with no action to tell us
    if ((!hit || hit[1][3] === "wait" || L.target > 1) && onWay() && Date.now() - freshAt > 5000) ask();
  }
  setInterval(tick, 200);
  window.addEventListener("scroll", place, true);
  ["touchmove", "wheel"].forEach(function (n) { document.addEventListener(n, function () { mine = true; }, { passive: true, capture: true }); });
  window.addEventListener("resize", function () { place.sig = ""; place(); });

  bar.onclick = function (ev) {
    var b = ev.target.closest("[data-g]"); if (!b || !L) return;
    K.haptic();
    if (b.dataset.g === "go") enter();
    else if (b.dataset.g === "hunt") K.jump("hu_hunt");
    else if (b.dataset.g === "look") { looked[L.id] = true; tick(); }
    else if (target && ptr.classList.contains("away")) target.scrollIntoView({ block: "center", behavior: "smooth" });
    else intro();
  };
  document.addEventListener("click", function (ev) {
    var t = ev.target; if (!t.closest || !L) return;
    if (target && (target === t || target.contains(t))) { tapped = Date.now(); if (L.visit) looked[L.id] = true; }
    else if (!t.closest("#sheet, .kgb")) tapped = 0;
    // «قدم بعدی» of the lobby and the button of its page start the guide instead of only opening a section
    var goal = t.closest('.lb-goal, [data-act="dy-cta"]');
    if (!goal || !K.me || !K.me.lesson) return;
    ev.stopPropagation(); ev.preventDefault();
    off = false; later(""); chapter(L.chapter);
    if (done()) celebrate(); else if (goal.dataset.act === "dy-cta") enter(); else intro();
  }, true);

  // the single hints and the lobby tour stay silent while the guide leads (and do not pile up for afterwards)
  ["coach", "tour"].forEach(function (name) {
    var base = K[name], at = name === "coach" ? 2 : 1;
    K[name] = function () {
      L = K.me && K.me.lesson || null;
      if (!led() || !arguments[at]) return base.apply(this, arguments);
      if (!K.tourSeen(arguments[at])) K.markSeen(arguments[at]);
      return false;
    };
  });
  K.lead = {
    on: function () { return led(); },
    hatched: function (hunt) { rush = !!hunt; if (!K.tourSeen("tour_home")) K.markSeen("tour_home"); }
  };
})(window.K);
