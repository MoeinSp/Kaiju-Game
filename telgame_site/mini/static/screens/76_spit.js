/* «تف‌بازی»: games for two players, drawn as a cartoon (pictures and effects: 75_spit_art.js). Rules, clock, texts and
   secrets all live on the server (game/spit_rules.py, game/spitgame.py); this file only shows
   what api/spit.py returns. The same match can be open in a group message at the same time.

   Screens: spit (lobby) and spit_match {id}. Links: ?go=spit | spit_m<match id> | spit_c<code>.

   How a round reaches the player: the poll (or the answer to our own choice) brings a longer
   log → the new round is PLAYED as a little scene → only then the board shows the new state.
   Everything that moves uses transform / opacity only (see 99_perf.css). */
(function (K) {
  "use strict";
  var POLL = 2000, POLL_AFTER = 3500, AFTER_MS = 5 * 60 * 1000;
  /* a weak phone (few cores or little memory) gets the match without the endless idle motion */
  var LITE = (navigator.hardwareConcurrency || 8) <= 4 || (navigator.deviceMemory || 8) <= 3;
  var HOLO = false;   // the picture-card kaiju on the field (owner turned it off 2026-12-06: the cartoon figurine instead)
  var Art = K.SpitArt, kaiju = Art.kaiju, TARGET = Art.target, gadget = Art.gadget, boxArt = Art.box, DECO = Art.deco, BLOB = Art.blob, reduced = Art.reduced, rnd = Art.rnd;

  K.addIcons({
    spit: '<path d="M4 9.500c2.500-3 6-3.500 8.500-1.500M4 9.500c1 3.500 4.500 5 8.500 3.500M4 9.500h7"/><path d="M17 5.500s2.300 2.500 2.300 4.300a2.300 2.300 0 0 1-4.600 0C14.700 8 17 5.500 17 5.500zM14.500 15.500s1.800 1.900 1.800 3.300a1.800 1.800 0 0 1-3.600 0c0-1.400 1.800-3.300 1.800-3.300z"/>',
    bubble: '<path d="M4 5h16v10.500h-8L7.500 19.500v-4H4zM8 9h8M8 12h5"/>',
    nose: '<path d="M11 4c0 5 1 6 8.500 8.500.8.300.8 1.700 0 2H10c-2.500 0-4-1.500-4-3.500"/><path d="M4 20h9"/>',
    steps: '<path d="M8 4c2 0 2.500 2 2.500 4S9.500 12 8 12s-2.500-2-2.500-4S6 4 8 4zM6.500 14.500h3M16 9c2 0 2.500 2 2.500 4s-1 4-2.500 4-2.500-2-2.500-4S14 9 16 9zM14.500 19.500h3"/>'
  });
  K.hub("battle", { id: "spit", title: "تف‌بازی", sub: "سه بازی دونفره، فکری و خنده‌دار", icon: "spit", color: "#4fc9ff", go: "spit", order: 60, img: K.asset("img/spit_tile.svg") });
  K.onLink.push(function (go) {
    var m = /^spit(?:_([mc])([0-9a-z]{1,15}))?$/i.exec(go); if (!m) return;
    if (m[1] === "m") K.go("spit_match", { id: Number(m[2]) || 0 });
    else K.go("spit", m[1] === "c" ? { code: m[2] } : {});
  });

  function wait(ms) { return new Promise(function (ok) { setTimeout(ok, reduced ? Math.min(ms, 120) : ms); }); }

  // ───────────────────────── funny noises (made here, no files) ─────────────────────────
  var ac = null, noise = null;
  function audio() {
    if (!K.soundOn || !K.soundOn()) return null;
    if (!ac) {
      var AC = window.AudioContext || window.webkitAudioContext; if (!AC) return null;
      try {
        ac = new AC();
        noise = ac.createBuffer(1, ac.sampleRate, ac.sampleRate);
        var d = noise.getChannelData(0); for (var i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
      } catch (e) { ac = null; return null; }
    }
    if (ac.state === "suspended") ac.resume().catch(function () {});
    return ac;
  }
  function envelope(at, len, vol) {
    var g = ac.createGain();
    g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(vol, at + Math.min(0.02, len / 4));
    g.gain.exponentialRampToValueAtTime(0.0001, at + len); g.connect(ac.destination); return g;
  }
  function tone(type, from, to, len, vol, delay) {
    if (!audio()) return;
    var at = ac.currentTime + (delay || 0), o = ac.createOscillator();
    o.type = type; o.frequency.setValueAtTime(from, at); o.frequency.exponentialRampToValueAtTime(Math.max(30, to), at + len);
    o.connect(envelope(at, len, vol)); o.start(at); o.stop(at + len + 0.02);
  }
  function hiss(from, to, len, vol, delay, q) {
    if (!audio()) return;
    var at = ac.currentTime + (delay || 0), s = ac.createBufferSource(), f = ac.createBiquadFilter();
    s.buffer = noise; s.loop = true; f.type = "bandpass"; f.Q.value = q || 1.2;
    f.frequency.setValueAtTime(from, at); f.frequency.exponentialRampToValueAtTime(to, at + len);
    s.connect(f); f.connect(envelope(at, len, vol)); s.start(at); s.stop(at + len + 0.02);
  }
  var SND = {
    puff: function (n) { tone("triangle", 150 + n * 22, 240 + n * 70, 0.16 + n * 0.02, 0.09); },        // cheeks filling up
    ptoo: function () { tone("square", 420, 110, 0.06, 0.06); hiss(2600, 700, 0.2, 0.22, 0.02); },
    splat: function () { tone("sine", 190, 55, 0.2, 0.3); hiss(1100, 260, 0.28, 0.3, 0, 0.8); },
    drip: function () { tone("sine", 700, 1500, 0.09, 0.07); },
    hop: function () { tone("sine", 260, 560, 0.12, 0.09); },
    boing: function () { tone("sine", 500, 170, 0.16, 0.13); tone("sine", 170, 420, 0.16, 0.1, 0.14); tone("sine", 420, 210, 0.14, 0.07, 0.28); },
    wind: function () { hiss(350, 1700, 0.7, 0.16, 0, 3); hiss(1700, 300, 0.7, 0.13, 0.6, 3); },
    giggle: function () { for (var i = 0; i < 5; i++) tone("triangle", 720 - i * 45, 560 - i * 40, 0.09, 0.09, i * 0.11); },
    sad: function () { [330, 294, 262, 196].forEach(function (f, i) { tone("sawtooth", f, f * 0.94, i === 3 ? 0.6 : 0.24, 0.05, i * 0.27); }); },
    yay: function () { [392, 494, 587, 784].forEach(function (f, i) { tone("triangle", f, f, i === 3 ? 0.4 : 0.13, 0.1, i * 0.12); }); },
    blab: function () { for (var i = 0; i < 4; i++) { var f = rnd(260, 520); tone("triangle", f, f * rnd(0.8, 1.3), 0.07, 0.07, i * 0.08); } },
    nose: function () { tone("sine", 240, 900, 0.35, 0.09); },
    // «تف شانسی»
    drum: function () { for (var i = 0; i < 9; i++) tone("triangle", 130 + i * 9, 70, 0.07, 0.12, i * 0.1); },
    pop: function () { tone("sine", 300, 1100, 0.08, 0.2); hiss(1800, 600, 0.12, 0.16, 0.03); },
    quack: function () { [0, 0.24].forEach(function (d) { tone("sawtooth", 520, 330, 0.15, 0.1, d); tone("square", 260, 170, 0.15, 0.05, d); }); },
    ah: function () { [300, 350, 420].forEach(function (f, i) { tone("triangle", f, f * 1.15, 0.13, 0.08, i * 0.16); }); },
    choo: function () { tone("sawtooth", 620, 120, 0.16, 0.12); hiss(3800, 900, 0.32, 0.3); },
    fizz: function () { hiss(3200, 6500, 0.85, 0.14, 0, 0.8); },
    hose: function () { hiss(1200, 1700, 0.95, 0.24, 0, 0.6); },
    rain: function () { hiss(4200, 3600, 0.95, 0.12, 0, 0.6); },
    thunder: function () { hiss(160, 55, 0.8, 0.5, 0, 0.7); tone("sine", 90, 40, 0.6, 0.2); },
    ting: function () { tone("sine", 1900, 1860, 0.45, 0.12); tone("sine", 2850, 2800, 0.3, 0.05); },
    pat: function () { hiss(900, 500, 0.12, 0.22); tone("triangle", 240, 160, 0.09, 0.12); },
    dryer: function () { tone("sawtooth", 150, 210, 1.0, 0.035); hiss(700, 1000, 1.0, 0.14, 0, 0.8); },
    whoosh: function () { hiss(500, 1500, 0.28, 0.16, 0, 2); hiss(1500, 500, 0.28, 0.14, 0.26, 2); },
    squeak: function () { var f = rnd(600, 1000); tone("sine", f, f * 1.7, 0.09, 0.12); tone("sine", f * 1.7, f * 0.8, 0.12, 0.1, 0.09); }
  };
  function snd(name, arg) { try { SND[name](arg); } catch (e) {} }

  // ───────────────────────── what the app says itself ─────────────────────────
  var WORDS = {
    near: ["هوووف، نزدیک بود!", "یه ذره مونده بود!", "قلبم وایساد!", "بادش بهم خورد!", "نفسم بند اومد!", "وای، پیدام نکنه!"],
    far: ["من اینجام، نه اونجا!", "اشتباه گرفتی!", "هنوز خشکم!", "اونجا که کسی نیست!", "بیشتر بگرد!", "هه‌هه، نخورد!"],
    mine: ["مال منه!", "نه، مال منه!", "من اول دیدمش!", "ولش کن!", "بده به من!", "دستت رو بردار!"],
    sneeze: ["هپچه!", "هاااپچی!", "آآآپچه!", "هپیشته!", "اچووو!"],
    full: ["دارم می‌ترکم!", "لپ‌هام جا نداره!", "برین کنار!", "این یکی سیله!", "اووومف!"],
    saved: ["هنوز تموم نشده!", "یه فرصت دیگه!", "من که هنوز هستم!", "ادامه می‌دیم!"],
    quack: ["کواک!", "کواک کواک!", "کواااک!", "کواک؟"],
    ouch: ["آخ! خیس شدم!", "چشمم!", "این چی بود؟", "رفت توی گوشم!", "حوله بدین!", "سرده، سرده!"],
    dry: ["آخیش، گرم شدم!", "چه پفی!", "خشکِ خشک!", "موهام قشنگ شد؟"],
    poke: ["نکن، قلقلکم میاد!", "آی! دماغم نه!", "بازیت رو بکن!", "هه‌هه، یه بار دیگه!", "من عروسک نیستم!", "باز هم تویی؟", "الان تف می‌کنم‌ها!", "وای، شکمم!"],
    splash: ["شلپ!", "شالاپ!", "چلپ!", "فیششش!", "چالاپ!", "پیشت!"],
    crash: ["تق!", "بووم!", "شترق!", "ترق!", "گرومب!"],
    block: ["نخورد!", "سد شد!", "تق!", "رد شد!"],
    clash: ["مساوی!", "بووم!", "چالاپ!", "هم‌زور!"],
    wait: ["هیولات داره آب دهنش رو جمع می‌کنه.", "یه قلپ آب هم خورد.", "داره نشونه‌گیری تمرین می‌کنه.", "قوطی دیگه خیسِ خیسه!", "داره لپ‌هاش رو گرم می‌کنه.", "یه نگاه به ساعت انداخت.", "داره برای حریفش شکلک درمیاره.", "یه بار هم اشتباهی روی پای خودش تف کرد."]
  };
  // (these stay the same while a screen is drawn again and again, so they go by a number)
  var LINES = {
    won: ["خیسش کردی!", "عجب بردی!", "برد مال توئه!", "قهرمان تف!", "کولاک کردی!", "کسی حریفت نیست!"],
    lost: ["خیس شدی!", "این بار نشد!", "یه حوله لازم داری!", "حریفت زرنگ بود!", "تلافیش کن!", "خیسِ آب شدی!"],
    draw: ["مساوی!", "زورتون یکیه!", "هیچ‌کی نبرد!", "هر دو خیس!"],
    rival: ["منتظر {a} هستیم…", "{a} داره فکر می‌کنه…", "{a} هنوز انتخاب نکرده…", "{a} داره سبک‌سنگین می‌کنه…", "الان نوبت {a} هم می‌رسه…"],
    hurry: ["حریفت انتخابش رو کرده. منتظر توئه!", "حریفت آماده‌ست. تو چی؟", "فقط انتخاب تو مونده!", "حریفت داره نگاهت می‌کنه. بجنب!"],
    hide: ["اول مخفیانه قایم شو، بعد به زمین حریفت تف کن.", "یه جای خوب برای قایم شدن پیدا کن، بعد نشونه بگیر.", "حریفت نمی‌بینه کجا قایم می‌شی. خوب انتخاب کن!"],
    far: ["یه زور انتخاب کن. حریفت تا آخر دور نمی‌بیندش.", "هر زور فقط یه بار! برای این هدف چقدر خرج می‌کنی؟", "تف قوی‌تر هدف رو می‌بره. مخفیانه انتخاب کن."],
    luck: ["یه جعبه بزن. همون انتخاب اول حسابه!", "شانست رو امتحان کن و یه جعبه بزن!", "توی هر جعبه یه چیز دیگه‌ست. یکی رو بزن!"],
    tickle: ["روی هیولاها هم بزن، قلقلکی‌ان!", "فکر نکن، فقط بزن!", "شاید این یکی شلنگ باشه!", "از اردک نترس، کاری نداره!", "دلت کدوم رو می‌گه؟", "چتر هم توی جعبه‌ها هست!"]
  };
  var decks = {}, lastWord = {};
  /* One line of a pile. None comes back before the whole pile is used up. */
  function word(key) {
    var d = decks[key];
    if (!d || !d.length) {
      d = decks[key] = WORDS[key].map(function (w) { return [Math.random(), w]; }).sort(function (a, b) { return a[0] - b[0]; }).map(function (x) { return x[1]; });
      if (d.length > 1 && d[d.length - 1] === lastWord[key]) d.unshift(d.pop());
    }
    return (lastWord[key] = d.pop());
  }
  function line(key, n) { var p = LINES[key]; return p[n % p.length]; }

  // ───────────────────────── moving things ─────────────────────────
  function mood(el, m) { if (el) el.dataset.mood = m; }
  function puff(el, v) { if (el) el.style.setProperty("--puff", v); }
  function pop(el, frames, ms, opts) {
    if (!el || !el.animate || reduced) return Promise.resolve();
    var o = { duration: ms, easing: "ease-out" }; for (var k in opts || {}) o[k] = opts[k];
    return new Promise(function (ok) { var a = el.animate(frames, o); a.onfinish = a.oncancel = ok; });
  }
  function shake(el) { return pop(el, [0, -7, 6, -5, 4, -2, 0].map(function (x) { return { transform: "translateX(" + x + "px)" }; }), 420); }
  /* The camera itself: for the big hits. */
  function quake(el) { return pop(el, [[0, 0, 0], [-7, 5, -.8], [8, -5, .9], [-6, -4, -.6], [5, 4, .5], [-2, 1, 0], [0, 0, 0]].map(function (f) { return { transform: "translate(" + f[0] + "px," + f[1] + "px) rotate(" + f[2] + "deg)" }; }), 460); }
  /* A one-off layer over `host` at (x, y) pixels of it. */
  function layer(host, cls, html, x, y) {
    var el = document.createElement("i"); el.className = cls; el.innerHTML = html; el.style.left = x + "px"; el.style.top = y + "px";
    host.appendChild(el); return el;
  }
  function centre(el, host) {
    var a = el.getBoundingClientRect(), b = host.getBoundingClientRect();
    return { x: a.left - b.left + a.width / 2, y: a.top - b.top + a.height / 2 };
  }
  function fx(host) { return Art.engine(host); }
  function within(v, a, b) { return Math.max(a, Math.min(b, v)); }
  /* A comic-book word: «شلپ!» */
  function comic(host, x, y, text, cls) {
    var el = layer(host, "sp-comic " + (cls || ""), Art.burst + "<b>" + text + "</b>", within(x, 62, host.clientWidth - 62), within(y, 46, host.clientHeight - 46));
    pop(el, [{ transform: "scale(.1) rotate(-30deg)", opacity: 1 }, { transform: "scale(1.22) rotate(7deg)", opacity: 1, offset: .2 }, { transform: "scale(1) rotate(-4deg)", opacity: 1, offset: .36 },
      { transform: "scale(1) rotate(-4deg)", opacity: 1, offset: .8 }, { transform: "scale(.7) rotate(-4deg)", opacity: 0 }], 1050, { fill: "forwards" }).then(function () { el.remove(); });
  }
  /* A number that rises: «2+» */
  function float(host, x, y, text, cls) {
    var el = layer(host, "sp-float " + (cls || ""), text, within(x, 40, host.clientWidth - 40), within(y, 20, host.clientHeight - 12));
    pop(el, [{ transform: "translateY(16px) scale(.4)", opacity: 0 }, { transform: "translateY(-6px) scale(1.25)", opacity: 1, offset: .25 }, { transform: "translateY(-14px) scale(1)", opacity: 1, offset: .7 }, { transform: "translateY(-38px) scale(.9)", opacity: 0 }], 1250, { fill: "forwards" })
      .then(function () { el.remove(); });
  }
  function banner(host, text, sub) {
    if (!host) return;
    var el = layer(host, "sp-banner", text + (sub ? "<small>" + sub + "</small>" : ""), 0, 0); el.style.top = "";
    pop(el, [{ transform: "translateX(60%)", opacity: 0 }, { transform: "none", opacity: 1, offset: .25 }, { transform: "none", opacity: 1, offset: .75 }, { transform: "translateX(-60%)", opacity: 0 }], 1300, { fill: "forwards" })
      .then(function () { el.remove(); });
  }
  function splash(host, x, y, big, text) {
    var s = layer(host, "sp-splat" + (big ? " big" : ""), Art.splat, x, y);
    snd("splat"); K.haptic("hit");
    fx(host).burst(x, y, big ? 24 : 10, big ? 340 : 210);
    if (text) comic(host, x, y - (big ? 58 : 44), text, "blue");
    pop(s, [{ transform: "scale(.2)", opacity: 1 }, { transform: "scale(1.15)", opacity: 1, offset: .2 }, { transform: "scale(1)", opacity: 1, offset: .6 }, { transform: "scale(1.04, .96)", opacity: 0 }], 1250, { fill: "forwards" })
      .then(function () { setTimeout(function () { s.remove(); }, reduced ? 500 : 0); });
  }
  function fly(host, a, b, size, h, ms) { return fx(host).fly(a, b, size, h, ms); }
  function say(host, text, cls) {
    var old = host.querySelector(".sp-say"); if (old) old.remove();
    var el = document.createElement("span"); el.className = "sp-say " + (cls || ""); el.textContent = text; host.appendChild(el);
    setTimeout(function () { el.remove(); }, 3200);
  }
  function party() {
    if (reduced) return;
    var el = document.createElement("div"); el.className = "sp-party"; document.body.appendChild(el);
    fx(el).confetti(); setTimeout(function () { el.remove(); }, 4700);
  }
  /* A player's picture: the kaiju's real card, over its cartoon until (or unless) it has loaded. */
  function face(w) {
    return '<span class="sp-face ' + K.esc(w.el) + '">' + kaiju(w.el, "idle", "still") + (w.img ? '<img alt="" decoding="async" src="' + K.esc(w.img) + '">' : "") + "</span>";
  }
  document.addEventListener("error", function (ev) { var t = ev.target; if (t && t.tagName === "IMG" && t.closest(".sp-face")) t.remove(); }, true);

  // ───────────────────────── lobby ─────────────────────────
  var META = null;   // games, emotes and names: the same for everyone, kept after the first visit
  function meta() { return META ? Promise.resolve(META) : K.api.get("spit/").then(function (d) { META = d; return d; }); }
  function gameOf(id) { return META.games.filter(function (g) { return g.id === id; })[0] || META.games[0]; }

  function howHtml(g) {
    var skip = g.id === "luck" ? META.gadget_how : [];
    return '<div class="grab"></div><div class="pad sp-how"><div class="sp-how-h ' + g.id + '">' + Art.scene(g.id) + "<b>" + K.esc(g.title) + "</b></div><ol>" +
      g.how.filter(function (l) { return skip.indexOf(l) < 0; }).map(function (l) { return "<li>" + K.esc(l) + "</li>"; }).join("") + "</ol>" +
      (skip.length ? '<h3>توی جعبه‌ها چیه؟</h3><div class="sp-gads">' + Object.keys(META.gadgets).map(function (k) {
        return "<div>" + gadget(k) + "<span><b>" + K.esc(META.gadgets[k]) + "</b><small>" + K.esc(META.gadget_notes[k]) + "</small></span></div>";
      }).join("") + "</div>" : "") +
      "<p>" + K.ic("clock") + " " + K.esc(META.timing) + '</p><button class="btn primary block" data-close>فهمیدم</button></div>';
  }
  function open(d) { K.go("spit_match", { id: d.match.id }); }

  function duelArt() {
    return '<div class="sp-hero-art">' + kaiju("water", "spit", "a") + '<i class="sp-loop">' + BLOB + "</i>" + kaiju("fire", "scared", "b") + "</div>";
  }
  var CAST = {
    hide: function () { return '<span class="c1">' + kaiju("earth", "think", "still") + '</span><span class="c2">' + kaiju("crystal", "scared", "still") + "</span>" + Art.hedge; },
    far: function () { return '<span class="c1">' + kaiju("electric", "puff", "still big") + '</span><span class="sp-tg">' + TARGET[7] + '</span><span class="c2">' + kaiju("plasma", "puff", "still mid") + "</span>"; },
    luck: function () { return '<span class="c1">' + kaiju("fire", "laugh", "still") + '</span><span class="bx">' + boxArt(1) + "</span><span class=\"dk\">" + gadget("duck") + '</span><span class="c2">' + kaiju("water", "wet", "still") + "</span>"; }
  };
  function gameArt(id) { return '<div class="sp-thumb ' + id + '">' + Art.scene(id) + CAST[id]() + "</div>"; }

  K.screen("spit", {
    title: "تف‌بازی", tab: "battle", skeleton: "detail",
    render: function (root, params, ctx) {
      return K.api.get("spit/").then(function (d) {
        META = d;
        var r = d.record;
        root.className = "sp";
        root.innerHTML = '<div class="sp-hero">' + Art.scene("luck") + duelArt() + "<h1>تف‌بازی</h1><p>سه بازی دونفره، فکری و خنده‌دار</p></div>" +
          (d.live ? '<button class="btn primary lg block sp-live" data-act="live">' + K.ic("play") + "بازیت هنوز ادامه داره. برگرد!</button>" : "") +
          '<div class="sp-info"><span>' + K.ic("trophy") + "<b>" + K.n(r.wins) + "</b>برد</span><span>" + K.ic("drop", "f") + "<b>" + K.n(r.losses) + "</b>باخت</span>" +
          '<span class="gift ' + "on" + '">' + K.ic("gift") +
            (d.wins_today >= d.day_wins ? "امروز " + K.n(d.day_wins) + " برد داشتی؛ جایزه‌ها فردا برمی‌گردن" :
             d.prize_taken ? "از الان هر برد یه جایزه‌ی کوچیک شانسی داره" : !d.prizes_paid ? "اولین برد امروز جایزه‌ی خوب داره" : "هنوز " + K.n(3 - d.prizes_paid) + " برد امروز جایزه داره") + "</span></div>" +
          d.games.map(function (g) {
            return '<article class="sp-card ' + g.id + '">' + gameArt(g.id) + '<div class="sp-card-b"><h2 class="sp-t">' + K.esc(g.title) + "</h2><p>" + K.esc(g.tag) + "</p></div>" +
              '<div class="sp-card-f"><button class="btn primary" data-act="play" data-id="' + g.id + '">' + K.ic("play") + "بازی</button>" +
              '<button class="btn" data-act="how" data-id="' + g.id + '">' + K.ic("info") + "چطوریه؟</button></div></article>";
          }).join("") +
          '<div class="callout sp-newbie">' + K.ic("users") + "<span>یه دوست تازه‌وارد بیار: اولین تف‌بازیش با تو باشه، برد یا باخت هر دوتون <b>" + K.n(d.newbie_diamonds || 50) + "</b> الماس می‌گیرین.</span></div>" +
          weekHtml(d.week) +
          '<div class="callout mt">' + K.ic("users") + "<span>توی گروه هم می‌شه: روی پیام حریفت ریپلای کن و بنویس «تف‌بازی». جایزه فقط مال برد جلوی بازیکن واقعیه.</span></div>";
        K.on(root, "live", function () { K.go("spit_match", { id: d.live }); });
        K.on(root, "how", function (el) { K.sheet(howHtml(gameOf(el.dataset.id))); });
        K.on(root, "play", function (el) { choose(gameOf(el.dataset.id)); });
        if (params.code) { var code = params.code; params.code = null; setTimeout(function () { if (ctx.alive()) invited(code); }, 350); }
      });
    }
  });

  /* the weekly table: the top 5, my place, the three prizes, time left */
  function weekHtml(w) {
    if (!w) return "";
    var rows = w.top.length ? w.top.map(function (r) {
      return '<div class="sp-wk-row' + (r.me ? " me" : "") + '"><span class="sp-wk-rank r' + r.rank + '">' + K.n(r.rank) + "</span><span class=\"sp-wk-name\">" + K.esc(r.name) +
        '</span><b class="num">' + K.n(r.wins) + "</b><small>برد</small></div>";
    }).join("") : '<p class="sp-wk-empty">هنوز کسی این هفته نبرده. اولین نفر باش!</p>';
    return '<section class="sp-week mt"><div class="sp-wk-h">' + K.ic("trophy") + "<b>جدول هفتگی</b><small>" + K.dur(w.left) + " مونده</small></div>" + rows +
      '<div class="sp-wk-me">تو: <b class="num">' + K.n(w.wins) + "</b> برد" + (w.rank ? " · رتبه‌ی " + K.n(w.rank) : "") + "</div>" +
      '<div class="sp-wk-prizes">' + w.prizes.map(function (p) {
        return '<div><span class="sp-wk-rank r' + p.rank + '">' + K.n(p.rank) + "</span>" + K.amounts({ coins: p.coins, dna: p.dna }) +
          ' <span class="faint">·</span> <span class="t-accent b">' + K.ic("clock") + " " + K.n(p.cards) + " کارت " + K.n(p.min) + " دقیقه‌ای</span></div>";
      }).join("") + "</div><p class=\"sp-wk-note\">فقط برد واقعی جلوی بازیکن‌ها حساب می‌شه؛ از یه حریف روزی حداکثر 3 برد. حداقل " + K.n(w.min) + " برد برای جایزه لازمه.</p></section>";
  }

  function choose(g) {
    function opt(act, icon, title, text) {
      return '<button class="sp-opt" data-act="' + act + '"><span>' + K.ic(icon) + "</span><b>" + title + "</b><small>" + text + "</small></button>";
    }
    var box = K.sheet('<div class="grab"></div><div class="pad">' + gameArt(g.id) + '<div class="sp-pick"><b>' + K.esc(g.title) + '</b><small>با کی بازی می‌کنی؟</small></div>' + '<div class="sp-opts">' +
      opt("queue", "globe", "حریف شانسی", "با هر کی الان منتظر بازیه") +
      opt("link", "send", "دعوت رفیق", "لینک بازی رو براش بفرست") +
      opt("solo", "flask", "تمرین", "جلوی هیولای تمرینی، بدون محدودیت وقت و جایزه") + "</div></div>");
    ["queue", "link", "solo"].forEach(function (act) {
      K.on(box, act, function (el) {
        K.api.post("spit/" + act + "/", { game: g.id }, el).then(function (d) { K.closeSheet(); if (act === "link") share(d); open(d); }).catch(function () {});
      });
    });
  }
  var links = {};   // match id → {url, text}, so «فرستادن لینک» can be pressed again
  function share(d) { if (d) links[d.match.id] = { url: d.url, text: d.text }; }
  function sendLink(id) {
    var l = links[id]; if (!l) return;
    var url = "https://t.me/share/url?url=" + encodeURIComponent(l.url) + "&text=" + encodeURIComponent(l.text);
    try { if (K.tg && K.tg.openTelegramLink && K.tg.initData) { K.tg.openTelegramLink(url); return; } } catch (e) {}
    window.open(url, "_blank");
  }
  function invited(code) {
    K.api.get("spit/invite/?code=" + encodeURIComponent(code)).then(function (d) {
      if (d.match_id) { K.go("spit_match", { id: d.match_id }); return; }
      var g = gameOf(d.game);
      var box = K.sheet('<div class="grab"></div><div class="sp-inv">' + kaiju("fire", "laugh") + "<h3>" + K.esc(d.from) + " می‌خواد خیست کنه!</h3><p>" + K.esc(g.title) + "<br>" + K.esc(g.tag) + '</p></div><div class="pad btns"><button class="btn" data-act="how">' +
        K.ic("info") + 'چطوریه؟</button><button class="btn primary" data-act="yes">بزن بریم!</button></div>');
      K.on(box, "how", function () { K.sheet(howHtml(g), { onClose: function () { setTimeout(function () { invited(code); }, 60); } }); });
      K.on(box, "yes", function (el) { K.api.post("spit/join/", { code: code }, el).then(function (j) { K.closeSheet(); open(j); }).catch(function () {}); });
    }).catch(function (err) { K.toast(err.message, "err"); });
  }

  // ───────────────────────── the match ─────────────────────────
  var met = {};   // matches whose opening was already shown
  K.screen("spit_match", {
    title: "تف‌بازی", tab: "battle", skeleton: "detail",
    render: function (root, params, ctx) {
      var path = "spit/match/" + params.id + "/";
      var S = null, G = null, shown = 0, playing = false, queued = null, polling = false, sending = false, cheering = false;
      var until = 0, choice = {}, choiceFor = 0, heard = [0, 0], heardCheerT = 0, started = Date.now(), endedAt = 0, finaleDone = false, tab = "foe", warned = 0, acts = 0, whole = 0, topFor = "", endHtml = "";

      function spectating() { return S && S.me == null; }
      function me() { return S.me == null ? 0 : S.me; }
      function foe() { return 1 - me(); }
      function q(sel) { return root.querySelector(sel); }
      var lastSig = "";
      function sigOf(m) { try { return JSON.stringify(m, function (k, val) { return this === m && (k === "left" || k === "cheers") ? undefined : val; }); } catch (e) { return String(Math.random()); } }
      /* Keep a local deadline; only snap to the server if it drifted (stops the wait clock jumping by the poll gap). */
      function syncUntil(m) {
        if (m.left == null) { until = 0; return; }
        var end = Date.now() + m.left * 1000;
        if (!until || Math.abs(end - until) > 1500) until = end;
      }
      function fmtClock(sec) {
        sec = Math.max(0, sec | 0);
        return Math.floor(sec / 60) + ":" + ("0" + (sec % 60)).slice(-2);
      }
      function tickArrive() {
        var el = q("#sp-arrive");
        if (!el || !until) return;
        var left = Math.max(0, Math.ceil((until - Date.now()) / 1000));
        el.textContent = fmtClock(left);
        if (!left) poll();
      }
      /* the wooden-table look and the hidden bars are for the match itself, not its waiting rooms */
      function table(on) {
        document.body.classList.toggle("sp-on", on);
        document.body.classList.toggle("sp-lite", on && LITE);
      }
      function fetchNow() {
        // the kept copy must not be used when the screen is opened again (it would play old rounds)
        return K.api.get(path).then(function (d) { K.invalidate(path); return d; });
      }

      function poll() {
        if (polling || sending || document.hidden || !ctx.alive()) return;
        if (endedAt && Date.now() - endedAt > AFTER_MS) return;
        polling = true;
        var seq = acts;
        fetchNow().then(function (d) { if (ctx.alive() && seq === acts) take(d.match); }, function (err) {
          if (err.status === 400 && ctx.alive()) gone(err.message);
        }).finally(function () { polling = false; });
      }
      function gone(text) {
        endedAt = 1; ctx.actions("");
        clearReactFab();
        table(false);
        root.innerHTML = K.state("drop", "این بازی بسته شد", text, '<button class="btn primary mt" data-act="home">برگشت به تف‌بازی</button>');
      }

      /* A new answer from the server. While a round is being played it waits its turn —
         but cheer / watcher updates still land so reacts work during the spit animation. */
      function take(m) {
        if (playing) {
          if (S && m && m.id === S.id) {
            S.cheers = m.cheers || S.cheers;
            S.watchers = m.watchers;
            if ((m.rev || 0) > (S.rev || 0)) S.rev = m.rev;
            syncUntil(m);
            showCheers();
          }
          queued = m;
          return;
        }
        // an answer that left the server before one we already have (a slow poll) is dropped
        if (S && m.id === S.id && (m.rev || 0) < (S.rev || 0)) return;
        // most polls bring nothing new: then only the clock moves. Re-drawing the field and the
        // controls every 2 s is what made weak phones stutter.
        var sig = sigOf(m);
        if (S && m.id === S.id && sig === lastSig && q(".sp-match")) {
          S = m; syncUntil(m); showCheers(); return;
        }
        lastSig = sig;
        var was = S; S = m; G = gameOf(m.game);
        if (m.next && m.next !== m.id) { K.replace("spit_match", { id: m.next }); return; }
        syncUntil(m);
        if (m.status === "queue" || m.status === "invite") return waiting();
        if (m.status === "live" && m.wait) return m.me == null ? watchingWait() : arriving();
        if (m.status === "off") return gone(m.why === "late" ? "وقتش تموم شد و کسی نیومد." : m.why === "absent" ? "حریفت به موقع نیومد؛ بازی شروع نشد و چیزی هم از دست ندادی." :
          "خودت رفتی سراغ یه بازی دیگه یا بازی لغو شد.");
        ctx.setTitle(G.title);
        var log = m.view.log;
        if (!was || !was.view || !q(".sp-match")) {          // first time here: rounds already played are not replayed
          if (!was || m.status === "done") shown = log.length;
          build();
          if (m.status === "live" && !log.length && !met[m.id]) { met[m.id] = true; intro(); }
        }
        if (m.status === "done" && !endedAt) endedAt = Date.now();
        listen();
        showCheers();
        if (log.length > shown) {
          var row = log[log.length - 1]; shown = log.length;
          playing = true; q(".sp-match").classList.add("playing");
          Promise.resolve().then(function () { return PLAY[m.game](row); })
            .catch(function (e) { console.error(e); }).then(function () {
              playing = false;
              if (!ctx.alive()) return;
              q(".sp-match").classList.remove("playing");
              draw();
              if (queued) { var n = queued; queued = null; take(n); }
            });
          return;
        }
        draw();
      }

      // ── waiting for somebody ──
      function waiting() {
        if (q(".sp-wait")) { hint(); return; }
        var link = S.status === "invite";
        table(false); root.className = "sp";
        root.innerHTML = '<div class="sp-wait"><div class="sp-wait-art ' + S.game + '">' + Art.scene(S.game) + '<span class="sp-who">' + kaiju((K.me && K.me.active && K.me.active.element) || "water", "think", "me") +
          '</span><span class="sp-tg">' + TARGET[1] + "</span></div><h2 class=\"sp-t\">" + (link ? "منتظر رفیقتیم" : "دارم دنبال حریف می‌گردم") + '</h2><p id="sp-hint">' +
          (link ? "لینک رو براش بفرست. تا 15 دقیقه بازه و وقتی بیاد، ربات هم خبرت می‌کنه." : word("wait")) + "</p>" +
          (link && links[S.id] ? '<button class="btn primary lg block" data-act="send">' + K.ic("send") + "فرستادن لینک</button>" : "") +
          '<button class="btn block mt" data-act="solo">' + K.ic("flask") + "بی‌خیال، تمرین کنیم</button>" +
          '<button class="btn ghost block mt" data-act="cancel">لغو</button></div>';
      }
      /* started from a chat or a link: the clock waits until both players have opened the match */
      function arriving() {
        var left = Math.max(0, Math.ceil((until - Date.now()) / 1000)), el = q("#sp-arrive");
        if (el) { el.textContent = fmtClock(left); return; }
        table(false); root.className = "sp";
        root.innerHTML = '<div class="sp-wait sp-arriving"><div class="sp-wait-art ' + S.game + '">' + Art.scene(S.game) + '<span class="sp-who">' +
          kaiju((K.me && K.me.active && K.me.active.element) || "water", "think", "me") + '</span><span class="sp-tg">' + TARGET[1] + "</span></div>" +
          '<h2 class="sp-t">منتظر حریفیم</h2><p>حریفت هنوز وارد بازی نشده. وقتی بیاد، بازی خودش شروع می‌شه.</p>' +
          '<p class="sp-arrive-t"><b id="sp-arrive" class="num">' + fmtClock(left) + "</b>اگه تا این وقت نیاد، بازی بسته می‌شه و چیزی از دست نمی‌دی.</p>" +
          '<button class="btn ghost block mt" data-act="cancel">لغو</button></div>';
      }
      function watchingWait() {
        var left = Math.max(0, Math.ceil((until - Date.now()) / 1000)), el = q("#sp-arrive");
        if (el) { el.textContent = fmtClock(left); return; }
        table(false); root.className = "sp";
        root.innerHTML = '<div class="sp-wait sp-arriving"><div class="sp-wait-art ' + S.game + '">' + Art.scene(S.game) +
          '<span class="sp-tg">' + TARGET[1] + "</span></div>" +
          '<h2 class="sp-t">👁 داری تماشا می‌کنی</h2><p>بازیکن‌ها هنوز وارد نشدن. وقتی بازی شروع بشه همین‌جا می‌بینی.</p>' +
          '<p class="sp-arrive-t"><b id="sp-arrive" class="num">' + fmtClock(left) + "</b></p>" +
          '<button class="btn block mt" data-act="home">برگشت</button></div>';
        ensureReactFab();
      }
      var hinted = 0;
      function hint() {
        if (S.status !== "queue") return;
        var el = q("#sp-hint"), k = q(".sp-wait .kj"), n = Math.floor((Date.now() - started) / 5000);
        if (el && n !== hinted) {
          hinted = n;
          el.textContent = n === 6 || n > 6 && n % 4 === 0 ? "الان کسی منتظر بازی نیست. می‌تونی تمرین کنی یا یه رفیق رو دعوت کنی." : word("wait");
        }
        if (k && n && n % 2 === 0 && k.dataset.n !== String(n)) {
          k.dataset.n = n;
          var host = q(".sp-wait-art"), from = centre(k, host), to = centre(q(".sp-wait .sp-tg"), host);
          puff(k, 0.8); mood(k, "puff"); snd("puff", 4);
          wait(700).then(function () { if (!ctx.alive() || !k.isConnected) return; mood(k, "spit"); puff(k, 0); snd("ptoo"); return fly(host, from, to, 0.8, 46, 560); })
            .then(function () { if (!ctx.alive() || !k.isConnected) return; splash(host, to.x, to.y, false, word("splash")); shake(q(".sp-wait .sp-tg")); mood(k, "laugh"); return wait(1200); })
            .then(function () { mood(k, "think"); });
        }
      }

      // ── the parts the games share ──
      var SCORE = { hide: "hearts", far: "pts", luck: "gauge" };
      function whoName(i) {
        var w = S.who[i] || {};
        if (!spectating() && i === S.me) return "تو";
        return w.lab || w.name || ("بازیکن " + (i + 1));
      }
      function whoLabel(i) { return K.esc(whoName(i)); }
      function hudSide(i) {
        var w = S.who[i], mine = !spectating() && i === S.me, kind = SCORE[S.game];
        return '<div class="sp-p ' + (mine ? "mine" : "foe") + '" data-p="' + i + '">' + face(w) + '<i class="sp-ok">' + K.ic("check") + "</i>" +
          '<div><b class="cut">' + whoLabel(i) + '</b><span class="sp-' + kind + '" data-' + kind + '="' + i + '"></span></div></div>';
      }
      function build() {
        table(true); root.className = "sp sp-match-root";
        root.innerHTML = '<div class="sp-match ' + S.game + '"><div class="sp-hud">' + hudSide(me()) +
          '<div class="sp-time" id="sp-time"><svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="27"/><circle class="v" id="sp-ring" cx="32" cy="32" r="27" pathLength="100" stroke-dasharray="100 100"/></svg><b id="sp-clock"></b><small id="sp-round"></small></div>' +
          hudSide(foe()) + '</div><div class="sp-watch-badge" id="sp-watch-n">' + (S.watchers ? ("👁 تماشاگر: " + Number(S.watchers)) : "") + "</div>" +
          SHELL[S.game]() +
          '<div class="sp-news" id="sp-news" role="status" aria-live="polite"></div><div class="sp-ctl" id="sp-ctl"></div></div>';
        choice = {}; choiceFor = 0; topFor = ""; endHtml = "";
        ensureReactFab();
      }
      function arena() { return q("#sp-stage") || q("#sp-arena"); }
      /* «راهنما» and «ول کردن» live in the app's top bar, so the match keeps its height. */
      function topButtons() {
        var key = S.status === "live" && !S.solo && !spectating() ? "both" : "how";
        if (key === topFor) return;
        topFor = key;
        ctx.actions('<button class="iconbtn" id="sp-how" aria-label="راهنما">' + K.ic("info") + "</button>" + (key === "both" ? '<button class="iconbtn" id="sp-quit" aria-label="ول کردن">' + K.ic("flag") + "</button>" : ""));
        var how = document.getElementById("sp-how"), quit = document.getElementById("sp-quit");
        if (how) how.onclick = function () { K.sheet(howHtml(G)); };
        if (quit) quit.onclick = giveUp;
      }
      /* Both players slide in, «VS» lands between them. A tap skips it. */
      function intro() {
        snd("drum"); K.haptic("ok");
        if (reduced) return;
        var el = document.createElement("div");
        function half(i, cls) { return '<div class="half ' + cls + '">' + face(S.who[i]) + "<span><b class=\"cut\">" + whoLabel(i) + "</b></span></div>"; }
        el.className = "sp-vs " + S.game;
        el.innerHTML = Art.scene(S.game) + half(foe(), "foe") + half(me(), "mine") + '<i class="vs"><b>VS</b></i><em>' + K.esc(G.title) + "</em>";
        el.onclick = function () { el.remove(); };
        document.body.appendChild(el);
        setTimeout(function () { if (el.isConnected) { snd("pop"); K.haptic("hit"); } }, 620);
        setTimeout(function () { el.remove(); }, 2300);
      }
      function draw() {
        var v = S.view, over = S.status === "done", next = choiceFor && choiceFor !== S.round && !over;
        q(".sp-match").classList.toggle("over", over);
        q("#sp-round").innerHTML = over ? "پایان" : '<span class="num">' + S.round + "/" + v.rounds + "</span>";
        topButtons();
        if (choiceFor !== S.round) { choiceFor = S.round; choice = {}; warned = 0; whole = 0; if (!over && v.mine) adopt(); }
        [0, 1].forEach(function (i) { q('.sp-p[data-p="' + i + '"]').classList.toggle("ready", !over && !!S.ready[i]); });
        DRAW[S.game]();
        news();
        if (over) drawEnd(); else drawControls();
        tick();
        if (next) banner(arena(), S.round === v.rounds ? "دور آخر!" : "دور " + S.round, S.round === v.rounds ? "همین یکی مونده" : "");
      }
      /* Start from what the server already holds (a choice half-made in the group). */
      function adopt() {
        var p = v().mine.pick;
        if (S.game === "hide") { choice = { to: p.to != null ? p.to : v().mine.fresh ? null : v().mine.pos, shot: p.shot, lie: p.lie }; tab = choice.to == null || p.to == null ? "me" : "foe"; }
        else choice = S.game === "luck" ? { box: p.box } : { n: p.n, wind: p.wind };
      }
      function v() { return S.view; }
      function locked() { return spectating() || S.status !== "live" || playing || sending || S.ready[me()]; }
      function news() {
        var log = S.view.log, el = q("#sp-news"), row = log[log.length - 1];
        el.innerHTML = row ? row.say.map(function (t) { return "<p>" + K.esc(t) + "</p>"; }).join("")
          : "<p>" + line(S.game, S.id) + "</p>";
      }
      function tick() {
        var el = q("#sp-clock"), box = q("#sp-time"); if (!el) return;
        if (S.status !== "live" || !until) { el.innerHTML = S.status === "done" ? K.ic("flag") : S.solo ? K.ic("flask") : ""; box.classList.remove("hot"); q("#sp-ring").style.strokeDashoffset = 0; return; }
        var left = Math.max(0, Math.ceil((until - Date.now()) / 1000));
        whole = Math.max(whole, left, S.secs || 30);
        el.textContent = left; box.classList.toggle("hot", left <= 10);
        q("#sp-ring").style.strokeDashoffset = String(100 - left / whole * 100);
        if (left <= 10 && left > 0 && warned !== left && !S.ready[me()] && !playing) { warned = left; snd("drip"); if (left === 10) { var k = q(".kj.me"); if (k) mood(k, "scared"); } }
        if (!left) poll();
      }
      function rivalLine() { return line("rival", S.id + S.round).replace("{a}", whoLabel(foe())); }
      function listen() {
        (S.emotes || []).forEach(function (e, i) {
          if (!e || e[1] <= heard[i]) return;
          var first = !heard[i] && K.now() - e[1] > 8; heard[i] = e[1];
          if (first || i === S.me) return;   // (mine was shown when I sent it; an old one isn't news)
          talk(i, e[0]);
        });
      }
      function talk(i, key) {
        var host = q('.sp-end [data-end="' + i + '"]') || q('.sp-who[data-side="' + i + '"]'), text = META.emotes[key]; if (!host || !text) return;
        say(host, text); snd(key === "laugh" ? "giggle" : "blab");
        pop(host.querySelector(".kj"), [{ transform: "scale(1)" }, { transform: "scale(1.18) rotate(-6deg)" }, { transform: "scale(1.1) rotate(6deg)" }, { transform: "scale(1)" }], 520);
      }
      function confirmBtn(ok, label, why) {
        var done = S.ready[me()];
        return '<div class="sp-go"><button class="btn primary lg" data-act="fire"' + (ok && !done && !sending ? "" : " disabled") + ">" +
          (done ? K.ic("check") + "ثبت شد" : K.ic("drop", "f") + label) + "</button>" + (S.solo ? "" : '<button class="btn sp-talk" data-act="talk" aria-label="حرف زدن">' + K.ic("bubble") + "</button>") + "</div>" +
          '<p class="sp-why">' + (done ? rivalLine() : S.ready[foe()] ? line("hurry", S.id + S.round) : why || "") + "</p>";
      }
      function clearReactFab() {
        var fab = document.getElementById("sp-react-fab");
        if (fab) fab.remove();
      }
      function ensureReactFab() {
        if (!spectating() || !S || (S.status !== "live" && S.status !== "done")) {
          clearReactFab();
          return;
        }
        var fab = document.getElementById("sp-react-fab");
        if (fab) return;
        fab = document.createElement("button");
        fab.id = "sp-react-fab";
        fab.type = "button";
        fab.className = "sp-react-fab";
        fab.setAttribute("aria-label", "ایموجی");
        fab.textContent = "😍";
        fab.addEventListener("click", function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          openReactFlow();
        });
        document.body.appendChild(fab);
      }
      function openReactFlow() {
        if (!spectating() || !S) return;
        var cheers = (META && META.cheers) || {};
        var keys = Object.keys(cheers);
        if (!keys.length) return;
        var box = K.sheet('<div class="grab"></div><div class="pad"><div class="sp-react-grid">' +
          keys.map(function (k) {
            return '<button type="button" class="sp-cheer" data-act="pick_emoji" data-key="' + k + '">' + cheers[k] + "</button>";
          }).join("") + "</div></div>");
        K.on(box, "pick_emoji", function (el) {
          var key = el.getAttribute("data-key");
          K.closeSheet();
          K.after(50, function () { if (ctx.alive()) pickReactSide(key); });
        });
      }
      function pickReactSide(key) {
        if (!S || !S.who) return;
        var glyph = ((META && META.cheers) || {})[key] || "👏";
        var box = K.sheet('<div class="grab"></div><div class="pad"><div class="sp-react-sides">' +
          '<button type="button" class="btn sp-react-side" data-act="send_react" data-side="0"><span class="g">' + glyph + "</span><b>" + whoLabel(0) + "</b></button>" +
          '<button type="button" class="btn sp-react-side" data-act="send_react" data-side="1"><span class="g">' + glyph + "</span><b>" + whoLabel(1) + "</b></button>" +
          "</div></div>");
        K.on(box, "send_react", function (el) {
          var side = Number(el.getAttribute("data-side"));
          K.closeSheet();
          sendReact(key, side);
        });
      }
      function sendReact(key, side) {
        if (cheering || !S) return;
        cheering = true;
        K.api.post("spit/cheer/", { id: S.id, key: key, side: side }).then(function (d) {
          cheering = false;
          if (!ctx.alive() || !d || !d.match) return;
          if (playing && S && d.match.id === S.id) {
            S.cheers = d.match.cheers || S.cheers;
            S.watchers = d.match.watchers;
            if ((d.match.rev || 0) > (S.rev || 0)) S.rev = d.match.rev;
            showCheers();
            queued = d.match;
          } else {
            take(d.match);
          }
        }, function (err) {
          cheering = false;
          if (err && err.message) K.toast(err.message, "err");
        });
      }
      function showCheers() {
        var list = (S && S.cheers) || [];
        list.forEach(function (c) {
          if ((c.t || 0) <= heardCheerT) return;
          heardCheerT = Math.max(heardCheerT, c.t || 0);
          var host = (c.side === 0 || c.side === 1)
            ? (q('.sp-end [data-end="' + c.side + '"]') || q('.sp-who[data-side="' + c.side + '"]') || arena())
            : (arena() || root);
          if (!host) return;
          var bubble = document.createElement("div");
          bubble.className = "sp-cheer-fly" + (c.roast ? " roast" : "");
          bubble.textContent = (c.glyph || "👏") + (c.name ? " " + c.name : "");
          host.appendChild(bubble);
          setTimeout(function () { if (bubble.parentNode) bubble.parentNode.removeChild(bubble); }, 4500);
          if (c.roast) { K.haptic("hit"); snd("sad"); }
          else { K.haptic("ok"); snd("blab"); }
        });
        var badge = q("#sp-watch-n");
        if (badge) badge.textContent = S.watchers ? ("👁 تماشاگر: " + Number(S.watchers)) : "";
        ensureReactFab();
      }
      function drawControls() {
        ensureReactFab();
        if (spectating()) {
          q("#sp-ctl").innerHTML = '<div class="sp-go"><button class="btn lg" data-act="home">برگشت</button></div>';
          if (S.game === "luck") drawBoxes();
          return;
        }
        q("#sp-ctl").innerHTML = CONTROLS[S.game]();
        if (S.game === "luck") drawBoxes();   // the boxes are the controls
      }
      // (the functions are hoisted from each game's part below)
      var SHELL = { hide: hideShell, far: farShell, luck: luckShell }, DRAW = { hide: drawHide, far: drawFar, luck: drawLuck },
        CONTROLS = { hide: hideControls, far: farControls, luck: luckControls }, PLAY = { hide: playHide, far: playFar, luck: playLuck };
      /* Two kaiju of one element must not look the same: the rival wears its second colours. */
      function body(i, m, cls) { return kaiju(S.who[i].el, m, (cls || "") + (i !== S.me && S.who[0].el === S.who[1].el ? " alt" : "")); }
      /* On the field each kaiju is a hologram of its real first-form picture. The cartoon stays in
         the DOM, unseen: the game keeps setting its mood, and the hologram reacts to it (76_spit.css). */
      function holo(i) {
        // owner 2026-12-06: «شکل کاراکتر بازی‌ها رو مثل قبل کن، همون کاراکتر باحال بجای عکس کایجو»:
        // the cartoon figurine is back on the field; HOLO turns the picture card on again
        if (!HOLO) return "";
        var art = S.who[i].art;
        return art ? '<span class="holo"><i class="beam"></i><span class="pic"><img alt="" decoding="async" src="' + K.esc(art) + '"><i class="scan"></i><i class="wet"></i></span><i class="ring"></i><i class="pad"></i></span>' : "";
      }
      function who(i, attrs) {
        var mine = i === S.me, h = holo(i);
        return '<div class="sp-who ' + (mine ? "mine" : "foe") + (h ? " holo-on" : "") + '" data-side="' + i + '" ' + (attrs || 'data-act="poke"') + ">" + body(i, "idle", mine ? "me" : "foe") + h + "</div>";
      }

      // ── «قایم‌باشک تفی» ──
      function hideShell() {
        return '<div class="sp-arena" id="sp-arena"><div class="sp-yard">' + Art.scene("hide", "YMid") + who(foe(), 'data-act="tab" data-tab="foe"') + who(me(), 'data-act="tab" data-tab="me"') + Art.hedge +
          '<button class="sp-side" data-act="swap"><span class="cut" id="sp-side"></span>' + K.ic("swap") + '</button></div><div class="sp-field" id="sp-field"><div class="sp-cells" id="sp-cells"></div></div></div>';
      }
      /* The newest answer on each cell of side `i`'s field since it last hid: {cell: {n, age}}. */
      function clues(i, log) {
        var out = {};
        log.forEach(function (row) {
          var s = row.s[1 - i];
          if (s.hit) out = {}; else if (s.shot != null) out[s.shot] = { n: s.ans, r: row.r };
        });
        return out;
      }
      function fieldHtml(i, log, opts) {
        var side = S.view.sides[i], mine = i === S.me, c = clues(i, log), wet = opts.wet || side.wet, out = "", last = log.length;
        var anywhere = opts.ok && opts.ok.length > 5;     // (a step reaches 5 cells at most, so this is a new hiding place)
        for (var n = 0; n < S.view.size * S.view.size; n++) {
          var isWet = wet.indexOf(n) >= 0, clue = c[n], ok = opts.ok && opts.ok.indexOf(n) >= 0, cls = "sp-cell";
          if (isWet) cls += " wet";
          if (ok && !anywhere) cls += " ok";
          if (opts.aim === n) cls += " aim";
          out += '<button class="' + cls + '" data-cell="' + n + '" data-act="cell"' + (opts.act && (ok || !opts.ok) ? "" : " disabled") + ' aria-label="خونه‌ی ' + (n + 1) + '">' +
            DECO[(n * 5 + i * 3 + (n >> 2)) % DECO.length] +
            (isWet ? '<i class="pud"></i>' : "") +
            (clue ? '<b class="clue' + (last - clue.r >= 3 ? " old" : "") + '"><em>' + clue.n + "</em><small>قدم</small></b>" : "") +
            (ok && mine && !anywhere ? '<i class="foot">' + K.ic("steps") + "</i>" : "") +
            (opts.aim === n ? '<i class="cross">' + K.ic("target") + "</i>" : "") + "</button>";
        }
        return out;
      }
      function sitAt(cell, m, cls) {
        var host = q("#sp-field"), box = q('#sp-cells [data-cell="' + cell + '"]'); if (!box) return null;
        var old = host.querySelector(".sp-sit"), p = centre(box, host), el = old;
        if (!el) { el = document.createElement("i"); el.className = "sp-sit"; host.appendChild(el); }
        el.innerHTML = body(cls === "foe" ? foe() : me(), m, cls);
        el.style.width = box.offsetWidth * 0.94 + "px"; el.style.left = p.x + "px"; el.style.top = p.y + "px";
        return el.firstChild;
      }
      function hideTab(name) {
        Array.prototype.forEach.call(root.querySelectorAll(".sp-yard .sp-who"), function (b) { b.classList.toggle("on", b.dataset.tab === name); });
        var side = q("#sp-side"); if (side) side.textContent = name === "me" ? "زمین تو" : "زمین " + whoName(foe());
      }
      function drawHide() {
        if (!root || !root.isConnected || !S || !S.view) return;
        var match = root.querySelector(".sp-match");
        if (!match) return;
        var view = S.view, over = S.status === "done", mineOn = tab === "me", i = mineOn ? me() : foe(), can = !locked();
        match.dataset.tab = tab; hideTab(tab);
        [0, 1].forEach(function (k) {
          var h = "", el = q('[data-hearts="' + k + '"]'); for (var n = 0; n < view.hearts; n++) h += K.ic("heart", "f" + (n < view.sides[k].hp ? " on" : ""));
          if (el) el.innerHTML = h;
          var sk = q('.sp-who[data-side="' + k + '"] .kj');
          if (!sk) return;
          if (!over) mood(sk, S.ready[k] ? "laugh" : "idle");
          sk.classList.toggle("liar", k === S.me && !!choice.lie && !over);
        });
        var sit = q("#sp-field .sp-sit"); if (sit) sit.remove();
        var cells = q("#sp-cells"); if (!cells) return;
        cells.innerHTML = fieldHtml(i, view.log, over ? { act: false } : mineOn
          ? { act: can, ok: view.mine.spots } : { act: can, aim: choice.shot });
        if (over) {
          var lastRow = view.log[view.log.length - 1];
          if (lastRow && lastRow.at) place(lastRow.at[i], S.end.winner === i ? "laugh" : view.sides[i].hp ? "sad" : "wet", mineOn ? "me" : "foe");
        } else if (mineOn && choice.to != null) {
          var k = place(choice.to, "idle", "me"); if (k) k.classList.toggle("liar", !!choice.lie);
        }
        function place(cell, m, cls) { if (cell == null) return null; var field = q("#sp-field"); if (!field || !field.offsetWidth) { K.after(60, function () { if (ctx.alive() && !playing) drawHide(); }); return null; } return sitAt(cell, m, cls); }
      }
      function hideControls() {
        var m = S.view.mine, can = !locked(), fresh = m.pos == null;
        var step = '<div class="sp-steps"><button data-act="tab" data-tab="me" class="' + (tab === "me" ? "on" : "") + (choice.to != null ? " done" : "") + '">' + K.ic(choice.to != null ? "check" : "steps") +
          (fresh ? "کجا قایم می‌شی؟" : "می‌ری یا می‌مونی؟") + '</button><button data-act="tab" data-tab="foe" class="' + (tab === "foe" ? "on" : "") + (choice.shot != null ? " done" : "") + '">' +
          K.ic(choice.shot != null ? "check" : "target") + "کجا تف می‌کنی؟</button>" +
          // the lie is a small switch at the end of the row (it used to take a whole row)
          '<button class="sp-lie' + (choice.lie ? " on" : "") + (m.lie ? "" : " used") + '" data-act="lie"' + (m.lie && can ? "" : " disabled") +
          ' aria-label="دروغ" aria-pressed="' + !!choice.lie + '">' + K.ic("nose") + "<small>دروغ</small></button></div>";
        return step + confirmBtn(choice.to != null && choice.shot != null, "تف کن!",
          choice.to == null ? (fresh ? "روی زمین خودت یه خونه‌ی خشک انتخاب کن." : "") : choice.shot == null ? "روی زمین حریفت یه خونه رو نشونه بگیر." :
            choice.lie ? "با دروغ: عددی که حریف می‌بینه یکی غلط می‌شه. پس تف کن!" : "مطمئنی؟ پس تف کن!");
      }
      /* One round: my spit on the rival's field, then theirs on mine. */
      function playHide(row) {
        var view = S.view, before = view.log.slice(0, -1), order = [me(), foe()];
        q("#sp-news").innerHTML = "";
        return order.reduce(function (p, shooter) { return p.then(function () { if (ctx.alive()) return oneShot(shooter); }); }, Promise.resolve());

        function oneShot(shooter) {
          var victim = 1 - shooter, s = row.s[shooter], mineField = victim === S.me, host = q("#sp-field");
          tab = mineField ? "me" : "foe"; hideTab(tab); root.querySelector(".sp-match").dataset.tab = tab;
          var sit = host.querySelector(".sp-sit"); if (sit) sit.remove();
          q("#sp-cells").innerHTML = fieldHtml(victim, before, { act: false, wet: wetBefore(victim, before) });
          var shooterK = q('.sp-who[data-side="' + shooter + '"] .kj'), victimK = q('.sp-who[data-side="' + victim + '"] .kj'), all = arena();
          var at = row.at ? row.at[victim] : mineField ? row.mine : s.hit ? s.shot : null;
          var k = mineField && at != null ? sitAt(at, s.shot == null ? "idle" : "scared", "me") : null;
          if (s.shot == null) {
            mood(shooterK, "think");
            return wait(250).then(function () { tell(shooter); return wait(1500); });
          }
          mood(shooterK, "puff"); puff(shooterK, 0.9); mood(victimK, "scared"); snd("puff", 5);
          var cell = q('#sp-cells [data-cell="' + s.shot + '"]');
          return wait(850).then(function () {
            mood(shooterK, "spit"); puff(shooterK, 0); snd("ptoo");
            var to = centre(cell, all);
            cell.classList.add("target");
            return fly(all, centre(shooterK, all), to, 1.15, 34, 720).then(function () { return to; });
          }).then(function (to) {
            if (!ctx.alive()) return;
            cell.classList.remove("target");
            splash(all, to.x, to.y, !!s.hit, s.hit ? word("splash") : "");
            tell(shooter);
            if (s.hit) {
              if (!k) k = sitAt(s.shot, "wet", "foe"); else mood(k, "wet");
              if (k) pop(k, [{ transform: "translateY(30%) scale(.5)" }, { transform: "translateY(-30%) scale(1.25)", offset: .5 }, { transform: "none" }], 520);
              mood(victimK, "wet"); mood(shooterK, "laugh"); quake(all); if (k) setTimeout(function () { if (ctx.alive() && k.isConnected) say(k.parentNode, word("ouch")); }, 900); K.haptic(victim === S.me ? "err" : "ok");
              var hearts = q('[data-hearts="' + victim + '"]').querySelectorAll(".on"), lost = hearts[hearts.length - 1];
              setTimeout(function () { snd(victim === S.me ? "sad" : "giggle"); }, 350);
              if (lost && hearts.length > view.sides[victim].hp) pop(lost, [{ transform: "scale(1)", opacity: 1 }, { transform: "scale(1.9) rotate(20deg)", opacity: 1 }, { transform: "translateY(26px) scale(.4)", opacity: 0 }], 800, { fill: "forwards" });
              return wait(1900);
            }
            cell.classList.add("wet");
            cell.insertAdjacentHTML("beforeend", '<i class="pud"></i><b class="clue new"><em>' + s.ans + "</em><small>قدم</small></b>");
            pop(cell.querySelector(".clue.new"), [{ transform: "scale(0) rotate(-30deg)" }, { transform: "scale(1.5) rotate(8deg)" }, { transform: "none" }], 460);
            setTimeout(function () { snd("boing"); }, 200);
            if (mineField && at != null && k) {   // how it really was: only I can see my own kaiju
              var gap = Math.abs((at >> 2) - (s.shot >> 2)) + Math.abs((at & 3) - (s.shot & 3));
              mood(k, gap <= 1 ? "scared" : "laugh"); say(k.parentNode, word(gap <= 1 ? "near" : "far"));
              if (gap > 1) snd("giggle");
            }
            mood(victimK, s.ans === 1 ? "scared" : "laugh"); mood(shooterK, s.ans === 1 ? "think" : "sad");
            return wait(1900);
          });
        }
        function tell(shooter) { var t = row.say[shooter]; if (t) q("#sp-news").insertAdjacentHTML("beforeend", "<p>" + K.esc(t) + "</p>"); }
        /* the wet cells as they were when this round's spits flew (a spit stays wet for 2 rounds) */
        function wetBefore(i, log) {
          return log.slice(-2).map(function (r) { return r.s[1 - i].shot; }).filter(function (c) { return c != null; });
        }
      }

      // ── «تف دوربرد» ──
      function farShell() {
        return '<div class="sp-stage far" id="sp-stage">' + Art.scene("far") + '<div class="sp-gust" aria-hidden="true"><i></i><i></i><i></i><i></i></div>' +
          who(foe()) +
          '<div class="sp-mid"><span class="sp-pot" id="sp-pot"></span><span class="sp-tg" id="sp-tg"></span><b id="sp-tn"></b></div>' +
          who(me()) + '<span class="sp-next" id="sp-next" hidden></span></div>' +
          '<div class="sp-left" id="sp-left"></div>';
      }
      function leftHtml(i) {
        var s = S.view.sides[i], out = "";
        for (var n = 1; n <= S.view.top; n++) out += '<i class="' + (s.left.indexOf(n) >= 0 ? "" : "used") + '">' + n + "</i>";
        // my wind is a small switch at the end of my row (it used to take a whole row under the cards)
        var wind = i === S.me && S.status === "live"
          ? '<button class="sp-w btn-w' + (choice.wind ? " on" : "") + (s.wind ? "" : " used") + '" data-act="wind"' + (s.wind && !locked() ? "" : " disabled") +
            ' aria-label="باد مخالف" aria-pressed="' + !!choice.wind + '">' + K.ic("wind") + "<small>باد</small></button>"
          : '<span class="sp-w' + (s.wind ? "" : " used") + '">' + K.ic("wind") + "</span>";
        return '<div><small class="cut">' + whoLabel(i) + '</small><span class="sp-nums">' + out + "</span>" + wind + "</div>";
      }
      function drawFar() {
        var view = S.view, over = S.status === "done";
        [0, 1].forEach(function (i) {
          q('[data-pts="' + i + '"]').innerHTML = K.n(view.sides[i].pts);
          var sk = q('.sp-who[data-side="' + i + '"] .kj');
          if (over) { mood(sk, S.end.winner == null ? "idle" : S.end.winner === i ? "laugh" : "wet"); puff(sk, 0); }
          else if (i === S.me && choice.n) { mood(sk, "puff"); puff(sk, choice.n / view.top); }
          else { mood(sk, S.ready[i] && i !== S.me ? "puff" : i === S.me ? "idle" : "think"); puff(sk, S.ready[i] && i !== S.me ? 0.5 : 0); }
        });
        q("#sp-stage").classList.toggle("windy", !!choice.wind && !over);
        var t = view.target;
        q(".sp-mid").classList.toggle("none", !t);
        if (t && q("#sp-tg").dataset.t !== String(t)) {
          q("#sp-tg").dataset.t = t; q("#sp-tg").innerHTML = TARGET[t]; q("#sp-tn").textContent = META.targets[t];
          pop(q("#sp-tg"), [{ transform: "translateY(-120px) rotate(-20deg)" }, { transform: "translateY(0) rotate(0)", offset: .6 }, { transform: "translateY(-14px)", offset: .8 }, { transform: "none" }], 620);
        }
        q("#sp-pot").innerHTML = t ? K.n(t + view.pot) + "<small>امتیاز</small>" : "";
        q("#sp-pot").classList.toggle("more", !!view.pot);
        q("#sp-left").innerHTML = leftHtml(foe()) + leftHtml(me());
        var next = q("#sp-next"), show = view.coming.length && !over;   // on the stage's corner, where it can be read
        next.hidden = !show;
        if (show) next.innerHTML = "<small>هدف‌های بعدی</small><b class=\"num\">" + view.coming.join(" ") + "</b>";
      }
      function farControls() {
        var m = S.view.mine, can = !locked(), out = '<div class="sp-power">';
        for (var n = 1; n <= S.view.top; n++) {
          var has = m.left.indexOf(n) >= 0;
          out += '<button class="' + (choice.n === n ? "on" : "") + (has ? "" : " used") + '" data-act="power" data-n="' + n + '"' + (has && can ? "" : " disabled") + ' style="--s:' + (0.5 + n * 0.07).toFixed(2) + '" aria-label="زور ' + n + '">' +
            '<i>' + BLOB + '</i><b class="num">' + n + "</b></button>";
        }
        out += "</div>";
        return out + confirmBtn(!!choice.n, choice.n ? "تف کن! (" + choice.n + ")" : "تف کن!",
          choice.n ? "«" + K.esc(META.spits[choice.n]) + "»" + (choice.wind ? " با باد مخالف. بپا تو صورت خودت برنگرده!" : "") :
            "یه زور انتخاب کن." + (m.wind ? " (باد مخالف: دکمه‌ی «باد» کنار ردیفت، یه بار در بازی)" : ""));
      }
      function playFar(row) {
        var host = q("#sp-stage"), ks = [0, 1].map(function (i) { return q('.sp-who[data-side="' + i + '"] .kj'); });
        var target = q("#sp-tg"), turned = row.wind[0] !== row.wind[1], top = S.view.top;
        q("#sp-news").innerHTML = "";
        host.classList.remove("windy");
        // the stage still shows this round's target, not the next one
        if (target.dataset.t !== String(row.v)) { target.dataset.t = row.v; target.innerHTML = TARGET[row.v]; q("#sp-tn").textContent = META.targets[row.v]; }
        q("#sp-pot").innerHTML = K.n(row.pot) + "<small>امتیاز</small>"; q(".sp-mid").classList.remove("none");
        ks.forEach(function (k) { mood(k, "puff"); puff(k, 0); });
        var max = Math.max(row.n[0], row.n[1]), chain = Promise.resolve();
        for (var step = 1; step <= max; step++) (function (st) {
          chain = chain.then(function () {
            if (!ctx.alive()) return;
            ks.forEach(function (k, i) { if (st <= row.n[i]) puff(k, st / top); }); snd("puff", st); return wait(150);
          });
        })(step);
        return chain.then(function () {
          if (!ctx.alive()) return;
          ks.forEach(function (k, i) { say(k.parentNode, "زور " + row.n[i] + (row.wind[i] ? " + باد!" : "")); });
          return wait(700);
        }).then(function () {
          if (!ctx.alive()) return;
          var calm = row.calm || [false, false];   // a headwind on equal spits does nothing and stays
          if (calm[0] || calm[1]) { host.classList.add("gust"); snd("wind"); banner(host, "باد مخالف!", "زورها برابره، باد اثری نداشت و خرج نشد"); return wait(1300); }
          if (row.wind[0] || row.wind[1]) { host.classList.add("gust"); snd("wind"); K.haptic("hit"); banner(host, "باد مخالف!", turned ? "تف ضعیف‌تر می‌بره" : "بادها همدیگه رو خنثی کردن"); return wait(1300); }
        }).then(function () {
          if (!ctx.alive()) return;
          var mid = centre(target, host), from = ks.map(function (k) { var c = centre(k, host); return { x: c.x, y: c.y + k.offsetHeight * 0.12 }; });
          ks.forEach(function (k) { mood(k, "spit"); puff(k, 0); }); snd("ptoo");
          var size = function (n) { return 0.55 + n * 0.1; };
          if (row.w == null) {            // both meet over the target and it rains
            var air = { x: mid.x, y: mid.y - 62 };
            return Promise.all([0, 1].map(function (i) { return fly(host, from[i], air, size(row.n[i]), 46, 760); })).then(function () {
              splash(host, air.x, air.y, true, word("clash")); ks.forEach(function (k) { mood(k, "scared"); }); quake(host);
              fx(host).rain(air.x, air.y, 170, host.clientHeight - air.y - 24, 36);
            });
          }
          var win = row.w, lose = 1 - win, short = { x: from[lose].x + (mid.x - from[lose].x) * 0.55, y: mid.y + 34 };
          var first = turned
            ? fly(host, from[lose], { x: from[lose].x + (mid.x - from[lose].x) * 0.6, y: mid.y - 30 }, size(row.n[lose]), 50, 620).then(function () {   // the heavy one turns round…
              return fly(host, { x: from[lose].x + (mid.x - from[lose].x) * 0.6, y: mid.y - 30 }, from[lose], size(row.n[lose]), 26, 560);
            }).then(function () {                                                                                                                     // …and finds its owner
              if (!ctx.alive()) return; splash(host, from[lose].x, from[lose].y, true); mood(ks[lose], "wet"); shake(ks[lose]); say(ks[lose].parentNode, word("ouch"));
            })
            : fly(host, from[lose], short, size(row.n[lose]), 70, 640).then(function () { if (!ctx.alive()) return; splash(host, short.x, short.y); mood(ks[lose], "sad"); });
          var second = wait(turned ? 350 : 120).then(function () { return fly(host, from[win], mid, size(row.n[win]), 84, 700); }).then(function () {
            if (!ctx.alive()) return;
            splash(host, mid.x, mid.y, true, word("crash")); mood(ks[win], "laugh"); quake(host); float(host, from[win].x, from[win].y - 40, "+" + row.pot, "gold");
            pop(target, [{ transform: "none", opacity: 1 }, { transform: "translateY(-18px) rotate(14deg)", opacity: 1, offset: .35 }, { transform: "translateY(90px) rotate(70deg)", opacity: 0 }], 900, { fill: "forwards", delay: 250 });
          });
          return Promise.all([first, second]);
        }).then(function () {
          if (!ctx.alive()) return;
          host.classList.remove("gust"); news();
          [0, 1].forEach(function (i) { var el = q('[data-pts="' + i + '"]'), to = S.view.sides[i].pts; if (el.textContent !== String(to)) { el.innerHTML = K.n(to); pop(el, [{ transform: "scale(1)" }, { transform: "scale(1.7)" }, { transform: "scale(1)" }], 500); } });
          setTimeout(function () { if (ctx.alive()) snd(row.w == null ? "boing" : row.w === S.me ? "giggle" : "sad"); }, 150);
          K.haptic(row.w === S.me ? "ok" : "hit");
          return wait(2000);
        }).then(function () { if (!ctx.alive()) return; target.getAnimations && target.getAnimations().forEach(function (a) { a.cancel(); }); target.dataset.t = ""; });
      }

      // ── «تف شانسی» ──
      function luckShell() {
        return '<div class="sp-stage luck" id="sp-stage">' + Art.scene("luck") + who(foe()) + "<span></span>" + who(me()) + '</div><div class="sp-boxes" id="sp-boxes"></div>';
      }
      function gauge(i, n) {
        var el = q('[data-gauge="' + i + '"]'), full = S.view.full, out = "";
        n = Math.max(0, Math.min(full, n));
        for (var d = 0; d < full; d++) out += '<i class="' + (d < n ? "on" : "") + '"></i>';
        var old = el.dataset.n; el.dataset.n = n; el.innerHTML = out; el.setAttribute("aria-label", "خیسی " + n + " از " + full);
        q('.sp-who[data-side="' + i + '"] .kj').classList.toggle("soaked", n >= full - 2);
        if (old != null && old !== String(n)) pop(el, [{ transform: "scale(1)" }, { transform: "scale(1.45)" }, { transform: "scale(1)" }], 420);
      }
      function drawBoxes() {
        var el = q("#sp-boxes"), out = "", can = !locked(), mine = S.status !== "live" ? null : S.ready[me()] ? S.view.mine.pick.box : choice.box;
        el.hidden = S.status !== "live";
        for (var n = 1; n <= S.view.boxes; n++) {
          out += '<button class="sp-box' + (mine === n ? " mine" : mine ? " not" : "") + '" data-act="box" data-n="' + n + '"' + (can ? "" : " disabled") + ' aria-label="جعبه‌ی ' + n + '" style="--i:' + n + '">' +
            boxArt(n) + '<span class="in"></span><b class="num">' + n + "</b>" + (mine === n ? "<em>تو</em>" : "") + "</button>";
        }
        el.innerHTML = out;
      }
      function drawLuck() {
        [0, 1].forEach(function (i) {
          var n = S.view.sides[i].wet, k = q('.sp-who[data-side="' + i + '"] .kj');
          gauge(i, n); puff(k, 0);
          if (S.status === "done") mood(k, S.end.winner == null ? "idle" : S.end.winner === i ? "laugh" : "wet");
          else mood(k, n >= S.view.full - 1 ? "scared" : i !== S.me && !S.ready[i] ? "think" : "idle");
        });
        drawBoxes();
      }
      function luckControls() {
        return '<div class="sp-row"><p class="sp-why">' + (S.ready[me()] ? rivalLine() : S.ready[foe()] ? line("hurry", S.id + S.round) : line("tickle", S.id + S.round)) + "</p>" +
          (S.solo ? "" : '<button class="btn sp-talk" data-act="talk" aria-label="حرف زدن">' + K.ic("bubble") + "</button>") + "</div>";
      }
      /* Both boxes open, the gadgets jump out to their kaiju, and one after the other they do their thing. */
      function playLuck(row) {
        var host = q("#sp-stage"), ks = [0, 1].map(function (i) { return q('.sp-who[data-side="' + i + '"] .kj'); });
        var log = S.view.log, prev = log.length > 1 ? log[log.length - 2].wet : [0, 0], live = [prev[0], prev[1]], gads = [null, null];
        var at = ks.map(function (k) { return centre(k, host); }), dir = [0, 1].map(function (i) { return at[i].x < at[1 - i].x ? 1 : -1; });
        var front = [0, 1].map(function (i) { return { x: at[i].x + dir[i] * 46, y: at[i].y + 4 }; });   // where a gadget is held
        var over = at.map(function (p) { return { x: p.x, y: Math.max(26, p.y - 62) }; });                // above the head
        q("#sp-news").innerHTML = "";
        [0, 1].forEach(function (i) { gauge(i, live[i]); mood(ks[i], "idle"); });
        var boxes = q("#sp-boxes"); boxes.hidden = false; choice = {};
        boxes.innerHTML = row.inside.map(function (g, j) {
          var n = j + 1, tags = [0, 1].filter(function (i) { return row.box[i] === n; });
          return '<span class="sp-box' + (tags.length ? " picked" : " not") + '" data-n="' + n + '">' + boxArt(n) + '<span class="in">' + gadget(g) + '</span><b class="num">' + n + "</b>" +
            tags.map(function (i) { return '<em class="cut ' + (i === S.me ? "" : "foe") + '">' + whoLabel(i) + "</em>"; }).join("") + "</span>";
        }).join("");
        function box(n) { return boxes.querySelector('[data-n="' + n + '"]'); }
        function ok() { return ctx.alive() && host.isConnected; }
        function then(list) { return list.reduce(function (p, fn) { return p.then(function () { if (ok()) return fn(); }); }, Promise.resolve()); }
        function rattle(n, ms) { pop(box(n), [0, -7, 6, -6, 7, -4, 0].map(function (a) { return { transform: "rotate(" + a + "deg)" }; }), 230, { iterations: Math.round(ms / 230) }); }
        function soak(i, n, big) {
          if (!ok()) return;
          live[i] += n; gauge(i, live[i]); splash(host, at[i].x, at[i].y, big, big ? word("splash") : ""); mood(ks[i], "wet"); quake(host);
          float(host, at[i].x, at[i].y + 30, "+" + n);
        }
        function bounce(p) { fx(host).burst(p.x, p.y, 10, 190, true); }
        function rain(from, to, then_) {
          snd("rain");
          fx(host).rain(from.x, from.y + 14, 56, Math.max(20, to.y - from.y - 8), 26);
          return wait(760).then(function () { if (ok()) then_(); });
        }
        /* One shot of side `i`'s attack: it lands, bounces off an umbrella, or comes back from a mirror. */
        function shoot(i, f, size, n, big) {
          var j = 1 - i, shield = { x: front[j].x, y: front[j].y - 4 };
          if (f.out === "hit") return fly(host, front[i], at[j], size, 24, 420).then(function () { if (n) soak(j, n, big); });
          return fly(host, front[i], shield, size, 18, 380).then(function () {
            if (!ok()) return;
            shake(gads[j]);
            if (f.out === "block") { snd("pat"); bounce(shield); mood(ks[j], "laugh"); if (n) comic(host, shield.x, shield.y - 46, word("block"), "red"); return; }
            snd("ting"); mood(ks[i], "scared"); mood(ks[j], "laugh");
            return fly(host, shield, at[i], size, 30, 480).then(function () { if (n) soak(i, n, big); });
          });
        }
        var DO = {
          pistol: function (i, f) { mood(ks[1 - i], "scared"); shake(gads[i]); snd("ptoo"); return shoot(i, f, 0.9, f.n, true); },
          hose: function (i, f) {
            var last, victim = f.out === "hit" ? 1 - i : f.out === "back" ? i : null;
            mood(ks[1 - i], "scared"); snd("hose");
            for (var s = 0; s < 8; s++) (function (s) { last = wait(s * 95).then(function () { if (ok()) return shoot(i, f, 0.75 + (s % 3) * 0.12, s === 7 ? f.n : 0, true); }); })(s);
            return last.then(function () {
              if (victim != null && ok()) return pop(ks[victim], [{ transform: "none" }, { transform: "translateX(" + -dir[victim] * 34 + "px) rotate(" + -dir[victim] * 24 + "deg)", offset: .35 }, { transform: "none" }], 800);
            });
          },
          pepper: function (i, f) {
            var todo = []; puff(ks[i], 0.3);
            for (var s = 0; s < f.n; s++) todo.push(function () {
              mood(ks[i], "puff"); puff(ks[i], 0.7); snd("ah");
              return wait(520).then(function () { if (!ok()) return; mood(ks[i], "spit"); puff(ks[i], 0); snd("choo"); say(ks[i].parentNode, word("sneeze")); return shoot(i, f, 1, 1, true); });
            });
            return then(todo);
          },
          boomerang: function (i) {
            var j = 1 - i, far = { x: at[j].x - dir[j] * -26, y: at[j].y - 26 };
            mood(ks[j], "scared"); snd("whoosh");
            return fly(host, front[i], far, 1, 50, 560).then(function () { if (!ok()) return; mood(ks[j], "laugh"); snd("whoosh"); return fly(host, far, at[i], 1, 66, 640); }).then(function () { soak(i, 1, true); });
          },
          soda: function (i, f) {
            snd("fizz"); pop(gads[i], [0, -12, 12, -14, 14, -10, 0].map(function (a) { return { transform: "rotate(" + a + "deg) scale(1.15)" }; }), 260, { iterations: 3 });
            [0, 1].forEach(function (s) { mood(ks[s], "scared"); });
            return wait(800).then(function () {
              if (!ok()) return; snd("pop");
              return Promise.all(f.want.map(function (s) {
                var hit = f.to.indexOf(s) >= 0, end = hit ? at[s] : front[s], all = [0, 1, 2, 3].map(function (d) { return wait(d * 80).then(function () { if (ok()) return fly(host, front[i], end, 0.6 + d * 0.1, s === i ? 60 : 34, 460); }); });
                return Promise.all(all).then(function () { if (!ok()) return; if (hit) soak(s, 1, true); else { snd("pat"); bounce(end); mood(ks[s], "laugh"); } });
              }));
            });
          },
          cloud: function (i, f) {
            gads[i].style.opacity = 0; snd("thunder");
            return Promise.all(f.want.map(function (s) {
              var c = layer(host, "sp-gad", gadget("cloud"), over[s].x, over[s].y); mood(ks[s], "scared");
              pop(c, [{ transform: "translate(" + (front[i].x - over[s].x) + "px," + (front[i].y - over[s].y) + "px)" }, { transform: "none" }], 700);
              return wait(800).then(function () {
                if (!ok()) return;
                var hit = f.to.indexOf(s) >= 0;
                return rain(over[s], at[s], function () { if (hit) soak(s, 1, false); else { snd("pat"); bounce(over[s]); mood(ks[s], "laugh"); } });
              }).then(function () { return wait(350); }).then(function () { c.remove(); });
            }));
          },
          dryer: function (i, f) {
            snd("dryer"); mood(ks[i], "laugh");
            fx(host).steam(front[i].x, front[i].y, -dir[i], 22);
            return wait(650).then(function () {
              if (!ok()) return;
              live[i] -= f.n; gauge(i, live[i]); snd("puff", 7); say(ks[i].parentNode, word("dry"));
              if (f.n) float(host, at[i].x, at[i].y - 6, "-" + f.n, "warm");
              return pop(ks[i], [{ transform: "none" }, { transform: "scale(1.34,1.16)", offset: .3 }, { transform: "scale(1.28,1.12)", offset: .8 }, { transform: "none" }], 900);
            });
          },
          umbrella: function (i) { mood(ks[i], "think"); snd("drip"); return wait(650); },
          mirror: function (i) { mood(ks[i], "laugh"); snd("ting"); return pop(ks[i], [{ transform: "none" }, { transform: "rotate(-8deg) scale(1.08)" }, { transform: "rotate(8deg) scale(1.08)" }, { transform: "none" }], 700); },
          duck: function (i) {
            [0, 1].forEach(function (s) { mood(ks[s], "think"); }); snd("quack"); say(gads[i], word("quack"));
            return pop(gads[i], [{ transform: "none" }, { transform: "translateY(-30px) rotate(-10deg)" }, { transform: "none" }, { transform: "translateY(-18px) rotate(10deg)" }, { transform: "none" }], 900)
              .then(function () { if (!ok()) return; snd("giggle"); [0, 1].forEach(function (s) { mood(ks[s], "laugh"); }); return wait(350); });
          }
        };
        function used(i) { var f = row.fx[i], o = row.fx[1 - i].out; return f.g === "umbrella" && o === "block" || f.g === "mirror" && o === "back"; }
        function hold(i) {
          var f = row.fx[i], g = gads[i] = layer(host, "sp-gad" + (dir[i] < 0 && f.g !== "dryer" || dir[i] > 0 && f.g === "dryer" ? " flip" : ""), gadget(f.g), front[i].x, front[i].y);
          pop(g, [{ transform: "translateY(120px) scale(.2) rotate(-90deg)", opacity: 0 }, { transform: "translateY(-18px) scale(1.25)", opacity: 1, offset: .7 }, { transform: "none", opacity: 1 }], 560);
          say(ks[i].parentNode, META.gadgets[f.g] + "!");
        }
        return then([
          function () { row.box.forEach(function (n) { rattle(n, 900); }); snd("drum"); K.haptic(); return wait(950); },
          row.same ? function () {
            [0, 1].forEach(function (i) { mood(ks[i], "puff"); puff(ks[i], 0.5); say(ks[i].parentNode, word("mine")); });
            snd("blab"); rattle(row.box[0], 1400);
            return wait(1400).then(function () {
              if (!ok()) return;
              box(row.box[0]).classList.add("boom"); snd("pop"); comic(host, host.clientWidth / 2, host.clientHeight * 0.42, word("crash"));
              [0, 1].forEach(function (i) { puff(ks[i], 0); soak(i, 1, true); });
              return wait(900);
            });
          } : function () {
            row.box.forEach(function (n) { box(n).classList.add("open"); }); snd("pop"); K.haptic("ok");
            return wait(650).then(function () { if (!ok()) return; row.box.forEach(function (n) { box(n).classList.add("out"); }); [0, 1].forEach(hold); snd("hop"); return wait(1050); });
          },
          function () {
            if (row.same) return;
            // a hairdryer works first; a shield that was used already showed in the rival's scene
            var order = [0, 1].sort(function (x, y) { return (row.fx[y].g === "dryer") - (row.fx[x].g === "dryer"); }).filter(function (i) { return !used(i); });
            return then(order.map(function (i) { return function () { return DO[row.fx[i].g](i, row.fx[i]).then(function () { return wait(350); }); }; }));
          },
          function () {
            if (!row.saved) return;
            snd("wind"); say(ks[me()].parentNode, word("saved")); banner(host, "یه فرصت دیگه!");
            return wait(700).then(function () { if (ok()) { gauge(0, row.wet[0]); gauge(1, row.wet[1]); } });
          },
          function () {
            [0, 1].forEach(function (i) { gauge(i, row.wet[i]); });
            news();
            var d = [0, 1].map(function (i) { return row.wet[i] - prev[i]; }), m = me();
            if (d[m] !== d[1 - m]) snd(d[m] < d[1 - m] ? "giggle" : "sad");
            K.haptic(d[m] > 0 ? "hit" : "ok");
            boxes.querySelectorAll(".sp-box.not").forEach(function (el) { el.classList.add("peek"); });   // what nobody took
            return wait(2100);
          }
        ]).then(function () { gads.forEach(function (g) { if (g) g.remove(); }); });
      }

      // ── the end ──
      /* Three facts about the match: [label, mine, rival's]. */
      function facts() {
        var log = S.view.log, sides = S.view.sides, both = [me(), foe()];
        function per(label, fn) { return [label].concat(both.map(fn)); }
        function count(test) { return function (i) { return log.filter(function (r) { return test(r, i); }).length; }; }
        if (!log.length) return [];
        if (S.game === "hide") return [per("قلب مونده", function (i) { return sides[i].hp; }), per("تف‌های به هدف", count(function (r, i) { return r.s[i].hit; })),
          per("تف‌های یک‌قدمی", count(function (r, i) { return r.s[i].shot != null && !r.s[i].hit && (r.s[i].real != null ? r.s[i].real : r.s[i].ans) === 1; }))];
        if (S.game === "far") return [per("امتیاز", function (i) { return sides[i].pts; }), per("هدف‌هایی که زد", function (i) { return sides[i].won; }),
          per("بهترین شکار", function (i) { return log.reduce(function (m, r) { return r.w === i ? Math.max(m, r.pot) : m; }, 0); })];
        return [per("خیسی", function (i) { return sides[i].total; }), per("حریف رو خیس کرد", function (i) { return log.reduce(function (n, r) { var f = r.fx[i]; return n + (f && f.to.indexOf(1 - i) >= 0 ? f.n : 0); }, 0); }),
          per("اردک پیدا کرد", count(function (r, i) { return r.fx[i] && r.fx[i].g === "duck"; }))];
      }
      function drawEnd() {
        var e = S.end, watch = spectating(), won = !watch && e.winner === S.me, draw = e.winner == null, lies = e.lies || [], table = facts();
        var again = S.again || [false, false], i = me(), f = foe(), top = draw ? null : (e.winner != null ? e.winner : null);
        q("#sp-news").innerHTML = "";
        var html = '<div class="sp-end ' + (draw ? "draw" : watch ? "draw" : won ? "won" : "lost") + '"><div class="sp-end-art ' + S.game + '">' + Art.scene(S.game) + '<i class="rays"></i>' +
          (draw || top == null ? '<span data-end="' + f + '">' + body(f, "wet") + '</span><span data-end="' + i + '">' + body(i, "wet") + "</span>"
            : '<span class="win" data-end="' + top + '"><i class="crown">' + TARGET[7] + "</i>" + body(top, "laugh") + '</span><span class="lose" data-end="' + (1 - top) + '">' + body(1 - top, "wet") + "</span>") + "</div>" +
          '<div class="sp-end-b"><h2 class="sp-t">' + (S.why === "asleep" ? "بازی لغو شد" : watch ? "👁 تموم شد" : draw ? line("draw", S.id) : S.why === "quit" || S.why === "timeout" ? (won ? "بردی!" : "باختی!") : line(won ? "won" : "lost", S.id)) + "</h2><p>" + K.esc(e.say) + "</p>" +
          (table.length ? '<div class="sp-facts">' + face(S.who[i]) + "<b>نتیجه</b>" + face(S.who[f]) + table.map(function (t) {
            return '<span class="num">' + t[1] + "</span><small>" + t[0] + '</small><span class="num">' + t[2] + "</span>";
          }).join("") + "</div>" : "") +
          lies.map(function (l) { return '<p class="sp-lie">' + K.ic("nose") + K.esc(l) + "</p>"; }).join("") +
          (watch ? '<div class="sp-prize"><b>👁 تماشا کردی</b></div>' : "") +
          (!watch && S.newbie && (S.newbie.side !== i || S.newbie.host !== false) ? '<div class="sp-prize newbie">' + K.ic("users") + "<b>" + (S.newbie.side === i ? "با یه عضو جدید بازی کردی!" : "اولین تف‌بازیت! خوش اومدی") + "</b><span>" + K.amounts({ diamonds: S.newbie.n }) + "</span></div>" : "") +
          (S.prize && won ? '<div class="sp-prize">' + K.ic("gift") + "<b>جایزه‌ی " + (["", "اولین", "دومین", "سومین", "چهارمین", "پنجمین", "ششمین", "هفتمین", "هشتمین", "نهمین", "دهمین"][S.prize.nth || 1] || K.n(S.prize.nth) + "مین") + " برد امروز</b>" + prizeHtml(S.prize) + "</div>" : "") +
          (!watch && S.rival_cap ? '<div class="sp-prize" style="color:#ffb4a2;background:rgba(255,100,80,.12);border-color:rgba(255,100,80,.45)">' + K.ic("users") + "<b>" + (S.rival_cap.last
            ? ("این آخرین جایزه‌ی امروز با این حریف بود (" + K.n(S.rival_cap.n || 10) + " تا در روز). تا فردا باهاش جایزه نداره — یکی دیگه پیدا کن.")
            : ("امروز با این شخص دیگه جایزه نمی‌گیری؛ روزی " + K.n(S.rival_cap.n || 10) + " تا می‌تونی. فردا دوباره، یا الان یکی دیگه پیدا کن.")) + "</b></div>" : "") +
          '<div class="sp-go">' + (!watch && S.can_again && S.why !== "asleep" ? '<button class="btn primary lg" data-act="again"' + (again[i] ? " disabled" : "") + ">" + K.ic("refresh") + (again[i] ? "منتظر حریف" : "دوباره") + "</button>" : "") +
          (!watch && !S.solo ? '<button class="btn sp-talk" data-act="talk" aria-label="حرف زدن">' + K.ic("bubble") + "</button>" : "") + '<button class="btn lg" data-act="home">بازی دیگه</button></div>' +
          (!watch && again[f] && !again[i] ? '<p class="sp-why hot">حریفت می‌خواد دوباره بازی کنه!</p>' : "") +
          (S.game === "hide" && table.length ? '<p class="sp-why">پایین‌تر زمین‌ها رو ببین: آخرش هر کی کجا بود؟</p>' : "") + "</div></div>";
        if (html === endHtml) return;      // every poll comes by here: what's on screen (and moving) stays
        q("#sp-ctl").innerHTML = endHtml = html;
        if (finaleDone) { q(".sp-end").classList.add("still"); return; }
        finaleDone = true;
        if (Date.now() - started < 1500) { q(".sp-end").classList.add("still"); return; }   // the match was already over when it was opened
        if (won) party();
        K.sfx(draw || watch ? "coin" : won ? "win" : "lose"); setTimeout(function () { snd(draw || watch ? "boing" : won ? "yay" : "sad"); }, 500);
        K.haptic(won ? "ok" : "hit"); K.invalidate("spit/");
        window.scrollTo(0, 0);
      }
      function prizeHtml(p) {
        if (p.kind === "speedup") return '<span class="t-accent b">' + K.ic("clock") + (p.n > 1 ? K.n(p.n) + " " : "") + "کارت سرعت " + K.n(p.min || 30) + " دقیقه‌ای</span>";
        if (p.kind === "dust") return '<span class="b">' + K.ic("mdust") + " " + K.n(p.n) + " خاکه‌ی فلز</span>";
        var o = {}; o[p.kind] = p.n; return "<span>" + K.amounts(o) + "</span>";
      }

      // ── taps ──
      K.on(root, "home", function () { clearReactFab(); K.replace("spit"); });
      K.on(root, "send", function () { sendLink(S.id); });
      K.on(root, "cancel", function (el) { K.api.post("spit/leave/", { id: S.id }, el).then(function () { clearReactFab(); K.replace("spit"); }, function () {}); });
      K.on(root, "solo", function (el) { K.api.post("spit/solo/", { game: S.game }, el).then(function (d) { clearReactFab(); K.replace("spit_match", { id: d.match.id }); }, function () {}); });
      function giveUp() {
        K.confirm({ title: "بازی رو ول می‌کنی؟", text: "حریفت برنده می‌شه.", ok: "آره، ول می‌کنم", cancel: "می‌مونم", danger: true, icon: "flag" }).then(function (yes) {
          if (yes && ctx.alive() && S.status === "live") act("leave", { id: S.id });
        });
      }
      K.on(root, "again", function (el) {
        K.api.post("spit/again/", { id: S.id }, el).then(function (d) {
          if (!ctx.alive()) return;
          if (d.match.id !== S.id) K.replace("spit_match", { id: d.match.id }); else take(d.match);
        }, function () {});
      });
      K.on(root, "talk", function () {
        var box = K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">چی بگی بهش؟</div><div class="sp-lines">' +
          Object.keys(META.emotes).map(function (k) { return '<button class="btn" data-act="line" data-key="' + k + '">' + K.esc(META.emotes[k]) + "</button>"; }).join("") + "</div></div>");
        K.on(box, "line", function (el) {
          var key = el.dataset.key;
          K.closeSheet();
          K.api.post("spit/emote/", { id: S.id, key: key }).then(function (d) { if (!ctx.alive()) return; acts++; talk(me(), key); take(d.match); }, function () {});
        });
      });
      function show(name) {
        if (playing || S.game !== "hide") return;
        tab = name; K.haptic(); drawHide(); if (S.status === "live") drawControls();
      }
      K.on(root, "tab", function (el) { show(el.dataset.tab); });
      K.on(root, "swap", function () { show(tab === "me" ? "foe" : "me"); });
      K.on(root, "cell", function (el) {
        if (locked()) return;
        var n = Number(el.dataset.cell);
        if (tab === "me") {
          if (S.view.mine.spots.indexOf(n) < 0) return;
          choice.to = n; snd("hop"); K.haptic();
          drawHide(); drawControls();
          var k = q("#sp-field .sp-sit .kj");
          pop(k, [{ transform: "translateY(0) scale(1.15,.8)" }, { transform: "translateY(-40%) scale(.9,1.1)", offset: .45 }, { transform: "scale(1.15,.85)", offset: .8 }, { transform: "none" }], 380);
          if (choice.shot == null) K.after(reduced ? 60 : 560, function () { if (ctx.alive() && !locked() && tab === "me" && choice.shot == null) { tab = "foe"; drawHide(); drawControls(); } });
        } else {
          choice.shot = n; snd("drip"); K.haptic(); drawHide(); drawControls();
        }
        saveDraft();
      });
      K.on(root, "lie", function () {
        if (locked() || !S.view.mine.lie) return;
        choice.lie = !choice.lie; if (choice.lie) snd("nose"); K.haptic(); drawHide(); drawControls(); saveDraft();
      });
      K.on(root, "power", function (el) {
        if (locked()) return;
        var n = Number(el.dataset.n); choice.n = choice.n === n ? null : n;
        if (choice.n) snd("puff", n); K.haptic(); drawFar(); drawControls(); saveDraft();
        if (choice.n === S.view.top) say(q('.sp-who[data-side="' + me() + '"]'), word("full"));
      });
      K.on(root, "wind", function () {
        if (locked() || !S.view.mine.wind) return;
        choice.wind = !choice.wind; if (choice.wind) snd("wind"); K.haptic(); drawFar(); drawControls(); saveDraft();
      });
      K.on(root, "box", function (el) {
        if (locked()) return;
        choice.box = Number(el.dataset.n); snd("hop"); K.haptic();
        act("pick", { id: S.id, round: S.round, box: choice.box });
      });
      var pokes = 0;
      K.on(root, "poke", function (el) {      // just a toy: the kaiju are soft
        if (playing) return;
        snd("squeak"); K.haptic();
        pop(el.querySelector(".kj"), [{ transform: "none" }, { transform: "scale(1.25,.72)", offset: .3 }, { transform: "scale(.88,1.16)", offset: .6 }, { transform: "none" }], 460);
        if (++pokes % 3 === 0) { say(el, word("poke")); snd("giggle"); }
      });
      function choiceBody() {
        var body = { id: S.id, round: S.round };
        if (S.game === "hide") { body.to = choice.to; body.shot = choice.shot; body.lie = !!choice.lie; }
        else { body.n = choice.n; body.wind = !!choice.wind; }
        return body;
      }
      /* What is chosen so far goes to the server quietly (no «ok»), so a clock that runs out before
         the button is pressed plays THIS choice, headwind included, not the weakest spit. */
      var draftT = 0, draftP = Promise.resolve();
      function saveDraft() {
        clearTimeout(draftT);
        if (S.solo || S.game === "luck") return;      // practice has no clock; a box is sent at once
        draftT = setTimeout(function () {
          if (!ctx.alive() || locked()) return;
          var body = choiceBody(); body.draft = true;
          draftP = draftP.then(function () { return K.api.post("spit/pick/", body, null, true).catch(function () {}); });
        }, 300);
      }
      K.on(root, "fire", function () {
        if (locked()) return;
        var body = choiceBody();
        clearTimeout(draftT); sending = true; drawControls();
        draftP.then(function () { sending = false; if (ctx.alive()) act("pick", body); });
      });
      /* Send an action; polls that were already on their way are ignored until its answer is in. */
      function act(name, body) {
        sending = true; acts++; if (S.status === "live") drawControls();
        K.api.post("spit/" + name + "/", body).then(function (d) { sending = false; if (ctx.alive()) take(d.match); },
          function () { sending = false; choice.box = null; if (ctx.alive()) { if (S.status === "live") drawControls(); poll(); } });
      }

      // the texts and the match at once (one after the other cost a whole round trip on mobile)
      return Promise.all([meta(), fetchNow()]).then(function (r) { return r[1]; }).then(function (d) {
        take(d.match);
        K.every(POLL, function () { if (!S || S.solo) return; if (endedAt && (Date.now() - endedAt) % POLL_AFTER > POLL) return; poll(); });
        K.every(250, function () {
          if (!ctx.alive() || !S) return;
          if (S.wait || (S.status === "live" && S.wait) || q("#sp-arrive")) tickArrive();
          else if (S.view) tick();
        });
        K.after(50, function () { if (ctx.alive() && S && S.view && S.game === "hide" && !playing) drawHide(); });
      }, function (err) {
        if (err.status !== 400) throw err;
        gone(err.message);
      });
    }
  });
})(window.K);
