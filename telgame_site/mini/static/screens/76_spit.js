/* «تف‌بازی»: two thinking games for two players, drawn as a cartoon. Rules, clock, texts and
   secrets all live on the server (game/spit_rules.py, game/spitgame.py); this file only shows
   what api/spit.py returns. The same match can be open in a group message at the same time.

   Screens: spit (lobby) and spit_match {id}. Links: ?go=spit | spit_m<match id> | spit_c<code>.

   How a round reaches the player: the poll (or the answer to our own choice) brings a longer
   log → the new round is PLAYED as a little scene → only then the board shows the new state.
   Everything that moves uses transform / opacity only (see 99_perf.css). */
(function (K) {
  "use strict";
  var POLL = 2000, POLL_AFTER = 3500, AFTER_MS = 5 * 60 * 1000;
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  K.addIcons({
    spit: '<path d="M4 9.500c2.500-3 6-3.500 8.500-1.500M4 9.500c1 3.500 4.500 5 8.500 3.500M4 9.500h7"/><path d="M17 5.500s2.300 2.500 2.300 4.300a2.300 2.300 0 0 1-4.600 0C14.700 8 17 5.500 17 5.500zM14.500 15.500s1.800 1.900 1.800 3.300a1.800 1.800 0 0 1-3.600 0c0-1.400 1.800-3.300 1.800-3.300z"/>',
    bubble: '<path d="M4 5h16v10.500h-8L7.500 19.500v-4H4zM8 9h8M8 12h5"/>',
    nose: '<path d="M11 4c0 5 1 6 8.500 8.500.8.300.8 1.700 0 2H10c-2.500 0-4-1.500-4-3.500"/><path d="M4 20h9"/>',
    steps: '<path d="M8 4c2 0 2.500 2 2.500 4S9.500 12 8 12s-2.500-2-2.500-4S6 4 8 4zM6.500 14.500h3M16 9c2 0 2.500 2 2.500 4s-1 4-2.500 4-2.500-2-2.500-4S14 9 16 9zM14.500 19.500h3"/>'
  });
  K.hub("battle", { id: "spit", title: "تف‌بازی", sub: "دو بازی فکری دونفره", icon: "spit", color: "#4fc9ff", go: "spit", order: 60, img: K.asset("img/spit_tile.svg") });
  K.onLink.push(function (go) {
    var m = /^spit(?:_([mc])([0-9a-z]{1,15}))?$/i.exec(go); if (!m) return;
    if (m[1] === "m") K.go("spit_match", { id: Number(m[2]) || 0 });
    else K.go("spit", m[1] === "c" ? { code: m[2] } : {});
  });

  function wait(ms) { return new Promise(function (ok) { setTimeout(ok, reduced ? Math.min(ms, 120) : ms); }); }
  function rnd(a, b) { return a + Math.random() * (b - a); }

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
    nose: function () { tone("sine", 240, 900, 0.35, 0.09); }
  };
  function snd(name, arg) { try { SND[name](arg); } catch (e) {} }

  // ───────────────────────── the cartoon kaiju ─────────────────────────
  /* One drawing with every face in it; the data-mood attribute shows one of them (76_spit.css):
     idle · puff · spit · wet · laugh · sad · scared · think. `--puff` (0–1) blows up the cheeks and
     the class `liar` grows the nose. Flat fills only: iPhone webviews don't always draw gradients by id. */
  var CREST = {
    fire: '<path class="c3" d="M44 30C40 18 48 14 47 4c9 5 9 13 13 15 1-6 4-9 8-11-1 9 8 12 5 23z"/><path fill="#ffd76a" d="M53 31c-2-7 3-9 4-15 4 4 4 8 7 10 2-2 3-3 4-3 0 4 2 6 0 9z"/>',
    water: '<path class="c3" d="M60 3c9 5 14 13 13 28H47C46 16 51 8 60 3z"/><path d="M60 9v20M53 15l2 14M67 15l-2 14" stroke="#fff" stroke-opacity=".5" stroke-width="2" fill="none" stroke-linecap="round"/>',
    earth: '<path class="c3" d="M36 34 42 17l11 5 7-11 9 10 10-4 6 18z"/><path d="m44 28 4-6M60 25v-7M75 28l-3-6" stroke="#fff" stroke-opacity=".35" stroke-width="2.500" stroke-linecap="round"/>',
    electric: '<path class="c3" d="m42 32-9-20 10 5 1-11 12 23zM78 32l9-20-10 5-1-11-12 23z"/>',
    crystal: '<path class="c3" d="m60 1 9 14-9 18-9-18z"/><path class="c3" d="m43 12 6 9-4 12-8-9zM77 12l-6 9 4 12 8-9z"/><path d="m60 5 4 10-4 12z" fill="#fff" fill-opacity=".5"/>',
    plasma: '<path d="M48 30C44 20 38 20 37 12M72 30c4-10 10-10 11-18" class="s3"/><circle class="c3" cx="37" cy="10" r="7"/><circle class="c3" cx="83" cy="10" r="7"/><circle cx="35" cy="8" r="2.200" fill="#fff" fill-opacity=".7"/><circle cx="81" cy="8" r="2.200" fill="#fff" fill-opacity=".7"/>'
  };
  function kaiju(el, mood, cls) {
    el = CREST[el] ? el : "water";
    return '<span class="kj ' + el + " " + (cls || "") + '" data-mood="' + (mood || "idle") + '"><svg viewBox="0 0 120 120" aria-hidden="true">' +
      '<ellipse class="kj-sh" cx="60" cy="113" rx="34" ry="5"/><g class="kj-all">' +
      '<path class="c2" d="M92 92c10 2 17-2 20-11 4 12-4 25-21 22z"/>' +                                            // tail
      '<g class="kj-crest">' + CREST[el] + "</g>" +
      '<ellipse class="c2" cx="44" cy="109" rx="13" ry="6"/><ellipse class="c2" cx="76" cy="109" rx="13" ry="6"/>' +  // feet
      '<path class="c1" d="M60 22c25 0 38 21 38 47 0 27-14 40-38 40S22 96 22 69c0-26 13-47 38-47z"/>' +
      '<ellipse class="c4" cx="60" cy="94" rx="21" ry="14"/><path d="M50 90h20M48 96h24" stroke="#000" stroke-opacity=".1" stroke-width="2.500" stroke-linecap="round"/>' +
      '<path class="c2 kj-arm l" d="M25 74c-9 1-12 8-9 14 5 1 10-3 12-8z"/><path class="c2 kj-arm r" d="M95 74c9 1 12 8 9 14-5 1-10-3-12-8z"/>' +
      '<g class="kj-cheek l"><circle class="c4" cx="36" cy="72" r="9"/></g><g class="kj-cheek r"><circle class="c4" cx="84" cy="72" r="9"/></g>' +
      // eyes
      '<g class="f f-idle f-puff f-spit f-think"><circle cx="45" cy="52" r="11.500" fill="#fff"/><circle cx="75" cy="52" r="11.500" fill="#fff"/><g class="kj-pupil"><circle cx="46" cy="53" r="5.600" fill="#10131c"/><circle cx="74" cy="53" r="5.600" fill="#10131c"/><circle cx="48" cy="51" r="1.900" fill="#fff"/><circle cx="76" cy="51" r="1.900" fill="#fff"/></g></g>' +
      '<g class="kj-lid f f-idle f-think"><circle class="c1" cx="45" cy="52" r="12"/><circle class="c1" cx="75" cy="52" r="12"/><path d="M36 54q9 5 18 0M66 54q9 5 18 0" class="ln"/></g>' +
      '<g class="f f-scared"><circle cx="45" cy="51" r="13" fill="#fff"/><circle cx="75" cy="51" r="13" fill="#fff"/><circle cx="45" cy="51" r="2.600" fill="#10131c"/><circle cx="75" cy="51" r="2.600" fill="#10131c"/><path d="M33 34l13-4M87 34l-13-4" class="ln"/></g>' +
      '<g class="f f-laugh"><path d="M35 54q10-14 20 0M65 54q10-14 20 0" class="ln"/></g>' +
      '<g class="f f-wet"><circle cx="45" cy="52" r="11.500" fill="#fff"/><circle cx="75" cy="52" r="11.500" fill="#fff"/><g class="kj-dizzy l"><path d="M45 52c0-3 5-2 5 1s-6 5-9 1-1-10 5-10" class="ln t"/></g><g class="kj-dizzy r"><path d="M75 52c0-3 5-2 5 1s-6 5-9 1-1-10 5-10" class="ln t"/></g></g>' +
      '<g class="f f-sad"><circle cx="45" cy="54" r="10.500" fill="#fff"/><circle cx="75" cy="54" r="10.500" fill="#fff"/><circle cx="45" cy="58" r="5" fill="#10131c"/><circle cx="75" cy="58" r="5" fill="#10131c"/><path d="M34 47l18-6M86 47l-18-6" class="ln"/><path class="kj-tear" d="M37 64s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z" fill="#8fe0ff"/></g>' +
      '<path class="f f-puff f-spit ln" d="M35 40l17 5M85 40l-17 5"/>' +
      // the nose (only a liar has one)
      '<g class="kj-nose"><rect class="c4" x="54" y="56" width="62" height="14" rx="7" stroke="#10131c" stroke-width="3"/><circle cx="114" cy="63" r="10" fill="#ff4d5e" stroke="#10131c" stroke-width="3"/><circle cx="111" cy="60" r="2.500" fill="#fff" fill-opacity=".8"/></g>' +
      // mouths
      '<g class="f f-idle"><path d="M48 73q12 9 24 0" class="ln"/><path d="M65 75l3 5 2-7z" fill="#fff"/></g>' +
      '<g class="f f-puff"><circle cx="60" cy="75" r="3.200" fill="#10131c"/><path d="M54 70q6-3 12 0M54 80q6 3 12 0" class="ln t"/></g>' +
      '<g class="f f-spit"><ellipse cx="60" cy="76" rx="9" ry="10.500" fill="#3a0d1c"/><ellipse cx="60" cy="81" rx="5.500" ry="4" fill="#ff7c96"/></g>' +
      '<g class="f f-laugh"><path d="M44 68h32c0 14-7 19-16 19s-16-5-16-19z" fill="#3a0d1c"/><path d="M51 81q9-7 18 0-3 6-9 6t-9-6z" fill="#ff7c96"/><path d="M48 68h24l-2 4H50z" fill="#fff"/></g>' +
      '<g class="f f-wet"><path d="M46 77q4-5 7 0t7 0 7 0 7 0" class="ln"/><path d="M60 78c0 9 3 12 7 12s5-5 3-11z" fill="#ff7c96"/></g>' +
      '<path class="f f-sad ln" d="M49 80q11-9 22 0"/><path class="f f-scared ln" d="M47 78l4-4 5 5 5-5 5 5 5-5 3 4"/><path class="f f-think ln" d="M53 77h13"/>' +
      '<g class="f f-wet kj-slime"><path d="M30 33c5-11 20-16 32-14 14 0 25 8 28 19 1 6-5 7-6 1-1 10-9 9-9 0-2 5-8 5-9-1-2 15-11 14-11 1-2 4-7 4-8-1-1 9-9 8-9 0-2 4-9 3-8-5z" fill="#9be8ff" fill-opacity=".88"/><path d="M42 27q8-6 18-5" stroke="#fff" stroke-width="3" stroke-linecap="round" fill="none"/></g>' +
      "</g>" +
      '<g class="f f-wet kj-drops"><path d="M24 60s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z"/><path d="M97 52s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z"/><path d="M84 88s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z"/></g>' +
      '<g class="f f-think kj-dots"><circle cx="92" cy="26" r="3"/><circle cx="101" cy="18" r="4"/><circle cx="111" cy="8" r="5"/></g></svg></span>';
  }
  function mood(el, m) { if (el) el.dataset.mood = m; }
  function puff(el, v) { if (el) el.style.setProperty("--puff", v); }
  function pop(el, frames, ms, opts) {
    if (!el || !el.animate || reduced) return Promise.resolve();
    var o = { duration: ms, easing: "ease-out" }; for (var k in opts || {}) o[k] = opts[k];
    return new Promise(function (ok) { var a = el.animate(frames, o); a.onfinish = a.oncancel = ok; });
  }
  function shake(el) { return pop(el, [0, -7, 6, -5, 4, -2, 0].map(function (x) { return { transform: "translateX(" + x + "px)" }; }), 420); }
  var BLOB = '<svg viewBox="0 0 40 40" aria-hidden="true"><path d="M6 21C5 11 13 4 22 5s14 8 13 17-9 14-16 13S7 30 6 21z" fill="#8fe3ff"/><path d="M12 15q4-6 10-5" stroke="#fff" stroke-width="3.500" stroke-linecap="round" fill="none"/><circle cx="26" cy="25" r="2.500" fill="#fff" fill-opacity=".7"/></svg>';
  var SPLAT = '<svg viewBox="0 0 80 80" aria-hidden="true"><path d="M40 20c6-14 13-13 11 0 10-9 18-5 8 5 15-2 17 7 3 10 13 6 8 15-5 9 6 12-3 18-9 7-2 15-12 14-12 1-9 10-18 4-10-6-14 3-17-7-3-11-12-7-6-16 6-9-4-12 6-18 16-8z" fill="#8fe3ff" fill-opacity=".92"/><ellipse cx="34" cy="32" rx="7" ry="4" transform="rotate(-25 34 32)" fill="#fff" fill-opacity=".8"/><circle cx="50" cy="48" r="3" fill="#fff" fill-opacity=".6"/></svg>';
  /* A one-off layer over `host` at (x, y) pixels of it. */
  function layer(host, cls, html, x, y) {
    var el = document.createElement("i"); el.className = cls; el.innerHTML = html; el.style.left = x + "px"; el.style.top = y + "px";
    host.appendChild(el); return el;
  }
  function centre(el, host) {
    var a = el.getBoundingClientRect(), b = host.getBoundingClientRect();
    return { x: a.left - b.left + a.width / 2, y: a.top - b.top + a.height / 2 };
  }
  function splash(host, x, y, big) {
    var s = layer(host, "sp-splat" + (big ? " big" : ""), SPLAT, x, y);
    snd("splat"); K.haptic("hit");
    for (var i = 0; i < (reduced ? 0 : big ? 9 : 5); i++) (function () {
      var d = layer(host, "sp-dot", "", x, y), a = rnd(0, Math.PI * 2), r = rnd(24, big ? 78 : 46);
      pop(d, [{ transform: "translate(0,0) scale(1)", opacity: 1 }, { transform: "translate(" + Math.cos(a) * r + "px," + (Math.sin(a) * r + 14) + "px) scale(.3)", opacity: 0 }], rnd(380, 640), { fill: "forwards" })
        .then(function () { d.remove(); });
    })();
    pop(s, [{ transform: "scale(.2)", opacity: 1 }, { transform: "scale(1.15)", opacity: 1, offset: .25 }, { transform: "scale(1)", opacity: 1, offset: .7 }, { transform: "scale(1)", opacity: 0 }], 1250, { fill: "forwards" })
      .then(function () { setTimeout(function () { s.remove(); }, reduced ? 500 : 0); });
  }
  /* A drop thrown from `a` to `b` in an arc of height `h`. */
  function fly(host, a, b, size, h, ms) {
    var el = layer(host, "sp-blob", BLOB, a.x, a.y), frames = [], n = 14;
    el.style.setProperty("--z", size);
    for (var i = 0; i <= n; i++) {
      var t = i / n, x = (b.x - a.x) * t, y = (b.y - a.y) * t - Math.sin(Math.PI * t) * h;
      frames.push({ transform: "translate(" + x + "px," + y + "px) rotate(" + Math.round(t * 300) + "deg) scale(" + (0.8 + Math.sin(Math.PI * t) * 0.35) + ")" });
    }
    return pop(el, frames, ms, { easing: "linear", fill: "forwards" }).then(function () { el.remove(); });
  }
  function say(host, text, cls) {
    var old = host.querySelector(".sp-say"); if (old) old.remove();
    var el = document.createElement("span"); el.className = "sp-say " + (cls || ""); el.textContent = text; host.appendChild(el);
    setTimeout(function () { el.remove(); }, 3200);
  }

  // ───────────────────────── lobby ─────────────────────────
  var META = null;   // games, emotes and names: the same for everyone, kept after the first visit
  function meta() { return META ? Promise.resolve(META) : K.api.get("spit/").then(function (d) { META = d; return d; }); }
  function gameOf(id) { return META.games.filter(function (g) { return g.id === id; })[0] || META.games[0]; }

  function howHtml(g) {
    return '<div class="grab"></div><div class="pad sp-how"><div class="ttl">' + K.esc(g.title) + "</div><ol>" +
      g.how.map(function (l) { return "<li>" + K.esc(l) + "</li>"; }).join("") + "</ol><p>" + K.ic("clock") + " " + K.esc(META.timing) + "</p>" +
      '<button class="btn primary block" data-close>فهمیدم</button></div>';
  }
  function open(d) { K.go("spit_match", { id: d.match.id }); }

  function duelArt() {
    return '<div class="sp-hero-art">' + kaiju("water", "spit", "a") + '<i class="sp-loop">' + BLOB + "</i>" + kaiju("fire", "scared", "b") + "</div>";
  }
  function gameArt(id) {
    if (id === "far") return '<div class="sp-thumb far">' + kaiju("electric", "puff", "big") + '<span class="sp-tg">' + TARGET[5] + "</span></div>";
    var cells = ""; for (var i = 0; i < 8; i++) cells += "<i" + (i === 2 || i === 5 ? ' class="w"' : "") + "></i>";
    return '<div class="sp-thumb hide"><div class="cells">' + cells + "</div>" + kaiju("earth", "scared") + "</div>";
  }

  K.screen("spit", {
    title: "تف‌بازی", tab: "battle", skeleton: "detail",
    render: function (root, params, ctx) {
      return K.api.get("spit/").then(function (d) {
        META = d;
        var r = d.record;
        root.className = "sp";
        root.innerHTML = '<div class="sp-hero">' + duelArt() + "<h1>تف‌بازی</h1><p>قدرت هیولا هیچ اثری نداره؛ فقط فکر!</p></div>" +
          (d.live ? '<button class="btn primary lg block sp-live" data-act="live">' + K.ic("play") + "بازیت هنوز ادامه داره. برگرد!</button>" : "") +
          '<div class="sp-info"><span>' + K.ic("trophy") + "برد " + K.n(r.wins) + "</span><span>" + K.ic("drop") + "باخت " + K.n(r.losses) + "</span>" +
          '<span class="' + (d.prize_taken ? "off" : "on") + '">' + K.ic(d.prize_taken ? "check" : "gift") + (d.prize_taken ? "جایزه‌ی امروز رو گرفتی" : "اولین برد امروز جایزه داره") + "</span></div>" +
          d.games.map(function (g) {
            return '<article class="sp-card ' + g.id + '">' + gameArt(g.id) + '<div class="sp-card-b"><h2 class="sp-t">' + K.esc(g.title) + "</h2><p>" + K.esc(g.tag) + "</p></div>" +
              '<div class="sp-card-f"><button class="btn primary" data-act="play" data-id="' + g.id + '">' + K.ic("play") + "بازی</button>" +
              '<button class="btn" data-act="how" data-id="' + g.id + '">' + K.ic("info") + "چطوریه؟</button></div></article>";
          }).join("") +
          '<div class="callout mt">' + K.ic("users") + "<span>توی گروه هم می‌شه: روی پیام حریفت ریپلای کن و بنویس «تف‌بازی». جایزه فقط مال برد جلوی بازیکن واقعیه.</span></div>";
        K.on(root, "live", function () { K.go("spit_match", { id: d.live }); });
        K.on(root, "how", function (el) { K.sheet(howHtml(gameOf(el.dataset.id))); });
        K.on(root, "play", function (el) { choose(gameOf(el.dataset.id)); });
        if (params.code) { var code = params.code; params.code = null; setTimeout(function () { if (ctx.alive()) invited(code); }, 350); }
      });
    }
  });

  function choose(g) {
    function opt(act, icon, title, text) {
      return '<button class="sp-opt" data-act="' + act + '"><span>' + K.ic(icon) + "</span><b>" + title + "</b><small>" + text + "</small></button>";
    }
    var box = K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">' + K.esc(g.title) + '</div><div class="sp-opts">' +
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

  // ───────────────────────── targets of «تف دوربرد» ─────────────────────────
  var TARGET = ["",
    '<svg viewBox="0 0 80 80"><path d="M24 16h32v50q-16 6-32 0z" fill="#d8524a"/><ellipse cx="40" cy="16" rx="16" ry="5" fill="#c9d2df"/><ellipse cx="40" cy="16" rx="11" ry="3" fill="#8d99ab"/><path d="M24 32q16 6 32 0v16q-16 6-32 0z" fill="#fff2d8"/><circle cx="40" cy="42" r="5" fill="#d8524a"/></svg>',
    '<svg viewBox="0 0 80 80"><path d="M20 26h40l-4 44H24z" fill="#5d8a68"/><path d="M30 34l2 30M40 34v30M50 34l-2 30" stroke="#3f6449" stroke-width="3" stroke-linecap="round"/><rect x="15" y="17" width="50" height="10" rx="4" fill="#7fb08b"/><path d="M33 17v-5h14v5" stroke="#7fb08b" stroke-width="4" fill="none"/></svg>',
    '<svg viewBox="0 0 80 80"><path d="M16 50c0-22 10-34 24-34s24 12 24 34z" fill="#3f5fa8"/><path d="M10 48h60q4 10-6 12H16q-10-2-6-12z" fill="#2a4075"/><path d="m40 24 3 7 8 .5-6 5 2 8-7-4.500-7 4.500 2-8-6-5 8-.5z" fill="#ffd25a"/></svg>',
    '<svg viewBox="0 0 80 80"><rect x="18" y="62" width="44" height="12" rx="3" fill="#727d8e"/><path d="M27 62c0-12 3-16 6-18-8-4-9-14-7-22l7 5 7-9 7 9 7-5c2 8 1 18-7 22 3 2 6 6 6 18z" fill="#a9b4c4"/><circle cx="34" cy="33" r="3" fill="#4d5868"/><circle cx="46" cy="33" r="3" fill="#4d5868"/><path d="M35 41q5-3 10 0" stroke="#4d5868" stroke-width="2.500" fill="none" stroke-linecap="round"/></svg>',
    '<svg viewBox="0 0 80 80"><ellipse cx="40" cy="70" rx="33" ry="6" fill="#c9d2df"/><path d="M14 44h52v22q-26 8-52 0z" fill="#f29ac0"/><path d="M24 28h32v18H24z" fill="#ffd9e8"/><path d="M14 46q6 9 10 0 5 9 11 0 5 9 10 0 5 9 11 0 5 7 10 0v-4H14zM24 30q4 6 8 0 4 6 8 0 4 6 8 0 4 6 8 0v-3H24z" fill="#fff"/><path d="M40 27V16" stroke="#5cc8ff" stroke-width="4"/><path d="M40 4c4 5 5 11 0 12-5-1-4-7 0-12z" fill="#ffb02e"/></svg>',
    '<svg viewBox="0 0 80 80"><path d="M6 30h68v6c0 14-6 21-16 21-9 0-14-7-15-16h-6c-1 9-6 16-15 16C12 57 6 50 6 36z" fill="#181c28"/><path d="M14 36h18c0 9-4 14-9 14s-9-5-9-14zM48 36h18c0 9-4 14-9 14s-9-5-9-14z" fill="#5a3fb8"/><path d="m18 40 7-4M52 40l7-4" stroke="#fff" stroke-opacity=".75" stroke-width="3" stroke-linecap="round"/></svg>',
    '<svg viewBox="0 0 80 80"><path d="m10 24 14 14 16-24 16 24 14-14-6 38H16z" fill="#ffc53d"/><path d="M15 56h50l-1 10H16z" fill="#e29a1c"/><circle cx="10" cy="22" r="5" fill="#ff5470"/><circle cx="40" cy="12" r="6" fill="#3ad6ff"/><circle cx="70" cy="22" r="5" fill="#ff5470"/><circle cx="28" cy="61" r="3" fill="#fff3c4"/><circle cx="40" cy="61" r="3" fill="#fff3c4"/><circle cx="52" cy="61" r="3" fill="#fff3c4"/></svg>'];

  // ───────────────────────── the match ─────────────────────────
  K.screen("spit_match", {
    title: "تف‌بازی", tab: "battle", skeleton: "detail",
    render: function (root, params, ctx) {
      var path = "spit/match/" + params.id + "/";
      var S = null, G = null, shown = 0, playing = false, queued = null, polling = false, sending = false;
      var until = 0, choice = {}, choiceFor = 0, heard = [0, 0], started = Date.now(), endedAt = 0, finaleDone = false, tab = "foe", warned = 0, acts = 0;

      function me() { return S.me == null ? 0 : S.me; }
      function foe() { return 1 - me(); }
      function q(sel) { return root.querySelector(sel); }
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
        endedAt = 1;
        root.innerHTML = K.state("drop", "این بازی بسته شد", text, '<button class="btn primary mt" data-act="home">برگشت به تف‌بازی</button>');
      }

      /* A new answer from the server. While a round is being played it waits its turn. */
      function take(m) {
        if (playing) { queued = m; return; }
        // an answer that left the server before one we already have (a slow poll) is dropped
        if (S && m.id === S.id && (m.rev || 0) < (S.rev || 0)) return;
        var was = S; S = m; G = gameOf(m.game);
        if (m.next && m.next !== m.id) { K.replace("spit_match", { id: m.next }); return; }
        until = m.left == null ? 0 : Date.now() + m.left * 1000;
        if (m.status === "queue" || m.status === "invite") return waiting();
        if (m.status === "off") return gone(m.why === "late" ? "وقتش تموم شد و کسی نیومد." : "خودت رفتی سراغ یه بازی دیگه یا بازی لغو شد.");
        ctx.setTitle(G.title);
        var log = m.view.log;
        if (!was || !was.view || !q(".sp-match")) {          // first time here: rounds already played are not replayed
          if (!was || m.status === "done") shown = log.length;
          if (was && !was.view) { K.haptic("ok"); snd("yay"); }
          build();
        }
        if (m.status === "done" && !endedAt) endedAt = Date.now();
        listen();
        if (log.length > shown) {
          var row = log[log.length - 1]; shown = log.length;
          playing = true;
          Promise.resolve().then(function () { return (m.game === "hide" ? playHide : playFar)(row); })
            .catch(function (e) { console.error(e); }).then(function () {
              playing = false;
              if (!ctx.alive()) return;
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
        root.className = "sp";
        root.innerHTML = '<div class="sp-wait"><div class="sp-wait-art">' + kaiju((K.me && K.me.active && K.me.active.element) || "water", "think") +
          '<span class="sp-tg">' + TARGET[1] + "</span></div><h2 class=\"sp-t\">" + (link ? "منتظر رفیقت…" : "دارم دنبال حریف می‌گردم…") + '</h2><p id="sp-hint">' +
          (link ? "لینک رو براش بفرست. تا 15 دقیقه بازه و وقتی بیاد، ربات هم خبرت می‌کنه." : "هیولات داره آب دهنش رو جمع می‌کنه.") + "</p>" +
          (link && links[S.id] ? '<button class="btn primary lg block" data-act="send">' + K.ic("send") + "فرستادن لینک</button>" : "") +
          '<button class="btn block mt" data-act="solo">' + K.ic("flask") + "بی‌خیال، تمرین کنیم</button>" +
          '<button class="btn ghost block mt" data-act="cancel">لغو</button></div>';
      }
      var HINTS = ["هیولات داره آب دهنش رو جمع می‌کنه.", "یه قلپ آب هم خورد.", "داره روی قوطی تمرین می‌کنه.", "قوطی دیگه خیسه. کاش حریف زودتر بیاد!"];
      function hint() {
        if (S.status !== "queue") return;
        var el = q("#sp-hint"), k = q(".sp-wait .kj"), n = Math.floor((Date.now() - started) / 5000);
        if (el) el.textContent = n >= 6 ? "الان کسی منتظر بازی نیست. می‌تونی تمرین کنی یا یه رفیق رو دعوت کنی." : HINTS[Math.min(n, HINTS.length - 1)];
        if (k && n && n % 2 === 0 && k.dataset.n !== String(n)) {
          k.dataset.n = n;
          var host = q(".sp-wait-art"), from = centre(k, host), to = centre(q(".sp-wait .sp-tg"), host);
          puff(k, 0.8); mood(k, "puff"); snd("puff", 4);
          wait(700).then(function () { if (!ctx.alive() || !k.isConnected) return; mood(k, "spit"); puff(k, 0); snd("ptoo"); return fly(host, from, to, 0.8, 46, 560); })
            .then(function () { if (!ctx.alive() || !k.isConnected) return; splash(host, to.x, to.y); shake(q(".sp-wait .sp-tg")); mood(k, "laugh"); return wait(1200); })
            .then(function () { mood(k, "think"); });
        }
      }

      // ── the parts both games share ──
      function build() {
        root.className = "sp sp-match-root";
        root.innerHTML = '<div class="sp-match ' + S.game + '">' +
          '<div class="sp-bar"><span class="sp-round" id="sp-round"></span><span class="sp-clock" id="sp-clock"></span>' +
          '<button class="iconbtn" data-act="how" aria-label="راهنما">' + K.ic("info") + '</button><button class="iconbtn" data-act="quit" id="sp-quit" aria-label="ول کردن">' + K.ic("flag") + "</button></div>" +
          (S.game === "hide" ? hideShell() : farShell()) +
          '<div class="sp-news" id="sp-news" role="status" aria-live="polite"></div><div class="sp-ctl" id="sp-ctl"></div></div>';
        choice = {}; choiceFor = 0;
      }
      function draw() {
        var v = S.view, over = S.status === "done";
        q("#sp-round").innerHTML = over ? "پایان" : "دور " + K.n(S.round) + " از " + K.n(v.rounds);
        q("#sp-quit").hidden = over || S.solo;
        if (choiceFor !== S.round) { choiceFor = S.round; choice = {}; warned = 0; if (!over && v.mine) adopt(); }
        if (S.game === "hide") drawHide(); else drawFar();
        news();
        if (over) drawEnd(); else drawControls();
        tick();
      }
      /* Start from what the server already holds (a choice half-made in the group). */
      function adopt() {
        var p = v().mine.pick;
        if (S.game === "hide") { choice = { to: p.to != null ? p.to : v().mine.fresh ? null : v().mine.pos, shot: p.shot, lie: p.lie }; tab = choice.to == null || p.to == null ? "me" : "foe"; }
        else choice = { n: p.n, wind: p.wind };
      }
      function v() { return S.view; }
      function locked() { return S.status !== "live" || playing || sending || S.ready[me()]; }
      function news() {
        var log = S.view.log, el = q("#sp-news"), row = log[log.length - 1];
        el.innerHTML = row ? row.say.map(function (t) { return "<p>" + K.esc(t) + "</p>"; }).join("")
          : "<p>" + (S.game === "hide" ? "اول مخفیانه قایم شو، بعد به زمین حریفت تف کن." : "یه زور انتخاب کن. حریفت تا آخر دور نمی‌بیندش.") + "</p>";
      }
      function tick() {
        var el = q("#sp-clock"); if (!el) return;
        if (S.status !== "live" || !until) { el.innerHTML = S.solo && S.status === "live" ? "تمرین" : ""; return; }
        var left = Math.max(0, Math.ceil((until - Date.now()) / 1000));
        el.innerHTML = K.ic("clock") + K.n(left); el.classList.toggle("hot", left <= 10);
        if (left <= 10 && left > 0 && warned !== left && !S.ready[me()] && !playing) { warned = left; snd("drip"); if (left === 10) { var k = q(".kj.me"); if (k) mood(k, "scared"); } }
        if (!left) poll();
      }
      function listen() {
        (S.emotes || []).forEach(function (e, i) {
          if (!e || e[1] <= heard[i]) return;
          var first = !heard[i] && K.now() - e[1] > 8; heard[i] = e[1];
          if (first || i === S.me) return;   // (mine was shown when I sent it; an old one isn't news)
          talk(i, e[0]);
        });
      }
      function talk(i, key) {
        var host = q('.sp-who[data-side="' + i + '"]'), text = META.emotes[key]; if (!host || !text) return;
        say(host, text); snd(key === "laugh" ? "giggle" : "blab");
        pop(host.querySelector(".kj"), [{ transform: "scale(1)" }, { transform: "scale(1.18) rotate(-6deg)" }, { transform: "scale(1.1) rotate(6deg)" }, { transform: "scale(1)" }], 520);
      }
      function confirmBtn(ok, label, why) {
        var done = S.ready[me()];
        return '<div class="sp-go"><button class="btn primary lg" data-act="fire"' + (ok && !done && !sending ? "" : " disabled") + ">" +
          (done ? K.ic("check") + "ثبت شد" : K.ic("drop", "f") + label) + "</button>" + (S.solo ? "" : '<button class="btn sp-talk" data-act="talk" aria-label="حرف زدن">' + K.ic("bubble") + "</button>") + "</div>" +
          '<p class="sp-why">' + (done ? "منتظر " + K.esc(S.who[foe()].name) + " هستیم…" : S.ready[foe()] ? "حریفت انتخابش رو کرده. منتظر توئه!" : why || "") + "</p>";
      }
      function drawControls() { q("#sp-ctl").innerHTML = S.game === "hide" ? hideControls() : farControls(); }
      function who(i, extra) {
        var w = S.who[i], mine = i === S.me;
        return '<div class="sp-who ' + (mine ? "mine" : "foe") + '" data-side="' + i + '">' + kaiju(w.el, "idle", mine ? "me" : "foe") +
          '<b class="cut">' + K.esc(w.name) + '</b><small class="cut">' + (mine ? "تو" : K.esc(w.lab)) + "</small>" + (extra || "") + "</div>";
      }

      // ── «قایم‌باشک تفی» ──
      function hideShell() {
        return '<div class="sp-tabs">' + tabCard(me()) + tabCard(foe()) + "</div>" +
          '<div class="sp-field" id="sp-field"><div class="sp-cells" id="sp-cells"></div></div>';
        function tabCard(i) { return '<button class="sp-tab" data-act="tab" data-tab="' + (i === S.me ? "me" : "foe") + '">' + who(i, '<span class="sp-hearts" data-hearts="' + i + '"></span>') + "</button>"; }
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
      var DECO = ['<path d="M8 33q2-12 8-12 2-7 8-6 7-1 8 7 7 2 5 11z" fill="#2f7d4b"/><path d="M13 31q2-7 6-7M24 30q1-8 5-9" stroke="#4da869" stroke-width="2" fill="none" stroke-linecap="round"/>',
        '<path d="M8 33c0-9 5-14 12-14s13 5 13 14z" fill="#67738a"/><path d="M14 27q2-4 6-4" stroke="#8f9bb1" stroke-width="2.500" fill="none" stroke-linecap="round"/>',
        '<path d="M12 33V17q8-5 16 0v16q-8 4-16 0z" fill="#9a683c"/><path d="M12 22q8 4 16 0M12 28q8 4 16 0" stroke="#6d4726" stroke-width="2.500" fill="none"/>',
        '<path d="M18 33h5V23h-5z" fill="#eadfc8"/><path d="M8 24c0-8 5-12 12-12s13 4 13 12z" fill="#e0555f"/><circle cx="16" cy="19" r="2.500" fill="#fff"/><circle cx="25" cy="18" r="2" fill="#fff"/>'];
      function fieldHtml(i, log, opts) {
        var side = S.view.sides[i], mine = i === S.me, c = clues(i, log), wet = opts.wet || side.wet, out = "", last = log.length;
        for (var n = 0; n < S.view.size * S.view.size; n++) {
          var isWet = wet.indexOf(n) >= 0, clue = c[n], ok = opts.ok && opts.ok.indexOf(n) >= 0, cls = "sp-cell";
          if (isWet) cls += " wet";
          if (ok) cls += " ok";
          if (opts.aim === n) cls += " aim";
          out += '<button class="' + cls + '" data-cell="' + n + '" data-act="cell"' + (opts.act && (ok || !opts.ok) ? "" : " disabled") + ' aria-label="خونه‌ی ' + (n + 1) + '">' +
            '<svg class="deco" viewBox="0 0 40 40" aria-hidden="true">' + DECO[(n * 7 + i * 3 + (n >> 2)) % DECO.length] + "</svg>" +
            (isWet ? '<i class="pud"></i>' : "") +
            (clue ? '<b class="clue' + (last - clue.r >= 3 ? " old" : "") + '"><em>' + clue.n + "</em><small>قدم</small></b>" : "") +
            (ok && mine ? '<i class="foot">' + K.ic("steps") + "</i>" : "") +
            (opts.aim === n ? '<i class="cross">' + K.ic("target") + "</i>" : "") + "</button>";
        }
        return out;
      }
      function sitAt(cell, m, cls) {
        var host = q("#sp-field"), box = q('#sp-cells [data-cell="' + cell + '"]'); if (!box) return null;
        var old = host.querySelector(".sp-sit"), p = centre(box, host), el = old;
        if (!el) { el = document.createElement("i"); el.className = "sp-sit"; host.appendChild(el); }
        el.innerHTML = kaiju(S.who[cls === "foe" ? foe() : me()].el, m, cls);
        el.style.width = box.offsetWidth * 0.94 + "px"; el.style.left = p.x + "px"; el.style.top = p.y + "px";
        return el.firstChild;
      }
      function hideTab(name) {
        Array.prototype.forEach.call(root.querySelectorAll(".sp-tab"), function (b) { b.classList.toggle("on", b.dataset.tab === name); });
      }
      function drawHide() {
        var view = S.view, over = S.status === "done", mineOn = tab === "me", i = mineOn ? me() : foe(), can = !locked();
        root.querySelector(".sp-match").dataset.tab = tab; hideTab(tab);
        [0, 1].forEach(function (k) {
          var h = "", el = q('[data-hearts="' + k + '"]'); for (var n = 0; n < view.hearts; n++) h += K.ic("heart", "f" + (n < view.sides[k].hp ? " on" : ""));
          el.innerHTML = h;
          var sk = q('.sp-who[data-side="' + k + '"] .kj');
          if (!over) mood(sk, S.ready[k] ? "laugh" : "idle");
          sk.classList.toggle("liar", k === S.me && !!choice.lie && !over);
        });
        var sit = q("#sp-field .sp-sit"); if (sit) sit.remove();
        q("#sp-cells").innerHTML = fieldHtml(i, view.log, over ? { act: false } : mineOn
          ? { act: can, ok: view.mine.spots } : { act: can, aim: choice.shot });
        if (over) {
          var lastRow = view.log[view.log.length - 1];
          if (lastRow && lastRow.at) place(lastRow.at[i], S.end.winner === i ? "laugh" : view.sides[i].hp ? "sad" : "wet", mineOn ? "me" : "foe");
        } else if (mineOn && choice.to != null) {
          var k = place(choice.to, "idle", "me"); if (k) k.classList.toggle("liar", !!choice.lie);
        }
        function place(cell, m, cls) { if (cell == null) return null; if (!q("#sp-field").offsetWidth) { K.after(60, function () { if (ctx.alive() && !playing) drawHide(); }); return null; } return sitAt(cell, m, cls); }
      }
      function hideControls() {
        var m = S.view.mine, can = !locked(), fresh = m.pos == null;
        var step = '<div class="sp-steps"><button data-act="tab" data-tab="me" class="' + (tab === "me" ? "on" : "") + (choice.to != null ? " done" : "") + '">' + K.ic(choice.to != null ? "check" : "steps") +
          (fresh ? "کجا قایم می‌شی؟" : "می‌ری یا می‌مونی؟") + '</button><button data-act="tab" data-tab="foe" class="' + (tab === "foe" ? "on" : "") + (choice.shot != null ? " done" : "") + '">' +
          K.ic(choice.shot != null ? "check" : "target") + "کجا تف می‌کنی؟</button></div>";
        var trick = '<button class="sp-trick' + (choice.lie ? " on" : "") + '" data-act="lie"' + (m.lie && can ? "" : " disabled") + ">" + K.ic("nose") +
          "<span><b>" + (m.lie ? "دروغ" : "دروغت خرج شده") + "</b><small>" + (m.lie ? "عددی که حریف می‌بینه یکی غلط می‌شه (یه بار)" : "دماغت هم برگشت سر جاش") + "</small></span><i></i></button>";
        return step + trick + confirmBtn(choice.to != null && choice.shot != null, "تف کن!",
          choice.to == null ? (fresh ? "روی زمین خودت یه خونه‌ی خشک انتخاب کن." : "") : choice.shot == null ? "روی زمین حریفت یه خونه رو نشونه بگیر." : "مطمئنی؟ پس تف کن!");
      }
      /* One round: my spit on the rival's field, then theirs on mine. */
      function playHide(row) {
        var view = S.view, before = view.log.slice(0, -1), order = [me(), foe()];
        q("#sp-ctl").innerHTML = ""; q("#sp-news").innerHTML = "";
        return order.reduce(function (p, shooter) { return p.then(function () { if (ctx.alive()) return oneShot(shooter); }); }, Promise.resolve());

        function oneShot(shooter) {
          var victim = 1 - shooter, s = row.s[shooter], mineField = victim === S.me, host = q("#sp-field");
          tab = mineField ? "me" : "foe"; hideTab(tab); root.querySelector(".sp-match").dataset.tab = tab;
          var sit = host.querySelector(".sp-sit"); if (sit) sit.remove();
          q("#sp-cells").innerHTML = fieldHtml(victim, before, { act: false, wet: wetBefore(victim, before) });
          var shooterK = q('.sp-who[data-side="' + shooter + '"] .kj'), victimK = q('.sp-who[data-side="' + victim + '"] .kj');
          var at = row.at ? row.at[victim] : mineField ? row.mine : s.hit ? s.shot : null;
          var k = mineField && at != null ? sitAt(at, s.shot == null ? "idle" : "scared", "me") : null;
          if (s.shot == null) {
            mood(shooterK, "think");
            return wait(250).then(function () { line(shooter); return wait(1500); });
          }
          mood(shooterK, "puff"); puff(shooterK, 0.9); mood(victimK, "scared"); snd("puff", 5);
          var cell = q('#sp-cells [data-cell="' + s.shot + '"]');
          return wait(850).then(function () {
            mood(shooterK, "spit"); puff(shooterK, 0); snd("ptoo");
            var to = centre(cell, host), from = { x: centre(shooterK, host).x, y: -30 };
            cell.classList.add("target");
            return fly(host, from, to, 1.1, 60, 720).then(function () { return to; });
          }).then(function (to) {
            if (!ctx.alive()) return;
            cell.classList.remove("target");
            splash(host, to.x, to.y, !!s.hit);
            line(shooter);
            if (s.hit) {
              if (!k) k = sitAt(s.shot, "wet", "foe"); else mood(k, "wet");
              if (k) pop(k, [{ transform: "translateY(30%) scale(.5)" }, { transform: "translateY(-30%) scale(1.25)", offset: .5 }, { transform: "none" }], 520);
              mood(victimK, "wet"); mood(shooterK, "laugh"); shake(host); K.haptic(victim === S.me ? "err" : "ok");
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
              mood(k, gap <= 1 ? "scared" : "laugh"); say(k.parentNode, gap <= 1 ? "هوووف، نزدیک بود!" : "من اینجام، نه اونجا!", "up");
              if (gap > 1) snd("giggle");
            }
            mood(victimK, s.ans === 1 ? "scared" : "laugh"); mood(shooterK, s.ans === 1 ? "think" : "sad");
            return wait(1900);
          });
        }
        function line(shooter) { var t = row.say[shooter]; if (t) q("#sp-news").insertAdjacentHTML("beforeend", "<p>" + K.esc(t) + "</p>"); }
        /* the wet cells as they were when this round's spits flew (a spit stays wet for 2 rounds) */
        function wetBefore(i, log) {
          return log.slice(-2).map(function (r) { return r.s[1 - i].shot; }).filter(function (c) { return c != null; });
        }
      }

      // ── «تف دوربرد» ──
      function farShell() {
        return '<div class="sp-stage" id="sp-stage"><div class="sp-sky"><i></i><i></i></div><div class="sp-gust" aria-hidden="true"><i></i><i></i><i></i><i></i></div>' +
          who(foe(), '<span class="sp-pts" data-pts="' + foe() + '"></span>') +
          '<div class="sp-mid"><span class="sp-pot" id="sp-pot"></span><span class="sp-tg" id="sp-tg"></span><b id="sp-tn"></b></div>' +
          who(me(), '<span class="sp-pts" data-pts="' + me() + '"></span>') + "</div>" +
          '<div class="sp-left" id="sp-left"></div>';
      }
      function leftHtml(i) {
        var s = S.view.sides[i], out = "";
        for (var n = 1; n <= S.view.top; n++) out += '<i class="' + (s.left.indexOf(n) >= 0 ? "" : "used") + '">' + n + "</i>";
        return '<div><small class="cut">' + (i === S.me ? "تو" : K.esc(S.who[i].name)) + '</small><span class="sp-nums">' + out + '</span><span class="sp-w' + (s.wind ? "" : " used") + '">' + K.ic("wind") + "</span></div>";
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
        q("#sp-left").innerHTML = leftHtml(foe()) + leftHtml(me()) +
          (view.coming.length && !over ? '<p class="sp-why">هدف‌های بعدی (بی‌ترتیب): <span class="num">' + view.coming.join("  ") + "</span></p>" : "");
      }
      function farControls() {
        var m = S.view.mine, can = !locked(), out = '<div class="sp-power">';
        for (var n = 1; n <= S.view.top; n++) {
          var has = m.left.indexOf(n) >= 0;
          out += '<button class="' + (choice.n === n ? "on" : "") + (has ? "" : " used") + '" data-act="power" data-n="' + n + '"' + (has && can ? "" : " disabled") + ' style="--s:' + (0.5 + n * 0.07).toFixed(2) + '" aria-label="زور ' + n + '">' +
            '<i>' + BLOB + '</i><b class="num">' + n + "</b></button>";
        }
        out += '</div><button class="sp-trick' + (choice.wind ? " on" : "") + '" data-act="wind"' + (m.wind && can ? "" : " disabled") + ">" + K.ic("wind") +
          "<span><b>" + (m.wind ? "باد مخالف" : "بادت خرج شده") + "</b><small>" + (m.wind ? "این دور تف ضعیف‌تر می‌بره (یه بار در بازی)" : "دیگه باید خودت فوت کنی") + "</small></span><i></i></button>";
        return out + confirmBtn(!!choice.n, choice.n ? "تف کن! (" + choice.n + ")" : "تف کن!",
          choice.n ? "«" + K.esc(META.spits[choice.n]) + "»" + (choice.wind ? " با باد مخالف. بپا تو صورت خودت برنگرده!" : "") : "یه زور انتخاب کن.");
      }
      function playFar(row) {
        var host = q("#sp-stage"), ks = [0, 1].map(function (i) { return q('.sp-who[data-side="' + i + '"] .kj'); });
        var target = q("#sp-tg"), turned = row.wind[0] !== row.wind[1], top = S.view.top;
        q("#sp-ctl").innerHTML = ""; q("#sp-news").innerHTML = "";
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
          if (row.wind[0] || row.wind[1]) { host.classList.add("gust"); snd("wind"); K.haptic("hit"); return wait(1100); }
        }).then(function () {
          if (!ctx.alive()) return;
          var mid = centre(target, host), from = ks.map(function (k) { var c = centre(k, host); return { x: c.x, y: c.y + k.offsetHeight * 0.12 }; });
          ks.forEach(function (k) { mood(k, "spit"); puff(k, 0); }); snd("ptoo");
          var size = function (n) { return 0.55 + n * 0.1; };
          if (row.w == null) {            // both meet over the target and it rains
            var air = { x: mid.x, y: mid.y - 62 };
            return Promise.all([0, 1].map(function (i) { return fly(host, from[i], air, size(row.n[i]), 46, 760); })).then(function () {
              splash(host, air.x, air.y, true); ks.forEach(function (k) { mood(k, "scared"); });
              for (var d = 0; d < (reduced ? 0 : 12); d++) (function () {
                var drop = layer(host, "sp-dot", "", air.x + rnd(-70, 70), air.y);
                pop(drop, [{ transform: "translateY(0)", opacity: 1 }, { transform: "translateY(120px)", opacity: .2 }], rnd(500, 900), { easing: "ease-in", delay: rnd(0, 300), fill: "both" }).then(function () { drop.remove(); });
              })();
            });
          }
          var win = row.w, lose = 1 - win, short = { x: from[lose].x + (mid.x - from[lose].x) * 0.55, y: mid.y + 34 };
          var first = turned
            ? fly(host, from[lose], { x: from[lose].x + (mid.x - from[lose].x) * 0.6, y: mid.y - 30 }, size(row.n[lose]), 50, 620).then(function () {   // the heavy one turns round…
              return fly(host, { x: from[lose].x + (mid.x - from[lose].x) * 0.6, y: mid.y - 30 }, from[lose], size(row.n[lose]), 26, 560);
            }).then(function () {                                                                                                                     // …and finds its owner
              if (!ctx.alive()) return; splash(host, from[lose].x, from[lose].y, true); mood(ks[lose], "wet"); shake(ks[lose]);
            })
            : fly(host, from[lose], short, size(row.n[lose]), 70, 640).then(function () { if (!ctx.alive()) return; splash(host, short.x, short.y); mood(ks[lose], "sad"); });
          var second = wait(turned ? 350 : 120).then(function () { return fly(host, from[win], mid, size(row.n[win]), 84, 700); }).then(function () {
            if (!ctx.alive()) return;
            splash(host, mid.x, mid.y, true); mood(ks[win], "laugh");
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

      // ── the end ──
      function drawEnd() {
        var e = S.end, won = e.winner === S.me, draw = e.winner == null, lies = e.lies || [];
        q("#sp-news").innerHTML = "";
        var again = S.again || [false, false], i = me(), f = foe();
        q("#sp-ctl").innerHTML = '<div class="sp-end ' + (draw ? "draw" : won ? "won" : "lost") + '"><div class="sp-end-art">' +
          (draw ? kaiju(S.who[i].el, "wet", "me") + kaiju(S.who[f].el, "wet", "foe") : kaiju(S.who[won ? i : f].el, "laugh", "win") + kaiju(S.who[won ? f : i].el, "wet", "lose")) + "</div>" +
          "<h2 class=\"sp-t\">" + (draw ? (S.why === "asleep" ? "بازی لغو شد" : "مساوی!") : S.why === "quit" || S.why === "timeout" ? (won ? "بردی!" : "باختی!") : won ? "خیسش کردی!" : "خیس شدی!") + "</h2><p>" + K.esc(e.say) + "</p>" +
          lies.map(function (l) { return '<p class="sp-lie">' + K.ic("nose") + K.esc(l) + "</p>"; }).join("") +
          (S.game === "hide" && S.view.log.length ? '<p class="sp-why">روی زمین‌ها بزن تا ببینی آخرش هر کی کجا بود.</p>' : "") +
          (S.prize && won ? '<div class="sp-prize">' + K.ic("gift") + "<b>جایزه‌ی اولین برد امروز</b>" + prizeHtml(S.prize) + "</div>" : "") +
          '<div class="sp-go">' + (S.can_again && S.why !== "asleep" ? '<button class="btn primary lg" data-act="again"' + (again[i] ? " disabled" : "") + ">" + K.ic("refresh") + (again[i] ? "منتظر حریف…" : "دوباره") + "</button>" : "") +
          (S.solo ? "" : '<button class="btn sp-talk" data-act="talk" aria-label="حرف زدن">' + K.ic("bubble") + "</button>") + '<button class="btn lg" data-act="home">بازی دیگه</button></div>' +
          (again[f] && !again[i] ? '<p class="sp-why hot">حریفت می‌خواد دوباره بازی کنه!</p>' : "") + "</div>";
        if (finaleDone) return;
        finaleDone = true;
        if (Date.now() - started < 1500) return;   // the match was already over when it was opened
        K.sfx(draw ? "coin" : won ? "win" : "lose"); setTimeout(function () { snd(draw ? "boing" : won ? "yay" : "sad"); }, 500);
        K.haptic(won ? "ok" : "hit"); K.invalidate("spit/");
        setTimeout(function () { var el = q(".sp-end"); if (el && ctx.alive()) el.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" }); }, 250);
      }
      function prizeHtml(p) {
        if (p.kind === "speedup") return '<span class="t-accent b">' + K.ic("clock") + "کارت سرعت 30 دقیقه‌ای</span>";
        var o = {}; o[p.kind] = p.n; return "<span>" + K.amounts(o) + "</span>";
      }

      // ── taps ──
      K.on(root, "home", function () { K.replace("spit"); });
      K.on(root, "how", function () { K.sheet(howHtml(G)); });
      K.on(root, "send", function () { sendLink(S.id); });
      K.on(root, "cancel", function (el) { K.api.post("spit/leave/", { id: S.id }, el).then(function () { K.replace("spit"); }, function () {}); });
      K.on(root, "solo", function (el) { K.api.post("spit/solo/", { game: S.game }, el).then(function (d) { K.replace("spit_match", { id: d.match.id }); }, function () {}); });
      K.on(root, "quit", function () {
        K.confirm({ title: "بازی رو ول می‌کنی؟", text: "حریفت برنده می‌شه.", ok: "آره، ول می‌کنم", cancel: "می‌مونم", danger: true, icon: "flag" }).then(function (yes) {
          if (yes && ctx.alive() && S.status === "live") act("leave", { id: S.id });
        });
      });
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
      K.on(root, "tab", function (el) {
        if (playing || S.game !== "hide") return;
        tab = el.dataset.tab; K.haptic(); drawHide(); if (S.status === "live") drawControls();
      });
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
      });
      K.on(root, "lie", function () {
        if (locked() || !S.view.mine.lie) return;
        choice.lie = !choice.lie; if (choice.lie) snd("nose"); K.haptic(); drawHide(); drawControls();
      });
      K.on(root, "power", function (el) {
        if (locked()) return;
        var n = Number(el.dataset.n); choice.n = choice.n === n ? null : n;
        if (choice.n) snd("puff", n); K.haptic(); drawFar(); drawControls();
        if (choice.n === S.view.top) say(q('.sp-who[data-side="' + me() + '"]'), "دارم می‌ترکم!");
      });
      K.on(root, "wind", function () {
        if (locked() || !S.view.mine.wind) return;
        choice.wind = !choice.wind; if (choice.wind) snd("wind"); K.haptic(); drawFar(); drawControls();
      });
      K.on(root, "fire", function () {
        if (locked()) return;
        var body = { id: S.id, round: S.round };
        if (S.game === "hide") { body.to = choice.to; body.shot = choice.shot; body.lie = !!choice.lie; }
        else { body.n = choice.n; body.wind = !!choice.wind; }
        act("pick", body);
      });
      /* Send an action; polls that were already on their way are ignored until its answer is in. */
      function act(name, body) {
        sending = true; acts++; if (S.status === "live") drawControls();
        K.api.post("spit/" + name + "/", body).then(function (d) { sending = false; if (ctx.alive()) take(d.match); },
          function () { sending = false; if (ctx.alive()) { drawControls(); poll(); } });
      }

      return meta().then(fetchNow).then(function (d) {
        take(d.match);
        K.every(POLL, function () { if (!S || S.solo) return; if (endedAt && (Date.now() - endedAt) % POLL_AFTER > POLL) return; poll(); });
        K.every(500, function () { if (ctx.alive() && S && S.view && !playing) tick(); });
        K.after(50, function () { if (ctx.alive() && S && S.view && S.game === "hide" && !playing) drawHide(); });
      }, function (err) {
        if (err.status !== 400) throw err;
        gone(err.message);
      });
    }
  });
})(window.K);
