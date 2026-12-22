/* The pictures and effects of «تف‌بازی» (76_spit.js): the cartoon kaiju, gadgets, targets, boxes,
   the three scenes, and one small canvas engine for water, rain and confetti.

   Flat fills only (shade and light are half-see-through shapes): iPhone webviews don't always draw
   SVG gradients by id. Scenery is still; the canvas only runs while something is flying. */
(function (K) {
  "use strict";
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function rnd(a, b) { return a + Math.random() * (b - a); }
  var INK = "#161b2e";

  /* The sticker look: the same shapes once more behind the picture, grown and dark = one even outline. */
  function ink(art, w) {
    w = w || 6;
    return '<g fill="' + INK + '" stroke="' + INK + '" stroke-width="' + w + '" stroke-linejoin="round" stroke-linecap="round">' +
      art.replace(/ (?:stroke|stroke-opacity|fill-opacity|opacity|fill)="([^"]*)"/g, function (all, v) { return all.indexOf(" fill=") === 0 && v === "none" ? all : ""; })
        .replace(/stroke-width="([\d.]+)"/g, function (_, n) { return 'stroke-width="' + (Number(n) + w) + '"'; }) + "</g>" + art;
  }
  function pic(size, art, w) { return '<svg viewBox="0 0 ' + size + " " + size + '" aria-hidden="true">' + ink(art, w) + "</svg>"; }

  // ───────────────────────── the cartoon kaiju ─────────────────────────
  /* One drawing with every face in it; the data-mood attribute shows one of them (75_spit_art.css):
     idle · puff · spit · wet · laugh · sad · scared · think. `--puff` (0–1) blows up the cheeks and
     the class `liar` grows the nose. Each element has its own crest, ears, tail and forehead mark. */
  var LOOK = {
    fire: {
      back: '<path class="c3 o" d="M38 34C30 22 42 15 40 2c12 6 11 14 17 19C61 13 66 8 73 4c-3 11 13 15 9 30z"/><path d="M48 32c-4-9 4-12 5-19 5 5 5 10 9 13 2-3 4-4 6-5-1 5 2 8 0 11z" fill="#ffd76a"/>' +
        '<path class="c1 o" d="M27 47c-10-4-14-14-11-25 4 6 14 7 18 15zM93 47c10-4 14-14 11-25-4 6-14 7-18 15z"/><path class="c3" d="M27 41c-5-3-7-8-7-13 3 3 8 5 10 9zM93 41c5-3 7-8 7-13-3 3-8 5-10 9z"/>',
      tail: '<path class="c3 o" d="M111 86c-9-5-4-13-5-21 9 4 15 11 12 18-1 3-4 5-7 3z"/><path d="M112 83c-3-3-2-6-1-10 3 3 5 6 3 9z" fill="#ffd76a"/>',
      mark: '<path class="c2" d="M60 37c-5-4-2-8-2-12 5 2 8 6 7 9 0 2-3 4-5 3z"/>'
    },
    water: {
      back: '<path class="c3 o" d="M60 0c12 5 18 16 16 32H44C42 16 48 5 60 0z"/><path d="M60 8v21M52 14l3 15M68 14l-3 15" stroke="#fff" stroke-opacity=".55" stroke-width="2.400" stroke-linecap="round"/>' +
        '<path class="c3 o" d="M28 60C16 62 6 54 3 41c5 1 7-1 8-6 9 1 17 5 20 13zM92 60c12 2 22-6 25-19-5 1-7-1-8-6-9 1-17 5-20 13z"/><path d="M27 54 12 44M28 49 16 39M93 54l15-10M92 49l12-10" stroke="#fff" stroke-opacity=".5" stroke-width="2.200" stroke-linecap="round"/>',
      tail: '<path class="c3 o" d="M108 87c-7-8-5-17 4-24 1 5 3 7 8 8-1 9-5 15-12 16z"/>',
      mark: '<circle class="c4" cx="53" cy="31" r="2.600"/><circle class="c4" cx="60" cy="28" r="3.200"/><circle class="c4" cx="67" cy="31" r="2.600"/>'
    },
    earth: {
      back: '<path class="c3 o" d="M33 38 37 17l13 5L59 5l11 15 13-5 5 24z"/><path d="m37 17 13 5-4 14zM59 5l11 15-12 4z" fill="#fff" fill-opacity=".28"/>' +
        '<path class="c3 o" d="m29 50-17-8 3-16 18 12zM91 50l17-8-3-16-18 12z"/><path d="m15 26 4 12-7 4zM105 26l-4 12 7 4z" fill="#fff" fill-opacity=".28"/>',
      tail: '<path class="c3 o" d="m106 88-3-12 6-9 10 4 1 11-7 8z"/><path d="m109 67 1 11-7-2z" fill="#fff" fill-opacity=".28"/>',
      mark: '<path class="c2" d="m50 33 4-5 4 5-4 3zM62 33l4-5 4 5-4 3z"/>'
    },
    electric: {
      back: '<path class="c3 o" d="M44 38 27 6l15 7 1-13 18 36zM76 38 93 6l-15 7-1-13-18 36z"/><path d="m33 12 9 4 1 14zM87 12l-9 4-1 14z" fill="#fff" fill-opacity=".3"/>' +
        '<path class="c1 o" d="m27 50-20-4 10-5-6-10 21 7zM93 50l20-4-10-5 6-10-21 7z"/>',
      tail: '<path class="c3 o" d="m105 90-1-13 6 1-3-15 12 17-7-1 2 11z"/>',
      mark: '<path class="c3" d="m62 23-10 10h6l-3 8 11-11h-6z"/>'
    },
    crystal: {
      back: '<path class="c3 o" d="m60-1 11 15-11 22-11-22z"/><path d="m60-1 11 15-11 4z" fill="#fff" fill-opacity=".5"/><path class="c3 o" d="m40 8 8 11-5 17-12-14zM80 8l-8 11 5 17 12-14z"/><path d="m40 8 8 11-9 2zM80 8l9 14-9-1z" fill="#fff" fill-opacity=".45"/>' +
        '<path class="c1 o" d="m29 52-19-2-4-13 23 2zM91 52l19-2 4-13-23 2z"/><path d="m6 37 23 2-15 5zM114 37l-23 2 15 5z" fill="#fff" fill-opacity=".4"/>',
      tail: '<path class="c3 o" d="m107 89-4-13 7-13 8 10-2 13z"/><path d="m110 63 1 14-8-1z" fill="#fff" fill-opacity=".5"/>',
      mark: '<path class="c4" d="m60 24 5 6-5 8-5-8z"/><path d="m60 24 5 6-5 2z" fill="#fff" fill-opacity=".8"/>'
    },
    plasma: {
      back: '<path d="M46 34C42 23 35 22 33 13M74 34c4-11 11-12 13-21" class="o s3" stroke-width="5"/><circle class="c3 o" cx="32" cy="10" r="8.500"/><circle class="c3 o" cx="88" cy="10" r="8.500"/><circle cx="29.500" cy="7.500" r="2.800" fill="#fff" fill-opacity=".85"/><circle cx="85.500" cy="7.500" r="2.800" fill="#fff" fill-opacity=".85"/>' +
        '<path class="c1 o" d="M28 54C15 55 8 47 8 36c9-1 18 2 23 9zM92 54c13 1 20-7 20-18-9-1-18 2-23 9z"/><path class="c3" d="M26 50c-7 0-12-4-13-10 6 0 11 3 14 6zM94 50c7 0 12-4 13-10-6 0-11 3-14 6z"/>',
      tail: '<circle class="c3 o" cx="111" cy="76" r="9"/><circle cx="108.500" cy="73" r="2.800" fill="#fff" fill-opacity=".85"/>',
      mark: '<path d="M52 32q8-9 16 0" stroke-width="3.500" class="s3"/><circle class="c3" cx="60" cy="25" r="2.600"/>'
    }
  };
  var LX = 44, RX = 76, EY = 54;
  function eye(x, dx, dy, small) {
    return '<ellipse cx="' + x + '" cy="' + EY + '" rx="12.500" ry="13.500" fill="#fff" class="o t"/>' +
      (small ? '<circle cx="' + x + '" cy="' + EY + '" r="3" fill="' + INK + '"/>'
        : '<g class="kj-pupil"><ellipse cx="' + (x + dx) + '" cy="' + (EY + 1 + dy) + '" rx="8" ry="9.500" class="iris"/><ellipse cx="' + (x + dx) + '" cy="' + (EY + 1 + dy) + '" rx="5" ry="6.500" fill="' + INK + '"/>' +
          '<path transform="translate(' + (x + dx - 2) + ' ' + (EY - 2 + dy) + ')" d="M0-5Q1-1 5 0Q1 1 0 5Q-1 1-5 0Q-1-1 0-5" fill="#fff"/><circle cx="' + (x + dx + 3) + '" cy="' + (EY + 5 + dy) + '" r="1.700" fill="#fff" fill-opacity=".85"/></g>') +
      '<path d="M' + (x - 12.5) + " " + EY + 'a12.500 13.500 0 0 1 25 0q-12.500-10-25 0z" fill="#000" fill-opacity=".13"/>';
  }
  function eyes(dx, dy, small) { return eye(LX, dx || 0, dy || 0, small) + eye(RX, -(dx || 0), dy || 0, small); }
  var BODY = (function () {
    var fangs = '<path d="M50 74.500l3.200 5.500 2.600-5zM70 74.500l-3.200 5.500-2.600-5z" fill="#fff" class="o x"/>';
    var foot = '<path class="c1 o" d="M43 100c-9 0-15 5-15 10 0 4 6 6 15 6s15-2 15-6c0-5-6-10-15-10z"/><path d="M33 111q2.500 4 5 0M40.500 112q2.500 4 5 0M48 111q2.500 4 5 0" fill="#fff" class="o x"/>';
    return {
      base: '<g>' + foot + '</g><g transform="translate(34 0)">' + foot + "</g>" +
        '<path class="c1 o" d="M60 20c25 0 38 18 38 39 0 9-3 13-3 19 2 6 3 10 2 16-2 11-17 16-37 16s-35-5-37-16c-1-6 0-10 2-16 0-6-3-10-3-19 0-21 13-39 38-39z"/>',
      light: '<path class="c2" fill-opacity=".85" d="M85 28c8 7 13 18 13 31 0 9-3 13-3 19 2 6 3 10 2 16-2 11-17 16-37 16-15 0-27-3-33-9 9 3 18 4 28 4 19 0 29-4 31-14 1-6 0-9-2-14 1-6 4-10 4-19 0-11 0-21-3-30z"/>' +
        '<path d="M30 45q5-15 20-19" stroke="#fff" stroke-opacity=".55" stroke-width="5.500" fill="none" stroke-linecap="round"/><circle cx="28.500" cy="54" r="2.800" fill="#fff" fill-opacity=".55"/>' +
        '<path class="c4" d="M60 80c14 0 24 6 24 14 0 9-11 13-24 13s-24-4-24-13c0-8 10-14 24-14z"/><path d="M40 91q20 7 40 0M43 99q17 6 34 0" class="scute"/>',
      arms: '<g class="kj-arm l"><path class="c1 o" d="M27 72c-11 1-16 9-13 16 2 4 6 5 10 3 5-2 8-7 8-13z"/><path d="M14 87q1 4 4 3M19 90q2 3 5 1" class="o x" fill="#fff"/></g>' +
        '<g class="kj-arm r"><path class="c1 o" d="M93 72c11 1 16 9 13 16-2 4-6 5-10 3-5-2-8-7-8-13z"/><path d="M106 87q-1 4-4 3M101 90q-2 3-5 1" class="o x" fill="#fff"/></g>',
      cheeks: '<g class="kj-cheek l"><circle class="c1 o t" cx="35" cy="73" r="9"/><path d="M29 70q2-5 7-5" stroke="#fff" stroke-opacity=".7" stroke-width="2" fill="none" stroke-linecap="round"/></g>' +
        '<g class="kj-cheek r"><circle class="c1 o t" cx="85" cy="73" r="9"/><path d="M79 70q2-5 7-5" stroke="#fff" stroke-opacity=".7" stroke-width="2" fill="none" stroke-linecap="round"/></g>' +
        '<g class="f f-idle f-laugh f-think f-puff"><ellipse cx="33" cy="71" rx="6.500" ry="4" class="blush"/><ellipse cx="87" cy="71" rx="6.500" ry="4" class="blush"/></g>',
      face:
        '<g class="f f-idle">' + eyes(1.2, 0) + '<path d="M34 36q8-5 16-1M86 36q-8-5-16-1" class="ln"/><path d="M48 73q12 9 24 0" class="ln"/>' + fangs + "</g>" +
        '<g class="f f-puff">' + eyes(2, 1) + '<path d="M33 35l18 7M87 35l-18 7" class="ln"/><circle cx="60" cy="77" r="3.600" fill="#3a0d1c"/><path d="M53.500 71.500q6.500-3.500 13 0M54 82q6 3 12 0" class="ln t"/></g>' +
        '<g class="f f-think">' + eyes(3, -5) + '<path d="M33 33q8-6 17-2M86 39q-8-3-16 0" class="ln"/><path d="M54 78q7-3 13 1" class="ln"/></g>' +
        '<g class="kj-lid f f-idle f-think"><ellipse class="c1 o t" cx="' + LX + '" cy="54" rx="12.500" ry="13.500"/><ellipse class="c1 o t" cx="' + RX + '" cy="54" rx="12.500" ry="13.500"/><path d="M33 56q11 7 22 0M65 56q11 7 22 0" class="ln t"/></g>' +
        '<g class="f f-spit"><path d="M35 44l16 9-16 8M85 44l-16 9 16 8" class="ln"/><ellipse cx="60" cy="78" rx="10" ry="11.500" fill="#3a0d1c" class="o t"/><ellipse cx="60" cy="84" rx="6" ry="4" fill="#ff7c96"/></g>' +
        '<g class="f f-laugh"><path d="M34 57q10-16 20 0M66 57q10-16 20 0" class="ln"/><path d="M43 68h34c0 14-7 20-17 20s-17-6-17-20z" fill="#3a0d1c" class="o t"/><path d="M50 82q10-8 20 0-3 5-10 5t-10-5z" fill="#ff7c96"/><path d="M47 69.500h26l-2 4.500H49z" fill="#fff"/>' +
          '<path d="M29 58q-5 3-4 7a3.500 3.500 0 0 0 7-1c0-2-1-4-3-6zM91 58q5 3 4 7a3.500 3.500 0 0 1-7-1c0-2 1-4 3-6z" class="tear"/></g>' +
        '<g class="f f-sad">' + eyes(0, 3) + '<path d="M32.500 60q11 9 23 0v3q-11 8-23 0zM64.500 60q11 9 23 0v3q-11 8-23 0z" class="tear"/><path d="M33 43l17-8M87 43l-17-8" class="ln"/><path d="M50 81q10-9 20 0" class="ln"/><path class="kj-tear tear" d="M36 68s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z"/></g>' +
        '<g class="f f-scared"><path d="M30 30h60M35 25h50M28 35h6M86 35h6" class="chill"/>' + eyes(0, 0, true) + '<path d="M34 37l14-5M86 37l-14-5" class="ln"/><path d="M45 79l5-5 5 6 5-6 5 6 5-6 5 5" class="ln"/><path d="M98 30s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z" class="tear"/></g>' +
        '<g class="f f-wet"><ellipse cx="44" cy="54" rx="12.500" ry="13.500" fill="#fff" class="o t"/><ellipse cx="76" cy="54" rx="12.500" ry="13.500" fill="#fff" class="o t"/>' +
          '<g class="kj-dizzy l"><path d="M44 54c0-3 5-2 5 1s-6 5-9 1-1-11 5-11 10 5 9 11" class="ln t"/></g><g class="kj-dizzy r"><path d="M76 54c0-3 5-2 5 1s-6 5-9 1-1-11 5-11 10 5 9 11" class="ln t"/></g>' +
          '<path d="M45 77q4-5 7.500 0t7.500 0 7.500 0 7.500 0" class="ln"/><path d="M60 78c0 10 3 13 8 13s6-6 3-12z" fill="#ff7c96" class="o t"/></g>' +
        // (only a liar has one)
        '<g class="kj-nose"><path class="c4 o" d="M58 57h50v14H58c-5 0-8-3-8-7s3-7 8-7z"/><path d="M58 60h46" stroke="#fff" stroke-opacity=".7" stroke-width="2.400" stroke-linecap="round"/><circle cx="111" cy="64" r="10.500" fill="#ff4d5e" class="o"/><circle cx="107.500" cy="60.500" r="3" fill="#fff" fill-opacity=".85"/></g>' +
        '<g class="f f-wet kj-slime"><path d="M28 36c5-13 20-18 33-16 15 0 26 8 30 20 2 7-5 8-6 1-1 12-10 11-10 0-2 5-8 5-9-1-2 18-12 17-12 1-2 4-7 4-8-1-1 11-10 10-10 0-2 5-10 4-8-4z" fill="#9be8ff" fill-opacity=".9" stroke="#2b9bd1" stroke-width="2.400"/><path d="M40 29q9-7 20-6M66 24q6 1 9 4" stroke="#fff" stroke-width="3.400" stroke-linecap="round" fill="none"/></g>'
    };
  })();
  function kaiju(el, mood, cls) {
    el = LOOK[el] ? el : "water";
    var l = LOOK[el];
    return '<span class="kj ' + el + " " + (cls || "") + '" data-mood="' + (mood || "idle") + '"><i class="kj-sh"></i><svg class="kj-all" viewBox="0 0 120 120" aria-hidden="true">' +
      '<path class="c1 o" d="M84 98c15 5 27-2 29-18-3-2-6-1-7 2-3 6-9 7-18 3z"/>' + l.tail +
      '<g class="kj-crest">' + l.back + "</g>" + BODY.base + BODY.light + l.mark + BODY.arms + BODY.cheeks +
      '<g fill="#ff7397" opacity=".8"><ellipse cx="32" cy="69" rx="8" ry="4"/><ellipse cx="88" cy="69" rx="8" ry="4"/>' +
      '<path d="M29 70l2-3m2 3 2-3m50 3 2-3m2 3 2-3" stroke="#ffe2d9" stroke-width="1.6" stroke-linecap="round"/></g>' + BODY.face +
      '<g class="f f-wet kj-drops tear"><path d="M22 60s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z"/><path d="M99 54s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z"/><path d="M84 88s4 5 4 8a4 4 0 0 1-8 0c0-3 4-8 4-8z"/></g>' +
      '<g class="f f-think kj-dots"><circle cx="94" cy="27" r="3"/><circle cx="102" cy="18" r="4"/><circle cx="111" cy="8" r="5"/></g></svg></span>';
  }

  // ───────────────────────── targets of «تف دوربرد» ─────────────────────────
  var TARGET = ["",
    '<path d="M22 15h36l3 8v42l-4 5H23l-4-5V23z" fill="#e4574c"/><path d="M50 15h8l3 8v42l-4 5h-9z" fill="#000" fill-opacity=".2"/><path d="M19 32q21 7 42 0v18q-21 7-42 0z" fill="#fff2d8"/><path d="M50 34q6-1 11-2v18q-5 2-11 3z" fill="#000" fill-opacity=".12"/><path d="m40 34 3 5 5 1-4 4 1 5-5-2-5 2 1-5-4-4 5-1z" fill="#e4574c"/><path d="M26 20v43" stroke="#fff" stroke-opacity=".55" stroke-width="3.500" stroke-linecap="round"/><ellipse cx="40" cy="15" rx="18" ry="5" fill="#dfe6f0"/><ellipse cx="40" cy="15" rx="10" ry="2.600" fill="#8d99ab"/>',
    '<path d="M18 26h44l-5 46H23z" fill="#5fae78"/><path d="M50 26h12l-5 46h-9z" fill="#000" fill-opacity=".2"/><path d="M30 34l2 30M40 34v30M50 34l-2 30" stroke="#356b49" stroke-width="3.500" stroke-linecap="round"/><path d="M14 16h52q3 0 3 3v5q0 3-3 3H14q-3 0-3-3v-5q0-3 3-3z" fill="#84d39c"/><path d="M15 19h38" stroke="#fff" stroke-opacity=".6" stroke-width="2.600" stroke-linecap="round"/><path d="M32 16v-5q0-3 3-3h10q3 0 3 3v5" stroke="#84d39c" stroke-width="4" fill="none"/>',
    '<path d="M15 50c0-24 10-36 25-36s25 12 25 36z" fill="#4a72cc"/><path d="M50 17c10 5 15 16 15 33H52c1-13 1-24-2-33z" fill="#000" fill-opacity=".2"/><path d="M22 44c1-12 5-19 11-23" stroke="#fff" stroke-opacity=".5" stroke-width="3.500" fill="none" stroke-linecap="round"/><path d="M8 48h64q5 10-6 14-26 6-52 0-11-4-6-14z" fill="#2b478f"/><path d="M10 51q30 7 60 0" stroke="#fff" stroke-opacity=".3" stroke-width="2.600" fill="none"/><path d="m40 22 4 8 9 1-7 6 2 9-8-5-8 5 2-9-7-6 9-1z" fill="#ffd25a"/><path d="m40 22 4 8 9 1-13 7z" fill="#fff" fill-opacity=".45"/>',
    '<path d="M16 61h48l3 13H13z" fill="#7f8b9e"/><path d="M50 61h14l3 13H52z" fill="#000" fill-opacity=".2"/><path d="M26 61c0-12 3-16 7-18-9-4-10-15-8-24l8 6 7-10 7 10 8-6c2 9 1 20-8 24 4 2 7 6 7 18z" fill="#c3cddb"/><path d="M47 25l8-6c2 9 1 20-8 24 4 2 7 6 7 18h-9c0-9-2-15-5-18 7-3 8-11 7-18z" fill="#000" fill-opacity=".16"/><circle cx="34" cy="33" r="3.400" fill="#3d4759"/><circle cx="46" cy="33" r="3.400" fill="#3d4759"/><path d="M34 40q6 4 12 0" stroke="#3d4759" stroke-width="2.800" fill="none" stroke-linecap="round"/><path d="M29 24v8" stroke="#fff" stroke-opacity=".7" stroke-width="2.600" stroke-linecap="round"/>',
    '<path d="M6 69q34-8 68 0-6 7-34 7T6 69z" fill="#dfe6f0"/><path d="M13 44h54v23q-27 8-54 0z" fill="#f58bb8"/><path d="M54 44h13v23q-6 2-13 3z" fill="#000" fill-opacity=".14"/><path d="M23 26h34v19H23z" fill="#ffd3e5"/><path d="M48 26h9v19h-9z" fill="#000" fill-opacity=".12"/><path d="M13 47q7 10 11 0 5 10 11 0 5 10 10 0 6 10 11 0 5 8 11 0v-6H13zM23 29q4 7 9 0 4 7 8 0 4 7 8 0 5 7 9 0v-5H23z" fill="#fff"/><circle cx="22" cy="59" r="2.600" fill="#ffd25a"/><circle cx="36" cy="62" r="2.600" fill="#62d5ff"/><circle cx="50" cy="60" r="2.600" fill="#8fe07a"/><path d="M40 24V14" stroke="#5cc8ff" stroke-width="5"/><path d="M40 1c5 5 6 12 0 13-6-1-5-8 0-13z" fill="#ffb02e"/><path d="M40 6c2 3 2 6 0 7-2-1-2-4 0-7z" fill="#fff3c4"/>',
    '<path d="M4 27h72v9c0 15-6 23-17 23-10 0-15-8-16-18h-6c-1 10-6 18-16 18C10 59 4 51 4 36z" fill="#2b3350"/><path d="M11 33h22c0 12-4 19-11 19s-11-7-11-19zM47 33h22c0 12-4 19-11 19s-11-7-11-19z" fill="#7a55e8"/><path d="M11 33h22l-1 6H12zM47 33h22l-1 6H48z" fill="#ff8fc6"/><path d="m17 46 9-11M53 46l9-11" stroke="#fff" stroke-opacity=".85" stroke-width="4" stroke-linecap="round"/><path d="M8 30h62" stroke="#fff" stroke-opacity=".35" stroke-width="2.400" stroke-linecap="round"/>',
    '<path d="m8 24 16 13L40 11l16 26 16-13-7 40H15z" fill="#ffc53d"/><path d="m56 37 16-13-7 40H50z" fill="#000" fill-opacity=".14"/><path d="m40 11 16 26-16-8z" fill="#fff" fill-opacity=".4"/><path d="M14 55h52l-2 13q-24 5-48 0z" fill="#e89a1a"/><path d="M17 58h30" stroke="#fff" stroke-opacity=".55" stroke-width="2.600" stroke-linecap="round"/><circle cx="8" cy="21" r="6" fill="#ff5470"/><circle cx="40" cy="9" r="7" fill="#3ad6ff"/><circle cx="72" cy="21" r="6" fill="#ff5470"/><circle cx="6" cy="19" r="2" fill="#fff"/><circle cx="38" cy="7" r="2.400" fill="#fff"/><circle cx="70" cy="19" r="2" fill="#fff"/><path d="m27 57 4 5-4 5-4-5zM53 57l4 5-4 5-4-5z" fill="#62e0ff"/><path d="m40 56 5 6-5 6-5-6z" fill="#ff5470"/>'
  ].map(function (art) { return art && pic(80, art, 5); });

  // ───────────────────────── gadgets and boxes of «تف شانسی» ─────────────────────────
  var GADGET = {
    pistol: '<path d="M8 24h50l11 5v10H45l-3 8H30l-4 25H9l6-27-7-4z" fill="#ff5fa2"/><path d="M8 33h61v6H45l-3 8H30l-4 25H17l6-27z" fill="#000" fill-opacity=".14"/><path d="M13 29h38" stroke="#fff" stroke-opacity=".75" stroke-width="3.500" stroke-linecap="round"/><path d="M66 27h9v13h-9z" fill="#ffd25a"/><path d="M28 9h18q8 0 8 8t-8 8H28q-8 0-8-8t8-8z" fill="#62d5ff"/><path d="M20 17q17 5 34 0 0 8-8 8H28q-8 0-8-8z" fill="#1e8fce"/><path d="M28 13h10" stroke="#fff" stroke-width="3" stroke-linecap="round"/><path d="M34 47q8 2 6 10" stroke="#b8326e" stroke-width="4" fill="none" stroke-linecap="round"/>',
    hose: '<circle cx="31" cy="48" r="26" fill="#d63a34"/><path d="M50 30a26 26 0 0 1-37 37 26 26 0 0 0 37-37z" fill="#000" fill-opacity=".2"/><circle cx="31" cy="48" r="17" fill="none" stroke="#ff9384" stroke-width="5"/><circle cx="31" cy="48" r="8" fill="#7c1818"/><circle cx="29" cy="46" r="2.600" fill="#fff" fill-opacity=".7"/><path d="M47 29q4-15 16-13" stroke="#ff6a5e" stroke-width="8" fill="none" stroke-linecap="round"/><path d="m57 6 20 6-4 16-20-6z" fill="#ffd25a"/><path d="m71 10 6 2-4 16-6-2z" fill="#c9862c"/><path d="m60 11 8 2" stroke="#fff" stroke-opacity=".8" stroke-width="3" stroke-linecap="round"/>',
    pepper: '<path d="M21 25c14-9 35 2 41 20 4 12 3 20 10 28-18 4-34-4-42-18-6-10-15-20-9-30z" fill="#ff3f3f"/><path d="M27 48c10 14 24 20 42 21l3 4c-18 4-34-4-42-18-6-10-15-20-9-30-1 9 2 17 6 23z" fill="#000" fill-opacity=".18"/><path d="M30 30c10-1 20 6 25 17" stroke="#fff" stroke-opacity=".65" stroke-width="5" fill="none" stroke-linecap="round"/><path d="M15 30c3-11 15-14 24-6-7 0-10 5-15 9z" fill="#3fbf63"/><path d="M26 22q-5-9 2-16" stroke="#3fbf63" stroke-width="6" fill="none" stroke-linecap="round"/>',
    boomerang: '<path d="M11 16c4-7 13-6 17 1l14 21 25 5c8 2 10 11 5 16-3 3-8 4-13 3L32 55c-4-1-7-3-9-7L10 27c-3-4-2-8 1-11z" fill="#8fe3ff"/><path d="M14 33 10 27c-3-4-2-8 1-11l17 29 28 7c8 2 13 5 16 7-3 3-8 4-13 3L32 55c-4-1-7-3-9-7z" fill="#1e8fce" fill-opacity=".45"/><path d="m20 18 15 23 28 7" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round" stroke-linejoin="round"/><path d="M52 12q15 2 15 17m0 0-7-5m7 5 6-6" stroke="#ffd25a" stroke-width="4.500" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
    soda: '<path d="M25 26h30l6 9v34q-21 8-42 0V35z" fill="#ff8a1f"/><path d="M50 26h5l6 9v34q-5 2-11 3z" fill="#000" fill-opacity=".2"/><path d="M19 42q21 7 42 0v17q-21 7-42 0z" fill="#fff4de"/><path d="m36 45 12 4-7 4 7 6-14-4 7-5z" fill="#ff5470"/><path d="M25 37v26" stroke="#fff" stroke-opacity=".65" stroke-width="3.500" stroke-linecap="round"/><ellipse cx="40" cy="26" rx="15" ry="4.500" fill="#dfe6f0"/><circle cx="40" cy="14" r="6" fill="#fff"/><circle cx="28" cy="9" r="4.500" fill="#fff"/><circle cx="52" cy="8" r="4.500" fill="#fff"/>',
    cloud: '<path d="M20 52C6 52 4 35 17 32c0-15 19-20 26-8 11-7 24 1 21 13 13 1 12 15 0 15z" fill="#b9c9e6"/><path d="M20 52C9 52 5 42 10 36c4 8 12 9 20 8 12 1 26 1 42-3 3 6-1 11-8 11z" fill="#5f74a6" fill-opacity=".5"/><path d="M23 31q2-8 11-9" stroke="#fff" stroke-opacity=".85" stroke-width="4" fill="none" stroke-linecap="round"/><circle cx="31" cy="39" r="3.200" fill="#28324a"/><circle cx="49" cy="39" r="3.200" fill="#28324a"/><path d="m25 32 8 3M55 32l-8 3M36 47q4-4 8 0" stroke="#28324a" stroke-width="3" fill="none" stroke-linecap="round"/><path d="M24 59l-3 9M40 59l-3 13M56 59l-3 9" stroke="#62d5ff" stroke-width="5" stroke-linecap="round"/>',
    umbrella: '<path d="M40 40v25q0 8 8 8 7 0 7-8" stroke="#e8edf7" stroke-width="5" fill="none" stroke-linecap="round"/><path d="M40 10V4" stroke="#e8edf7" stroke-width="5" stroke-linecap="round"/><path d="M5 43C7 20 21 9 40 9s33 11 35 34q-9-8-18 0-8-8-17 0-9-8-17 0-9-8-18 0z" fill="#a06bff"/><path d="M23 43c0-19 6-30 17-34 11 4 17 15 17 34q-8-8-17 0-9-8-17 0z" fill="#ffd25a"/><path d="M40 9c19 0 33 11 35 34q-9-8-18 0c0-19-6-30-17-34z" fill="#000" fill-opacity=".14"/><path d="M14 32q4-11 13-15" stroke="#fff" stroke-opacity=".7" stroke-width="3.500" fill="none" stroke-linecap="round"/>',
    mirror: '<path d="M33 56h14v16q-7 6-14 0z" fill="#e29a1c"/><ellipse cx="40" cy="31" rx="27" ry="29" fill="#ffc53d"/><path d="M60 12c12 20 4 46-20 48 18-8 24-28 20-48z" fill="#000" fill-opacity=".16"/><ellipse cx="40" cy="31" rx="19" ry="21" fill="#a9e9ff"/><path d="M22 37q18 8 36 0-4 15-18 15T22 37z" fill="#1e8fce" fill-opacity=".35"/><path d="m29 36 14-19M37 42l12-16" stroke="#fff" stroke-width="5" stroke-linecap="round"/>',
    dryer: '<path d="M40 47h15l-4 27H37z" fill="#1d8f74"/><path d="M13 19h35c17 0 25 8 25 15s-8 15-25 15H13q-5-15 0-30z" fill="#35d0ac"/><path d="M11 37h61c-2 7-10 12-24 12H13q-2-6-2-12z" fill="#000" fill-opacity=".16"/><path d="M13 19h10v30H13q-5-15 0-30z" fill="#1d8f74"/><path d="M28 24h20" stroke="#fff" stroke-opacity=".75" stroke-width="3.500" stroke-linecap="round"/><circle cx="54" cy="34" r="7" fill="#d8fff4"/><circle cx="54" cy="34" r="3" fill="#1d8f74"/><path d="M6 22q-4 3 0 7M6 39q-4 3 0 7" stroke="#ffb35c" stroke-width="4" fill="none" stroke-linecap="round"/>',
    duck: '<path d="M7 46c6 4 15 2 21-2-8-16 2-33 18-33 14 0 22 13 16 25 12 6 13 23 2 31H26C13 67 6 58 7 46z" fill="#ffdc45"/><path d="M8 54c14 8 44 9 62-2-1 6-3 11-6 15H26C17 67 10 62 8 54z" fill="#e89a1a" fill-opacity=".55"/><path d="M29 49c10 7 21 6 28-3-2 14-20 19-28 3z" fill="#f2b51c"/><path d="M37 22q3-6 9-6" stroke="#fff" stroke-opacity=".85" stroke-width="4" fill="none" stroke-linecap="round"/><circle cx="51" cy="26" r="5" fill="#161b2e"/><circle cx="52.800" cy="24" r="1.900" fill="#fff"/><path d="M61 27q15-2 17 4-6 8-18 5z" fill="#ff8a3c"/><path d="M61 32q9 1 16-1" stroke="#c9501a" stroke-width="2" fill="none"/>'
  };
  Object.keys(GADGET).forEach(function (g) { GADGET[g] = pic(80, GADGET[g], 5.5); });
  function gadget(g) { return GADGET[g] || ""; }

  var BOXC = [["#ff5d86", "#ffd25a"], ["#ffa928", "#fff3c4"], ["#3fb9ff", "#ffe08a"], ["#55cf6b", "#fff"], ["#9b78ff", "#8fe3ff"], ["#ff7d4d", "#b6f5d8"]];
  var BOX = BOXC.map(function (c) {
    var body = '<path d="M13 37h74v42q0 8-8 8H21q-8 0-8-8z" fill="' + c[0] + '"/>';
    var lid = '<path d="M50 20C41 0 18 0 21 12c2 8 16 10 29 8 13 2 27 0 29-8C82 0 59 0 50 20z" fill="' + c[1] + '"/><path d="M11 19h78q4 0 4 4v11q0 5-5 5H12q-5 0-5-5V23q0-4 4-4z" fill="' + c[0] + '"/>';
    return '<svg viewBox="0 0 100 94" aria-hidden="true"><ellipse cx="50" cy="90" rx="42" ry="4" fill="#000" fill-opacity=".28"/>' + ink(body, 5) +
      '<path d="M13 37h74v10H13z" fill="#000" fill-opacity=".2"/><path d="M70 47h17v32q0 8-8 8H64q6-18 6-40z" fill="#000" fill-opacity=".14"/><path d="M42 39h16v48H42z" fill="' + c[1] + '"/><path d="M52 39h6v48h-6z" fill="#000" fill-opacity=".12"/>' +
      '<path d="M20 54v19" stroke="#fff" stroke-opacity=".5" stroke-width="4" stroke-linecap="round"/><g class="lid">' + ink(lid, 5) +
      '<path d="M42 19h16v20H42z" fill="' + c[1] + '"/><path d="M47 17q-10-11-19-7 3 6 19 7zM53 17q10-11 19-7-3 6-19 7z" fill="#000" fill-opacity=".2"/><path d="M13 24h22" stroke="#fff" stroke-opacity=".65" stroke-width="4" stroke-linecap="round"/><path d="M7 32h86v2q0 5-5 5H12q-5 0-5-5z" fill="#000" fill-opacity=".14"/></g></svg>';
  });
  function boxArt(n) { return BOX[(n - 1) % BOX.length]; }

  // what grows on the cells of «قایم‌باشک»
  var DECO = [
    '<path d="M6 34q-2-10 6-12 2-9 9-8 8-2 9 8 8 2 5 12z" fill="#3fa862"/><path d="M6 34q0-5 4-7 12 6 25-1 2 4 0 8z" fill="#000" fill-opacity=".18"/><path d="M13 24q2-5 6-6" stroke="#b6f5b0" stroke-width="2.400" fill="none" stroke-linecap="round"/><circle cx="27" cy="24" r="2" fill="#ff7c96"/><circle cx="18" cy="29" r="2" fill="#ff7c96"/>',
    '<path d="M6 34c0-10 6-16 14-16s14 6 14 16z" fill="#97a5bc"/><path d="M24 19c6 2 10 7 10 15h-9c2-6 2-11-1-15z" fill="#000" fill-opacity=".2"/><path d="M12 27q2-4 6-5" stroke="#fff" stroke-opacity=".7" stroke-width="2.600" fill="none" stroke-linecap="round"/>',
    '<path d="M11 33V16q9-5 18 0v17q-9 4-18 0z" fill="#b9793f"/><path d="M24 14q3 1 5 2v17q-2 1-5 1.500z" fill="#000" fill-opacity=".2"/><path d="M11 21q9 4 18 0M11 28q9 4 18 0" stroke="#6d4726" stroke-width="2.400" fill="none"/><ellipse cx="20" cy="15.500" rx="9" ry="2.600" fill="#e0a868"/>',
    '<path d="M16 34h8l-1-12h-6z" fill="#f5e9cf"/><path d="M6 24c0-9 6-14 14-14s14 5 14 14q-14 4-28 0z" fill="#f0525f"/><path d="M25 11c6 2 9 7 9 13q-4 1-8 1.600c1-5 1-10-1-14.600z" fill="#000" fill-opacity=".18"/><circle cx="14" cy="18" r="2.600" fill="#fff"/><circle cx="23" cy="16" r="2.200" fill="#fff"/><circle cx="20" cy="22" r="1.600" fill="#fff"/>',
    '<path d="M20 34V22" stroke="#3fa862" stroke-width="3" stroke-linecap="round"/><path d="M20 30q-7 0-8-6 7 0 8 6zM20 32q7 0 8-6-7 0-8 6z" fill="#3fa862"/><circle cx="14" cy="14" r="4.600" fill="#ffd25a"/><circle cx="26" cy="14" r="4.600" fill="#ffd25a"/><circle cx="20" cy="9.500" r="4.600" fill="#ffd25a"/><circle cx="17" cy="20" r="4.600" fill="#ffd25a"/><circle cx="24" cy="20" r="4.600" fill="#ffd25a"/><circle cx="20" cy="15" r="4.600" fill="#c9702c"/>',
    '<path d="M9 33q-3-13 11-14 14 1 11 14-11 4-22 0z" fill="#ff8f3c"/><path d="M15 20q-4 7 0 14M25 20q4 7 0 14M20 19v15" stroke="#c9561a" stroke-width="2" fill="none"/><path d="M20 19q0-6 5-7" stroke="#3fa862" stroke-width="3.500" fill="none" stroke-linecap="round"/>'
  ].map(function (art) { return '<svg class="deco" viewBox="0 0 40 40" aria-hidden="true">' + ink(art, 3) + "</svg>"; });

  // ───────────────────────── scenes ─────────────────────────
  function bunting(y, colors) {
    var out = '<path d="M-4 ' + y + 'q102 26 204 4t204-6" stroke="#fff" stroke-opacity=".7" stroke-width="1.600" fill="none"/>';
    for (var i = 0; i < 14; i++) {
      var x = 8 + i * 29, d = y + 3 + (i < 7 ? Math.sin(i / 7 * Math.PI) * 11 : Math.sin((i - 7) / 7 * Math.PI) * -3);
      out += '<path d="M' + x + " " + d + "h16l-8 15z\" fill=\"" + colors[i % colors.length] + '"/><path d="M' + (x + 8) + " " + d + 'h8l-8 15z" fill="#000" fill-opacity=".14"/>';
    }
    return out;
  }
  function cloud(x, y, s, o) { return '<path transform="translate(' + x + " " + y + ") scale(" + s + ')" d="M14 30C2 30 1 17 12 16c1-12 17-16 24-6 9-6 21 1 19 11 11 0 11 9 1 9z" fill="#fff" fill-opacity="' + o + '"/>'; }
  function wheel() {
    var out = '<path d="m88 128-26 74h9l17-52 17 52h9z" fill="#5b4b9a"/><circle cx="88" cy="122" r="58" fill="none" stroke="#f4f0ff" stroke-width="4"/><circle cx="88" cy="122" r="46" fill="none" stroke="#f4f0ff" stroke-opacity=".5" stroke-width="2"/>';
    var c = ["#ff5d86", "#ffc53d", "#55cf6b", "#9b78ff"];
    for (var i = 0; i < 8; i++) {
      var a = i * Math.PI / 4 + 0.2, x = 88 + Math.cos(a) * 58, y = 122 + Math.sin(a) * 58;
      out += '<path d="M88 122L' + x.toFixed(1) + " " + y.toFixed(1) + '" stroke="#f4f0ff" stroke-opacity=".75" stroke-width="2"/><path d="M' + (x - 9).toFixed(1) + " " + (y + 1).toFixed(1) + 'h18v5q0 8-9 8t-9-8z" fill="' + c[i % 4] + '"/><path d="M' + (x - 10).toFixed(1) + " " + (y + 1).toFixed(1) + 'q10-12 20 0z" fill="#fff"/>';
    }
    return out + '<circle cx="88" cy="122" r="8" fill="#ffc53d"/>';
  }
  function tent(x, y, s, a, b) {
    return '<g transform="translate(' + x + " " + y + ") scale(" + s + ')"><path d="M60-12v16" stroke="#fff" stroke-width="3"/><path d="M60-12l20 6-20 6z" fill="#ffc53d"/><path d="M60 2 4 48h112z" fill="' + a + '"/><path d="M60 2 32 48h20zM60 2l8 46h20z" fill="' + b + '"/>' +
      '<path d="M8 48h104v54H8z" fill="' + a + '"/><path d="M26 48h17v54H26zM77 48h17v54H77z" fill="' + b + '"/><path d="M4 48h112v5q-7 10-14 0-7 10-14 0-7 10-14 0-7 10-14 0-7 10-14 0-7 10-14 0-7 10-14 0-7 10-14 0z" fill="#fff"/>' +
      '<path d="M60 58q-15 14-16 44h32q-1-30-16-44z" fill="#3a1d4a"/><path d="M60 2l56 46v54H84V48z" fill="#000" fill-opacity=".13"/></g>';
  }
  var sceneId = 0;
  function scene(id, at) {
    var uid = "spSky" + (++sceneId), grove = id === "hide", fair = id === "luck";
    var colors = grove ? ["#08284f","#138599","#ffed99","#094550","#082635"] :
      fair ? ["#281862","#a246b7","#ffb976","#673783","#331f61"] :
      ["#121650","#4c52ba","#ff939a","#373271","#1e2051"];
    function circle(x,y,r,c,o) {
      return '<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+c+'" opacity="'+o+'"/>';
    }
    function path(d,c) { return '<path d="'+d+'" fill="'+c+'"/>'; }
    var out = '<defs><linearGradient id="'+uid+'" x2="0" y2="1"><stop stop-color="'+colors[0]+'"/><stop offset=".48" stop-color="'+colors[1]+'"/><stop offset=".8" stop-color="'+colors[2]+'"/></linearGradient></defs>' +
      '<rect width="400" height="250" fill="url(#'+uid+')"/>';
    var i, x, y, j, moon = grove ? 186 : fair ? 301 : 268;
    for (i=0;i<60;i++) out += circle((i*179)%401, (i*i*31)%153, .45+i%4*.23, "#fffde6", .35+i%5*.13);
    for (i=4;i>=0;i--) out+=circle(moon,91,26+i*9,"#fff8c7",i ? .07 : .98);
    out+=cloud(29,72,.72,.16)+cloud(212,103,.91,.2)+cloud(312,63,.58,.16);
    if (grove) {
      for (i=0;i<3;i++) {
        out+='<g opacity="'+(.43+i*.25)+'">';
        for (j=0;j<13;j++) {
          x=j*34-2+i*6; y=66+(j*59+i*37)%77+i*20;
          out+=path("M"+x+" "+y+"l-16 32h7l-18 29h10l-18 33h70l-18-33h10l-18-29h7z",colors[i===2?4:3]);
        }
        out+='</g>';
      }
      out+=path("M0 0h60Q36 61 47 114L123 61Q80 125 50 140L78 240H0ZM400 0h-70q46 83 11 109l-72-45 67 79-19 107h83Z","#06273b");
      for(i=0;i<24;i++) out+=circle(i*17,23+Math.sin(i*.4)*24,25+i%5*3,i%2?"#0c4952":"#09605d",1);
    } else if (fair) {
      for(i=0;i<25;i++){
        x=i*17;y=124+i*79%45;
        out+=path("M"+x+" "+y+"h16v78h-16z",colors[3]);
        for(j=0;j<4;j++)out+=circle(x+5,y+6+j*8,1.4,"#ffe7a7",.72);
      }
      out+='<g transform="translate(82 -10) scale(.93)">'+wheel()+'</g>';
      out+=tent(-22,104,1.01,"#f05282","#ffe0a6")+tent(272,91,1.18,"#7150c8","#ffd196");
      for(j=0;j<2;j++){
        out+='<path d="M'+(j*200)+' 25q100 76 200 0" fill="none" stroke="#291739" stroke-width="2"/>';
        for(i=0;i<10;i++){
          x=i*20+10;y=30+152*x/200*(1-x/200);
          out+=circle(x+j*200,y,8,"#ffb949",.18)+circle(x+j*200,y,3.8,i%2?"#fff1ac":"#ff8d8a",1);
        }
      }
    } else {
      out+='<path d="M-20 112Q90 -12 183 49T430 21" stroke="#56ffff" stroke-width="19" opacity=".12" fill="none"/>';
      for(i=0;i<9;i++){
        x=i*56-30;y=77+(i*37)%61;
        out+=path("M"+x+" "+y+"l-87 119h174z",i%2?"#6763b8":"#5959a3")+
          path("M"+x+" "+y+"l-26 36 21-12 9 10 5-11 20 18z","#ffd2df")+
          path("M"+x+" "+y+"l87 119h-74z","#48488e88");
      }
      for(i=0;i<13;i++){
        x=i*36-16;y=100+(i*53)%65;
        out+=path("M"+x+" "+y+"l-18 25h5v80h26v-80h5z",colors[4]);
        for(j=0;j<3;j++)out+=path("M"+(x-3)+" "+(y+32+j*16)+"q3-7 6 0v7h-6z","#ffba81");
      }
    }
    out+=path("M0 180Q70 159 137 180T280 177T400 183V250H0Z",colors[3])+
      path("M0 202Q200 174 400 202V250H0Z",colors[4]);
    for(i=0;i<22;i++){
      x=i*67%400;y=199+i*43%51;
      out+=path("M"+x+" "+y+"h"+(5+i%6*5)+"l4 2h-18z","#ffffff16");
    }
    out+='<g class="sp-wisps">';
    for(i=0;i<20;i++){
      x=i*97%397;y=76+i*71%112;
      out+=circle(x,y,4,"#fff5aa",.17)+circle(x,y,1.3,"#fff9b3",1);
    }
    return '<svg class="sp-scene" viewBox="0 0 400 250" preserveAspectRatio="xMid' + (at || "YMax") + ' slice" aria-hidden="true">' + out + "</g></svg>";
  }

  /* The hedge in front of the kaiju of «قایم‌باشک»: they look over it. */
  var HEDGE = '<svg class="sp-hedge" viewBox="0 0 400 40" preserveAspectRatio="none" aria-hidden="true"><path d="M0 40V17q8-13 20-4 7-14 23-5 9-13 24-1 9-12 24 0 11-12 24 0 11-11 24 2 9-13 24-2 11-11 24 2 9-13 24-2 11-13 24 0 9-13 24 0 11-13 24 0 9-11 22 2 9-13 22 0 11-9 19 4 11-9 22 4 9-8 22 6 5-5 10-2v25z" fill="#2f9a5f"/><path d="M0 40V27q200 16 400 0v13z" fill="#000" fill-opacity=".2"/>' +
    '<path d="M14 17q5-6 11-2M96 13q6-6 12 0M204 16q6-6 12 0M300 13q6-6 12 0M372 19q5-5 10 0" stroke="#b6f5b0" stroke-opacity=".8" stroke-width="2.600" fill="none" stroke-linecap="round"/><g fill="#ff8fc0"><circle cx="52" cy="22" r="3"/><circle cx="150" cy="24" r="3"/><circle cx="262" cy="22" r="3"/><circle cx="342" cy="26" r="3"/></g><g fill="#ffe08a"><circle cx="76" cy="28" r="2.600"/><circle cx="184" cy="30" r="2.600"/><circle cx="232" cy="28" r="2.600"/><circle cx="318" cy="22" r="2.600"/></g></svg>';

  // ───────────────────────── water, rain and confetti (one canvas per scene) ─────────────────────────
  var BLOB = pic(40, '<path d="M6 21C5 11 13 4 22 5s14 8 13 17-9 14-16 13S7 30 6 21z" fill="#7fdcff"/><path d="M7 25q12 9 27-1-3 11-15 11S8 30 7 25z" fill="#1e8fce" fill-opacity=".5"/><path d="M12 16q4-7 10-6" stroke="#fff" stroke-width="3.500" stroke-linecap="round" fill="none"/>', 3);
  var SPLAT = '<svg viewBox="0 0 80 80" aria-hidden="true"><g><path d="M40 20c6-14 13-13 11 0 10-9 18-5 8 5 15-2 17 7 3 10 13 6 8 15-5 9 6 12-3 18-9 7-2 15-12 14-12 1-9 10-18 4-10-6-14 3-17-7-3-11-12-7-6-16 6-9-4-12 6-18 16-8z" fill="#7fdcff" stroke="#1a78b4" stroke-width="3" stroke-linejoin="round"/><path d="M24 44q16 12 34 0-2 14-17 14T24 44z" fill="#1e8fce" fill-opacity=".35"/><ellipse cx="33" cy="32" rx="8" ry="4.500" transform="rotate(-25 33 32)" fill="#fff" fill-opacity=".9"/><circle cx="50" cy="46" r="3" fill="#fff" fill-opacity=".7"/></g></svg>';
  var TAU = Math.PI * 2;
  function engine(host) {
    if (host._spfx) return host._spfx;
    var cv = document.createElement("canvas"), g = cv.getContext("2d"), bits = [], raf = 0, last = 0, W = 0, H = 0, dpr = 1;
    cv.className = "sp-fx"; host.appendChild(cv);
    function frame(now) {
      var dt = Math.min(0.04, (now - last) / 1000 || 0.016); last = now;
      g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
      // Keep droplets spawned by a projectile while drawing the current frame.
      var count = bits.length, write = 0;
      for (var index = 0; index < count; index++) {
        var b = bits[index];
        b.t += dt;
        if (b.kind === "blob") b.t = (now - b.start) / 1000;
        if (b.t >= b.life) continue;
        bits[write++] = b;
        if (b.t >= 0) DRAW[b.kind](g, b, dt, b.t / b.life, now);
      }
      for (; index < bits.length; index++) bits[write++] = bits[index];
      bits.length = write;
      g.globalAlpha = 1;
      if (bits.length && cv.isConnected) raf = requestAnimationFrame(frame);
      else { raf = 0; bits = []; g.clearRect(0, 0, W, H); }
    }
    var api = host._spfx = {
      add: function (b) {
        if (reduced || bits.length > 260) return;
        b.t = -(b.delay || 0); bits.push(b);
        if (raf) return;
        if (W !== host.clientWidth || H !== host.clientHeight) {
          W = host.clientWidth; H = host.clientHeight; dpr = Math.min(2, window.devicePixelRatio || 1);
          cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
        }
        last = performance.now(); raf = requestAnimationFrame(frame);
      },
      flash: function (x, y, radius, gold) {
        api.add({kind:"flare", x:x, y:y, r:radius, life:.34, gold:gold});
        var n = document.body.classList.contains("sp-lite") ? 6 : 14;
        for (var i = 0; i < n; i++) {
          var a = TAU * (i + rnd(-.27,.27)) / n;
          api.add({kind:"spark", x:x, y:y, a:a, r:radius*rnd(.65,1.42), gold:gold,
            life:rnd(.36,.72), delay:rnd(0,.08)});
        }
      },
      burst: function (x, y, n, power, up) {
        if (power >= 300) api.flash(x,y,power*.25,false);
        for (var i = 0; i < n; i++) {
          var a = up ? rnd(-Math.PI * 0.95, -Math.PI * 0.05) : rnd(0, TAU), v = rnd(0.35, 1) * power;
          api.add({ kind: "drop", x: x, y: y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - power * 0.2, r: rnd(1.6, 4.6), life: rnd(0.45, 0.85) });
        }
        api.add({ kind: "ring", x: x, y: y, r: 6, to: power * 0.22, life: 0.38 });
      },
      rain: function (x, y, w, h, n) {
        for (var i = 0; i < n; i++) api.add({ kind: "rain", x: x + rnd(-w / 2, w / 2), y: y, vy: h / 0.34, life: 0.34, r: rnd(1.4, 2.6), delay: rnd(0, 0.65) });
      },
      steam: function (x, y, dir, n) {
        for (var i = 0; i < n; i++) api.add({ kind: "steam", x: x, y: y + rnd(-9, 9), vx: dir * rnd(90, 170), vy: rnd(-40, 14), r: rnd(4, 8), life: rnd(0.5, 0.8), delay: rnd(0, 0.5) });
      },
      confetti: function () {
        var c = ["#ff5d86", "#ffd25a", "#55cf6b", "#3fb9ff", "#b98cff", "#fff"], w = host.clientWidth;
        for (var i = 0; i < 130; i++) api.add({ kind: "paper", x: rnd(0, w), y: rnd(-60, -10), vx: rnd(-30, 30), vy: rnd(120, 260), r: rnd(4, 8), life: rnd(2.2, 3.4), delay: rnd(0, 0.9), c: c[i % c.length], a: rnd(0, TAU), va: rnd(-6, 6) });
      },
      /* A spit from `a` to `b` in an arc of height `h`. It lands after `ms` even if nothing is drawn. */
      fly: function (a, b, size, h, ms, tier) {
        api.add({ kind: "blob", tier:tier || 0, start: performance.now(), a: a, b: b, h: h, r: 11 * size, life: ms / 1000, add: api.add });
        return new Promise(function (ok) { setTimeout(ok, reduced ? 60 : ms); });
      }
    };
    return api;
  }
  var jets = ["#32dfff","#91edff","#52fdd3","#50aaff","#c37aff","#ff8757","#55f9ff","#ffd75f"];
  var DRAW = {
    echo: function (g,b,dt,p) {
      // Only the announced range is drawn, and always around the chosen tile.
      var d=b.distance, radius=b.r*(1-Math.pow(1-p,3));
      g.save();g.translate(b.x,b.y);g.globalAlpha=Math.min(1,(1-p)*2.6);
      g.strokeStyle=b.color;g.lineWidth=1.5+2*(1-p);g.lineCap="round";
      g.rotate(p*(d%2?-1:1)*1.25);
      g.beginPath();
      if(d===0) {
        for(var j=0;j<=16;j++){
          var z=j*TAU/16, len=radius*(j%2?.54:1);
          g.lineTo(Math.cos(z)*len,Math.sin(z)*len);
        }
      } else if(d===1){
        for(var i=0;i<12;i++){
          g.rotate(TAU/12);g.moveTo(radius*.76,0);g.lineTo(radius,0);
        }
      } else if(d===2){
        g.rect(-radius*.72,-radius*.72,radius*1.44,radius*1.44);
      } else if(d===3){
        for(var n=0;n<3;n++){g.rotate(TAU/3);g.moveTo(radius,0);g.arc(0,0,radius,0,1.35);}
      } else if(d===4){
        g.ellipse(0,0,radius,radius*.48,0,0,TAU);
      } else if(d===5){
        for(var m=0;m<5;m++){g.rotate(TAU/5);g.moveTo(radius+3,0);g.arc(radius,0,3,0,TAU);}
      } else {g.setLineDash([3,6]);g.arc(0,0,radius,0,TAU);}
      g.stroke();g.restore();
    },
    flare: function (g,b,dt,p) {
      g.save(); g.translate(b.x,b.y); g.globalAlpha = (1-p)*.9;
      var r = b.r * (.4 + .6*Math.sqrt(p));
      // Unit gradients follow the canvas transform. Reuse across frames of the same effect.
      if (!b.glow) {
        var glow = b.glow = g.createRadialGradient(0,0,0,0,0,1);
        glow.addColorStop(0,"#fff"); glow.addColorStop(.28,b.gold ? "#ffe67c" : "#7dfaff");
        glow.addColorStop(1,b.gold ? "#ff8e0000" : "#327aff00");
      }
      g.save(); g.scale(r,r); g.fillStyle=b.glow; g.fillRect(-1,-1,2,2); g.restore();
      g.strokeStyle=b.gold?"#fff7b4":"#adffff"; g.lineWidth=3*(1-p)+.5;
      g.beginPath(); g.ellipse(0,0,r,r*.49,-.18,0,TAU); g.stroke(); g.restore();
    },
    spark: function (g,b,dt,p) {
      var d=b.r*(1-Math.pow(1-p,3)), length=3+Math.sin(p*Math.PI)*6;
      g.save(); g.globalAlpha=1-p*p;
      g.translate(b.x+Math.cos(b.a)*d,b.y+Math.sin(b.a)*d*.72+30*p*p);
      g.rotate(b.a+p*1.4); g.scale(length,length);
      g.fillStyle=b.gold?"#fff6aa":"#ddffff";
      g.beginPath();g.moveTo(-1,0);g.quadraticCurveTo(0,-.08,0,-.82);
      g.quadraticCurveTo(.12,0,1,0);g.quadraticCurveTo(.08,.06,0,.82);
      g.quadraticCurveTo(-.09,0,-1,0);g.fill();g.restore();
    },
    drop: function (g, b, dt, p) {
      b.vy += 620 * dt; b.x += b.vx * dt; b.y += b.vy * dt;
      var r = b.r * (1 - p * 0.55), k = 0.022;
      g.globalAlpha = p > 0.6 ? (1 - p) / 0.4 : 1; g.lineCap = "round";
      g.strokeStyle = "#1a86c9"; g.lineWidth = r * 2 + 2; g.beginPath(); g.moveTo(b.x, b.y); g.lineTo(b.x - b.vx * k, b.y - b.vy * k); g.stroke();
      g.strokeStyle = "#8fe6ff"; g.lineWidth = r * 2; g.stroke();
      g.fillStyle = "#fff"; g.beginPath(); g.arc(b.x - r * 0.3, b.y - r * 0.3, r * 0.4, 0, TAU); g.fill();
    },
    ring: function (g, b, dt, p) {
      g.globalAlpha = 1 - p; g.strokeStyle = "#dff8ff"; g.lineWidth = 5 * (1 - p) + 1;
      g.beginPath(); g.arc(b.x, b.y, b.r + (b.to - b.r) * (1 - (1 - p) * (1 - p)), 0, TAU); g.stroke();
    },
    rain: function (g, b, dt, p) {
      b.y += b.vy * dt; g.globalAlpha = 0.95; g.lineCap = "round"; g.strokeStyle = "#8fe6ff"; g.lineWidth = b.r * 1.6;
      g.beginPath(); g.moveTo(b.x, b.y); g.lineTo(b.x, b.y - 11); g.stroke();
    },
    steam: function (g, b, dt, p) {
      b.x += b.vx * dt; b.y += b.vy * dt; g.globalAlpha = 0.55 * (1 - p); g.fillStyle = "#ffd9a0";
      g.beginPath(); g.arc(b.x, b.y, b.r * (1 + p * 1.4), 0, TAU); g.fill();
    },
    paper: function (g, b, dt, p) {
      if (b.gravity) b.vy += b.gravity * dt;
      b.x += (b.vx + Math.sin(b.t * 4 + b.a) * 40) * dt; b.y += b.vy * dt; b.a += b.va * dt;
      g.save(); g.globalAlpha = p > 0.8 ? (1 - p) / 0.2 : 1; g.translate(b.x, b.y); g.rotate(b.a); g.scale(1, Math.cos(b.t * 7 + b.r));
      g.fillStyle = b.c; g.fillRect(-b.r / 2, -b.r * 0.8, b.r, b.r * 1.6); g.restore();
    },
    blob: function (g, b, dt, p) {
      var x = b.a.x + (b.b.x - b.a.x) * p, y = b.a.y + (b.b.y - b.a.y) * p - Math.sin(Math.PI * p) * b.h;
      var dx = b.b.x - b.a.x, dy = b.b.y - b.a.y - Math.cos(Math.PI * p) * Math.PI * b.h, a = Math.atan2(dy, dx), r = b.r * (0.85 + Math.sin(Math.PI * p) * 0.3);
      var tier=b.tier, tint=jets[tier];
      // Sample the same arc backwards so the tail stays smooth at low frame rates.
      g.save(); g.lineCap="round";
      var t=Math.max(0,p-12*.024), rise=b.b.y-b.a.y;
      var tx=b.a.x+dx*t, ty=b.a.y+rise*t-Math.sin(t*Math.PI)*b.h;
      for (var i=12; i>0; i--) {
        var u=Math.max(0,p-(i-1)*.024);
        if (!u) continue;
        var weight=(13-i)/12;
        g.beginPath();
        g.moveTo(tx,ty);
        tx=b.a.x+dx*u; ty=b.a.y+rise*u-Math.sin(u*Math.PI)*b.h; g.lineTo(tx,ty);
        g.globalAlpha=.6*weight;g.lineWidth=r*weight*1.65;g.strokeStyle=tint;g.stroke();
        g.globalAlpha=.87*weight;g.lineWidth=r*weight*.52;g.strokeStyle="#caffff";g.stroke();
      }
      if (!b.aura) {
        b.aura=g.createRadialGradient(0,0,0,0,0,3);
        b.aura.addColorStop(0,tint); b.aura.addColorStop(1,"#00acff00");
      }
      g.translate(x,y); g.scale(r,r);
      g.globalAlpha=.8; g.fillStyle=b.aura; g.fillRect(-3,-3,6,6); g.restore();
      if(tier>=2) {
        g.save();g.translate(x,y);g.rotate(a);g.globalAlpha=.9;g.lineWidth=2;
        g.strokeStyle=tint;g.fillStyle="#f1ffff";
        if(tier===2 || tier===4) {
          for(var j=1;j<=(tier===2?2:6);j++){
            g.beginPath();g.arc(-r*(1.4+j*.48),Math.sin(j*4+p*13)*r*(tier===2?.82:1.55),r*(tier===2?.32:.4),0,TAU);
            if(tier===2)g.fill();else g.stroke();
          }
        }
        if(tier===3 || tier===5 || tier===7) {
          for(var n=0;n<(tier===3?1:3);n++) {
            g.beginPath();g.ellipse(-r*.64*n,0,r*.58,r*(1.4+n*.23),Math.sin(p*15+n)*.4,0,TAU);g.stroke();
          }
        }
        if(tier>=6) {
          for(var sign=-1;sign<=1;sign+=2){
            g.beginPath();g.moveTo(0,0);
            for(var k=1;k<=15;k++){
              var u=k/15;
              g.lineTo(-r*u*3.3,sign*r*(Math.sin(u*4+p*9)*.54+u*1.7+(tier===7?(k%2)*.5:0)));
            }
            g.strokeStyle=sign===1?tint:"#fff";g.stroke();
          }
          if(Math.random()<dt*22)b.add({kind:"spark",x:x,y:y,a:rnd(0,TAU),r:r*1.8,gold:tier===7,life:.32});
        }
        g.restore();
      }
      if (Math.random() < Math.min(.95,dt*34)) b.add({ kind: "drop", x: x - Math.cos(a) * r, y: y - Math.sin(a) * r, vx: rnd(-26, 26) + Math.cos(a) * 30, vy: rnd(-20, 30), r: rnd(1.2, 2.2 + r * 0.14), life: rnd(0.25, 0.5) });
      g.save(); g.translate(x, y); g.rotate(a); g.globalAlpha = 1;
      g.beginPath(); g.moveTo(-r * 2.3, 0); g.quadraticCurveTo(-r * 0.9, -r * 0.95, 0, -r); g.arc(0, 0, r, -Math.PI / 2, Math.PI / 2); g.quadraticCurveTo(-r * 0.9, r * 0.95, -r * 2.3, 0); g.closePath();
      g.lineJoin = "round"; g.lineWidth = 4; g.strokeStyle = "#a9faff"; g.stroke();
      var water=g.createLinearGradient(0,-r,0,r);
      water.addColorStop(0,"#efffff");water.addColorStop(.45,tint);water.addColorStop(1,"#2560e9");
      g.fillStyle=water; g.fill();
      g.fillStyle = "rgba(30,143,206,.45)"; g.beginPath(); g.ellipse(-r * 0.15, r * 0.5, r * 0.9, r * 0.35, 0, 0, TAU); g.fill();
      g.fillStyle = "#fff"; g.beginPath(); g.ellipse(r * 0.1, -r * 0.42, r * 0.42, r * 0.22, -0.2, 0, TAU); g.fill();
      g.restore();
    }
  };

  var BURST = (function () {
    var pts = [];
    for (var i = 0; i < 24; i++) { var r = i % 2 ? 33 + (i % 3) * 2 : 48 - (i % 5), a = i / 24 * TAU; pts.push((60 + Math.cos(a) * r * 1.2).toFixed(1) + " " + (50 + Math.sin(a) * r).toFixed(1)); }
    return '<svg viewBox="0 0 120 100" aria-hidden="true"><path d="M' + pts.join("L") + 'z" class="b" stroke="' + INK + '" stroke-width="4" stroke-linejoin="round"/></svg>';
  })();

  K.SpitArt = { kaiju: kaiju, target: TARGET, gadget: gadget, box: boxArt, deco: DECO, scene: scene, hedge: HEDGE, blob: BLOB, splat: SPLAT, burst: BURST, engine: engine, reduced: reduced, rnd: rnd };
})(window.K);
