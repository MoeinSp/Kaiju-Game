/* Motion that carries meaning (owner 2026-12-22), and the switch that keeps it cheap:
   1) effect level: «خودکار / کامل / سبک». Auto turns light on weak phones and when frames really drop
   2) K.flight: a tapped kaiju's picture flies to its place on the next screen, and back
   3) K.liveStage: the lobby's kaiju and the scene behind it follow the tilt of the phone
   Everything moves by transform / opacity / clip-path; nothing here changes what the game does. */
(function (K) {
  "use strict";
  var html = document.documentElement;
  var reduced = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  function read(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function write(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }

  /* ── 1. effect level ── */
  var WEEK = 7 * 864e5;
  function slowBefore() { return Date.now() - Number(read("klSlow") || 0) < WEEK; }
  K.fxMode = function () { var m = read("klFx"); return m === "full" || m === "lite" ? m : "auto"; };
  function applyLevel() {
    var m = K.fxMode(), net = navigator.connection || {};
    K.lite = m === "lite" || (m === "auto" && (K.constrained || !!net.saveData || slowBefore()));
    html.classList.toggle("lite", K.lite);
  }
  K.setFxMode = function (m) { write("klFx", m); if (m === "auto") write("klSlow", "0"); probes = slow = 0; applyLevel(); };
  applyLevel();
  /* Two calm samples of the lobby must both be slow (median under ~38 fps) before auto goes light,
     so one busy second (a download, another app) does not take the effects away. */
  var probes = 0, slow = 0, probing = false;
  function probe(alive) {
    if (probing || probes >= 2 || K.lite || K.fxMode() !== "auto") return;
    probing = true;
    var last = 0, dt = [];
    requestAnimationFrame(function tick(now) {
      if (!alive() || document.hidden) { probing = false; return; }
      if (last) dt.push(now - last);
      last = now;
      if (dt.length < 60) { requestAnimationFrame(tick); return; }
      probing = false; probes++;
      dt.sort(function (a, b) { return a - b; });
      if (dt[30] > 26) slow++;
      if (probes < 2) setTimeout(function () { probe(alive); }, 1500);
      else if (slow === 2) { write("klSlow", String(Date.now())); applyLevel(); }
    });
  }

  /* ── 2. the picture's flight ── */
  var FLY = { creature: 1, item: 1 };
  var tapped = null, fly = null;
  document.addEventListener("click", function (ev) {
    var el = ev.target.closest && ev.target.closest(".tile, .lb-hero");
    tapped = el ? { el: el, at: Date.now() } : null;
  }, true);
  /* what part of a picture is on screen, and how wide the whole picture is drawn there */
  function look(box, img) {
    var b = box.getBoundingClientRect(), i = img.getBoundingClientRect();
    if (b.width < 20 || !img.naturalWidth) return null;
    var ratio = img.naturalWidth / img.naturalHeight;
    return { x: b.left, y: b.top, w: b.width, h: b.height, art: Math.max(i.width, i.height * ratio), src: img.currentSrc || img.src,
             radius: parseFloat(getComputedStyle(box).borderTopLeftRadius) || 0 };
  }
  function visible(r) { return r && r.y + r.h > 40 && r.y < window.innerHeight - 60; }
  function drop() { if (!fly) return; var f = fly; fly = null; clearTimeout(f.timer); if (f.node) f.node.remove(); if (f.hidden) f.hidden.style.opacity = ""; }
  function arm(f) { drop(); fly = f; f.timer = setTimeout(drop, 1200); }
  K.flight = {
    active: function () { return !!fly; },
    take: function (name, params) {
      drop();
      if (reduced || !FLY[name] || !tapped || Date.now() - tapped.at > 1500 || !params) return;
      var el = tapped.el, id = el.dataset.creature || el.dataset.equip || el.dataset.id;
      if (String(params.id) !== String(id)) return;
      var img = el.querySelector("img"), box = el.classList.contains("lb-hero") ? el.querySelector(".lb-pic") : el;
      var from = img && box && look(box, img);
      if (visible(from)) arm({ from: from });
    },
    leave: function (name, params) {
      drop();
      if (reduced || !FLY[name] || !params) return;
      var art = document.querySelector("#view .hero > .art"), img = art && art.querySelector("img"), from = img && look(art, img);
      if (visible(from)) arm({ from: from, back: true, id: params.id });
    },
    land: function (root) {
      var f = fly; if (!f || f.node) return;
      var box, img;
      if (f.back) {
        var id = Number(f.id);
        var t = root.querySelector('.tile[data-creature="' + id + '"], .tile[data-equip="' + id + '"], .lb-hero[data-id="' + id + '"]');
        box = t && t.classList.contains("lb-hero") ? t.querySelector(".lb-pic") : t; img = t && t.querySelector("img");
      } else { box = root.querySelector(".hero > .art"); img = box && box.querySelector("img"); }
      if (!box || !img) { drop(); return; }
      var b = box.getBoundingClientRect(), a = f.from, ib = img.getBoundingClientRect();
      if (b.width < 20 || b.bottom < 40 || b.top > window.innerHeight - 60) { drop(); return; }
      var to = { x: b.left, y: b.top, w: b.width, h: b.height, radius: parseFloat(getComputedStyle(box).borderTopLeftRadius) || 0 };
      to.art = Math.max(ib.width, ib.height * (img.naturalWidth ? img.naturalWidth / img.naturalHeight : 4 / 3));
      // the copy is built at the size of the bigger place and only scaled down, so it stays sharp
      var big = a.w >= to.w ? a : to;
      var node = document.createElement("div"), pic = document.createElement("img");
      node.className = "k-fly"; pic.src = a.src; pic.alt = ""; node.appendChild(pic);
      node.style.cssText = "left:" + big.x + "px;top:" + big.y + "px;width:" + big.w + "px;height:" + big.h + "px";
      pic.style.objectPosition = "50% 16%";
      function pose(r) {
        var s = Math.max(.05, r.art / big.art), ix = Math.max(0, (big.w - r.w / s) / 2), iy = Math.max(0, (big.h - r.h / s) / 2);
        return { transform: "translate(" + (r.x + r.w / 2 - big.x - big.w / 2) + "px," + (r.y + r.h / 2 - big.y - big.h / 2) + "px) scale(" + s + ")",
                 clipPath: "inset(" + iy + "px " + ix + "px round " + (r.radius / s) + "px)" };
      }
      if (!node.animate) { drop(); return; }
      document.body.appendChild(node);
      f.node = node; f.hidden = img; img.style.opacity = "0";
      clearTimeout(f.timer);
      var done = function () {
        if (fly !== f) return;
        var ready = img.decode ? img.decode().catch(function () {}) : Promise.resolve();
        Promise.race([ready, new Promise(function (ok) { setTimeout(ok, 700); })]).then(function () {
          if (fly !== f) return;
          img.style.opacity = ""; f.hidden = null;
          node.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 110, fill: "forwards" });
          f.timer = setTimeout(function () { if (fly === f) drop(); }, 120);
        });
      };
      f.timer = setTimeout(done, 420);   // also when the webview never reports the end
      node.animate([pose(a), pose(to)], { duration: f.back ? 280 : 340, easing: "cubic-bezier(.22,.9,.26,1)", fill: "both" });
    }
  };

  /* ── 3. the living lobby ── */
  var MOTES = 7;
  K.motes = function (element) {
    var h = ""; for (var i = 0; i < MOTES; i++) h += "<i></i>";
    return '<span class="lb-motes m-' + K.esc(element || "fire") + '" aria-hidden="true">' + h + "</span>";
  };
  var tilt = { x: 0, y: 0, tx: 0, ty: 0, base: null, raf: 0, stage: null, on: false };
  function parts() {
    var lb = document.querySelector(".lobby");
    return lb && { pic: lb.querySelector(".lb-pic"), bg: lb.querySelector(".lb-bg"), motes: lb.querySelector(".lb-motes") };
  }
  function step() {
    tilt.raf = 0;
    if (!tilt.on) return;
    tilt.x += (tilt.tx - tilt.x) * .12; tilt.y += (tilt.ty - tilt.y) * .12;
    var p = tilt.stage && tilt.stage.pic && tilt.stage.pic.isConnected ? tilt.stage : (tilt.stage = parts());
    if (!p) return;
    function put(el, k) { if (el) el.style.translate = (tilt.x * k).toFixed(2) + "px " + (tilt.y * k * .6).toFixed(2) + "px"; }
    put(p.pic, 9); put(p.bg, -7); put(p.motes, 18);
    if (Math.abs(tilt.tx - tilt.x) + Math.abs(tilt.ty - tilt.y) > .01) tilt.raf = requestAnimationFrame(step);
  }
  /* beta / gamma in degrees; the pose the phone is held in is the middle, and it follows slowly */
  function lean(beta, gamma) {
    if (beta == null || gamma == null || isNaN(beta) || isNaN(gamma)) return;
    if (!tilt.base) tilt.base = [beta, gamma];
    tilt.base[0] += (beta - tilt.base[0]) * .02; tilt.base[1] += (gamma - tilt.base[1]) * .02;
    var cl = function (v) { return Math.max(-1, Math.min(1, v / 16)); };
    var nx = cl(gamma - tilt.base[1]), ny = cl(beta - tilt.base[0]);
    if (Math.abs(nx - tilt.tx) + Math.abs(ny - tilt.ty) < .02) return;
    tilt.tx = nx; tilt.ty = ny;
    if (!tilt.raf) tilt.raf = requestAnimationFrame(step);
  }
  var tg = window.Telegram && Telegram.WebApp, viaTg = false;
  function onWin(e) { lean(e.beta, e.gamma); }
  function onTg() { var d = tg.DeviceOrientation; lean(d.beta * 180 / Math.PI, d.gamma * 180 / Math.PI); }
  function listen(on) {
    if (on === tilt.on) return;
    tilt.on = on; tilt.base = null;
    try {
      if (tg && tg.DeviceOrientation && tg.isVersionAtLeast && tg.isVersionAtLeast("8.0")) {
        if (on) { viaTg = true; tg.onEvent("deviceOrientationChanged", onTg); tg.DeviceOrientation.start({ refresh_rate: 50 }); }
        else if (viaTg) { viaTg = false; tg.offEvent("deviceOrientationChanged", onTg); tg.DeviceOrientation.stop(); }
        return;
      }
    } catch (e) {}
    window[on ? "addEventListener" : "removeEventListener"]("deviceorientation", onWin);
  }
  /* called by the lobby after each draw; everything stops by itself when the player moves on */
  var watcher = 0;
  K.liveStage = function (alive) {
    tilt.stage = null;
    setTimeout(function () { if (alive()) probe(alive); }, 2500);
    if (reduced || K.lite) return;
    listen(true);
    clearInterval(watcher);
    watcher = setInterval(function () {
      if (alive() && !K.lite) { if (document.hidden) listen(false); else listen(true); return; }
      clearInterval(watcher); listen(false);
    }, 1000);
  };

  /* a full-screen scene covers the page: what is behind it stops moving */
  K.cover = function (promise) {
    document.body.classList.add("covered");
    var off = function () { if (!document.querySelector(".rs, .dl, .cx")) document.body.classList.remove("covered"); };
    promise.then(function () { setTimeout(off, 300); }, function () { setTimeout(off, 300); });
    return promise;
  };
  ["duel", "result"].forEach(function (k) { var base = K[k]; if (base) K[k] = function (o) { return K.cover(base(o)); }; });
})(window.K);
