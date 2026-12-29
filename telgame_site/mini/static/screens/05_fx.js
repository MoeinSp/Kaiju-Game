/* Game feel: rewards that fly into the resource bar, numbers that count up, and the full-screen
   «پیروزی / شکست» result. Nothing here talks to the server; it wraps K.setRes and K.reward from
   core.js, so every screen that already shows a reward gets the effect for free.

     K.result({won, title, sub, img, coins, dna, diamonds, energy, cup, xp, extra: ["…html…"],
               button: "ادامه", auto: ms}) → Promise (resolves when closed; `auto` closes it by itself)
     K.fly(key, fromRect, amount)   key: coins | dna | diamonds | energy | cup */
(function (K) {
  "use strict";

  // reward key → [resource-bar class, icon]
  /* «تنظیمات»: the scenes this player switched off (game/fx.py keys; the bot's panel changes the same list) */
  K.fxOff = function (key) { return !!(K.me && K.me.fx_off && K.me.fx_off.indexOf(key) >= 0); };
  var KIND = { coins: ["coin", "coin"], dna: ["dna", "dna"], diamonds: ["gem", "gem"], energy: ["energy", "energy"], cup: ["cup", "cup"] };
  var hudIn = document.getElementById("hud-in");
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function fmt(key, v) {
    if (key === "energy") return Number(v) + "<small>/" + ((K.res && K.res.max_energy) || "") + "</small>";
    return key === "cup" ? K.n(v) : K.tiny(v);
  }
  function pill(key) { return hudIn && hudIn.querySelector(".res.t-" + KIND[key][0]); }

  /* ── count-up in the resource bar ──
     A number that went UP is first shown at its old value; it rolls to the new one when the
     flying icons land (or at once when nothing is flying). */
  var pend = {}, hold = 0, flying = 0, fallback = null;
  function showing() { return K.sheetOpen() || !!document.querySelector(".rs"); }
  /* Roll what is waiting once nothing holds it. A reward sheet that another sheet replaced never
     reports its close, so «held» also ends when no reward is on screen any more (or after ~10 s). */
  function scheduleRoll() {
    clearTimeout(fallback);
    var tries = 0;
    (function check() {
      fallback = setTimeout(function () {
        if (flying) return check();
        if (hold && showing() && ++tries < 20) return check();
        hold = 0; rollAll();
      }, tries ? 500 : 450);
    })();
  }
  function roll(key) {
    var p = pend[key]; if (!p) return; delete pend[key];
    var el = pill(key), b = el && el.querySelector("b"); if (!b) return;
    el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump");
    if (reduced) { b.innerHTML = fmt(key, p.to); return; }
    var t0 = performance.now(), dur = 650;
    (function step(now) {
      var k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      b.innerHTML = fmt(key, Math.round(p.from + (p.to - p.from) * e));
      if (k < 1) requestAnimationFrame(step);
    })(t0);
  }
  function rollAll() { Object.keys(pend).forEach(roll); }
  var baseSet = K.setRes;
  K.setRes = function (res) {
    var prev = K.res;
    baseSet(res);
    if (!prev || !res) return;
    var any = false;
    Object.keys(KIND).forEach(function (key) {
      if (res[key] > prev[key]) {
        pend[key] = { from: pend[key] ? pend[key].from : prev[key], to: res[key] }; any = true;
      } else if (pend[key] && res[key] !== pend[key].to) delete pend[key];   // spent meanwhile: just show it
    });
    // the bar was just rebuilt with the new numbers: everything still waiting goes back to its old value
    Object.keys(pend).forEach(function (key) { var b = pill(key) && pill(key).querySelector("b"); if (b) b.innerHTML = fmt(key, pend[key].from); });
    if (any) scheduleRoll();
  };

  /* ── flying icons ── */
  K.fly = function (key, from, amount) {
    var target = pill(key), ri = target && target.querySelector(".ri");
    if (!KIND[key] || !ri || !from || reduced || !Element.prototype.animate) { roll(key); return Promise.resolve(); }
    var to = ri.getBoundingClientRect(), n = Math.max(3, Math.min(8, 2 + Math.round(Math.log10(Math.max(1, Math.abs(amount || 1))) * 1.5)));
    var x0 = from.left + from.width / 2, y0 = from.top + from.height / 2, x1 = to.left + to.width / 2, y1 = to.top + to.height / 2;
    var landed = 0;
    flying++;
    return new Promise(function (resolve) {
      for (var i = 0; i < n; i++) (function (i) {
        var el = document.createElement("i");
        el.className = "fx-coin"; el.innerHTML = K.resArt(KIND[key][1]);
        el.style.left = (x0 - 13) + "px"; el.style.top = (y0 - 13) + "px";
        document.body.appendChild(el);
        var ang = Math.random() * Math.PI * 2, r = 26 + Math.random() * 30, bx = Math.cos(ang) * r, by = Math.sin(ang) * r;
        var a = el.animate([
          { transform: "translate(0,0) scale(.3)", opacity: 0 },
          { transform: "translate(" + bx + "px," + by + "px) scale(1.1)", opacity: 1, offset: 0.28 },
          { transform: "translate(" + (x1 - x0) + "px," + (y1 - y0) + "px) scale(.55)", opacity: 0.95 }
        ], { duration: 820 + i * 55, delay: i * 45, easing: "cubic-bezier(.55,0,.35,1)", fill: "forwards" });
        a.onfinish = function () {
          el.remove(); landed++;
          if (landed === 1) { roll(key); K.sfx("coin"); }
          if (landed === n) { flying = Math.max(0, flying - 1); resolve(); }
        };
      })(i);
    });
  };
  /* fly every reward pill found inside `box` (classes t-coin / t-dna / t-diamond / t-energy / t-cup) */
  var PILL_KEY = { "t-coin": "coins", "t-dna": "dna", "t-diamond": "diamonds", "t-gem": "diamonds", "t-energy": "energy", "t-cup": "cup" };
  function flyFrom(box, amounts) {
    if (!box || K.fxOff("a_fly")) { rollAll(); return; }
    var flown = {};
    Array.prototype.forEach.call(box.querySelectorAll("[data-fly], .it"), function (el) {
      var key = el.dataset.fly; if (!key) for (var c in PILL_KEY) if (el.classList.contains(c)) key = PILL_KEY[c];
      if (!key || flown[key] || !(amounts[key] > 0)) return;
      flown[key] = true; K.fly(key, el.getBoundingClientRect(), amounts[key]);
    });
    setTimeout(rollAll, 1400);   // anything that did not fly still rolls
  }

  /* For a module with its own reward sheet (15_daily.js reveal): hold the count-up while it is
     open, then fly from its loot pills when it closes. */
  K.fxHold = function () { hold++; K.sfx("collect"); };
  K.fxRelease = function (box, amounts) { hold = Math.max(0, hold - 1); flyFrom(box, amounts || {}); };

  /* ── coach marks: the screen dims around one element (a spotlight), a hand taps on it and a
     small card labelled «راهنما» explains it, with a «فهمیدم» button. Once per key on this device.
     Any tap closes it; a tap inside the spotlight also goes through to the element. ── */
  var coachEl = null;
  /* "seen" lives on the SERVER (profile/me `coach`, saved by profile/coach/): some Telegram clients
     wipe the web view's localStorage on every launch, which brought the hints back each time.
     localStorage stays as a fast local copy; without a loaded profile nothing is shown. */
  function seen(key) {
    var me = K.me;
    if (!me || !me.coach) return true;
    // the server list only (owner 2026-12-11): this device's copy outlived an account reset and
    // hid every lesson from the fresh player; markSeen() adds to me.coach at once anyway
    return me.coach.indexOf(key) >= 0;
  }
  function markSeen(key) {   // one key or a list — a list goes in ONE request
    var keys = [].concat(key);
    keys.forEach(function (k) {
      try { localStorage.setItem("kcoach:" + k, "1"); } catch (e) {}
      if (K.me && K.me.coach && K.me.coach.indexOf(k) < 0) K.me.coach.push(k);
    });
    K.api.post("profile/coach/", { keys: keys }, null, true).catch(function () {});
  }
  function uncoach() {
    if (coachEl) { var el = coachEl; coachEl = null; el.classList.add("out"); setTimeout(function () { el.remove(); }, 200); }
    window.removeEventListener("scroll", uncoach, true);
  }
  K.coach = function (target, text, key) {
    if (!target || !target.isConnected || seen(key) || coachEl || K.sheetOpen()) return false;
    var r = target.getBoundingClientRect(), H = window.innerHeight, W = window.innerWidth;
    if (!r.width || r.bottom < 60 || (r.top > H - 90 && !target.closest("nav.tabs"))) return false;   // only for something on screen (the tab bar counts)
    markSeen(key);
    var el = coachEl = document.createElement("div"), pad = 6;
    var below = r.top + r.height / 2 < H * 0.5, x = r.left + r.width / 2;
    el.className = "coach " + (below ? "down" : "up");
    el.innerHTML = '<i class="coach-spot" style="left:' + (r.left - pad) + "px;top:" + (r.top - pad) + "px;width:" + (r.width + pad * 2) + "px;height:" + (r.height + pad * 2) + 'px"></i>' +
      '<i class="coach-hand" style="left:' + (x - 8) + "px;top:" + (below ? r.bottom - 10 : r.top - 34) + 'px"><svg viewBox="0 0 32 32" aria-hidden="true"><path d="M12 3.5a2.2 2.2 0 0 1 4.4 0V14l.6-.1a2.2 2.2 0 0 1 2.6 1.4l.2.5.5-.1a2.2 2.2 0 0 1 2.6 1.5l.1.4.4-.1a2.1 2.1 0 0 1 2.6 2v4.6a8 8 0 0 1-8 8h-1.4a8 8 0 0 1-6.4-3.2l-4-5.4a2.2 2.2 0 0 1 3.4-2.8L12 18z" fill="#fff" stroke="#1b2335" stroke-width="1.6" stroke-linejoin="round"/></svg></i>' +
      '<div class="coach-card"><span class="coach-lbl">' + K.ic("info") + "راهنما</span><p>" + K.esc(text) + '</p><button class="coach-ok">فهمیدم</button></div>';
    document.body.appendChild(el);
    var card = el.querySelector(".coach-card"), ch = card.offsetHeight;
    card.style.top = (below ? Math.min(H - ch - 12, r.bottom + pad + 34) : Math.max(12, r.top - pad - ch - 40)) + "px";
    el.addEventListener("click", function (ev) {
      var inSpot = ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
      uncoach();
      if (inSpot && !ev.target.closest(".coach-card") && target.isConnected) target.click();
    });
    var mine = el;
    // gone with its target: a screen change (even one that no tap started) takes the hint away too
    (function watch() {
      if (coachEl !== mine) return;
      if (!target.isConnected) return uncoach();
      setTimeout(watch, 300);
    })();
    window.addEventListener("scroll", uncoach, true);
    return true;
  };

  /* ── text that doesn't fit its box (owner 2026-12-04). A phone or Telegram set to a bigger font
     size enlarges every text but not the boxes (Android ignores text-size-adjust), so long words
     spilled out. K.textScale = that enlargement (1 = normal). K.fit(root): every one-line label
     (.cut or [data-fit]) that is too long first shrinks — down to 70% — and only then gets «…».
     K.overflowCheck(root, where): text still spilling out of its box is reported once per screen
     to «خطاهای مینی‌اپ» with the phone size and text scale, so the cases we miss show up. ── */
  K.textScale = (function () {
    try {
      var p = document.createElement("span");
      p.style.cssText = "position:absolute;visibility:hidden;font-size:100px;line-height:1";
      p.textContent = "x"; document.body.appendChild(p);
      var f = parseFloat(getComputedStyle(p).fontSize) / 100; p.remove();
      return f > 0.5 && f < 4 ? Math.round(f * 100) / 100 : 1;
    } catch (e) { return 1; }
  })();
  if (K.textScale > 1.05) document.documentElement.classList.add("big-text");
  K.fit = function (root, sel) {
    if (!root) return;
    // Reset, measure, then write. Interleaving these forces a layout per truncated label.
    var labels = root.querySelectorAll(sel || ".cut, [data-fit]"), changes = [];
    [].forEach.call(labels, function (el) {
      if (el.dataset.fz) { el.style.fontSize = ""; delete el.dataset.fz; }
    });
    [].forEach.call(labels, function (el) {
      var width = el.clientWidth, full = el.scrollWidth;
      if (!width || full <= width + 1 || !el.offsetParent) return;
      var size = parseFloat(getComputedStyle(el).fontSize);
      changes.push([el, Math.max(9, size * .7, Math.floor(size * width / full * 10) / 10)]);
    });
    changes.forEach(function (change) {
      change[0].style.fontSize = change[1] + "px";
      change[0].dataset.fz = "1";
    });
  };
  var ovSent = {};
  K.overflowCheck = function (root, where) {
    if (ovSent[where]) return;
    setTimeout(function () {
      try {
        if (!root || !root.isConnected || !root.offsetParent || ovSent[where]) return;
        var W = window.innerWidth, H = window.innerHeight;
        if (W < 40 || H < 40) return;   // webview not laid out yet (reports used to say 0x0)
        var bad = null;
        [].some.call(root.querySelectorAll("b, small, span, button, strong, em"), function (el) {
          if (!el.offsetParent || !el.clientWidth || el.closest("svg")) return false;
          // only an element holding text itself (a container's overflow is its children's business)
          var own = [].some.call(el.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim(); });
          var txt = (el.textContent || "").trim(); if (!own || !txt) return false;
          var cs = getComputedStyle(el);
          if (cs.textOverflow === "ellipsis") return false;   // cut on purpose, with «…»
          var r = el.getBoundingClientRect();
          var spills = cs.overflowX === "visible" && el.scrollWidth > el.clientWidth + 3;
          if (spills || r.right > W + 2 || r.left < -2) { bad = { el: el, txt: txt, r: r }; return true; }
          return false;
        });
        if (!bad) return;
        ovSent[where] = 1;
        var cls = String(bad.el.className && bad.el.className.baseVal != null ? bad.el.className.baseVal : bad.el.className).split(" ")[0] || bad.el.tagName.toLowerCase();
        if (K.reportError) K.reportError("layout: text overflow on " + where + " ." + cls + " «" + bad.txt.slice(0, 24) + "» " +
          W + "x" + window.innerHeight + " text×" + K.textScale);
      } catch (e) { /* never let the check break the app */ }
    }, 1500);
  };

  /* ── «آموزش قدم‌به‌قدم» (owner 2026-12-04): K.tour(steps, key, done) walks through a screen one
     spotlight at a time — «بعدی» / «رد کردن», step dots. steps = [{el, title, text}]; a step whose
     el is missing or off screen is skipped, a step without el is a centred card. Shown once: the
     key is saved on the server like the coach marks (K.tour(…, null) replays without saving).
     Taps outside the card do nothing, so a stray tap can't skip a step. ── */
  var tourEl = null;
  K.tourSeen = function (key) { return seen(key); };
  K.markSeen = markSeen;

  /* ── windows that open by themselves (owner 2026-12-22): each comes back every few days, and has a
     «نشون نده» tick. K.later(name, days) puts one off (K.NEVER = for good, 0 = show it again),
     K.off(name) says whether it is put off now, K.muteRow() is the tick, K.muted(root) reads it.
     Saved on the server with the lessons, as `p_<name>__<day>`. ── */
  K.NEVER = 90000; K.WEEK = 7;   // owner 2026-12-22: the tick is for good on the quality sheet, a week on offers and energy / gold
  function offDay(name) {
    var pre = "p_" + name + "__", day = 0;
    ((K.me && K.me.coach) || []).forEach(function (k) { if (k.indexOf(pre) === 0) day = +k.slice(pre.length) || 0; });
    return day;
  }
  function epochDay() { return Math.floor(Date.now() / 864e5); }
  K.off = function (name) { return !K.me || !K.me.coach || offDay(name) > epochDay(); };
  K.later = function (name, days) {
    var pre = "p_" + name + "__";
    if (K.me && K.me.coach) K.me.coach = K.me.coach.filter(function (k) { return k.indexOf(pre) !== 0; });
    markSeen(pre + (days ? Math.min(99999, epochDay() + days) : 0));
  };
  K.mutedNames = function () {   // what the player ticked away (longer than the usual 3 days): settings can bring it back
    return ((K.me && K.me.coach) || []).map(function (k) { return /^p_(\w+?)__(\d+)$/.exec(k); })
      .filter(function (m) { return m && +m[2] - epochDay() > 3; }).map(function (m) { return m[1]; });
  };
  K.muteRow = function (text) {
    return '<button type="button" class="k-mute" role="checkbox" aria-checked="false" data-mute><i>' + K.ic("check") + "</i>" + K.esc(text || "دیگه نشون نده") + "</button>";
  };
  K.muted = function (root) { var b = root.querySelector("[data-mute]"); return !!b && b.getAttribute("aria-checked") === "true"; };
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("[data-mute]"); if (!b) return;
    b.setAttribute("aria-checked", b.getAttribute("aria-checked") === "true" ? "false" : "true"); K.haptic();
  });
  K.tour = function (steps, key, done) {
    if (tourEl || coachEl || (key && seen(key))) return false;
    var H = window.innerHeight;
    var list = steps.filter(function (s) {
      if (!s.el) return true;
      if (!s.el.isConnected) return false;
      var r = s.el.getBoundingClientRect();
      return r.width && r.height && r.bottom > 0 && r.top < H;
    });
    if (!list.length) return false;
    var save = (key ? [key] : []).concat((steps.alsoSeen || []).filter(function (k) { return !seen(k); }));
    if (save.length) markSeen(save);
    var el = tourEl = document.createElement("div"), i = 0, pad = 6;
    el.className = "coach tour";
    document.body.appendChild(el);
    function close(finished) {
      if (tourEl !== el) return;
      tourEl = null; el.classList.add("out"); setTimeout(function () { el.remove(); }, 200);
      if (done) done(finished);
    }
    function draw() {
      var s = list[i], last = i === list.length - 1, r = s.el && s.el.isConnected ? s.el.getBoundingClientRect() : null;
      var dots = list.map(function (x, j) { return '<i class="' + (j === i ? "on" : j < i ? "past" : "") + '"></i>'; }).join("");
      el.innerHTML = (r ? '<i class="coach-spot" style="left:' + (r.left - pad) + "px;top:" + (r.top - pad) + "px;width:" + (r.width + pad * 2) + "px;height:" + (r.height + pad * 2) + 'px"></i>'
                        : '<i class="coach-spot tour-none"></i>') +
        '<div class="coach-card tour-card"><div class="tour-top"><span class="coach-lbl">' + K.ic("info") + "آموزش</span>" +
        (list.length > 1 ? '<span class="tour-n">' + (i + 1) + " از " + list.length + "</span>" : "") + "</div>" +
        (s.title ? "<h4>" + K.esc(s.title) + "</h4>" : "") + "<p>" + K.esc(s.text) + "</p>" +
        (list.length > 1 ? '<div class="tour-dots">' + dots + "</div>" : "") +
        '<div class="tour-btns">' + (last ? "" : '<button class="tour-skip" data-t="skip">رد کردن</button>') +
        (i > 0 ? '<button class="tour-prev" data-t="prev">قبلی</button>' : "") +
        '<button class="coach-ok" data-t="next">' + (!last ? "بعدی" : list.length > 1 ? "شروع کنیم" : "فهمیدم") + "</button></div></div>";
      var card = el.querySelector(".coach-card"), ch = card.offsetHeight;
      if (!r) card.style.top = Math.max(12, (H - ch) / 2) + "px";
      else if (r.top + r.height / 2 < H * 0.5) card.style.top = Math.min(H - ch - 12, r.bottom + pad + 14) + "px";
      else card.style.top = Math.max(12, r.top - pad - ch - 14) + "px";
    }
    el.addEventListener("click", function (ev) {
      var b = ev.target.closest("[data-t]");
      if (!b) return;
      K.haptic();
      if (b.dataset.t === "skip") return close(false);
      if (b.dataset.t === "prev") { i = Math.max(0, i - 1); return draw(); }
      if (i >= list.length - 1) return close(true);
      i++; draw();
    });
    draw();
    return true;
  };

  /* ── seasons: the scene's tint and falling particles follow the season (Tehran calendar), or the
     element of a running festival. K.season = {key, label}; K.seasonFx() → particle layer html;
     K.setFestival(element|null) is called by the lobby when the home summary arrives. ── */
  var SEASONS = { spring: "بهار", summer: "تابستان", autumn: "پاییز", winter: "زمستان" };
  function seasonKey(d) {
    var md = (d.getMonth() + 1) * 100 + d.getDate();   // the Persian seasons start on the 21st–23rd
    return md >= 321 && md < 622 ? "spring" : md >= 622 && md < 923 ? "summer" : md >= 923 && md < 1222 ? "autumn" : "winter";
  }
  K.season = { key: seasonKey(new Date()), label: "" };
  K.season.label = SEASONS[K.season.key];
  var tint = document.createElement("div");
  tint.id = "season-tint"; document.body.insertBefore(tint, document.body.firstChild);
  document.body.classList.add("season-" + K.season.key);
  K.setFestival = function (element) {
    if (element) { document.body.dataset.fest = element; document.body.style.setProperty("--fest", "var(--" + element + ")"); }
    else { delete document.body.dataset.fest; document.body.style.removeProperty("--fest"); }
  };
  var fxHtml = null;   // one layout per visit: a redraw must not make the leaves jump
  K.seasonFx = function () {
    if (reduced) return "";
    if (fxHtml) return fxHtml;
    var n = K.season.key === "winter" ? 22 : 14, out = "";
    for (var i = 0; i < n; i++) {
      out += '<i style="--x:' + (Math.random() * 100).toFixed(1) + "%;--s:" + (K.season.key === "winter" ? 3 + Math.random() * 4 : 7 + Math.random() * 6).toFixed(1) +
        "px;--d:" + (7 + Math.random() * 8).toFixed(1) + "s;--w:-" + (Math.random() * 12).toFixed(1) + "s;--dx:" + Math.round(Math.random() * 120 - 60) + "px;--r:" + Math.round(Math.random() * 360) + 'deg"></i>';
    }
    return (fxHtml = '<span class="season-fx" aria-hidden="true">' + out + "</span>");
  };

  /* ── sound effects (static/sfx/*.mp3, made for the game): K.sfx(name). Off with K.setSound(false)
     (settings screen); decoded once with WebAudio on the first tap, which phones require anyway. ── */
  /* Each file is prepared once after decoding (prep): the silence around it is cut (a click must
     sound the instant of the tap), the ends fade so nothing clicks, UI sounds are capped short, and
     the loudness is evened out per kind — soft for the interface, louder for rewards and results. */
  var SFX = {};
  Object.entries({"ui":"tap tab open card error puff ptoo splat drip hop boing nose pop ah choo pat squeak wind fizz hose rain thunder dryer whoosh ting quack blab yay sad giggle sp_peep sp_rasp sp_bloop toy_pistol toy_hose toy_pepper toy_boomerang toy_soda toy_cloud toy_dryer toy_duck toy_umbrella toy_mirror far_1 far_2 far_3 far_4 far_5 far_6 far_7 hide_0 hide_1 hide_2 hide_3 hide_4 hide_5 hide_6 final_hide_win final_hide_loss final_far_win final_far_loss final_luck_win final_luck_loss enter_hide enter_far enter_luck tie_hide tie_far tie_luck","reward":"coin collect chest levelup arena hunt dungeon tower wave boost miss guard bait spark mirror drain storm rift forge equip skin feed merge egg hatch serum research dispatch market alliance wheel quest roster build drum","big":"win lose hit boss break nova"}).forEach(function(pair){
    pair[1].split(" ").forEach(function(name){SFX[name]=pair[0];});
  });
  // The cast is registered by the match screen before playback.
  K.registerSpitVoices = function (names) { names.forEach(function (name) { SFX[name] = "ui"; }); };
  SFX.evolve_2 = SFX.evolve_3 = SFX.evolve_4 = SFX.evolve_5 = SFX.evolve_6 = "reward";
  SFX.charge_2 = SFX.charge_3 = SFX.charge_4 = SFX.charge_5 = "reward";
  SFX.strike_0 = SFX.strike_1 = SFX.strike_2 = "ui";
  SFX.fusion_2 = SFX.fusion_3 = SFX.fusion_4 = SFX.fusion_5 = "reward";
  SFX.cave_common = SFX.cave_rare = SFX.cave_epic = SFX.cave_legendary = SFX.cave_mythic = "reward";
  SFX.birth_pulse = SFX.birth_rise = SFX.birth_anthem = "reward";
  var TARGET = { ui: .035, reward: .07, big: .09 }, MAXLEN = { tap: .25, tab: .4, open: .6, card: .5, error: .5, coin: .8 };
  var actx = null, bufs = new Map(), lastAt = {};
  function prep(buf, name) {
    var ch = buf.getChannelData(0), n = ch.length, sr = buf.sampleRate, thr = .01, s = 0, e = n - 1, i, c;
    while (s < n && Math.abs(ch[s]) < thr) s++;
    while (e > s && Math.abs(ch[e]) < thr) e--;
    s = Math.max(0, s - Math.round(sr * .005)); e = Math.min(n - 1, e + Math.round(sr * .03));
    if (MAXLEN[name]) e = Math.min(e, s + Math.round(sr * MAXLEN[name]));
    var len = Math.max(1, e - s + 1), out = actx.createBuffer(buf.numberOfChannels, len, sr), sum = 0, peak = 0;
    for (i = s; i <= e; i++) { sum += ch[i] * ch[i]; peak = Math.max(peak, Math.abs(ch[i])); }
    var gain = Math.min(TARGET[SFX[name]] / (Math.sqrt(sum / len) || .01), .95 / (peak || 1));
    var fi = Math.min(len, Math.round(sr * .004)), fo = Math.min(len, Math.round(sr * .06));
    for (c = 0; c < buf.numberOfChannels; c++) {
      var src = buf.getChannelData(c), dst = out.getChannelData(c);
      for (i = 0; i < len; i++) { var v = src[s + i] * gain; if (i < fi) v *= i / fi; if (i > len - fo) v *= (len - i) / fo; dst[i] = v; }
    }
    return out;
  }
  K.soundOn = function () { try { return localStorage.getItem("ksfx") !== "0"; } catch (e) { return true; } };
  var pendingSounds = {}, playing = new Set(), bus, epoch = 0;
  function loadSound(name) {
    if (bufs.has(name)) {
      var cached = bufs.get(name);
      bufs.delete(name); bufs.set(name, cached);
      return Promise.resolve(cached);
    }
    if (pendingSounds[name]) return pendingSounds[name];
    pendingSounds[name] = fetch(K.asset("sfx/" + name + ".mp3"))
      .then(function(r) { if (!r.ok) throw Error("audio"); return r.arrayBuffer(); })
      .then(function(b) { return new Promise(function(ok,no){ actx.decodeAudioData(b,ok,no); }); })
      .then(function (buf) {
        var ready = prep(buf, name);
        if (!K.soundOn()) return ready;
        bufs.set(name, ready);
        var bytes = 0, limit = (K.constrained ? 12 : 32) * 1024 * 1024;
        bufs.forEach(function (v) { bytes += v.length * v.numberOfChannels * 4; });
        // Playing sources retain their buffers until the sound has finished.
        while (bytes > limit && bufs.size) {
          var oldest = bufs.keys().next().value, v = bufs.get(oldest);
          bytes -= v.length * v.numberOfChannels * 4;
          bufs.delete(oldest);
        }
        return ready;
      })
      .catch(function(){ return null; })
      .finally(function(){ delete pendingSounds[name]; });
    return pendingSounds[name];
  }
  function stopAll() {
    epoch++;
    playing.forEach(function(src){ try { src.stop(); } catch(e) {} });
    playing.clear();
  }
  K.setSound = function(on) {
    try { localStorage.setItem("ksfx",on?"1":"0"); } catch(e) {}
    if (on) unlock(); else { stopAll(); bufs.clear(); }
  };
  function unlock() {
    if (!K.soundOn()) return;
    if (!actx) {
      try {
        actx = new (window.AudioContext || window.webkitAudioContext)();
        bus = actx.createDynamicsCompressor();
        bus.threshold.value=-12; bus.knee.value=9; bus.ratio.value=5;
        bus.attack.value=.004; bus.release.value=.15; bus.connect(actx.destination);
      } catch(e) { actx=null; return; }
      ["tap","tab","open","error"].forEach(loadSound);
    }
    if (actx.state==="suspended") actx.resume().catch(function(){});
  }
  let combatGain,combatVolume=22;
  try {
    const saved=localStorage.getItem('kaijuCombatVolume');
    if(saved!==null && Number.isFinite(+saved))combatVolume=Math.max(0,Math.min(70,+saved));
  }catch(e){}
  K.combatVolume=()=>combatVolume;
  K.setCombatVolume=function(value){
    combatVolume=Math.min(70,Math.max(0,Number(value)||0));
    if(combatGain)combatGain.gain.setTargetAtTime(combatVolume/100,actx.currentTime,.025);
    try{localStorage.setItem('kaijuCombatVolume',String(combatVolume))}catch(e){}
  };
  K.combatCue=function(key){
    if(!K.soundOn()||!actx)return;
    if(!combatGain){
      combatGain=actx.createGain();
      combatGain.gain.value=combatVolume/100;
      combatGain.connect(bus);
    }
    playCue(key);
  };
function playCue(key){
 if(!K.soundOn()||document.hidden||!actx)return;
 const ctx=actx,master=combatGain;
 if(!master)return;
 const now=ctx.currentTime;
 function layer(f,end,len,amp,delay=0,kind='sine',attack=.02){
 const at=now+delay,g=ctx.createGain();let v,p;
 if(kind==='air'){
 v=ctx.createBufferSource();let b=ctx.createBuffer(1,Math.ceil(ctx.sampleRate*len),ctx.sampleRate),d=b.getChannelData(0);
 for(let i=0;i<d.length;i++)d[i]=Math.random()*2-1;
 v.buffer=b;let filter=ctx.createBiquadFilter();filter.type='bandpass';filter.Q.value=.85;v.connect(filter);filter.connect(g);p=filter.frequency;
 }else{v=ctx.createOscillator();v.type=kind;p=v.frequency;v.connect(g)}
 p.setValueAtTime(f,at);p.exponentialRampToValueAtTime(end,at+len*.85);
 g.gain.setValueAtTime(0,at);g.gain.linearRampToValueAtTime(amp,at+attack);g.gain.exponentialRampToValueAtTime(.0001,at+len);
 g.connect(master);v.start(at);v.stop(at+len)
 }
 if(key==="evoRise"){
   [294,440,587,740,880].forEach((f,i)=>{
     layer(f,f,1.35,.116,i*.093,"sine",.036);
     layer(f*1.5,f*1.5,1.2,.032,.16+i*.093);
   });
   layer(450,1650,1.25,.18,0,"air",.39);return;
 }
 if(["evo1","evo2","evo3"].includes(key)){
   const i=Number(key.slice(-1)),root=[0,196,247,294][i];
   layer(162+i*25,48,.46,.39,0,"sine",.008);
   layer(1300,180,.35,.29,0,"air",.012);
   layer(root*.5,root*.5,.85,.18,.04);
   layer(root,root*2,.68,.095,.07,"sine",.1);
   for(let j=0;j<i;j++)layer(root*(j+2),root*(j+2),.8,.07,.07+j*.083);
   if(i===3){layer(260,1450,1.65,.24,.05,"air",.85);layer(73,147,1.56,.14,.08,"sine",.4)}
   return;
 }
 const songs={win:[294,370,440,587],lose:[330,294,220],wave:[220,330,440],boost:[196,294,392],research:[330,494],equip:[247,370]};
 if(songs[key])return songs[key].forEach((f,i)=>{layer(f,f,.78,.19,i*.113);layer(f*2,f*2,.4,.032,i*.113+.018)});
 if(key==='hit'||key==='miss'){
 const hit=key==='hit';layer(hit?156:109,59,.36,hit?.39:.18,0,'sine',.009);
 layer(hit?980:530,160,.31,.26,0,'air',.013);return
 }
 const f=({guard:196,bait:247,mirror:440,spark:370,break:147,drain:220,storm:110,nova:165,rift:294})[key];
 if(!f)return layer(392,330,.14,.12,0,'sine',.009);
 const big=['nova','rift','storm'].includes(key);
 layer(f*2, big?1650:1000,.56,.32,0,'air',.23);
 layer(f*.75,f,.54,.16,0,'sine',.095);
 layer(f*1.5,f*1.5,.51,.092,.135);
 if(big){layer(84,56,.85,.23,.17);layer(f*2,f*2,.88,.08,.28)}
}
  K.preloadSounds = function(names) { if(actx && K.soundOn()) names.filter(n=>SFX[n]).forEach(loadSound); };
  K.sfx = function(name, delay, rate, cue) {
    if (!K.soundOn() || !actx || !SFX[name] || document.hidden) return;
    var now=performance.now(), generation=epoch, start=actx.currentTime+(delay||0);
    if (!delay && lastAt[name] !== undefined && now-lastAt[name]<90) return;
    lastAt[name]=now;
    loadSound(name).then(function(buf){
      if (!buf || (cue && cue.closed) || generation!==epoch || !K.soundOn() || document.hidden ||
          performance.now()-now > (delay||0)*1000+650) return;
      if (playing.size>=8) {
        const first=playing.values().next().value;
        first.stop(); playing.delete(first);
      }
      var src=actx.createBufferSource();
      src.buffer=buf;
      src.playbackRate.value=rate || (["hit","tap","card","egg"].includes(name) ? .96+Math.random()*.08 : 1);
      if (cue) {
        var volume=actx.createGain();
        src.connect(volume);volume.connect(bus);
        cue.fade=function () {
          var t=actx.currentTime;
          volume.gain.setTargetAtTime(0,t,.08);
          src.stop(t+.32);
        };
      } else src.connect(bus);
      playing.add(src);
      src.onended=function(){playing.delete(src);src.disconnect();if(volume){volume.disconnect();cue.fade=null;}};
      src.start(Math.max(start,actx.currentTime));
    }).catch(function(){});
  };
  document.addEventListener("visibilitychange",function(){if(document.hidden)stopAll();});
  window.addEventListener("keydown",unlock,true);
  const screensAudio={ar_home:"arena",hu_hunt:"hunt",tw_tower:"tower",dg_home:"dungeon",
    wb_boss:"boss",mk_market:"market",sh_shop:"market",so_alliance:"alliance",
    creatures:"roster",dy_missions:"quest",br_cave:"dungeon",tr_home:"arena"};
  K.screenSound=function(name){ if(screensAudio[name])K.sfx(screensAudio[name]); };
  const actionAudio={
    "creature/feed/do/":"feed","creature/equip/":"equip","creature/unequip/":"equip",
    "creature/forge/do/":"forge","creature/merge/":"merge","creature/fuse/":"merge",
    "workshop/melt/do/":"forge","workshop/ascend/do/":"merge","creature/part/":"build",
    "base/upgrade/":"build","base/research/start/":"research","base/research/finish/":"research",
    "dispatch/send/":"dispatch","daily/wheel/spin/":"wheel","shop/store/buy/":"coin",
    "events/week/claim/":"quest","worldboss/hit/":"boss","tower/fight/":"tower"
  };
  K.actionSound=function(path,body) {
    if(path==="creature/skin/") K.sfx(body.action==="chest"?"chest":body.action==="reward"?"collect":"skin");
    else if(actionAudio[path]) K.sfx(actionAudio[path]);
  };
  window.addEventListener("pointerdown", unlock, { capture: true, passive: true });
  // which sound a tap makes: the bottom tabs swish, an attack hits, everything else clicks softly
  document.addEventListener("click", function (ev) {
    var t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest(".ab-stage, .ab-school, .cv-bigegg")) return;
    if (t.closest("nav.tabs button")) return K.sfx("tab");
    if (t.closest('[data-act="attack"]')) return K.combatCue("hit");
    if (t.closest("button, [data-hub], .tile, a")) K.sfx("tap");
  }, true);
  var baseHaptic = K.haptic;
  K.haptic = function (kind) { if (kind === "err") K.sfx("error"); return baseHaptic.apply(this, arguments); };
  var baseSheet = K.sheet;
  K.sheet = function () { K.sfx("open"); return baseSheet.apply(this, arguments); };

  /* The chest shakes and bursts before the loot shows; the better the best thing inside, the longer
     and brighter (colour, light rays, a heavier knock). What is inside was already decided and
     granted by the server. One tap skips it. */
  var RANK = ["common", "rare", "epic", "legendary", "mythic", "titan", "cosmic"], SHAKE = [560, 680, 860, 1120, 1400, 1500, 1600];
  function topOf(o) { return ((o && o.creatures) || []).concat((o && o.items) || []).reduce(function (m, x) { return Math.max(m, RANK.indexOf(x && x.rarity)); }, -1); }
  function chestScene(o, top) {
    return new Promise(function (resolve) {
      var rank = Math.max(0, top), ms = K.lite ? 420 : SHAKE[rank], done = false, timers = [], el = document.createElement("div");
      el.className = "cx " + RANK[rank]; el.style.setProperty("--t", ms + "ms");
      el.innerHTML = '<div class="cx-in"><span class="cx-rays"></span><span class="cx-glow"></span><span class="cx-box">' + (o.img ? '<img src="' + K.esc(o.img) + '" alt="">' : K.ic(o.icon || "chest")) + '</span><span class="cx-flash"></span></div>';
      document.body.appendChild(el);
      requestAnimationFrame(function () { el.classList.add("on"); });
      function open() {
        if (done) return; done = true; timers.forEach(clearTimeout);
        el.classList.add("pop"); K.haptic(rank >= 3 ? "heavy" : "hit");
        var box = el.querySelector(".cx-in"), n = K.lite ? 0 : 8 + rank * 4;
        for (var i = 0; i < n; i++) {
          var b = document.createElement("b"), a = i / n * Math.PI * 2 + Math.random() * .4, r = 110 + Math.random() * 90;
          b.style.left = b.style.top = "96px"; box.appendChild(b);
          if (b.animate) b.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translate(" + Math.cos(a) * r + "px," + Math.sin(a) * r + "px) rotate(260deg) scale(.4)" }], { duration: 420 + Math.random() * 160, easing: "ease-out" });
        }
        setTimeout(function () { resolve(); el.classList.add("off"); setTimeout(function () { el.remove(); }, 200); }, 230);
      }
      el.addEventListener("click", open);
      for (var k = 1; k <= 2 + rank; k++) timers.push(setTimeout(function () { K.haptic("light"); }, ms * k / (3 + rank)));
      timers.push(setTimeout(open, ms));
    });
  }

  /* ── K.reward: hold the count-up while the sheet is open, then fly on «عالیه» ── */
  var baseReward = K.reward;
  K.reward = function (o) {
    var top = topOf(o);
    if (reduced || K.fxOff("a_box") || !o || (o.icon !== "chest" && top < 2)) return showReward(o, top);
    var scene = chestScene(o, top);
    if (K.cover) K.cover(scene);
    return scene.then(function () { return showReward(o, top); });
  };
  function showReward(o, top) {
    hold++;
    var p = baseReward(o), box = document.querySelector(".sheet .loot");
    if (box && top >= 0) box.dataset.top = RANK[top];
    // the gift's sound, then one flip per card as they turn over (the delays of .loot .cards in 05_fx.css)
    var cards = ((o && o.creatures) || []).length + ((o && o.items) || []).length;
    K.sfx(cards ? "chest" : "collect");
    for (var ci = 0; ci < Math.min(cards, 6); ci++) K.sfx("card", .35 + ci * .2);
    return p.then(function () {
      hold = Math.max(0, hold - 1);
      flyFrom(box, o || {});
    });
  }

  /* ── K.result: the full-screen «پیروزی / شکست» ── */
  var LOOT = [["coins", "coin"], ["dna", "dna"], ["diamonds", "gem"], ["energy", "energy"], ["cup", "cup"]];
  K.result = function (o) {
    o = o || {};
    if (o.fx && K.fxOff(o.fx)) {   // the page under it already tells the whole story: one line is enough
      var got = [["coins", "طلا"], ["dna", "دی‌ان‌ای"], ["diamonds", "الماس"], ["xp", "XP"], ["cup", "کاپ"]].filter(function (l) { return Number(o[l[0]]); })
        .map(function (l) { return (o[l[0]] > 0 ? "+" : "") + Number(o[l[0]]).toLocaleString("en-US") + " " + l[1]; }).join(" · ");
      K.haptic(o.won ? "ok" : "hit");
      K.toast((o.title || (o.won ? "پیروزی!" : "شکست")) + (got ? " " + got : ""), o.won ? "ok" : "bad");
      return Promise.resolve();
    }
    hold++;
    var won = !!o.won, loot = "";
    LOOT.forEach(function (l) {
      var v = Number(o[l[0]]) || 0; if (!v) return;
      loot += '<span class="rs-it' + (v < 0 ? " neg" : "") + '" data-fly="' + l[0] + '"><i>' + K.resArt(l[1]) + '</i><b class="num" data-to="' + v + '">' + (v > 0 ? "+" : "") + "0</b></span>";
    });
    if (o.xp) loot += '<span class="rs-it xp"><i>' + K.ic("xp") + '</i><b class="num" data-to="' + o.xp + '">+0</b><small>XP</small></span>';
    (o.extra || []).forEach(function (h) { loot += '<span class="rs-it ex">' + h + "</span>"; });
    var confetti = "";
    if (won && !reduced) for (var i = 0; i < 26; i++) {
      confetti += '<i style="left:' + (Math.random() * 100).toFixed(1) + "%;--d:" + (1.6 + Math.random() * 1.6).toFixed(2) + "s;--w:" + (Math.random() * .7).toFixed(2) + "s;--r:" + Math.round(Math.random() * 360) + "deg;--x:" + Math.round(Math.random() * 80 - 40) + "px;background:" +
        ["#ffc53d", "#3ad6ff", "#ff5470", "#35d48a", "#a77bff", "#fff"][i % 6] + '"></i>';
    }
    var el = document.createElement("div");
    el.className = "rs " + (won ? "win" : "lose");
    el.innerHTML = (won ? '<div class="rs-rays"></div><div class="rs-confetti">' + confetti + "</div>" : "") +
      '<div class="rs-box">' +
      (o.img ? '<div class="rs-pic"><img src="' + o.img + '" alt=""></div>' : "") +
      '<div class="rs-banner"><span>' + K.esc(o.title || (won ? "پیروزی!" : "شکست")) + "</span></div>" +
      (won ? '<div class="rs-stars"><i>' + K.ic("star", "f") + "</i><i>" + K.ic("star", "f") + "</i><i>" + K.ic("star", "f") + "</i></div>" : "") +
      (o.sub ? '<div class="rs-sub">' + K.esc(o.sub) + "</div>" : "") +
      (loot ? '<div class="rs-loot">' + loot + "</div>" : "") +
      '<button class="rs-btn">' + K.esc(o.button || "ادامه") + "</button></div>";
    document.body.appendChild(el);
    K.haptic(won ? "ok" : "err");
    K.sfx(won ? "win" : "lose");
    if (o.levelup) K.sfx("levelup", 1.1);
    requestAnimationFrame(function () { el.classList.add("on"); });
    // the loot numbers count up after the banner has landed
    setTimeout(function () {
      Array.prototype.forEach.call(el.querySelectorAll(".rs-it b[data-to]"), function (b, i) {
        var to = Number(b.dataset.to), sign = to > 0 ? "+" : "", t0 = 0;
        setTimeout(function () {
          (function step(now) {
            if (!t0) t0 = now;
            var k = reduced ? 1 : Math.min(1, (now - t0) / 700), e = 1 - Math.pow(1 - k, 3);
            b.textContent = sign + Math.round(to * e).toLocaleString("en-US");
            if (k < 1) requestAnimationFrame(step);
          })(performance.now());
        }, i * 120);
      });
    }, reduced ? 0 : 650);
    return new Promise(function (resolve) {
      var done = false, opened = Date.now();
      function close() {
        if (done) return; done = true;
        var amounts = {}; LOOT.forEach(function (l) { amounts[l[0]] = Number(o[l[0]]) || 0; });
        var box = el.querySelector(".rs-loot");
        hold = Math.max(0, hold - 1);
        flyFrom(box, amounts);
        el.classList.remove("on"); el.classList.add("off");
        setTimeout(function () { el.remove(); }, 260);
        resolve();
      }
      el.querySelector(".rs-btn").onclick = close;
      // o.auto (ms): a quick loop (hunting) must not stop for a tap — it closes by itself, and any tap closes it at once
      if (o.auto) { el.classList.add("auto"); setTimeout(close, o.auto); el.addEventListener("click", close); }
      else el.addEventListener("click", function (ev) { if (ev.target === el && Date.now() - opened > 700) close(); });
    });
  };

  /* «نبرد»: a short scene of a fight the server has already decided, played before K.result.
     K.duel({me: {name, img, element}, foe: {...}, won, fight: {rounds, hp: [me%, foe%], max_hp, crits, mult}})
     → Promise. The health left on both sides is the server's own; the blows in between are
     cosmetic (the fight is decided by power, game/combat.py). 3 exchanges at most, about 2 s,
     and a tap ends it at once (not in the first moment: the double tap on «حمله» used to close it unseen).
     o.play = {special: "صاعقه"}: the newcomer's first fight, a won one only (owner 2026-12-24). The player strikes,
     chooses to dodge or to counter, and ends it with the special attack; it waits for them.
     With «reduce motion» the fight is still shown, without the shaking and the flashes. */
  K.duel = function (o) {
    var f = o && o.fight;
    if (!f || !f.hp || (o.fx && !o.play && K.fxOff(o.fx))) return Promise.resolve();
    var won = !!o.won, play = won && o.play ? o.play : null, maxHp = f.max_hp || [0, 0], crits = f.crits || [0, 0];
    var ends = [won ? Math.max(4, f.hp[0]) : 0, won ? 0 : Math.max(4, f.hp[1])];   // the loser always falls
    var turns = Math.min(3, Math.max(2, f.rounds || 3)), hits = [];
    // the attacker (me) strikes first; each exchange is my blow then theirs, the last blow is the winner's
    for (var t = 0; t < turns; t++) { hits.push(0); hits.push(1); }
    if (hits[hits.length - 1] !== (won ? 0 : 1)) hits.pop();
    var per = [0, 0]; hits.forEach(function (h) { per[h]++; });
    var hp = [100, 100], cut = [(100 - ends[1]) / Math.max(1, per[0]), (100 - ends[0]) / Math.max(1, per[1])], crit = [crits[0] > 0, crits[1] > 0];
    /* the arena (owner 2026-12-11, after a reference picture): the two kaiju face each other on a
       stone ring, each in its element's light; health bars + portraits on top, the round between.
       Everything moves by transform/opacity only (99_perf.css rules), no blur, no extra image. */
    var EC = { fire: "#ff6b3d", water: "#3aa8ff", earth: "#c1915a", electric: "#ffd84a", crystal: "#7cf0e2", plasma: "#ff62d0" };
    function col(w, dflt) { return EC[w && w.element] || dflt; }
    function card(cls, w) {
      return '<div class="dl-card ' + cls + '"><span class="dl-ava">' + (w.img ? '<img src="' + K.esc(K.sized(w.img, "s")) + '" alt="">' : "") +
        '<span class="el">' + K.ic(K.EL_ICON[w.element] || "atom") + "</span></span>" +
        '<span class="dl-meta"><b class="cut">' + K.esc(w.name || "") + '</b><span class="dl-hp"><i></i><em class="num">100%</em></span></span></div>';
    }
    function fighter(cls, w) {
      return '<div class="dl-f ' + cls + '"><span class="dl-glow"></span><span class="dl-ring"></span>' +
        '<span class="dl-pic">' + (w.img ? '<img src="' + K.esc(K.sized(w.img, "m")) + '" alt="" decoding="async">' : "") + "</span>" +
        '<span class="dl-motes"><i></i><i></i><i></i><i></i></span></div>';
    }
    var me0 = o.me || {}, foe0 = o.foe || {};
    var edge = f.mult > 1 ? "برتری عنصر با تو" : f.mult < 1 ? "برتری عنصر با حریف" : "";
    var el = document.createElement("div");
    var arena = o.fx === "a_arena";
    if (arena) {
      el.style.setProperty("--field", 'url("' + K.asset("img/duel-" + (o.field ? o.field.key : "bronze") + ".jpg") + '")');
    }
    el.className = (arena ? "dl dl-arena" : "dl") + (play ? " play" : "");
    el.style.setProperty("--ca", col(me0, "#3aa8ff"));
    el.style.setProperty("--cb", col(foe0, "#ff6b3d"));
    el.innerHTML = '<div class="dl-sky"></div><div class="dl-floor"><i></i></div>' +
      '<div class="dl-top">' + card("me", me0) + '<div class="dl-round">' + K.ic("swords") + '<b id="dl-r">راند 1</b></div>' + card("foe", foe0) + "</div>" +
      (edge ? '<div class="dl-edge ' + (f.mult > 1 ? "up" : "down") + '">' + edge + "</div>" : "") +
      '<div class="dl-stage">' + fighter("me", me0) + fighter("foe", foe0) + '</div><span class="dl-flash"></span>' +
      (play ? '<div class="dl-ask" aria-live="polite"></div>' : '<span class="dl-skip">برای رد شدن بزن</span>');
    document.body.appendChild(el);
    if (arena) {
      var seam = document.createElement("div");
      seam.className = "dl-cut";
      seam.textContent = o.field ? o.field.name : "آرنا";
      el.querySelector(".dl-stage").appendChild(seam);
    }
    var cards = [el.querySelector(".dl-card.me"), el.querySelector(".dl-card.foe")];
    var figs = [el.querySelector(".dl-f.me"), el.querySelector(".dl-f.foe")];
    var sides = figs;
    function mark(i, cls, on) { cards[i].classList.toggle(cls, on); figs[i].classList.toggle(cls, on); }
    function setHp(i, v) {
      var c = cards[i]; c.style.setProperty("--hp", (v / 100).toFixed(3));
      c.querySelector(".dl-hp em").textContent = Math.round(v) + "%";
      mark(i, "low", v <= 30);
    }
    function anim(node, frames, ms) { return node && node.animate ? node.animate(frames, { duration: ms, easing: "ease-out" }) : null; }
    function blow(k) {
      var a = hits[k], d = 1 - a, last = k === hits.length - 1, big = last || (crit[a] && k >= 2);
      if (big && !last) crit[a] = false;      // one crit shown per side is enough
      // each side's final blow lands exactly on the health the server left
      var dmg = hits.lastIndexOf(a) === k ? hp[d] - ends[d] : Math.min(hp[d] - ends[d] - 1, cut[a] * (0.75 + Math.random() * 0.5));
      strike(a, Math.max(0, dmg), big, last);
    }
    /* one lunge of side `a`; dmg = null: the other one steps aside */
    function strike(a, dmg, big, last, shot) {
      var d = 1 - a;
      if (last) el.classList.add("final");
      var dir = a === 0 ? 1 : -1;   // me (left) lunges right, the foe left
      // a wind-up, then the lunge; the last blow draws back further and reaches deeper
      var pull = big ? 16 : 6, reach = shot ? 14 : last ? 74 : big ? 56 : 40, land = shot ? 620 : last ? 300 : 140;
      if (arena && !reduced) {
        var pic = sides[a].querySelector(".dl-pic");
        anim(pic, [{ transform:"none" }, { transform:"translateY("+dir*3+"%) scale(.98)",offset:.25 },
          { transform:"translateY("+(-dir)*(last?13:7)+"%) scale(1.09)",offset:.5 },{transform:"none"}],land*2);
        var blade = document.createElement("span");
        blade.className = "dl-blade " + (a ? "reverse" : "");
        stageEl.appendChild(blade);
        anim(blade,[{transform:"scaleY(0)"},{transform:"scaleY(1)",opacity:1,offset:.7},{transform:"scaleY(1)",opacity:0}], land+85);
        setTimeout(function(){blade.remove();},land+85);
      } else {
      if (shot) orb(a, land);
      anim(sides[a].querySelector(".dl-pic"), [{ transform: "none" }, { transform: "translateX(" + -dir * pull + "px) scale(" + (big ? .94 : .98) + ")", offset: last ? .42 : .25 },
        { transform: "translateX(" + dir * reach + "px) scale(" + (big ? 1.18 : 1.1) + ") rotate(" + dir * (big ? 6 : 3) + "deg)", offset: last ? .6 : .47 }, { transform: "none" }], last ? 500 : 300);
      }
      setTimeout(function () {
        if (!el.isConnected) return;
        if (dmg == null) {
          anim(sides[d].querySelector(".dl-pic"), [{ transform: "none" }, { transform: "translate(" + dir * 46 + "px,-18px) rotate(" + dir * 8 + "deg)", offset: .35 }, { transform: "none" }], 520);
          var m = document.createElement("i"); m.className = "dl-dmg miss"; m.textContent = "جاخالی!";
          sides[d].querySelector(".dl-pic").appendChild(m); setTimeout(function () { m.remove(); }, 900);
          K.haptic("light");
          return;
        }
        impact(a, d, big, last);
        hp[d] = Math.max(ends[d], hp[d] - dmg); setHp(d, hp[d]);
        mark(d, "hit", true); setTimeout(function () { mark(d, "hit", false); }, 220);
        // knocked back along the blow, then it settles
        var kick = big ? 26 : 13;
        if (arena) {
          if (!reduced) anim(sides[d].querySelector(".dl-pic"), [{transform:"none"},{transform:"translateY("+(-dir)*kick+"px) scale(1.04)",offset:.2},{transform:"none"}],320);
          if (last) seam.textContent = won ? "پیروزی" : "شکست";
        } else anim(sides[d].querySelector(".dl-pic"), [{ transform: "none" }, { transform: "translateX(" + dir * kick + "px) rotate(" + dir * (big ? 9 : 4) + "deg) scale(.95)", offset: .22 }, { transform: "translateX(" + -dir * 5 + "px)", offset: .6 }, { transform: "none" }], big ? 420 : 300);
        var n = document.createElement("i"); n.className = "dl-dmg" + (big ? " crit" : "");
        // the real HP lost when the side's max HP is known, else the share of its health bar
        var shown = maxHp[d] ? Math.max(1, Math.round(dmg / 100 * maxHp[d])).toLocaleString("en-US") : Math.max(1, Math.round(dmg)) + "%";
        n.innerHTML = (big && !last ? "<small>بحرانی</small>" : "") + "−" + shown;
        sides[d].querySelector(".dl-pic").appendChild(n); setTimeout(function () { n.remove(); }, 900);
        K.sfx("hit", 0, last ? .72 : big ? .86 : 1); K.haptic(last ? "heavy" : big ? "hit" : "light");
        if (last) { mark(d, "down", true); mark(a, "up", true); }
      }, land);
    }
    /* the moment of contact: a shock ring and a slash in the attacker's colour, sparks, and the
       ground shakes; a big blow also freezes the picture for a blink so its weight is felt */
    var stageEl = el.querySelector(".dl-stage");
    /* the special attack: a ball of the attacker's element grows in front of it and flies over */
    function orb(a, ms) {
      var from = figs[a].getBoundingClientRect(), to = figs[1 - a].getBoundingClientRect(), box = stageEl.getBoundingClientRect(), b = document.createElement("span");
      b.className = "dl-orb"; b.style.setProperty("--c", "var(--c" + (a === 0 ? "a" : "b") + ")");
      b.style.left = from.left + from.width * (a === 0 ? .72 : .28) - box.left + "px"; b.style.top = from.top + from.height * .38 - box.top + "px";
      stageEl.appendChild(b);
      var x = to.left + to.width / 2 - (from.left + from.width * (a === 0 ? .72 : .28)), y = to.top + to.height * .46 - (from.top + from.height * .38);
      anim(b, [{ transform: "scale(.1)", opacity: .4 }, { transform: "scale(1.25)", opacity: 1, offset: .55 }, { transform: "translate(" + x + "px," + y + "px) scale(1)", opacity: 1 }], ms);
      setTimeout(function () { b.remove(); }, ms);
    }
    function impact(a, d, big, last) {
      if (reduced) return;
      var hitEl = document.createElement("span"), dir = a === 0 ? 1 : -1, c = "var(--c" + (a === 0 ? "a" : "b") + ")", s = "";
      hitEl.className = "dl-hit" + (big ? " big" : ""); hitEl.style.setProperty("--c", c); hitEl.style.setProperty("--dir", dir);
      for (var i = 0; i < (K.lite ? 0 : big ? 12 : 7); i++) {
        var ang = (dir > 0 ? 0 : 180) + (Math.random() * 150 - 75), far = (big ? 95 : 60) + Math.random() * 45;
        s += '<i style="--a:' + ang.toFixed(0) + "deg;--r:" + far.toFixed(0) + 'px"></i>';
      }
      hitEl.innerHTML = "<u></u><s></s>" + s;
      figs[d].appendChild(hitEl); setTimeout(function () { hitEl.remove(); }, 620);
      var p = big ? (last ? 13 : 9) : 4;
      anim(stageEl, [0, 1, -.8, .55, -.3, 0].map(function (k) { return { transform: "translate(" + (k * p * dir).toFixed(1) + "px," + (-k * p * .55).toFixed(1) + "px)" }; }), big ? 380 : 220);
      var flash = null;
      if (big) {
        var fl = el.querySelector(".dl-flash");
        fl.style.background = "radial-gradient(circle at " + (d === 0 ? "28% 66%" : "74% 48%") + ", " + c + ", transparent 62%)";
        flash = anim(fl, [{ opacity: last ? .6 : .4 }, { opacity: 0 }], last ? 260 : 180);
      }
      if (big && !K.lite && el.getAnimations) {
        var still = el.getAnimations({ subtree: true }).filter(function (x) { return x !== flash && x.playState === "running"; });
        still.forEach(function (x) { x.pause(); });
        setTimeout(function () { still.forEach(function (x) { try { x.play(); } catch (e) {} }); }, last ? 95 : 60);
      }
    }
    /* the three rounds of o.play */
    function playOut(end, timers) {
      var askEl = el.querySelector(".dl-ask"), foe = K.esc(foe0.name || "حریف"), hurt = 100 - ends[0];
      function wait(ms) { return new Promise(function (ok) { timers.push(setTimeout(ok, ms)); }); }
      function round(n) { el.querySelector("#dl-r").textContent = "راند " + n; }
      function ask(text, buttons) {
        return new Promise(function (ok) {
          askEl.innerHTML = "<p>" + text + '</p><div class="dl-btns">' + buttons.map(function (b, i) { return '<button class="btn lg ' + b[1] + '" data-i="' + i + '">' + K.ic(b[2]) + K.esc(b[0]) + "</button>"; }).join("") + "</div>";
          askEl.classList.add("on");
          askEl.onclick = function (ev) {
            var b = ev.target.closest("[data-i]"); if (!b) return;
            askEl.onclick = null; askEl.classList.remove("on"); K.haptic("hit"); ok(+b.dataset.i);
          };
        });
      }
      wait(650).then(function () { return ask("نوبت توئه! اولین ضربه رو تو بزن.", [["ضربه بزن!", "danger", "swords"]]); })
        .then(function () { strike(0, 36); return wait(800); })
        .then(function () { strike(1, hurt * .6); return wait(850); })
        .then(function () { round(2); return ask(foe + " داره خیز برمی‌داره! چیکار می‌کنی؟", [["جاخالی بده", "primary", "shield"], ["ضدحمله بزن", "danger", "swords"]]); })
        .then(function (i) { strike(1, i ? hurt * .4 : null); return wait(i ? 520 : 760).then(function () { strike(0, i ? 48 : 42, true); return wait(1000); }); })
        .then(function () { round(3); return ask("دیگه جون نداره! با «" + K.esc(play.special) + "» تمومش کن.", [[play.special + "!", "gold", K.EL_ICON[me0.element] || "bolt"]]); })
        .then(function () { strike(0, hp[1], true, true, true); return wait(1900); })
        .then(end);
    }
    return new Promise(function (resolve) {
      var done = false, timers = [];
      function end() {
        if (done) return; done = true; timers.forEach(clearTimeout);
        el.classList.add("off"); setTimeout(function () { el.remove(); }, 200); resolve();
      }
      var opened = Date.now();
      if (!play) el.addEventListener("click", function () { if (Date.now() - opened > 700) end(); });
      requestAnimationFrame(function () { el.classList.add("on"); });
      if (play) { playOut(end, timers); return; }
      var at = arena ? 680 : 520, step = arena ? 460 : 360;
      hits.forEach(function (h, k) {
        timers.push(setTimeout(function () {
          if (k && k % 2 === 0) { var r = el.querySelector("#dl-r"); if (r) r.textContent = "راند " + Math.min(f.rounds || 1, 1 + k / 2); }
          blow(k);
        }, at + k * step));
      });
      timers.push(setTimeout(end, at + hits.length * step + 950));
    });
  };
})(window.K);
