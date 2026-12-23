/* Skin effects, shared by the home stage, the gallery and the duel: K.skinFx(key) → html of two layers
   (behind the kaiju / in front of it) for a box with position:relative; isolation:isolate.
   Every regular theme has its OWN scene (moon and mist, neon scan, souls, light beams, a black hole);
   every exclusive has its own particle and motion (blossom for هما, feathers for بهرام …). */
(function (K) {
  "use strict";
  var GLOW = {
    royal: "#ffc65d", shadow: "#ad8bff", cyber: "#4efbff", undead: "#90ed96", divine: "#ffeb9e", cosmic: "#d48aff",
    simurgh: "#49d5ff", azhdahak: "#57ffd1", azargashasp: "#e8ab57", zahhak: "#4beed2", farnbagh: "#59ffc2", apam_napat: "#ff4160",
    anahita: "#fe90cc", tishtrya: "#84ffdb", karkas_darya: "#ff8732", mahivar: "#ff91ef", karkadann: "#ff670b", alborzkuh: "#8cff59",
    spandarmad: "#ff5879", gav_barmayeh: "#ff5026", sang_div: "#bb61ff", bahram: "#fff1af", vayu: "#56f1ff", homa: "#ffa7c5",
    rakhsh: "#90ff45", shahbaz: "#4bbdff", zebarjad: "#42ffcf", yashmtan: "#ffad67", boloorzad: "#adefff", derakhshandeh: "#ff852c",
    almasgoon: "#ff4258", akhgarzad: "#65edff", shahabshekan: "#ba63ff", tondarmehr: "#879fff", azarakhshtan: "#88caff", sholehsay: "#568aff"
  };
  // exclusive → [particle shape, how it moves]
  var OWN = {
    simurgh: ["tile", "fall"], azhdahak: ["thread", "streak"], azargashasp: ["leaf", "fall"], zahhak: ["dust", "swirl"], farnbagh: ["ribbon", "rise"],
    apam_napat: ["shard", "swirl"], anahita: ["petal", "rise"], tishtrya: ["ribbon", "streak"], karkas_darya: ["ember", "streak"], mahivar: ["lantern", "rise"],
    karkadann: ["ember", "rise"], alborzkuh: ["bubble", "rise"], spandarmad: ["seed", "fall"], gav_barmayeh: ["lantern", "rise"], sang_div: ["shard", "rise"],
    bahram: ["feather", "fall"], vayu: ["shard", "swirl"], homa: ["petal", "fall"], rakhsh: ["soul", "rise"], shahbaz: ["blade", "streak"],
    zebarjad: ["bubble", "rise"], yashmtan: ["tile", "swirl"], boloorzad: ["feather", "swirl"], derakhshandeh: ["leaf", "swirl"], almasgoon: ["star", "rise"],
    akhgarzad: ["snow", "fall"], shahabshekan: ["star", "swirl"], tondarmehr: ["bolt", "flash"], azarakhshtan: ["ink", "rise"], sholehsay: ["paper", "streak"]
  };
  var THEME = {   // [particle, motion, scene behind, scene in front]
    royal: ["star", "rise", '<b class="halo"></b>', ""],
    shadow: ["dust", "rise", '<b class="moon"></b><b class="mist"></b>', '<b class="mist m2"></b>'],
    cyber: ["bit", "streak", '<b class="grid"></b>', '<b class="scan"></b><b class="glitch"></b>'],
    undead: ["soul", "rise", '<b class="pit"></b>', ""],
    divine: ["star", "fall", '<b class="beam"></b><b class="beam b2"></b><b class="beam b3"></b>', ""],
    cosmic: ["star", "swirl", '<b class="hole"></b>', ""]
  };
  function theme(key) { return key.slice(-10) === "_exclusive" ? key.slice(0, -10) : key.split("_").pop(); }
  K.skinGlow = function (key) { return GLOW[theme(key || "")] || "#f4cf97"; };
  K.isExclusive = function (key) { return !!key && key.slice(-10) === "_exclusive"; };
  K.skinFx = function (key, count) {
    if (!key) return "";
    var t = theme(key), own = OWN[t], s = own ? [own[0], own[1], '<b class="halo"></b>', ""] : THEME[t] || THEME.royal;
    var seed = 7, html = "", n = count || 12, i, v, w;
    for (i = 0; i < key.length; i++) seed = (seed * 31 + key.charCodeAt(i)) % 9973;
    for (i = 0; i < n; i++) {
      v = (seed + i * 61) % 101; w = (seed * 3 + i * 37) % 97;
      html += '<i class="' + s[0] + '" style="--x:' + (4 + v * .92).toFixed(0) + "%;--y:" + (6 + w * .9).toFixed(0) + "%;--z:" + (.65 + (v % 9) / 11).toFixed(2) +
        ";--t:" + (3.2 + (w % 23) / 6).toFixed(1) + "s;--w:-" + (i * .73 + v / 29).toFixed(1) + "s;--k:" + ((v % 5) - 2) * 14 + 'px"></i>';
    }
    var open = '<span aria-hidden="true" style="--g:' + K.skinGlow(key) + '" class="skfx ' + (own ? "own" : t) + " ";
    return open + 'back">' + s[2] + "</span>" + open + "front mv-" + s[1] + '">' + s[3] + html + "</span>";
  };
  /* «شماره 7»: the little gold plate of an exclusive copy. */
  K.serialTag = function (n) { return n ? '<span class="sk-no' + (n <= 10 ? " first" : "") + '">شماره <b class="num">' + Number(n) + "</b></span>" : ""; };

  // an exclusive kaiju wears its own frame (and number) in every grid of the app
  var baseTile = K.creatureTile;
  K.creatureTile = function (c, opts) {
    var h = baseTile(c, opts);
    if (!K.isExclusive(c && c.skin)) return h;
    return h.replace('class="tile ', 'style="--g:' + K.skinGlow(c.skin) + '" class="tile excl ').replace('<span class="shade"></span>', '<span class="shade"></span>' + K.serialTag(c.serial));
  };

  /* The entrance of a dressed kaiju: its name sweeps over the scene. Resolves at once without a skin. */
  K.skinEntrance = function (scene, o) {
    if (!o || !o.key || !scene) return Promise.resolve();
    var own = K.isExclusive(o.key), el = document.createElement("div");
    el.className = "sk-enter" + (own ? " own" : ""); el.style.setProperty("--g", K.skinGlow(o.key));
    el.innerHTML = '<img src="' + o.img + '" alt=""><div><b>' + K.esc(o.name || "") + "</b>" + (own ? K.serialTag(o.serial) : "") + "</div>";
    scene.appendChild(el);
    if (K.sfx) K.sfx(own ? "levelup" : { cyber: "spark", undead: "rift", divine: "mirror", cosmic: "nova" }[theme(o.key)] || "storm");
    return new Promise(function (done) { setTimeout(function () { el.remove(); done(); }, own ? 1900 : 1100); });
  };
})(window.K);
