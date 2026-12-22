/* Keep navigation and Telegram links available before the match engine loads. */
(function (K) {
  "use strict";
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

  var tasks = {};
  K.spitViews = {};
  function load(kind) {
    if (tasks[kind]) return tasks[kind];
    var css = kind === "css";
    tasks[kind] = new Promise(function (resolve, reject) {
      var tag = document.createElement(css ? "link" : "script");
      function failed() {
        tag.remove();
        reject(new Error("Spit " + kind + " unavailable"));
      }
      tag.onerror = failed;
      tag.onload = function () {
        if (!css && (!K.spitViews.spit || !K.spitViews.spit_match)) return failed();
        resolve();
      };
      if (css) { tag.rel = "stylesheet"; tag.href = window.__KSPIT.css; tag.addEventListener("load", function () { K.stillStyles(); }); }
      else tag.src = window.__KSPIT.js;
      document.head.appendChild(tag);
    }).catch(function (err) { delete tasks[kind]; throw err; });
    return tasks[kind];
  }
  ["spit", "spit_match"].forEach(function (name) {
    K.screen(name, {
      title: "تف‌بازی", tab: "battle", skeleton: "detail",
      render: function (root, params, ctx) {
        return Promise.all([load("css"), load("js")]).then(function () {
          if (ctx.alive()) return K.spitViews[name].render(root, params, ctx);
        });
      }
    });
  });
})(window.K);
