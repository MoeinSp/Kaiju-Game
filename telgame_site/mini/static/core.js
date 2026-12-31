/* Kaiju Legends Mini App — the shared front-end layer (global `K`).

   A SCREEN MODULE is one file in static/screens/<name>.js (plus optional <name>.css). It is
   loaded automatically; it only talks to `K`:

     (function (K) {
       K.addIcons({ myicon: '<path d="..."/>' });            // optional, 24×24 stroke icons

       K.hub("battle", {                                       // a tile in a hub menu
         id: "hunt", title: "شکار", sub: "طلا و دی‌ان‌ای", icon: "target", color: "var(--fire)",
         go: "hunt", order: 10,
         badge: function (me) { return 0; }                    // optional number/"live" on the tile
       });

       K.screen("hunt", {
         title: "شکار",                                        // shown in the top bar
         tab: "battle",                                        // which bottom tab stays lit
         render: function (root, params, ctx) {                // root = empty <main>; return a Promise or nothing
           return K.api.get("hunt/").then(function (d) {
             root.innerHTML = "...";                           // build with K.* helpers
             K.on(root, "attack", function (el) {              // <button data-act="attack" data-id="3">
               K.api.post("hunt/attack/", { id: +el.dataset.id }, el).then(function (r) { ctx.reload(); });
             });
           });
         }
       });
     })(window.K);

   HUBS (bottom tabs): "home" (screen "home"), "creatures", "battle", "base", "more".
   Rules: NO emoji — use K.ic(name). Always escape game/player text with K.esc(). Numbers
   through K.n(). All requests through K.api (it adds auth, updates the top bar from
   `res`, and shows the server's error text as a toast). Persian UI text, informal tone.

   SPEED / ROBUSTNESS — what the core does for you, and what to prefer:
     * K.meFast(onChange) instead of K.refreshMe() at the top of a screen: it answers from memory
       and re-reads the profile in the background (K.refreshMe() waits for the network).
     * ctx.reload() re-draws IN PLACE: the old content stays (untouchable) until the new one is
       ready and the scroll position is kept. «back» returns to where the player was.
     * K.api.post ignores a second identical POST while the first is running (double tap);
       K.api.get retries a dropped connection once and gives up after 15 s; K.api.cached shares
       one request between simultaneous callers.
     * K.on(root, "act", fn) keeps ONE handler per action per root — binding again replaces it.
     * A K.every poll or a late callback must check ctx.alive() before touching the page.
     * Countdowns to a server timestamp use K.now() (server clock), not Date.now().
     * K.grid(list, fn, size, memo) remembers how far a list was opened; K.asset("img/x.jpg") gives
       a cache-for-ever URL of a static picture; K.hubRefresh() re-draws the open hub when your
       badge data arrives; a tile's `hall` may be a function(me) and `open(me)` exempts a player.   */

window.K = (function () {
  "use strict";
  var KQ = window.__KQ;   // the quality level, decided in shell.html before the first paint
  var K = {};

  // ───────────────────────── icons ─────────────────────────
  var ICONS = {
    coin: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5v9M14.5 9.6c-.5-.9-1.400-1.400-2.600-1.400-1.500 0-2.500.8-2.500 1.900 0 1.200.9 1.700 2.600 1.900 1.800.2 2.700.8 2.700 2s-1.100 1.900-2.700 1.900c-1.300 0-2.300-.6-2.800-1.500"/>',
    dna: '<path d="M7 3c0 5 10 5 10 9s-10 4-10 9M17 3c0 5-10 5-10 9s10 4 10 9M8.600 6.500h6.800M8.600 17.500h6.800M10 12h4"/>',
    gem: '<path d="M6.500 4h11L21 9 12 20 3 9z"/><path d="M3 9h18M9 4 7.500 9 12 20l4.500-11L15 4"/>',
    bolt: '<path d="M13.500 2.500 5 13.500h6l-1 8 8.500-11h-6z"/>',
    trophy: '<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 5.500H5a3 3 0 0 0 3 4.300M16 5.500h3a3 3 0 0 1-3 4.300M12 13v4M8.500 20.500h7M10 17h4l.6 3.500H9.400z"/>',
    heart: '<path d="M12 20s-7.500-4.600-7.500-10A4.300 4.300 0 0 1 12 7.300 4.300 4.300 0 0 1 19.500 10c0 5.400-7.500 10-7.500 10z"/>',
    sword: '<path d="M19.500 3.500 9 14M19.500 3.500l-4.500.6-8.200 8.200L9 14.500l1.700 2.200 8.200-8.200zM6 13l5 5M4 20l3.500-3.500"/>',
    swords: '<path d="M4 4l9 9M4 4l.5 4L13 16.500l1.500-1.500L16.500 13 8 4.500zM20 4l-9 9M20 4l-4 .5-2.500 2.500M4 20l3-3M20 20l-3-3M15.500 14.500l2.500 2.500M8.500 14.500 6 17"/>',
    shield: '<path d="M12 3 5 5.800v5.700c0 4.500 3 7.900 7 9.500 4-1.600 7-5 7-9.500V5.800z"/>',
    shieldcheck: '<path d="M12 3 5 5.800v5.700c0 4.500 3 7.900 7 9.500 4-1.600 7-5 7-9.500V5.800z"/><path d="m9.200 12 2 2 3.600-4"/>',
    wind: '<path d="M3 9h10.500a2.500 2.500 0 1 0-2.500-2.500M3 13h15a2.500 2.500 0 1 1-2.500 2.500M3 17h7.500a2 2 0 1 1-2 2"/>',
    power: '<path d="m6 13 6-6 6 6M6 18.500l6-6 6 6"/>',
    flask: '<path d="M9.500 3h5M10.500 3v6L5 18.500A1.700 1.700 0 0 0 6.500 21h11a1.700 1.700 0 0 0 1.500-2.500L13.500 9V3M7.800 14.500h8.400"/>',
    home: '<path d="M4 11 12 4l8 7v8.500a.5.500 0 0 1-.5.500H15v-6H9v6H4.500a.5.500 0 0 1-.5-.5z"/>',
    claw: '<path d="M6 4c1.500 4.500 1.500 9.500-1 15M12 3c1.500 5 1.500 11-.5 17M18 4c1.200 4.500 1 9.500-1.500 15"/>',
    chest: '<path d="M4 10.500a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4V19H4zM4 12.500h16M10 12.500V15h4v-2.500"/>',
    podium: '<path d="M9 21V8h6v13M3 21v-8h6M15 13h6v8M2.500 21h19"/>',
    star: '<path d="m12 3.200 2.700 5.500 6.100.9-4.400 4.300 1 6.100L12 17.100 6.600 20l1-6.100L3.200 9.600l6.100-.9z"/>',
    search: '<circle cx="10.800" cy="10.800" r="6.300"/><path d="m20 20-4.600-4.600"/>',
    close: '<path d="M6 6l12 12M18 6 6 18"/>',
    check: '<path d="m5 12.500 4.500 4.500L19 7.500"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    minus: '<path d="M5 12h14"/>',
    back: '<path d="M9 5l7 7-7 7"/>',
    chevron: '<path d="M15 5l-7 7 7 7"/>',
    up: '<path d="M12 19V5M5.500 11.500 12 5l6.500 6.500"/>',
    refresh: '<path d="M20 11a8 8 0 0 0-14.500-4.500L4 8M4 4v4h4M4 13a8 8 0 0 0 14.500 4.500L20 16M20 20v-4h-4"/>',
    clock: '<circle cx="12" cy="12" r="8.500"/><path d="M12 7.500V12l3 2"/>',
    hourglass: '<path d="M7 3.500h10M7 20.500h10M8 3.500c0 5 8 5 8 8.500s-8 3.500-8 8.500M16 3.500c0 5-8 5-8 8.500s8 3.500 8 8.500"/>',
    flame: '<path d="M12 21a6.300 6.300 0 0 0 6.300-6.300c0-3-1.800-4.700-3-6.700-.9-1.500-1.200-3-1.200-5-3 1.500-4.800 4-4.800 6.700 0 .9.200 1.700.5 2.400-1.300-.3-2.300-1.500-2.300-3.100-1.200 1.500-1.800 3.200-1.800 5.700A6.300 6.300 0 0 0 12 21z"/>',
    drop: '<path d="M12 3.200s6.300 6.400 6.300 11.300a6.300 6.300 0 0 1-12.600 0C5.700 9.600 12 3.200 12 3.200z"/>',
    mountain: '<path d="m3 19.500 6.500-12 3.500 6 2.500-3.500 5.500 9.500zM7.800 10.700l1.700 1.500 1.700-1.500"/>',
    crystal: '<path d="M12 2.500 17.500 9 12 21.500 6.500 9zM6.500 9h11M12 2.500v19"/>',
    atom: '<circle cx="12" cy="12" r="1.600"/><ellipse cx="12" cy="12" rx="9.500" ry="3.800"/><ellipse cx="12" cy="12" rx="9.500" ry="3.800" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="9.500" ry="3.800" transform="rotate(120 12 12)"/>',
    ring: '<circle cx="12" cy="14.500" r="6"/><path d="m9.500 4 2.500-1.500L14.500 4 12 8.500z"/>',
    vial: '<path d="M9 3h6M10 3v5.500L6.500 17a3 3 0 0 0 2.800 4h5.400a3 3 0 0 0 2.800-4L14 8.500V3M8.300 13.500h7.400"/>',
    tower: '<path d="M7 21V8L5.500 6.500v-3h3V5h2V3.500h3V5h2V3.500h3v3L17 8v13zM10.500 21v-4.500a1.500 1.500 0 0 1 3 0V21M4 21h16"/>',
    hall: '<path d="M3.500 9.500 12 4l8.500 5.500M5 9.500V19M9.700 9.500V19M14.300 9.500V19M19 9.500V19M3 19.500h18"/>',
    building: '<path d="M5 21V6l7-3 7 3v15M3 21h18M9 9h1.500M13.500 9H15M9 13h1.500M13.500 13H15M10.500 21v-4h3v4"/>',
    hammer: '<path d="M14 4l6 6-2.500 2.500-6-6zM12.500 8.500 4 17l3 3 8.500-8.500M9.500 3.500 14 4"/>',
    calendar: '<path d="M4 6.500h16v13H4zM4 10.500h16M8 4v4M16 4v4"/>',
    calcheck: '<path d="M4 6.500h16v13H4zM4 10.500h16M8 4v4M16 4v4M9.500 15.500l1.800 1.800 3.400-3.600"/>',
    users: '<circle cx="9" cy="8.500" r="3.300"/><path d="M2.800 19.500a6.200 6.200 0 0 1 12.400 0M16 5.500a3.300 3.300 0 0 1 0 6.200M18 14.300a6 6 0 0 1 3.300 5.200"/>',
    user: '<circle cx="12" cy="8.500" r="3.800"/><path d="M4.500 20a7.500 7.500 0 0 1 15 0"/>',
    medal: '<circle cx="12" cy="14.500" r="5.500"/><path d="m8.500 10.500-3-7h4L12 7l2.500-3.500h4l-3 7"/>',
    crown: '<path d="m3.500 8 4 4L12 5l4.500 7 4-4-1.800 10.500H5.300z"/>',
    wifi: '<path d="M3 9.500a13 13 0 0 1 18 0M6 13a8.700 8.700 0 0 1 12 0M9 16.300a4.300 4.300 0 0 1 6 0"/><circle cx="12" cy="19.300" r=".8"/>',
    lock: '<path d="M6.500 11h11v9h-11zM8.500 11V8a3.500 3.500 0 0 1 7 0v3"/>',
    gift: '<path d="M4 11h16v9.500H4zM3 7.500h18V11H3zM12 7.500v13M12 7.500c-1-3-5.500-3.500-5.500-1 0 1 1 1 5.500 1zM12 7.500c1-3 5.500-3.500 5.500-1 0 1-1 1-5.500 1z"/>',
    box: '<path d="m3.500 7.500 8.500-4 8.500 4v9l-8.500 4-8.500-4zM3.500 7.500l8.500 4 8.500-4M12 11.500v9"/>',
    egg: '<path d="M12 3c3.500 0 6.500 5.500 6.500 10a6.500 6.500 0 0 1-13 0C5.500 8.500 8.500 3 12 3z"/>',
    target: '<circle cx="12" cy="12" r="8.500"/><circle cx="12" cy="12" r="4.500"/><circle cx="12" cy="12" r=".9"/>',
    skull: '<path d="M5 11a7 7 0 0 1 14 0c0 2.500-1 4-2.500 5v3.500h-9V16C6 15 5 13.500 5 11zM10 19.500v-2M14 19.500v-2"/><circle cx="9.300" cy="11.500" r="1.400"/><circle cx="14.700" cy="11.500" r="1.400"/>',
    compass: '<circle cx="12" cy="12" r="8.500"/><path d="m15.500 8.500-2 5-5 2 2-5z"/>',
    flag: '<path d="M5 21V4M5 4.500c4-2 6 2 10 0v9c-4 2-6-2-10 0"/>',
    cart: '<path d="M3 4h2.500l2.200 11h10.600L20 7H7M9.500 19.500a1 1 0 1 0 0-.1M17 19.500a1 1 0 1 0 0-.1"/>',
    ticket: '<path d="M3.500 8a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4zM14 6v12"/>',
    wheel: '<circle cx="12" cy="12" r="8.500"/><circle cx="12" cy="12" r="2"/><path d="M12 3.500V10M12 14v6.500M3.500 12H10M14 12h6.500M6 6l4.600 4.600M13.400 13.400 18 18M18 6l-4.600 4.600M10.600 13.400 6 18"/>',
    info: '<circle cx="12" cy="12" r="8.500"/><path d="M12 11v5.500M12 7.800v.2"/>',
    warn: '<path d="M12 4 2.800 19.500h18.400zM12 10v4.500M12 17.200v.2"/>',
    list: '<path d="M8.500 6.500h11M8.500 12h11M8.500 17.500h11M4.500 6.500h.1M4.500 12h.1M4.500 17.500h.1"/>',
    grid: '<path d="M4 4h6.500v6.500H4zM13.500 4H20v6.500h-6.500zM4 13.500h6.500V20H4zM13.500 13.500H20V20h-6.500z"/>',
    more: '<circle cx="5.500" cy="12" r="1.300"/><circle cx="12" cy="12" r="1.300"/><circle cx="18.500" cy="12" r="1.300"/>',
    sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2.200"/><circle cx="9" cy="17" r="2.200"/>',
    swap: '<path d="M7 4v15M7 19l-3.500-3.500M7 19l3.500-3.500M17 20V5M17 5l-3.500 3.500M17 5l3.500 3.500"/>',
    food: '<path d="M6 3.500v7a3 3 0 0 0 3 3V21M6 3.500V9M9 3.500V9M12 3.500V10.500a3 3 0 0 1-3 3M17.500 21v-8M17.500 13c-2 0-3-2-3-5s1.500-4.500 3-4.500z"/>',
    send: '<path d="M20.500 3.500 3.500 10.500l6.500 3 3 6.500zM10 13.500l4.500-4.500"/>',
    map: '<path d="m3.500 6 5.500-2 6 2 5.500-2v14L15 20l-6-2-5.500 2zM9 4v14M15 6v14"/>',
    globe: '<circle cx="12" cy="12" r="8.500"/><path d="M3.500 12h17M12 3.500c2.500 2.500 3.800 5.300 3.800 8.500s-1.300 6-3.800 8.500c-2.500-2.500-3.800-5.300-3.800-8.500s1.300-6 3.800-8.500z"/>',
    spark: '<path d="M12 3v5M12 16v5M3 12h5M16 12h5M6 6l3 3M15 15l3 3M18 6l-3 3M9 15l-3 3"/>',
    doc: '<path d="M6 3.500h8l4 4v13H6zM14 3.500v4h4M9 12h6M9 15.500h6"/>',
    bell: '<path d="M6 16.500V11a6 6 0 0 1 12 0v5.500l1.500 2h-15zM10 20.500a2 2 0 0 0 4 0"/>',
    play: '<path d="M7.500 4.500v15l12-7.500z"/>'
  };
  K.icons = ICONS;
  K.addIcons = function (map) { for (var k in map) ICONS[k] = map[k]; };
  /* coin / dna / diamond are drawn in full colour (the same art as the resource bar) wherever they appear */
  K.ic = function (name, cls) {
    if (K.resourceIcon && K.resourceURL(name)) return K.resourceIcon(name, cls);
    return '<svg class="i ' + (cls || "") + '" viewBox="0 0 24 24" aria-hidden="true">' + (ICONS[name] || ICONS.info) + "</svg>";
  };
  K.EL_ICON = { fire: "flame", water: "drop", earth: "mountain", electric: "bolt", crystal: "crystal", plasma: "atom" };
  K.SLOT_ICON = { weapon: "sword", armor: "shield", rune: "ring", offhand: "vial" };

  // ───────────────────────── formatting ─────────────────────────
  K.esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  K.n = function (x) { return '<span class="num">' + Number(x || 0).toLocaleString("en-US") + "</span>"; };
  K.short = function (x) { x = Number(x || 0); return '<span class="num">' + (x >= 1e9 ? (x / 1e9).toFixed(1) + "B" : x >= 1e6 ? (x / 1e6).toFixed(1) + "M" : x >= 1e5 ? Math.round(x / 1e3) + "K" : x.toLocaleString("en-US")) + "</span>"; };
  /* the resource bar's numbers: at most 3 digits + a letter so four pills fit one phone row
     (84,400 → 84.4K, 100,000,000 → 100M). Rounded DOWN, so it never shows more than you have. */
  K.tiny = function (x) {
    x = Math.max(0, Number(x || 0));
    function cut(v, u) { var t = v >= 100 ? Math.floor(v) : v >= 10 ? Math.floor(v * 10) / 10 : Math.floor(v * 100) / 100; return String(t) + u; }
    return '<span class="num">' + (x >= 1e9 ? cut(x / 1e9, "B") : x >= 1e6 ? cut(x / 1e6, "M") : x >= 1e4 ? cut(x / 1e3, "K") : Math.floor(x).toLocaleString("en-US")) + "</span>";
  };
  /* «have / need» always reads left to right (two bare numbers around «/» flip in a RTL line) */
  K.frac = function (a, b) { return '<bdi class="num" dir="ltr">' + Number(a || 0).toLocaleString("en-US") + " / " + Number(b || 0).toLocaleString("en-US") + "</bdi>"; };
  K.pct = function (x) { return '<span class="num">' + Math.round(Number(x || 0) * 100) + "%</span>"; };
  /* seconds → «۲ ساعت و ۵ دقیقه» / «۴۵ ثانیه» */
  K.dur = function (sec) {
    sec = Math.max(0, Math.round(sec || 0));
    var d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
    if (d) return d + " روز" + (h ? " و " + h + " ساعت" : "");
    if (h) return h + " ساعت" + (m ? " و " + m + " دقیقه" : "");
    if (m) return m + " دقیقه" + (m < 5 && s ? " و " + s + " ثانیه" : "");
    return s + " ثانیه";
  };
  /* compact clock «01:23:45» */
  K.clock = function (sec) {
    sec = Math.max(0, Math.round(sec || 0));
    var h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60, p = function (v) { return (v < 10 ? "0" : "") + v; };
    return (h ? p(h) + ":" : "") + p(m) + ":" + p(s);
  };
  K.stars = function (k) { var s = '<span class="stars">'; for (var i = 1; i <= 5; i++) s += '<svg class="i f' + (i <= k ? " on" : "") + '" viewBox="0 0 24 24">' + ICONS.star + "</svg>"; return s + "</span>"; };
  K.rarLabel = function (r) {
    var m = K.meta && ((K.meta.equip_rarities && K.meta.equip_rarities[r]) || (K.meta.rarities && K.meta.rarities[r]));
    return m ? m.label : r;
  };
  K.equipRarityOrder = function () {
    return (K.meta && (K.meta.equip_rarity_order || K.meta.rarity_order)) || [];
  };
  K.elLabel = function (e) { var m = K.meta && K.meta.elements[e]; return m ? m.label : e; };
  K.slotLabel = function (s) { var m = K.meta && K.meta.slots[s]; return m ? m.label : s; };
  K.rarTag = function (r) { return '<span class="tag c-' + r + '">' + K.ic("gem") + K.esc(K.rarLabel(r)) + "</span>"; };
  K.elTag = function (e) { return '<span class="tag e-' + e + '">' + K.ic(K.EL_ICON[e] || "atom") + K.esc(K.elLabel(e)) + "</span>"; };
  K.tag = function (html, color, icon) { return '<span class="tag' + (color ? '" style="color:' + color + '"' : ' plain"') + ">" + (icon ? K.ic(icon) : "") + html + "</span>"; };
  /* amounts of the three currencies as coloured inline chips: K.amounts({coins:10,dna:2,diamonds:1,xp:5}) */
  K.amounts = function (o, sep) {
    var out = [];
    if (o.coins) out.push('<span class="t-coin b">' + K.ic("coin") + " " + K.n(o.coins) + "</span>");
    if (o.dna) out.push('<span class="t-dna b">' + K.ic("dna") + " " + K.n(o.dna) + "</span>");
    if (o.diamonds) out.push('<span class="t-diamond b">' + K.ic("diamond") + " " + K.n(o.diamonds) + "</span>");
    if (o.dust) out.push('<span class="t-coin b">' + K.ic("mdust") + " " + K.n(o.dust) + "</span>");
    if (o.energy) out.push('<span class="t-energy b">' + K.ic("bolt", "f") + " " + K.n(o.energy) + "</span>");
    if (o.xp) out.push('<span class="t-xp b">' + K.ic("up") + " " + K.n(o.xp) + " XP</span>");
    if (o.cup) out.push('<span class="t-cup b">' + K.ic("trophy") + " " + (o.cup > 0 ? "+" : "") + Number(o.cup) + "</span>");
    return out.join(sep || ' <span class="faint">·</span> ');
  };

  // ───────────────────────── Telegram shell ─────────────────────────
  var tg = window.Telegram && window.Telegram.WebApp;
  K.tg = tg;
  try { if (tg) { tg.ready(); tg.expand(); tg.setHeaderColor("#080b12"); tg.setBackgroundColor("#080b12"); if (tg.disableVerticalSwipes) tg.disableVerticalSwipes(); } } catch (e) {}
  K.haptic = function (kind) {
    try {
      if (!tg || !tg.HapticFeedback) return;
      if (kind === "ok") tg.HapticFeedback.notificationOccurred("success");
      else if (kind === "err") tg.HapticFeedback.notificationOccurred("error");
      else if (kind === "hit") tg.HapticFeedback.impactOccurred("medium");
      else if (kind === "heavy" || kind === "light" || kind === "rigid") tg.HapticFeedback.impactOccurred(kind);
      else tg.HapticFeedback.selectionChanged();
    } catch (e) {}
  };
  var initData = tg ? (tg.initData || "") : "";
  var devUser = new URLSearchParams(location.search).get("dev_user");

  // ───────────────────────── API ─────────────────────────
  K.cache = {};
  var inflight = {}, posting = {}, postSeq = 0;
  /* Screens open with no wait: the last answer of each GET is kept (memo), and a screen opened
     by the player (K.go / «back» / a tab — the reuseUntil window) is drawn from it at once
     while the server is asked again behind it; if the new answer differs, the screen is
     re-drawn in place (refreshShown). Polls, timers and ctx.reload after an action are outside
     that window and always wait for the server. K.prefetch fills the memo after the lobby. */
  var cacheAt = {};   // when each K.api.cached answer was read
  var memo = {}, pending = {}, reuseUntil = 0, freshUntil = 0, SKIP_MS = 3000, STALE_MS = 30 * 60 * 1000, MEMO_MAX = 300000;
  K.reuseRecent = function () { reuseUntil = Date.now() + 500; };
  // Bound the optional navigation cache independently of the player's working inventory.
  K.constrained = KQ.level === "low" || (navigator.hardwareConcurrency || 8) <= 4 || (navigator.deviceMemory || 8) <= 3;
  function trimMemo() {
    var keys = Object.keys(memo), budget = K.constrained ? 450000 : 1500000;
    var now = Date.now();
    keys.sort(function (a,b) { return memo[b].t - memo[a].t; });
    keys.forEach(function (path, i) {
      var m = memo[path];
      if (now - m.t > STALE_MS || i >= 48 || m.s.length > budget) delete memo[path];
      else budget -= m.s.length;
    });
  }
  function fetchGet(path) {
    var seq = postSeq, q = pending[path];
    if (q && q.seq === seq) return q.p;   // already on its way (a prefetch) and nothing was done since: share it
    var p = request("GET", path).then(function (j) {
      // an action that went out meanwhile may have changed this answer: it is not kept
      try { var s = JSON.stringify(j); if (seq === postSeq && s.length < MEMO_MAX) { memo[path] = { t: Date.now(), seq: seq, s: s }; trimMemo(); } } catch (e) {}
      return j;
    });
    pending[path] = { seq: seq, p: p };
    function done() { if (pending[path] && pending[path].p === p) delete pending[path]; }
    p.then(done, done);
    return p;
  }
  /* The screen `seq` showed an old answer and a different one has arrived: re-draw it in place
     (old content stays until the new is ready, scroll kept) — not under an open sheet, a field
     being typed in, or after the player acted (that action reloads the screen itself). */
  function refreshShown(seq, pseq) {
    var tries = 0;
    (function attempt() {
      if (seq !== renderSeq) return;
      var cur = current(), el = document.activeElement;
      var busy = !cur || !cur.shown || K.sheetOpen() || (el && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
      if (busy) { if (tries++ < 40) setTimeout(attempt, 400); return; }
      // an action went out meanwhile (the player's, or one the screen sends by itself, e.g. «plunder
      // seen»): the answer that just came may be older than it — re-read from the server instead
      if (pseq === postSeq) freshUntil = Date.now() + 500;
      paint(true);
    })();
  }
  /* Ask for these GETs now, quietly, so the screens behind them open instantly later.
     A path in `cachedPaths` goes into the per-session K.api.cached store its screen reads. */
  K.prefetch = function (paths, cachedPaths, alive) {
    cachedPaths = cachedPaths || [];
    var queue = paths.filter(function (p) { return cachedPaths.indexOf(p) >= 0 ? !K.cache[p] : !memo[p]; });
    function next() {
      var p = queue.shift();
      if (!p || document.visibilityState === "hidden" || (alive && !alive())) return;
      (cachedPaths.indexOf(p) >= 0 ? K.api.cached(p) : fetchGet(p)).catch(function () {}).then(next);
    }
    // Leave room for rendering on low-core phones. No change to artwork or frame rate.
    next();
    if (!K.constrained) next();
  };
  var GET_TIMEOUT = 15000, POST_TIMEOUT = 30000;
  /* Server clock − phone clock, in seconds (from the HTTP Date header). Countdowns to a server
     timestamp use K.now(), so a phone with a wrong clock still shows the right time left. */
  K.skew = 0;
  K.now = function () { return Date.now() / 1000 + K.skew; };
  function noteDate(header) {
    var t = header ? Date.parse(header) : NaN; if (isNaN(t)) return;
    var s = t / 1000 - Date.now() / 1000;
    K.skew = Math.abs(s) < 5 ? 0 : s;   // the header has 1 s resolution and arrives a little late: ignore small differences
  }
  /* One HTTP exchange → {r: Response, j: parsed body}. Rejects with err.network = true when the
     connection failed, the body was cut off, or nothing came back in `ms` (err.timeout = true). */
  function send(url, opts, ms) {
    var ctl = window.AbortController ? new AbortController() : null, timer = null, timedOut = false;
    if (ctl) { opts.signal = ctl.signal; timer = setTimeout(function () { timedOut = true; ctl.abort(); }, ms); }
    function fail() { clearTimeout(timer); var err = new Error("network"); err.network = true; err.timeout = timedOut; throw err; }
    var started = K.noteLatency && performance.now();
    return fetch(url, opts).then(function (r) {
      if (started != null && K.noteLatency) K.noteLatency(performance.now() - started);
      noteDate(r.headers.get("Date"));
      return r.text().then(function (t) { return JSON.parse(KQ.pics(t)); }).then(function (j) { clearTimeout(timer); return { r: r, j: j || {} }; }, function () {
        if (timedOut || r.ok) fail();            // a 200 whose JSON did not arrive whole is a network failure
        clearTimeout(timer); return { r: r, j: {} };   // an error page from the web server (502 …): not JSON
      });
    }, fail);
  }
  function request(method, path, body, btn) {
    var url = "/app/api/" + path + (devUser ? (path.indexOf("?") >= 0 ? "&" : "?") + "dev_user=" + encodeURIComponent(devUser) : "");
    var tries = 0;
    if (method === "POST") {
      reuseUntil = 0;   // whatever the screen reads after an action comes from the server
      // the kept answers of the same feature (dungeon/start/ → dungeon/…) are out of date now: a
      // screen of it opened next must wait for the server, not show the state before the action
      var mod = path.split("/")[0] + "/";
      for (var k in memo) if (k.indexOf(mod) === 0) delete memo[k];
    }
    if (btn) btn.classList.add("busy");
    function attempt() {
      var opts = { method: method, headers: { "X-Tg-Init-Data": initData } };
      if (method === "POST") { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body || {}); }
      return send(url, opts, method === "GET" ? GET_TIMEOUT : POST_TIMEOUT).catch(function (err) {
        // a read is safe to repeat: one silent retry hides a dropped connection (never for POST)
        if (method === "GET" && !err.timeout && tries++ < 1) return new Promise(function (ok) { setTimeout(ok, 600); }).then(attempt);
        throw err;
      });
    }
    return attempt().then(function (x) {
      var r = x.r, j = x.j;
      if (j && j.res) {
        // more alchemy seals than before this action: the next result sheet links to the furnace
        // (the next action forgets it, so an old gain never shows under another prize)
        if (method === "POST" && r.ok && K.res && path !== "profile/coach/") {
          var got = j.res.seals - K.res.seals;
          sealGain = got > 0 ? { n: got, at: Date.now() } : null;
          if (got > 0) { K.badges.market = (Number(K.badges.market) || 0) + got; paintDots(); }
        }
        K.setRes(j.res);
      }
      if (!r.ok) {
        var e = new Error(j.error && r.status !== 401 && r.status !== 404 && r.status !== 405 ? j.error
          : r.status === 401 ? (initData ? "نشستت تموم شده. مینی‌اپ رو ببند و دوباره از ربات بازش کن." : "این صفحه فقط از داخل تلگرام باز می‌شه.")
          : r.status >= 500 ? "سرور الان جواب نمی‌ده. کمی بعد دوباره امتحان کن." : "این کار الان ممکن نیست.");
        e.status = r.status; e.code = j.code; e.data = j; throw e;
      }
      if (method === "POST") { postSeq++; meStale = true; if(K.actionSound) K.actionSound(path,body||{}); if(j.seal_notes && j.seal_notes.length) K.toast(j.seal_notes.join(" · "),"ok"); if(j.skill_stones) K.toast("+"+Number(j.skill_stones)+" سنگ مهارت","ok"); }   // an action may have changed the profile
      return j;
    }, function (err) {
      err.message = !err.timeout ? "اتصال برقرار نشد. اینترنتت رو چک کن."
        : method === "GET" ? "اتصال خیلی کنده. دوباره امتحان کن."
        : "جواب سرور نرسید. صفحه رو تازه کن تا نتیجه رو ببینی.";
      if (method === "POST") { postSeq++; meStale = true; }   // it may have gone through all the same
      throw err;
    }).finally(function () { if (btn) btn.classList.remove("busy"); });
  }
  /* A refusal code a module handles itself instead of the error toast: K.onCode.team = function (err) {…} */
  K.onCode = {};
  K.api = {
    /* GET (no toast on error — screens show an error state through the router). A dropped
       connection is retried once by itself; it gives up after 15 s. */
    get: function (path) {
      var m = memo[path], now = Date.now();
      // the re-draw refreshShown asked for: the answer that has just arrived
      if (m && now < freshUntil && m.seq === postSeq) return Promise.resolve(JSON.parse(m.s));
      if (m && now < reuseUntil && now - m.t < STALE_MS) {
        // opened by the player: draw the kept answer now, check it with the server behind it
        // (an answer from the last few seconds with no action since is simply used)
        if (now - m.t > SKIP_MS || m.seq !== postSeq) {
          var seq = renderSeq, pseq = postSeq;
          // re-draw when the answer changed, or when an action went out meanwhile (then the
          // screen re-reads: this answer may predate it, see refreshShown)
          fetchGet(path).then(function () { if (pseq !== postSeq || (memo[path] && memo[path].s !== m.s)) refreshShown(seq, pseq); }).catch(function () {});
        }
        return Promise.resolve(JSON.parse(m.s));
      }
      return fetchGet(path);
    },
    /* GET with a per-session cache (use for lists that only change through your own actions;
       call K.invalidate(path) after changing them). Two callers asking at the same moment
       share one request. */
    cached: function (path) {
      if (K.cache[path]) {
        // opened by the player and kept a while (the lobby prefetch, an earlier visit): check it
        // behind the screen too — the bot may have changed it (a new kaiju, a gear drop …)
        var at = cacheAt[path] || 0, now = Date.now();
        if (now < reuseUntil && now - at > SKIP_MS && !inflight[path]) {
          var seq = renderSeq, pseq = postSeq, before = JSON.stringify(K.cache[path]);
          inflight[path] = request("GET", path).then(function (j) {
            delete inflight[path];
            if (pseq !== postSeq) return;   // an action since: its own invalidate/reload decides
            K.cache[path] = j; cacheAt[path] = Date.now();
            if (JSON.stringify(j) !== before) refreshShown(seq, pseq);
          }, function () { delete inflight[path]; });
        }
        return Promise.resolve(K.cache[path]);
      }
      if (inflight[path]) return inflight[path];
      var p = request("GET", path).then(function (j) { if (inflight[path] === p) { K.cache[path] = j; cacheAt[path] = Date.now(); delete inflight[path]; } return j; },
                                         function (err) { if (inflight[path] === p) delete inflight[path]; throw err; });
      inflight[path] = p; return p;
    },
    /* POST. `btn` (optional) gets a spinner while it runs. A failed action shows the server's
       message as a toast AND rejects, so `.then` only runs on success.
       A second identical POST (same path + body, or the same button) fired while the first is
       still running is IGNORED — its promise never settles — so a double tap cannot buy twice. */
    post: function (path, body, btn, quiet) {
      var key; try { key = path + "\n" + JSON.stringify(body || {}); } catch (e) { key = path; }
      if (posting[key] || (btn && btn._kbusy)) return new Promise(function () {});
      posting[key] = true; if (btn) btn._kbusy = true;
      return request("POST", path, body, btn).then(async function(result) {
        try {
          if (K.evolve && result && !document.hidden) {
            const items = Array.isArray(result.results) ? result.results : [result];
            for (const item of items) if (item && item.evolution) await K.evolve(item.evolution);
          }
        } catch (_) { /* A visual effect must never turn a paid action into a failed request. */ }
        return result;
      }).catch(function (err) {
        if (quiet) throw err;     // a background save (4th argument): no toast, no buzz
        K.haptic("err");
        // out of energy → the toast offers the refill screen (registered by the shop module)
        // short of energy / gold → the way out as a sheet (08_offers.js), at most every 45 s; else a toast
        if ((err.code === "energy" || err.code === "gold") && K.offers && K.offers.need(err.code, err.message)) { /* shown */ }
        else if (err.code === "energy" && K.hasScreen("sh_energy")) K.toast(err.message, "err", { label: "شارژ انرژی", run: function () { K.go("sh_energy"); } });
        else if (K.onCode[err.code]) K.onCode[err.code](err);   // a module answers this refusal with its own way out
        else K.toast(err.message, "err");
        throw err;
      }).finally(function () { delete posting[key]; if (btn) btn._kbusy = false; });
    }
  };
  /* Forget cached lists: K.invalidate("profile/creatures/", "profile/equipment/"). A request for
     that path that is still on its way is not stored either. */
  K.invalidate = function () { for (var i = 0; i < arguments.length; i++) { delete K.cache[arguments[i]]; delete inflight[arguments[i]]; delete memo[arguments[i]]; } };

  // ───────────────────────── HUD ─────────────────────────
  var hudIn = document.getElementById("hud-in");
  hudIn.addEventListener("click", function (ev) { var b = ev.target.closest("[data-go]"); if (b && K.hasScreen(b.dataset.go)) { K.haptic(); K.go(b.dataset.go); } });
  K.res = null;
  var resShown = "", energyTimer = null;
  var RES_TITLE = { coins: "طلا", dna: "دی‌ان‌ای", diamonds: "الماس", energy: "انرژی", cup: "کاپ" };
  /* the bottom tabs: small colourful drawings (32×32). The open tab is full colour with a gold
     label; the others are dimmed (core.css nav.tabs). */
  var TAB_SOLID = {
    home: '<path d="M5 15.5 16 5.5l11 10V27a1 1 0 0 1-1 1h-7v-7.5h-6V28H6a1 1 0 0 1-1-1z" fill="#3b82f6" stroke="#0b1530" stroke-width="2" stroke-linejoin="round"/><path d="M13 28v-7.5h6V28" fill="#ffd257" stroke="#0b1530" stroke-width="2" stroke-linejoin="round"/><path d="M2.8 15.2 16 3.6l13.2 11.6" fill="none" stroke="#ef4444" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>',
    creatures: '<path d="M6 5.5l5 5h10l5-5V18c0 6-4.5 10-10 10S6 24 6 18z" fill="#a855f7" stroke="#1d0b30" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="17" r="2.7" fill="#fff"/><circle cx="20" cy="17" r="2.7" fill="#fff"/><circle cx="12.6" cy="17.4" r="1.25" fill="#1d0b30"/><circle cx="20.6" cy="17.4" r="1.25" fill="#1d0b30"/><path d="M13 23q3 2 6 0" fill="none" stroke="#1d0b30" stroke-width="1.8" stroke-linecap="round"/>',
    battle: '<path d="M4.5 3.5h4l12 12-3 3-13-13zM27.5 3.5h-4l-12 12 3 3 13-13z" fill="#dbe4f0" stroke="#0f172a" stroke-width="1.8" stroke-linejoin="round"/><path d="M7.6 19.4l5 5-1.8 1.8-1.5-1.5-3 3-2-2 3-3-1.5-1.5zM24.4 19.4l-5 5 1.8 1.8 1.5-1.5 3 3 2-2-3-3 1.5-1.5z" fill="#f59e0b" stroke="#0f172a" stroke-width="1.6" stroke-linejoin="round"/>',
    base: '<path d="M4 28V10.5h4.5v3h3.5v-3h4v3h4v-3h3.5v3H28V28z" fill="#f97316" stroke="#2a1003" stroke-width="2" stroke-linejoin="round"/><path d="M13 28v-5.5a3 3 0 0 1 6 0V28z" fill="#2a1003"/><path d="M16 10.5V3.2l6 2.1-6 2.2" fill="#ef4444" stroke="#2a1003" stroke-width="1.6" stroke-linejoin="round"/>',
    more: '<rect x="4" y="4" width="10.4" height="10.4" rx="3" fill="#22c55e" stroke="#052e16" stroke-width="2"/><rect x="17.6" y="4" width="10.4" height="10.4" rx="3" fill="#06b6d4" stroke="#05202e" stroke-width="2"/><rect x="4" y="17.6" width="10.4" height="10.4" rx="3" fill="#eab308" stroke="#2e2405" stroke-width="2"/><rect x="17.6" y="17.6" width="10.4" height="10.4" rx="3" fill="#ec4899" stroke="#2e0516" stroke-width="2"/>'
  };
  /* the resource bar's icons: small solid coins in the resource's colour (gold, gem, energy) */
  K.hudIcon = function(key) { return K.resourceIcon(key); };
  var GEAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M13.4 2l.6 2.4c.6.2 1.2.4 1.7.7l2.1-1.3 2 2-1.3 2.1c.3.5.5 1.1.7 1.7l2.4.6v2.8l-2.4.6c-.2.6-.4 1.2-.7 1.7l1.3 2.1-2 2-2.1-1.3c-.5.3-1.1.5-1.7.7l-.6 2.4h-2.8l-.6-2.4a7 7 0 0 1-1.7-.7l-2.1 1.3-2-2 1.3-2.1a7 7 0 0 1-.7-1.7L2.4 13.4v-2.8l2.4-.6c.2-.6.4-1.2.7-1.7L4.2 6.2l2-2 2.1 1.3c.5-.3 1.1-.5 1.7-.7L10.6 2zM12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z"/></svg>';
  /* The resource bar: gold, DNA, diamonds and energy as dark pills (a coloured coin, the number, a
     green «+» that opens the store / exchange) and a gear for the settings. Cups live on their own screen.
     05_fx.js wraps this (count-up, flying rewards) and relies on .res.t-<key> > .ri / b; a reward
     whose pill is not here (cup) simply rolls without flying. */
  /* a very narrow phone: if the pills still overflow the row, drop to the tight look */
  function hudFit() {
    var hud = hudIn.parentElement; hud.classList.remove("tight", "tight2");
    if (hudIn.scrollWidth > hudIn.clientWidth + 1) hud.classList.add("tight");
    if (hudIn.scrollWidth > hudIn.clientWidth + 1) hud.classList.add("tight2");
  }
  window.addEventListener("resize", function () { if (resShown) hudFit(); });
  K.setRes = function (res) {
    if (!res) return;
    var prev = K.res; K.res = res;
    // every response carries `res`; the bar is only rebuilt when a number really changed
    var shown = [res.coins, res.dna, res.diamonds, res.energy, res.max_energy].join("|");
    if (shown !== resShown) {
      resShown = shown;
      // gold / diamonds open the real-money «خرید» store (sh_buy), not the daily gold shop
      // DNA's «+» opens the exchange (gold → DNA)
      var items = [["coin", "coins", K.tiny(res.coins), "sh_buy"], ["dna", "dna", K.tiny(res.dna), "sh_exchange"],
                   ["gem", "diamonds", K.tiny(res.diamonds), "sh_buy"],
                   ["energy", "energy", Number(res.energy) + "<small>/" + res.max_energy + "</small>", "sh_energy"]];
      hudIn.innerHTML = items.map(function (it) {
        var changed = prev && prev[it[1]] !== res[it[1]];
        return '<button class="res t-' + it[0] + " plus" + (changed ? " bump" : "") + '" data-go="' + it[3] + '" title="' + RES_TITLE[it[1]] + '">' +
          '<i class="ri">' + K.hudIcon(it[0]) + '</i><b class="num">' + it[2] + '</b><i class="rp">+</i></button>';
      }).join("") + '<button class="hud-gear" data-go="so_settings" title="تنظیمات">' + GEAR + "</button>";
      hudFit();
    }
    // energy refills by itself: ask again when the server said the next point is due
    clearTimeout(energyTimer);
    if (res.energy < res.max_energy && res.energy_in > 0) {
      energyTimer = setTimeout(function () { if (!document.hidden && K.me) K.refreshMe(true).catch(function () {}); }, (Number(res.energy_in) + 1) * 1000);
    }
  };

  // ───────────────────────── toasts, sheet, dialogs ─────────────────────────
  var toasts = document.getElementById("toasts");
  /* K.toast("متن", "ok"|"err", {label: "شارژ", run: fn}) — the optional third argument adds a tappable action. */
  var lastToast = "", lastToastAt = 0;
  K.toast = function (text, kind, action) {
    text = String(text == null ? "" : text); if (!text) return;
    // the same message twice in a row (two failed taps, two modules reporting one error) shows once
    var sig = kind + "|" + text, now = Date.now();
    if (sig === lastToast && now - lastToastAt < 1500) return;
    lastToast = sig; lastToastAt = now;
    var el = document.createElement("div");
    el.className = "toast " + (kind === "err" ? "err" : "ok");
    el.innerHTML = K.ic(kind === "err" ? "warn" : "check") + "<span>" + K.esc(text) + "</span>" + (action ? '<button class="tact">' + K.esc(action.label) + "</button>" : "");
    el.style.pointerEvents = "auto";
    el.onclick = function () { el.remove(); };   // tap to dismiss
    if (action) el.querySelector(".tact").onclick = function (ev) { ev.stopPropagation(); el.remove(); action.run(); };
    toasts.appendChild(el);
    while (toasts.children.length > 3) toasts.removeChild(toasts.firstChild);
    setTimeout(function () { el.classList.add("out"); setTimeout(function () { el.remove(); }, 260); }, action ? 5000 : kind === "err" ? 3600 : 2200);
  };
  var sheet = document.getElementById("sheet"), sheetBox = document.getElementById("sheet-box"), sheetClose = null;
  /* Bottom sheet. `html` is the content; returns the box element so you can K.on(box, ...).
     opts.onClose runs when it is dismissed. Close it with K.closeSheet(). */
  K.sheet = function (html, opts) {
    // a FRESH inner element per sheet: listeners a caller adds to the returned node die with it
    // (they used to pile up on the one shared box and fire in every later sheet)
    // a sheet opened over a waiting K.confirm / K.pickCreature / K.reward: that promise is settled
    // (as "dismissed") instead of hanging for ever. A module's own onClose keeps the old
    // behaviour: it only runs when its sheet is really closed.
    var prev = sheetClose; sheetClose = null;
    if (prev && prev.settle) { try { prev(); } catch (e) { console.error(e); } }
    sheetBox.innerHTML = '<button class="x" data-close aria-label="بستن">' + K.ic("close") + '</button><div class="sheet-in"></div>';
    var inner = sheetBox.lastChild; inner.innerHTML = html;
    sheetBox.scrollTop = 0; sheet.classList.add("open"); sheet.setAttribute("aria-hidden", "false"); document.body.classList.add("sheet-open");
    sheetClose = opts && opts.onClose; K.haptic();
    return inner;
  };
  function settle(fn) { fn.settle = true; return fn; }
  K.sheetOpen = function () { return sheet.classList.contains("open"); };
  K.closeSheet = function () {
    if (!sheet.classList.contains("open")) return;
    sheet.classList.remove("open"); sheet.setAttribute("aria-hidden", "true"); document.body.classList.remove("sheet-open");
    var f = sheetClose; sheetClose = null; if (f) f();
  };
  sheet.addEventListener("click", function (ev) { if (ev.target.closest("[data-close]")) K.closeSheet(); });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") K.closeSheet(); });
  /* K.confirm({title, text, ok: "بفرست", cancel: "نه", danger: false, icon: "warn"}) → Promise<boolean> */
  K.confirm = function (o) {
    return new Promise(function (resolve) {
      var done = false;
      var box = K.sheet('<div class="grab"></div><div class="loot"><div class="burst" style="color:' + (o.danger ? "var(--bad)" : "var(--accent)") + ';background:none;border-color:currentColor">' + K.ic(o.icon || (o.danger ? "warn" : "info")) + "</div>" +
        "<h3>" + K.esc(o.title || "مطمئنی؟") + "</h3>" + (o.html || (o.text ? "<p>" + K.esc(o.text) + "</p>" : "")) + "</div>" +
        '<div class="pad btns" style="margin-top:14px"><button class="btn" data-no>' + K.esc(o.cancel || "نه") + '</button><button class="btn ' + (o.danger ? "danger" : "primary") + '" data-yes>' + K.esc(o.ok || "آره") + "</button></div>",
        { onClose: settle(function () { if (!done) resolve(false); }) });
      box.querySelector("[data-yes]").onclick = function () { done = true; K.closeSheet(); resolve(true); };
      box.querySelector("[data-no]").onclick = function () { K.closeSheet(); };
    });
  };
  /* Reward reveal. K.reward({title, text, coins, dna, diamonds, xp, energy, cup, extra: ["…html…"],
     creatures: [creatureDict], items: [{name,rarity,level,img}], button: "عالیه"}) → Promise (resolves when closed) */
  /* «برو سر کوره» under a result sheet, only when that very action brought alchemy seals (whatever
     the screen: boxes, chests, boss, cup, war …) and alchemy is open for this player. */
  var sealGain = null;
  K.sealLink = function () {
    var g = sealGain, t = K.hubTile("market"); sealGain = null;
    if (!g || Date.now() - g.at > 120000 || !t || !K.unlocked("base") || K.hallNeed(t, K.me || {})) return "";
    return '<button class="btn block seal-link" data-seal-go>' + K.ic("flask") + g.n + " مُهر گرفتی؛ برو سر کوره</button>";
  };
  sheet.addEventListener("click", function (ev) {
    if (!ev.target.closest("[data-seal-go]")) return;
    K.closeSheet(); setTimeout(function () { K.go("mk_market"); }, 0);   // after whatever the sheet's own «close» does
  });
  K.reward = function (o) {
    return new Promise(function (resolve) {
      var chips = [];
      [["coins", "coin", "t-coin"], ["dna", "dna", "t-dna"], ["diamonds", "diamond", "t-diamond"], ["dust", "mdust", "t-coin"], ["shards", "mshard", "t-gold"], ["energy", "bolt", "t-energy"], ["xp", "xp", "t-xp"]].forEach(function (c) {
        if (o[c[0]]) chips.push('<span class="it ' + c[2] + '">' + K.ic(c[1]) + '<span style="color:var(--text)">+' + Number(o[c[0]]).toLocaleString("en-US") + (c[0] === "xp" ? " XP" : "") + "</span></span>");
      });
      if (o.cup) chips.push('<span class="it t-cup">' + K.ic("trophy") + '<span style="color:var(--text)" class="num">' + (o.cup > 0 ? "+" : "") + o.cup + "</span></span>");
      (o.extra || []).forEach(function (h) { chips.push('<span class="it">' + h + "</span>"); });
      var cards = (o.creatures || []).map(function (c) { return K.creatureTile(c, { tag: "div" }); }).concat((o.items || []).map(function (e) { return K.itemTile(e, { tag: "div" }); })).join("");
      var box = K.sheet('<div class="grab"></div><div class="loot"><div class="burst">' + K.ic(o.icon || "gift") + "</div><h3>" + K.esc(o.title || "جایزه گرفتی!") + "</h3>" +
        (o.text ? "<p>" + K.esc(o.text) + "</p>" : "") + (chips.length ? '<div class="items">' + chips.join("") + "</div>" : "") + (cards ? '<div class="cards">' + cards + "</div>" : "") + "</div>" +
        '<div class="pad" style="margin-top:16px">' + K.sealLink() + '<button class="btn primary block" data-close>' + K.esc(o.button || "عالیه") + "</button></div>", { onClose: settle(function () { resolve(); }) });
      K.haptic("ok"); return box;
    });
  };

  // ───────────────────────── shared components ─────────────────────────
  /* `ref` (optional) = {hp, atk, def, spd} to measure against (e.g. the player's best in each):
     each stat then gets a bar showing how close it is. */
  K.statGrid = function (c, ref) {
    function one(k, icon, cls, label) {
      var bar = ref && ref[k] > 0 ? '<i class="sb"><i style="width:' + Math.max(4, Math.min(100, 100 * c[k] / ref[k])).toFixed(0) + '%"></i></i>' : "";
      return '<div class="stat ' + k + '">' + K.ic(icon, cls) + "<b>" + K.n(c[k]) + "</b><small>" + label + "</small>" + bar + "</div>";
    }
    return '<div class="stats' + (ref ? " bars" : "") + '">' + one("hp", "heart", "f", "جان") + one("atk", "attack", "", "حمله") +
      one("def", "shield", "", "دفاع") + one("spd", "agility", "", "سرعت") + "</div>";
  };
  /* A creature in the image grid. opts: {tag:"button"|"div", attrs:'data-act="x"', sel:bool, dim:bool, flag:"متن"} */
  K.creatureTile = function (c, opts) {
    opts = opts || {}; var tag = opts.tag || "button";
    var flag = opts.flag ? '<span class="flag new">' + K.esc(opts.flag) + "</span>" : c.active ? '<span class="flag act">' + K.ic("check") + "فعال</span>" : c.busy ? '<span class="flag busy">' + K.ic("clock") + "مشغول</span>" : "";
    return "<" + tag + ' class="tile ' + c.rarity + K.shadowCls(c) + (opts.sel ? " sel" : "") + (opts.dim ? " dim" : "") + '" data-creature="' + (c.id || "") + '" data-el="' + (c.element || "") + '" ' + (opts.attrs || "") + ">" +
      '<img class="pic" loading="lazy" decoding="async" src="' + c.img + '" alt=""><span class="shade"></span>' + K.shadowFx(c) + flag +
      '<span class="el e-' + c.element + '">' + K.ic(K.EL_ICON[c.element] || "atom") + "</span>" +
      // the rarity is also written out: colour alone must never be the only difference
      '<span class="body"><span class="nm">' + K.esc(c.name) + '</span><span class="rl c-' + c.rarity + '">' + K.esc(K.rarLabel(c.rarity)) + '</span><span class="sub">' + K.stars(c.star) + (c.power != null ? '<span class="p">' + K.ic("power") + K.n(c.power) + "</span>" : "") + "</span></span></" + tag + ">";
  };
  /* An equipment piece in the image grid. e: {id,name,slot,rarity,level,power?,img,on?} */
  K.itemTile = function (e, opts) {
    opts = opts || {}; var tag = opts.tag || "button";
    return "<" + tag + ' class="tile ' + e.rarity + (opts.sel ? " sel" : "") + (opts.dim ? " dim" : "") + '" data-equip="' + (e.id || "") + '" ' + (opts.attrs || "") + ">" +
      '<img class="pic" loading="lazy" decoding="async" src="' + e.img + '" alt=""><span class="shade"></span>' +
      (e.on ? '<span class="flag act">' + K.ic("check") + "پوشیده</span>" : "") + '<span class="lvl num">+' + e.level + "</span>" +
      '<span class="body"><span class="nm">' + K.esc(e.name) + '</span><span class="sub"><span>' + K.esc(K.slotLabel(e.slot)) + "</span>" + (e.power != null ? '<span class="p">' + K.ic("power") + K.n(e.power) + "</span>" : "") + "</span></span></" + tag + ">";
  };
  /* Compact row: thumbnail + name + tags + power. c = creatureDict (or {name,img,rarity,element,star,level,power}) */
  /* «فرم سیاه» (game/shadow.py): c.shadow = level 0..5. The class drives the animated aura in
     core.css; the badge names the level. */
  K.shadowCls = function (c) { return c && c.shadow ? " shadow s" + c.shadow : ""; };
  K.shadowFx = function (c) {
    return c && c.shadow ? '<span class="aura" aria-hidden="true"><i></i><i></i><i></i></span><span class="shadow-tag">فرم سیاه ' + K.n(c.shadow) + "</span>" : "";
  };
  K.fighter = function (c, sub) {
    return '<div class="fighter ' + (c.rarity || "") + K.shadowCls(c) + '"><img class="tile ' + (c.rarity || "") + '" style="box-shadow:0 0 0 1.5px var(--rc,var(--line))" loading="lazy" decoding="async" src="' + c.img + '" alt=""><div class="grow"><div class="nm cut">' + K.esc(c.name) + "</div>" +
      '<div class="sm muted">' + (c.star ? K.stars(c.star) + " " : "") + (c.level ? "سطح " + K.n(c.level) : "") + "</div>" + (sub || "") + "</div>" +
      (c.power != null ? '<span class="pw">' + K.ic("power") + K.n(c.power) + "</span>" : "") + "</div>";
  };
  /* Element-advantage line for a duel: returns {html, mine:bool, theirs:bool}. Same rule as the bot:
     advantage = exactly +20% power. */
  K.advantage = function (mine, theirs) {
    var s = (K.meta && K.meta.strong_against) || {}, m = (s[mine] || []).indexOf(theirs) >= 0, t = (s[theirs] || []).indexOf(mine) >= 0;
    return { mine: m, theirs: t, html: m ? '<span class="tag" style="color:var(--good)">' + K.ic("up") + "برتری با تو: +۲۰٪ قدرت</span>"
      : t ? '<span class="tag" style="color:var(--bad)">' + K.ic("warn") + "برتری با حریف: +۲۰٪ قدرت</span>" : '<span class="tag plain">بدون برتری عنصری</span>' };
  };
  /* Progress bar: K.bar(0.4, "gold"|"good"|"bad"|"", "thick") */
  K.bar = function (ratio, kind, extra) { return '<div class="progress ' + (kind || "") + " " + (extra || "") + '"><i style="width:' + Math.max(0, Math.min(100, (ratio || 0) * 100)).toFixed(1) + '%"></i></div>'; };
  /* Empty / error state */
  K.state = function (icon, title, text, btnHtml) { return '<div class="state" data-ic="' + K.esc(icon) + '"><div class="big">' + K.ic(icon) + "</div><b>" + K.esc(title) + "</b>" + K.esc(text || "") + (btnHtml ? "<br>" + btnHtml : "") + "</div>"; };
  /* Loading placeholder shown while a screen's render() is running. A screen picks one with
     `skeleton: "grid" | "hub" | "detail" | "list"` in its K.screen definition (default: three blocks). */
  K.skeleton = function (kind) {
    var i, g;
    if (kind === "grid") { g = '<div class="sk" style="height:44px;margin-bottom:10px"></div><div class="grid">'; for (i = 0; i < 9; i++) g += '<div class="sk" style="aspect-ratio:1/1;border-radius:14px"></div>'; return g + "</div>"; }
    if (kind === "hub") { g = '<div class="sk" style="height:132px;margin-bottom:12px"></div><div class="hub">'; for (i = 0; i < 6; i++) g += '<div class="sk" style="height:112px"></div>'; return g + "</div>"; }
    if (kind === "detail") return '<div class="sk" style="aspect-ratio:16/10;margin-bottom:12px"></div><div class="sk" style="height:74px;margin-bottom:12px"></div><div class="sk" style="height:150px"></div>';
    if (kind === "list") { g = ""; for (i = 0; i < 6; i++) g += '<div class="sk" style="height:62px;margin-bottom:9px"></div>'; return g; }
    return '<div class="sk" style="height:110px;margin-bottom:12px"></div><div class="sk" style="height:220px;margin-bottom:12px"></div><div class="sk" style="height:140px"></div>';
  };
  /* Live countdown: put <span class="timer" data-until="<unix seconds>"></span> (or data-left="<seconds from now>")
     in your HTML and call K.timers(root, onDone). Text updates every second; onDone(el) fires once at zero. */
  K.timers = function (root, onDone) {
    var els = Array.prototype.slice.call(root.querySelectorAll("[data-until],[data-left]"));
    if (!els.length) return;
    var now0 = K.now(), id = null, seen = false, born = Date.now();
    els.forEach(function (el) { if (el.dataset.left != null && el.dataset.until == null) el.dataset.until = now0 + Number(el.dataset.left); });
    function tick(first) {
      var now = K.now(), live = 0;
      els.forEach(function (el) {
        if (el._done) return;
        // the first pass also FILLS elements that are not in the page yet (a screen is built
        // off-screen and attached when ready) — they used to stay empty for a second
        var conn = el.isConnected;
        if (conn) { seen = true; live++; } else if (first !== true) return;
        var left = Number(el.dataset.until) - now;
        if (left <= 0) {
          el.classList.add("done"); el.innerHTML = K.ic("check") + (el.dataset.done || "آماده");
          if (conn) { el._done = true; live--; if (onDone) onDone(el); }   // onDone only once it is on screen, as before
        } else el.innerHTML = K.ic("clock") + '<span class="num">' + (el.dataset.fmt === "long" ? K.dur(left) : K.clock(left)) + "</span>";
      });
      // nothing left to count (all done, or the block was re-drawn / closed): stop this interval
      // instead of letting one pile up per re-draw until the player leaves the screen
      if (id !== null && !live && (seen || Date.now() - born > 30000)) clearInterval(id);
    }
    tick(true); id = K.every(1000, tick);
  };
  /* A tile grid that draws `size` tiles and a «نمایش بیشتر» button for the rest (big accounts own thousands of pieces):
     html = K.grid(list, function (x) { return K.itemTile(x); })
     Optional 4th argument: an object you keep (e.g. per screen). K.grid stores in `memo.at` how many
     tiles are open and starts from there next time — so «back» shows the list as far as it was opened.
     Set memo.at = 0 when the list itself changes (another filter). */
  var grids = {}, gridSeq = 0;
  function moreLabel(n) { return 'نمایش بیشتر <span class="num">(' + Number(n).toLocaleString("en-US") + ")</span>"; }
  K.grid = function (list, fn, size, memo) {
    size = size || 90; var id = ++gridSeq, at = Math.min(list.length, Math.max(size, (memo && memo.at) || 0));
    if (list.length > at) grids[id] = { list: list, fn: fn, at: at, size: size, memo: memo || null };
    // A collection filter can replace a large list repeatedly without navigating.
    if (id > 24 && !document.getElementById("kg" + (id - 24))) delete grids[id - 24];
    if (memo) memo.at = at;
    return '<div class="grid" id="kg' + id + '">' + list.slice(0, at).map(fn).join("") + "</div>" +
      (list.length > at ? '<button class="btn ghost block mt" data-grid-more="' + id + '">' + moreLabel(list.length - at) + "</button>" : "");
  };
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("[data-grid-more]"); if (!b) return;
    var g = grids[b.dataset.gridMore], host = g && document.getElementById("kg" + b.dataset.gridMore); if (!host) return;
    host.insertAdjacentHTML("beforeend", g.list.slice(g.at, g.at + g.size).map(g.fn).join("")); g.at = Math.min(g.list.length, g.at + g.size);
    if (g.memo) g.memo.at = g.at;
    if (motionObserver) host.querySelectorAll(".tile.excl").forEach(function (el) { motionObserver.observe(el); });
    // (the counter used to be written with textContent and showed raw «<span …>» markup from the second page on)
    if (g.at >= g.list.length) { delete grids[b.dataset.gridMore]; b.remove(); } else b.innerHTML = moreLabel(g.list.length - g.at);
  });
  /* Delegated clicks: K.on(root, "name", fn(el, ev)) handles <… data-act="name"> */
  K.on = function (root, act, fn) {
    // ONE click listener per root and one handler per action name: calling K.on again for the
    // same root + action (a screen that re-draws itself and binds again) REPLACES the handler.
    // It used to add another listener each time, so one tap ran the action two, three … times.
    var map = root._kon;
    if (!map) {
      map = root._kon = {};
      root.addEventListener("click", function (ev) {
        var el = ev.target.closest && ev.target.closest("[data-act]");
        if (!el || !root.contains(el)) return;
        var h = map[el.dataset.act]; if (h) h(el, ev);
      });
    }
    map[act] = fn;
  };
  /* Creature picker sheet → Promise<creatureDict|null>.
     opts: {title, sub, filter: fn(c)→bool (false = hidden), disabled: fn(c)→"reason"|"" (shown dimmed), exclude:[ids],
            note: fn(c)→"short plain text" shown as a badge on the tile (e.g. "+12%"), empty: "text when nothing matches"} */
  K.pickCreature = function (opts) {
    opts = opts || {};
    return K.api.cached("profile/creatures/").then(function (d) {
      return new Promise(function (resolve) {
        var done = false, ex = opts.exclude || [];
        var list = d.creatures.filter(function (c) { return ex.indexOf(c.id) < 0 && (!opts.filter || opts.filter(c)); });
        // the ones that can be picked first; the dimmed (busy / active …) ones after them, order kept
        if (opts.disabled) {
          var ok = [], off = [];
          list.forEach(function (c) { (opts.disabled(c) ? off : ok).push(c); });
          list = ok.concat(off);
        }
        var html = '<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">' + K.esc(opts.title || "یه هیولا انتخاب کن") + "</div>" + (opts.sub ? '<p class="lead" style="margin:4px 0 12px">' + K.esc(opts.sub) + "</p>" : '<div style="height:10px"></div>');
        // K.grid: a big collection is drawn 60 at a time instead of thousands of tiles at once
        html += list.length ? K.grid(list, function (c) { var why = opts.disabled ? opts.disabled(c) : ""; var note = opts.note ? opts.note(c) : ""; return K.creatureTile(c, { attrs: why ? 'data-why="' + K.esc(why) + '"' : 'data-pick="' + c.id + '"', dim: !!why, flag: note || undefined }); }, 60)
                            : K.state("claw", "هیولای مناسبی نداری", opts.empty || "");
        var box = K.sheet(html + "</div>", { onClose: settle(function () { if (!done) resolve(null); }) });
        box.addEventListener("click", function (ev) {
          var t = ev.target.closest(".tile"); if (!t) return;
          if (t.dataset.why) { K.toast(t.dataset.why, "err"); return; }
          if (!t.dataset.pick) return;
          done = true; var id = Number(t.dataset.pick); K.closeSheet(); resolve(list.filter(function (c) { return c.id === id; })[0]);
        });
      });
    }, function (err) {
      // the list could not be loaded: say so and behave like «nothing picked» (callers only handle that)
      K.toast(err && err.message ? err.message : "لیست هیولاها باز نشد.", "err"); return null;
    });
  };

  // ───────────────────────── router ─────────────────────────
  var view = document.getElementById("view"), topbar = document.getElementById("topbar"), titleEl = document.getElementById("title"), topact = document.getElementById("topact"), backEl = document.getElementById("back");
  var tabsEl = document.getElementById("tabs");
  var screens = {}, hubs = { battle: [], base: [], more: [] }, stack = [], timers = [], renderSeq = 0, hubRedraw = null;
  var navDir = "tab";   // how the next screen arrives: "fwd" (K.go) slides in, "back" slides the other way, "tab" fades
  K.TABS = [["home", "home", "خانه"], ["creatures", "claw", "هیولاها"], ["battle", "swords", "نبرد"], ["base", "hall", "پایگاه"], ["more", "grid", "بیشتر"]];
  backEl.innerHTML = K.ic("back");
  K.resArt = function (k) { return K.resourceIcon(k); };


  /* Register a screen. def: {title: "…" | fn(params), tab: "home|creatures|battle|base|more",
     skeleton: "grid|hub|detail|list" (optional loading placeholder), render(root, params, ctx)} */
  // The navigation metadata is eager. The screen renderer is installed on first use.
  var featureLoads = {};
  function loadFeature(group) {
    if (featureLoads[group]) return featureLoads[group];
    featureLoads[group] = new Promise(function (resolve, reject) {
      var tag = document.createElement("script");
      tag.src = window.__KFEATURES[group];
      tag.onload = function () { tag.remove(); resolve(); };
      tag.onerror = function () { tag.remove(); reject(new Error("Cannot load " + group)); };
      document.head.appendChild(tag);
    }).catch(function (error) { delete featureLoads[group]; throw error; });
    return featureLoads[group];
  }
  K.lazyScreen = function (group, name, def) {
    def.render = function (root, params, ctx) {
      return loadFeature(group).then(function () {
        if (!ctx.alive()) return;
        if (screens[name] === def) {
          delete featureLoads[group];
          throw new Error("Missing renderer " + name);
        }
        return screens[name].render(root, params, ctx);
      });
    };
    K.screen(name, def);
  };
  K.screen = function (name, def) { screens[name] = def; };
  K.hasScreen = function (name) { return !!screens[name]; };
  /* Add a tile to a hub menu ("battle" | "base" | "more"). def: {id, title, sub, icon, color, go, params, order, img, wide,
     badge(me)  → number | "live" | 0   (without it the tile shows K.badges[id], see core.py `hub_badges`),
     hall: 3 | function (me) → level    (locked below that main-hall level; a function may return 0 = open, e.g. for an exemption),
     open(me) → true                    (optional: this player is exempt from `hall`)} */
  K.hub = function (hub, def) { (hubs[hub] = hubs[hub] || []).push(def); };
  /* The registered tile with this id (any hub), or null — e.g. to link to another module's screen: K.hubTile("dispatch").go */
  K.hubTile = function (id) { for (var h in hubs) for (var i = 0; i < hubs[h].length; i++) if (hubs[h][i].id === id) return hubs[h][i]; return null; };
  /* Run `fn` every `ms` while the CURRENT screen is shown (cleared automatically on navigation). */
  K.every = function (ms, fn) { var id = setInterval(fn, ms); timers.push(id); return id; };
  K.after = function (ms, fn) { var id = setTimeout(fn, ms); timers.push(id); return id; };

  function current() { return stack[stack.length - 1]; }
  K.here = function () { return current(); };   // {name, params} of the screen on top
  function scrollTop() { return window.scrollY || window.pageYOffset || 0; }
  function showError(err) {
    var st = err && err.status, expired = st === 401 && !!initData, s;
    if (st === 401) s = expired ? ["clock", "نشستت تموم شده", "مینی‌اپ رو ببند و دوباره از ربات بازش کن."] : ["lock", "از داخل تلگرام بازش کن", "این صفحه فقط از دکمه‌ی ربات باز می‌شه."];
    else if (st === 404 && err.data && err.data.error === "not_started") {
      // «اولین تخم» (owner 2026-12-11): a player who chose the Mini App right after /start breaks
      // their first egg here (10_home.js); afterwards the app starts as usual
      if (K.firstEgg) {
        view.innerHTML = "";
        var entry = current();
        K.firstEgg(entry.name === "home" && stack.length === 1).then(function (hunt) {
          if (current() !== entry) return;
          K.refreshMe(true).then(function (me) {
            if (current() !== entry) return;
            paint();
            if (K.lead) K.lead.hatched(hunt);   // 98_guide.js leads on from here, to the first hunt at once if they chose it
          }, function () { if (current() === entry) paint(); });
        }, function () {
          view.innerHTML = K.state("wifi", "اتصال برقرار نشد", "اینترنتت رو چک کن و دوباره امتحان کن.", '<button class="btn primary" id="retry" style="margin-top:16px">' + K.ic("refresh") + "تلاش دوباره</button>");
          document.getElementById("retry").onclick = function () { paint(); };
        });
        return;
      }
      s = ["flask", "هنوز بازی رو شروع نکردی", "اول توی ربات /start بزن و اولین هیولات رو بگیر."];
    }
    else if (st === 400) s = ["lock", "الان در دسترس نیست", err.message];
    else if (err && err.network) s = ["wifi", err.timeout ? "اتصال خیلی کنده" : "اتصال برقرار نشد", "اینترنتت رو چک کن و دوباره امتحان کن."];
    else if (st >= 500) s = ["warn", "سرور جواب نداد", "کمی بعد دوباره امتحان کن."];
    else s = ["warn", "یه مشکلی پیش اومد", "دوباره امتحان کن. اگه درست نشد مینی‌اپ رو ببند و باز کن."];
    view.innerHTML = K.state(s[0], s[1], s[2], '<button class="btn primary" id="retry" style="margin-top:16px">' + (expired ? K.ic("close") + "بستن" : K.ic("refresh") + "تلاش دوباره") + "</button>");
    var b = document.getElementById("retry");
    if (b) b.onclick = function () { if (expired && tg && tg.close) { try { tg.close(); return; } catch (e) {} } paint(); };
  }
  /* Draw the top screen of the stack. `soft` (ctx.reload / K.reload on a screen that is already
     showing): the old content stays visible, untouchable, until the new one is ready and the
     scroll position is kept — no skeleton flash and no jump to the top after every action. */
  var motionObserver;
  function watchMotion(root) {
    if (!window.IntersectionObserver) return;
    if (!motionObserver) motionObserver = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        e.target.classList.toggle("kl-offscreen", !e.isIntersecting);
      });
    }, { rootMargin: K.constrained ? "40px" : "120px" });
    motionObserver.disconnect();
    root.querySelectorAll(".lb-hero, .lb-fight, .tile.excl, .skfx, .season-fx, .of-buy").forEach(function (el) {
      motionObserver.observe(el);
    });
  }
  function paint(soft) {
    var cur = current(), def = screens[cur.name], seq = ++renderSeq;
    if (motionObserver) motionObserver.disconnect();
    timers.forEach(function (id) { clearInterval(id); clearTimeout(id); }); timers = [];
    K.closeSheet(); hubRedraw = null;
    document.body.classList.remove("sp-on");   // the «تف‌بازی» table look belongs to its match screen only
    soft = soft === true && cur.shown === true;
    var tab = def.tab || cur.name;
    Array.prototype.forEach.call(tabsEl.children, function (b) { b.classList.toggle("on", b.dataset.tab === tab); b.setAttribute("aria-current", b.dataset.tab === tab ? "page" : "false"); });
    var inner = stack.length > 1, acted = false;
    topbar.hidden = !inner;
    if (!soft) { topact.innerHTML = ""; if (inner) titleEl.textContent = typeof def.title === "function" ? def.title(cur.params) : (def.title || ""); }
    try { if (tg && tg.BackButton) { if (inner) tg.BackButton.show(); else tg.BackButton.hide(); } } catch (e) {}
    if (!soft && view.firstElementChild && !document.hidden) keepMenu(view.firstElementChild);
    if (soft) view.classList.add("reloading");
    else { view.classList.remove("reloading"); if (!(K.me && hubs[cur.name])) view.innerHTML = K.skeleton(def.skeleton); }

    var ctx = {
      reload: function () { if (current() === cur) { reuseUntil = 0; paint(true); } },   // after an action: always the server's answer
      back: K.back,
      setTitle: function (t) { if (seq === renderSeq) titleEl.textContent = t; },
      /* put buttons in the top bar: ctx.actions('<button class="iconbtn" data-act="x">…</button>') */
      actions: function (html) { if (seq === renderSeq) { acted = true; topact.innerHTML = html; } },
      /* false once the player has moved on — check it before touching the page from a late callback or a K.every poll */
      alive: function () { return seq === renderSeq; }
    };
    var root = document.createElement("div");
    K.ensure().then(function () { if (ctx.alive()) return def.render(root, cur.params || {}, ctx); }).then(function () {
      // a quiet re-draw swaps in pictures that are already decoded (no blank frame); 150 ms at most
      if (seq !== renderSeq || !soft || !window.Promise || !Promise.all) return;
      var imgs = Array.prototype.slice.call(root.querySelectorAll('img:not([loading="lazy"])'), 0, 16).filter(function (i) { return i.decode; });
      return Promise.race([Promise.all(imgs.map(function (i) { return i.decode().catch(function () {}); })),
                           new Promise(function (ok) { setTimeout(ok, 150); })]);
    }).then(function () {
      if (seq !== renderSeq) return;
      var y = soft ? scrollTop() : (cur.scrollY || 0);
      if (soft && !acted) topact.innerHTML = "";
      view.classList.remove("reloading");
      dressState(root, cur.name);
      // Each screen gets a fresh node, so its entrance starts without a forced reflow.
      if (!soft) root.classList.add("enter", K.flight && K.flight.active() ? "e-fly" : "e-" + navDir);
      view.innerHTML = ""; view.appendChild(root);
      if (ctx.afterMount) ctx.afterMount();
      watchMotion(root);
      Object.keys(grids).forEach(function (id) {
        if (!document.getElementById("kg" + id)) delete grids[id];
      });
      window.scrollTo(0, y);
      cur.scrollY = 0; cur.shown = true;
      if (!soft && K.flight) K.flight.land(root);   // 97_live.js: the tapped picture flies to its new place
    }).catch(function (err) {
      if (seq !== renderSeq) return;
      console.error(err);
      view.classList.remove("reloading"); cur.shown = false;
      showError(err);
    });
  }
  /* Open a screen on top of the current one. */
  K.go = function (name, params) {
    if (!screens[name]) { K.toast("این بخش هنوز آماده نیست.", "err"); return; }
    var top = current(), sig; try { sig = name + "|" + JSON.stringify(params || {}); } catch (e) { sig = name + "|" + Math.random(); }
    if (top && top.sig === sig && Date.now() - top.at < 700) return;   // a double tap would open it twice (and need two «back»)
    if (top) top.scrollY = scrollTop();                                // «back» returns to where the player was
    if(K.screenSound) K.screenSound(name);
    if (K.flight) K.flight.take(name, params);
    K.haptic(); navDir = "fwd"; stack.push({ name: name, params: params || {}, sig: sig, at: Date.now() }); K.reuseRecent(); paint();
  };
  /* Open a screen with only the lobby behind it (the guide: 30 steps must not pile up 30 «back»s). */
  K.jump = function (name, params) { stack = [{ name: "home", params: {} }]; K.go(name, params); };
  /* Replace the current screen (no extra «back» step). */
  K.replace = function (name, params) { if (!screens[name]) return; stack[stack.length - 1] = { name: name, params: params || {} }; K.reuseRecent(); paint(); };
  K.back = function () { if (stack.length > 1) { if (K.flight) K.flight.leave(current().name, current().params); navDir = "back"; stack.pop(); K.reuseRecent(); paint(); } };
  /* Switch bottom tab (resets the stack). */
  K.tab = function (name) { if (!screens[name]) return; navDir = "tab"; stack = [{ name: name, params: {} }]; K.reuseRecent(); paint(); };
  /* Re-draw the current screen in place (same as ctx.reload()). */
  K.reload = function () { if (stack.length) { reuseUntil = 0; paint(true); } };
  /* The «back» the PLAYER presses (top bar, Telegram's BackButton): an open sheet closes first. */
  function backPressed() { if (K.sheetOpen()) { K.closeSheet(); return; } K.back(); }
  backEl.onclick = backPressed;
  try { if (tg && tg.BackButton) tg.BackButton.onClick(backPressed); } catch (e) {}

  /* URL of a file in static/ with its version, so it is cached for good: K.asset("img/bg_home.jpg") */
  var KV = window.__KV || {};
  K.asset = function (rel) {   // (the duel sheets are icon atlases: a small copy would blur every icon)
    var small = KQ.tag && KV[rel] && /\.jpg$/.test(rel) && rel.indexOf("img/duel-") !== 0;
    return "/app/s/" + rel + (KV[rel] ? "?v=" + KV[rel] : "") + (small ? "&q=" + KQ.tag : "");
  };
  /* A picture that failed to load on a bad connection is tried once more; a second failure
     hides the browser's broken-image mark (the dark placeholder stays). */
  document.addEventListener("error", function (ev) {
    var el = ev.target; if (!el || el.tagName !== "IMG") return;
    var src = el.getAttribute("src") || ""; if (src.indexOf("/app/") !== 0) return;
    if (el._kretry) { el.classList.add("broken"); return; }
    el._kretry = 1;
    setTimeout(function () { if (el.isConnected) el.src = src + (src.indexOf("?") >= 0 ? "&" : "?") + "r=1"; }, 1500);
  }, true);

  /* Generic hub renderer, used by the built-in "battle" / "base" / "more" screens. */
  /* Tile background: the tile's own `img`, else the section art the bot uses for it
     (K.meta.art, keyed by feature name; HUB_ART maps tile ids that are named differently). */
  var HUB_ART = { tower: "mugen_tower", boss: "worldboss", chests: "arena_chests", forge: "blacksmith", boxes: "diamond_box", market: "blackmarket",
                  vip: "subscription", week: "events", pass: "battlepass", leaderboard: "rank", ranks: "rank", settings: "profile", fusion: "fusion",
                  cave: "cave", missions: "missions", wheel: "wheel", dispatch: "dispatch", hunt: "hunt", arena: "arena", tournament: "tournament",
                  league: "league", shop: "shop", buy: "buy", exchange: "exchange", festival: "festival", achievements: "achievements", alliance: "alliance",
                  guide: "guide", profile: "profile", recycle: "equip_exchange", gold_shop: "gold_shop", shield: "shield_shop", items: "item_shop" };
  var HUB_STATIC = { buildings: "img/bg_base.jpg", research: "img/bg_research.jpg", energy: "img/bg_energy.jpg" };
  /* A picture URL asked at a smaller size: "s" ≈ 168 px (icons, tiles), "m" ≈ 320 px (cards).
     The server answers with a cached webp/jpeg thumbnail (urls.py static_file / _serve_thumb). */
  K.sized = function (url, s) {
    if (!url || !s || url.indexOf("/app/") !== 0 || /[?&]s=/.test(url)) return url || "";
    return url + (url.indexOf("?") >= 0 ? "&" : "?") + "s=" + s;
  };
  function hubArt(t, size) {
    // the Mini App's own art (static/img/hub_<id>.jpg, the neon-lab set) comes first; the bot keeps its pictures
    var own = "img/hub_" + t.id + ".jpg";
    if (KV[own]) return K.sized(K.asset(own), size);
    var art = (K.meta && K.meta.art) || {};
    return K.sized(t.img || (HUB_STATIC[t.id] ? K.asset(HUB_STATIC[t.id]) : "") || art[t.art] || art[HUB_ART[t.id]] || art[t.id] || "", size);
  }
  K.hubArt = hubArt;
  /* A screen that is nothing but a K.state (locked / empty / all done) gets the full-page look:
     a card with the screen's own hub art on top and the icon in a gold hex under it. */
  function dressState(root, name) {
    var st = root.lastElementChild;
    if (!st || !st.classList.contains("state")) return;
    st.classList.add("st-full");
    if (st.previousElementSibling) return;   // under a hero / header: the card only, that hero is the art
    var art = "";
    Object.keys(hubs).some(function (k) { return hubs[k].some(function (t) { if (t.go === name) { art = hubArt(t, "m"); return true; } return false; }); });
    if (!art) return;
    st.classList.add("has-art");
    st.insertAdjacentHTML("afterbegin", '<div class="stx-art"><img src="' + K.esc(art) + '" alt="" decoding="async"></div>');
  }
  /* The main-hall level a tile still needs for this player (0 = open). */
  function hallNeed(t, me) {
    var need = 0;
    try {
      need = typeof t.hall === "function" ? t.hall(me) : t.hall;
      if (need && typeof t.open === "function" && t.open(me)) need = 0;
    } catch (e) { need = 0; }
    return need && me && me.hall_level < need ? need : 0;
  }
  K.hallNeed = hallNeed;
  /* A locked section: a sheet with its picture, the hall level it needs and how far the player is,
     instead of a toast that is gone before it is read. */
  K.locked = function (t, need) {
    var me = K.me || {}, have = Number(me.hall_level) || 0, art = t ? hubArt(t, "m") : "";
    K.haptic("err");
    var box = K.sheet('<div class="grab"></div><div class="lk">' +
      '<div class="lk-art">' + (art ? '<img src="' + K.esc(art) + '" alt="" decoding="async">' : "") + '<span class="lk-ic">' + K.ic("lock") + "</span></div>" +
      "<h3>" + K.esc(t && t.title || "قفله") + "</h3>" +
      '<p class="lk-why">از سطح <b class="num">' + need + "</b> تالار مِهر باز می‌شه</p>" +
      '<div class="lk-prog"><span>تالار مِهر الان</span><b class="num">' + have + " / " + need + "</b></div>" + K.bar(Math.min(1, have / need)) +
      '<div class="lk-btns"><button class="btn primary" data-hall>' + K.ic("hall") + "ارتقای تالار</button>" +
      '<button class="btn ghost" data-close>باشه</button></div></div>');
    var b = box && box.querySelector("[data-hall]");
    if (b) b.onclick = function () { K.closeSheet(); var h = K.hubTile("buildings"); if (h && h.go) K.go(h.go, h.params); else K.tab("base"); };
  };
  /* Server-side badges ({tile id: number | "live"}, from /profile/me/ — see core.py `hub_badges`). */
  K.badges = {};
  function tileBadge(t, me) { try { return (t.badge ? t.badge(me) : K.badges[t.id]) || 0; } catch (e) { return 0; } }
  /* A dot on the bottom tab whose hub has a server-side badge (tiles with their own `badge`
     function are not asked here: that could start their polling before the hub is opened). */
  function paintDots() {
    Array.prototype.forEach.call(tabsEl.children, function (b) {
      var list = hubs[b.dataset.tab] || [], n = 0, live = false, me = K.me || {};
      list.forEach(function (t) { var v = t.badge ? 0 : K.badges[t.id]; if (!v || hallNeed(t, me)) return; if (v === "live") live = true; else n += Number(v) || 0; });
      var dot = b.querySelector(".dot");
      if (!n && !live) { if (dot) dot.remove(); return; }
      if (!dot) { dot = document.createElement("i"); dot.className = "dot num"; b.appendChild(dot); }
      dot.classList.toggle("live", !n); dot.textContent = n ? (n > 99 ? "99+" : n) : "";
    });
  }
  var HUB_HERO = { base: ["buildings", "research"] };
  var HUB_WIDE = { base: "market" };   // one full-width card under the big ones
  var HX_LOCK = '<svg class="hx-lock" viewBox="0 0 12 13" aria-hidden="true"><rect x="1" y="5.5" width="10" height="7" rx="2" fill="currentColor"/><path d="M3.3 5.5V4a2.7 2.7 0 0 1 5.4 0v1.5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>';
  var HUB_HALL = { battle: [
    ["", ["hunt", "arena"]],
    ["چالش‌ها", ["dungeon", "tower", "boss", "campaign"]],
    ["رویدادها و جوایز", ["tournament", "chests", "dispatch"]],
    ["رقابت با دوستان", ["contest", "spit"]]
  ], more: [
    ["", ["shop", "skins"]],
    ["جوایز روزانه", ["missions", "wheel", "achievements"]],
    ["رویدادهای فصل", ["pass", "festival", "week"]],
    ["خرید و تبدیل", ["boxes", "market", "exchange", "buy", "energy", "vip"]],
    ["اتحاد و رقابت", ["alliance", "league", "leaderboard"]],
    ["حساب و پشتیبانی", ["profile", "inbox", "settings", "guide"]]
  ] };
  // Only passive menu markup is reusable. The live screen, handlers and timers never enter this cache.
  var menuNodes = new Map(), menuExpiry;
  function keepMenu(node) {
    var key = node.dataset.menu;
    if (!key || !node.firstElementChild || Array.prototype.some.call(node.querySelectorAll("img"), function (img) { return img._kretry; })) return;
    var card = node.firstElementChild;
    if (!card.classList.contains("hubx")) return;
    menuNodes.delete(key);
    menuNodes.set(key, { html: node._hubHtml, card: node.removeChild(card), at: Date.now() });
    clearTimeout(menuExpiry);
    menuExpiry = setTimeout(function () { menuNodes.clear(); }, 60000);
    if (menuNodes.size > (K.constrained ? 1 : 3)) menuNodes.delete(menuNodes.keys().next().value);
  }
  K.renderHub = function (root, hub, head) {
    var me = K.me || {}, items = (hubs[hub] || []).filter(function (t) { return !t.hide || !t.hide(me); }).sort(function (a, b) { return (a.order || 50) - (b.order || 50); });
    var html = "";
    head = head || {};
    html += '<div class="hx-bg"' + (head.img ? ' style="background-image:url(' + K.asset("img/" + head.img) + ')"' : "") + "></div>";
    if (head.title) html += '<div class="hx-head"><b>' + head.title + "</b><span>" + (head.sub || "") + "</span></div>";
    var map = HUB_HALL[hub] || [];
    if (hub === "base") {
      var hero = HUB_HERO.base.map(function (id) { return items.find(function (t) { return t.id === id; }); }).filter(Boolean);
      var wide = items.find(function (t) { return t.id === HUB_WIDE.base; });
      var rest = items.filter(function (t) { return hero.indexOf(t) < 0 && t !== wide; });
      if (hero.length) html += '<div class="hx-hero duo">' + hero.map(function (t) { return heroHtml(t); }).join("") + "</div>";
      if (wide) html += heroHtml(wide, true);
      if (rest.length) html += '<div class="hx-grid">' + rest.map(cardHtml).join("") + "</div>";
    } else html += hallHtml();
    function parts(t, size) {
      var badge = tileBadge(t, me), need = hallNeed(t, me), art = hubArt(t, size || "m");
      return {
        need: need, attrs: ' data-hub="' + K.esc(t.id) + '" style="--tc:' + (t.color || "var(--accent)") + '"',
        // the art is a lazy <img> (a CSS background would download every tile of a long menu at once)
        art: art ? '<img class="bg" loading="lazy" decoding="async" src="' + K.esc(art) + '" alt="">' : "",
        icon: '<span class="hx-ic">' + K.ic(need ? "lock" : t.icon) + "</span>",
        badge: badge && !need ? '<i class="hx-badge' + (badge === "live" ? " live" : "") + '">' + (badge === "live" ? "" : K.esc(badge)) + "</i>" : "",
        sub: need ? "از سطح " + need + " تالار مِهر" : (t.sub || "")
      };
    }
    function hallHtml() {
      var pending = items.slice(), out = "";
      function section(title, tiles, lead) {
        if (!tiles.length) return;
        if (title) out += '<h3 class="war-title">' + K.esc(title) + '</h3>';
        out += '<div class="war-grid' + (lead ? " war-lead" : hub === "more" && tiles.length % 3 === 0 ? " war-trio" : "") + '">';
        tiles.forEach(function (t) {
          var p = parts(t, lead ? "m" : "s");
          out += '<button class="pt war-card' + (p.need ? ' locked' : '') + '"' + p.attrs + '>' +
            '<span class="pt-gate">' + p.art + '</span>' + p.icon + p.badge +
            '<strong>' + K.esc(t.title) + '</strong><small>' + K.esc(p.sub) + '</small></button>';
        });
        out += '</div>';
      }
      map.forEach(function (group, index) {
        var tiles = [];
        group[1].forEach(function (id) {
          var i = pending.findIndex(function (t) { return t.id === id; });
          if (i >= 0) tiles.push(pending.splice(i, 1)[0]);
        });
        section(group[0], tiles, index === 0);
      });
      section("سایر بخش‌ها", pending, false);
      return '<div class="pt-hall">' + out + '</div>';
    }
    function heroHtml(t, wide) {
      var p = parts(t);
      return '<button class="hx-hcard' + (wide ? " hx-wide" : "") + (p.need ? " locked" : "") + '"' + p.attrs + ">" + p.art + p.icon + p.badge +
        '<span class="hx-txt"><b>' + K.esc(t.title) + "</b><small>" + K.esc(p.sub) + "</small></span>" +
        '<span class="hx-go">' + (p.need ? K.ic("lock") : "ورود" + K.ic("chevron")) + "</span></button>";
    }
    function cardHtml(t) {
      var p = parts(t);
      // a picture says what the section is: the line icon only stands in when there is no picture
      return '<button class="hx-card' + (p.need ? " locked" : "") + '"' + p.attrs + ">" + p.art + (p.art ? (p.need ? HX_LOCK : "") : p.icon) + p.badge +
        "<b>" + K.esc(t.title) + "</b>" + (p.need ? "<small>" + K.esc(p.sub) + "</small>" : "") + "</button>";
    }
    if (!items.length) html += K.state("hourglass", "به‌زودی", "این بخش داره آماده می‌شه.");
    if (root._hubHtml === html) { root._khub = items; return; }
    root._hubHtml = html;
    var old = root.querySelector(".hx-hero"), keep = old ? old.scrollLeft : 0;   // a re-draw must not snap the carousel back
    root.dataset.menu = hub;
    var saved = menuNodes.get(hub);
    menuNodes.delete(hub);
    if (!root.firstChild && saved && saved.html === html && Date.now() - saved.at < 60000) {
      root.appendChild(saved.card);
    } else {
      root.innerHTML = '<div class="hubx hubx-' + hub + '">' + html + "</div>";
    }
    if (keep) { var nw = root.querySelector(".hx-hero"); if (nw) nw.scrollLeft = keep; }
    if (hub === "battle" && K.coach) setTimeout(function () { K.coach(root.querySelector('.pt[data-hub="dungeon"]:not(.locked) .pt-gate'), "سیاه‌چال باز شده! یه سر بزن", "map_dungeon"); }, 900);
    var bound = !!root._khub; root._khub = items;
    if (bound) return;                       // re-drawn in place: the click handler is already there
    root.addEventListener("click", function (ev) {
      var b = ev.target.closest("[data-hub]"); if (!b) return;
      var t = root._khub.filter(function (x) { return x.id === b.dataset.hub; })[0]; if (!t) return;
      var need = hallNeed(t, K.me || {});    // asked NOW: the profile may have been refreshed since the tile was drawn
      if (need) { K.locked(t, need); return; }
      if (t.go) K.go(t.go, t.params); else if (t.run) t.run();
    });
  };
  /* Re-draw the hub that is on screen (no-op elsewhere). A module calls it when its own badge
     data arrives, so the tile shows the number without waiting for the next visit. */
  K.hubRefresh = function () { if (hubRedraw) hubRedraw(); };
  /* A hub opens at once from the profile we already have; if that is old (or an action
     happened since) it is refreshed in the background and the tiles are re-drawn only when
     something changed. */
  function hubScreen(hub, img, title, sub) {
    K.screen(hub, { skeleton: "hub", render: function (root, params, ctx) {
      function draw() { K.renderHub(root, hub, { img: img, title: title, sub: sub }); }
      return K.meFast(function () { if (ctx.alive()) draw(); }).then(function () { if (!ctx.alive()) return; draw(); hubRedraw = function () { if (ctx.alive()) draw(); }; });
    } });
  }
  hubScreen("battle", "bg_battle.jpg", "نبرد", "بجنگ، غارت کن و بالا برو");
  hubScreen("base", "bg_base.jpg", "پایگاه", "بساز، ارتقا بده و منابع جمع کن");
  hubScreen("more", "bg_more.jpg", "بیشتر", "فروشگاه، رویدادها، جدول‌ها و تنظیمات");

  /* Profile (`K.me`): lab name/level, league, hall_level, active creature … Refreshed on demand.
     `K.meta` (label tables) is written into the page by the server. */
  K.me = null; K.meta = window.__KMETA || null;
  if (KQ.tag && K.meta) K.meta = JSON.parse(KQ.pics(JSON.stringify(K.meta)));
  var meAt = 0, meStale = false, meFlight = null, meFlightSeq = -1, meReq = 0;
  function applyMe(me) {
    K.me = me; if (me.meta) K.meta = me.meta;
    K.badges = me.badges || {}; meAt = Date.now(); paintGuide(); paintDots();
    return me;
  }
  /* «حالت تازه‌کار» (owner 2026-12-11): a new player (me.guided = story steps done, null = everyone
     else) sees only the basics; a tab / lobby tile / the fight modes show up once the story reaches
     the step that needs them (index into game/story.py STORY_QUESTS). 10_home.js points at each
     newly opened one with a «باز شد!» hint. */
  K.GUIDE = {
    creatures: [2, "هیولاها", "اینجا کایجوت رو غذا می‌دی، ارتقا می‌دی و تجهیزات می‌پوشونی."],
    base: [4, "پایگاه", "ساختمون‌هات اینجان؛ حتی وقتی نیستی برات طلا و دی‌ان‌ای می‌سازن."],
    today: [5, "پاداش امروز", "هر چی آماده‌ست (معدن‌ها، گردونه، جعبه‌ها) رو اینجا با یه لمس می‌گیری."],
    more: [9, "بیشتر", "فروشگاه، مأموریت‌ها، لیگ، راهنما و تنظیمات اینجان."],
    // chapter 1 done: the everyday parts open together, so only three of them get a hint (one per visit)
    wheel: [9, "گردونه", ""], shop: [9, "فروشگاه", ""], missions: [9, "مأموریت‌ها", ""],
    battle: [9, "نبرد", "همه‌ی میدان‌ها: شکار، آرنا، برج موگن و بقیه."],
    modes: [9, "آرنا", "حالا می‌تونی بین شکار و آرنا انتخاب کنی؛ توی آرنا با بازیکن‌های واقعی می‌جنگی."],
    chests: [9, "جعبه‌ها", ""],
    week: [17, "رویدادها", ""], festival: [17, "رویدادها", ""], dungeon: [17, "سیاه‌چال", ""], alliance: [17, "اتحاد", ""]
  };
  K.unlocked = function (id) {
    var g = K.me && K.me.guided, need = K.GUIDE[id];
    return g == null || !need || g >= need[0];
  };
  K.guided = function () { return !!(K.me && K.me.guided != null); };
  function paintGuide() {
    Array.prototype.forEach.call(tabsEl.children, function (b) { b.hidden = !K.unlocked(b.dataset.tab); });
    document.body.classList.toggle("guided", K.guided());
  }
  /* Fetch the profile from the server → Promise<me>. Calls made at the same moment share one
     request, and an answer that is less than 1.5 s old is reused (K.refreshMe(true) always asks). */
  K.refreshMe = function (force) {
    if (meFlight && meFlightSeq === postSeq) return meFlight;          // already on its way, and no action since it left
    if (force !== true && K.me && !meStale && Date.now() - meAt < 1500) return Promise.resolve(K.me);
    var id = ++meReq, seq = postSeq;
    var p = request("GET", "profile/me/" + (K.meta ? "?meta=0" : "")).then(function (me) {
      if (id !== meReq) return K.me || me;                             // a newer request overtook this one
      if (seq === postSeq) meStale = false;
      return applyMe(me);
    });
    meFlight = p; meFlightSeq = seq;
    function clear() { if (meFlight === p) meFlight = null; }
    p.then(clear, clear);
    return p;
  };
  /* The profile WITHOUT waiting when we already have one → Promise<me> (resolves at once).
     If it is older than 20 s, or an action happened since it was read, it is re-read in the
     background and `onChange(me)` is called if anything differs — re-draw the part that shows it.
     Use this instead of K.refreshMe() at the top of a screen so navigation never waits. */
  K.meFast = function (onChange) {
    if (!K.me) return K.refreshMe();
    if (meStale || Date.now() - meAt > 20000) {
      var before = JSON.stringify(K.me);
      K.refreshMe(true).then(function (me) { if (onChange && JSON.stringify(me) !== before) onChange(me); }).catch(function () {});
    }
    return Promise.resolve(K.me);
  };

  /* Resolves once the profile + label tables are loaded (retries after a failed boot). The
     first call uses the request the shell page started before this file had even loaded. */
  var bootP = null;
  function bootMe() {
    var b = window.__KBOOT; window.__KBOOT = null;
    if (!b || !b.p || !K.meta || (b.dev || null) !== (devUser || null) || (!b.dev && b.d !== initData)) return K.refreshMe(true);
    return b.p.then(function (x) {
      if (!x || !x.ok || !x.j || x.j.id == null) return K.refreshMe(true);   // failed early: ask again the normal way (with its error handling)
      noteDate(x.date); if (x.j.res) K.setRes(x.j.res);
      return applyMe(x.j);
    });
  }
  K.ensure = function () { if (!bootP) bootP = bootMe().catch(function (err) { bootP = null; throw err; }); return bootP; };
  /* Extra blocks on the home screen: K.homeSection({order: 20, render: function (el, me) { el.innerHTML = "…"; }})
     `el` is an empty <section>; return a Promise if you load data (a failure just hides the block). */
  K.homeSections = [];
  K.homeSection = function (def) { K.homeSections.push(def); };

  /* A module that can be opened by a link: K.onLink.push(function (go) { if (go === "mine") K.go("my_screen"); }) */
  K.onLink = [];
  K.started = false;
  /* Script errors in the webview are sent to the server once per message (admin panel:
     «خطاهای مینی‌اپ»). Rule refusals (an API answer with a code) are not errors. */
  var reported = {};
  function reportError(message, stack) {
    try {
      message = String(message || "?").slice(0, 300);
      if (reported[message] || Object.keys(reported).length > 20) return;
      reported[message] = 1;
      K.api.post("profile/client_error/", { message: message, stack: String(stack || "").slice(0, 3000),
        screen: (K.current ? K.current() : ""), ua: navigator.userAgent }).catch(function () {});   // never the URL: it carries the signed initData
    } catch (e) { /* never let reporting break the app */ }
  }
  K.reportError = reportError;
  window.addEventListener("error", function (ev) {
    if (!ev || !ev.message) return;   // a failed <img> etc. — not a script error
    // «Script error.» without a file comes from a script of ANOTHER origin (Telegram's own
    // webview code, a browser extension): no detail is available and it is not ours
    if (!ev.filename && /^Script error\.?$/.test(ev.message)) return;
    reportError(ev.message + " @" + String(ev.filename || "").split("/").pop() + ":" + ev.lineno, ev.error && ev.error.stack);
  });
  window.addEventListener("unhandledrejection", function (ev) {
    var r = ev && ev.reason;
    if (!r || r.code || r.status) return;   // an API refusal / network problem, already shown as a toast
    reportError("unhandled: " + (r.message || r), r.stack);
  });

  K.start = function () {
    if (K.started) return; K.started = true;
    tabsEl.innerHTML = K.TABS.map(function (t) {
      return '<button data-tab="' + t[0] + '"><i class="ti">' + (TAB_SOLID[t[0]] ? '<svg viewBox="0 0 32 32" aria-hidden="true">' + TAB_SOLID[t[0]] + "</svg>" : K.ic(t[1])) + "</i><span>" + t[2] + "</span></button>";
    }).join("");
    // Keep inline icons if the strip fails to load.
    var strip = new Image();
    strip.onload = function () {
      tabsEl.style.setProperty("--tab-art", 'url("' + strip.src + '")');
      tabsEl.classList.add("gem-tabs");
    };
    if (KQ.level !== "low") strip.src = K.asset("img/nav_gems.png");
    tabsEl.addEventListener("click", function (ev) { var b = ev.target.closest("button[data-tab]"); if (!b) return;
      if (stack.length === 1 && current().shown && current().name === b.dataset.tab && !meStale && Date.now() - meAt < 20000 && !view.classList.contains("reloading")) {
        window.scrollTo(0, 0); return;
      }
      K.haptic(); K.tab(b.dataset.tab); });
    paintGuide();
    // back from another app / a locked phone: numbers may be old
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) { menuNodes.clear(); trimMemo(); }
      if (!document.hidden && K.me && Date.now() - meAt > 60000) K.refreshMe(true).then(K.hubRefresh).catch(function () {});
    });
    // opened from a link to one place: ?go=… on a bot button's URL, or a t.me link's startapp=…
    var go = new URLSearchParams(location.search).get("go") || (tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param) || "";
    var base = screens.home ? "home" : "creatures";
    var back = K.comeBack && K.comeBack();   // the page started again for a new quality level (74_social.js)
    if (!go || back) { K.tab(base); if (back) back(); return; }
    // the home screen sits under the linked one («back» goes there) but is not drawn first: on a
    // slow phone its pictures and requests used to hold up the screen the link was for
    navDir = "tab"; stack = [{ name: base, params: {} }];
    var mark = renderSeq;
    K.onLink.forEach(function (fn) { try { fn(String(go)); } catch (e) { console.error(e); } });
    if (renderSeq === mark) paint();   // no module took the link
  };
  return K;
})();
