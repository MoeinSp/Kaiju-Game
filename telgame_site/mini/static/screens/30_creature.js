/* Looking after one creature and its gear.
   Screens: cr_parts (body parts), cr_feed (XP capsules), cr_devour (eat spare creatures), cr_gear (the 4
   equipment slots), cr_forge (the blacksmith list), cr_item (one piece: forge with gold / merge a twin /
   same-slot fusion).
   Entry points: the «upgrade paths» block on the creature screen, buttons on the item screen and the
   «آهنگری» tile in "base".
   API: creature/…  — every number shown here (costs, before → after, chances, XP) comes from the server.
   Every action answers with the fresh screen, so nothing is fetched twice; long lists are paged. */
(function (K) {
  "use strict";

  K.addIcons({
    wing: '<path d="M3 6c6-2 12 0 18 6-3 0-5 1-6 3-2-1-4-1-5 1-1-2-3-3-5-3 1-2 0-5-2-7z"/>',
    fang: '<path d="M6 4h12l-2 6-2 9-2-7-2 7-2-9z"/>',
    pencil: '<path d="M4 20l1-4.500L16 4.500l3.500 3.500L8.500 19zM14 6.500l3.500 3.500"/>',
    anvil: '<path d="M5 8h14v3c-3 0-5 1.500-5 4h-4c0-2.500-2-4-5-4zM8 19h8M10 15v4M14 15v4"/>',
    mdust: '<path d="M4 19.500c1.500-3 4.500-5 8-5s6.500 2 8 5z"/><circle cx="9" cy="9" r="1.200"/><circle cx="14.500" cy="7" r="1"/><circle cx="12" cy="11" r=".900"/><circle cx="17" cy="11.500" r=".800"/>',
    mshard: '<path d="M12 3l2.200 6.800L21 12l-6.800 2.200L12 21l-2.200-6.800L3 12l6.800-2.200z"/>',
    mcore: '<circle cx="12" cy="12" r="8.500"/><path d="M12 7.500l1.400 3.100 3.100 1.400-3.100 1.400L12 16.500l-1.400-3.100L7.500 12l3.100-1.400z"/>',
    mfrag: '<path d="M12 12c0-2.200 1.800-4 4-4M12 12c2.200 0 4 1.800 4 4M12 12c0 2.200-1.800 4-4 4M12 12c-2.200 0-4-1.800-4-4"/><path d="M16 8c1.500-1.500 3.500-1.500 4.500 0M16 16c1.500 1.500 1.500 3.500 0 4.500M8 16c-1.500 1.500-3.500 1.500-4.500 0M8 8C6.500 6.500 6.500 4.500 8 3.500"/>',
    furnace: '<path d="M5 21V8l7-4.500L19 8v13zM9 21v-5a3 3 0 0 1 6 0v5"/><path d="M12 12.500c-1-1-1-2.300 0-3.500 1 1.200 1 2.500 0 3.500z"/>',
    trident: '<path d="M12 21V6M7 4v4a5 5 0 0 0 10 0V4M12 3l-1.500 3h3z"/><path d="M9 17h6"/>',
    rune: '<path d="M12 3l7 4v10l-7 4-7-4V7z"/><path d="M12 7v10M9 10l3 2 3-2"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.700 0l3-3a4 4 0 0 0-5.700-5.700l-1 1M14 10a4 4 0 0 0-5.700 0l-3 3a4 4 0 0 0 5.700 5.700l1-1"/>',
    jaws: '<path d="M3 9c3-4 15-4 18 0l-3 1-1.500 3-2-3-2.500 3-2.500-3-2 3L6 10zM3 15c3 4 15 4 18 0"/>'
  });

  var HALL_FORGE = 3;   // SECTION_HALL_REQ["blacksmith"] — the server enforces it
  var PART_ICON = { wings: "wing", armor: "armor", fangs: "fang", poison: "venom" };
  var PART_COLOR = { wings: "#62e6b4", armor: "#5aa9ff", fangs: "#ff9a3d", poison: "#b58cff" };
  var TIER_COLOR = { small: "var(--common)", medium: "var(--rare)", large: "var(--legendary)" };
  var LIST_PAGE = 40;      // rows of a long list drawn at a time
  var step = 1;            // ×1 / ×5 / ×10, remembered while the app is open
  var forgeSlot = "";      // slot filter of the blacksmith list
  var panels = {};         // creature id → last creature/panel/ payload (dropped whenever it may be stale)

  // ───────────────────────── small helpers ─────────────────────────
  function noop() {}
  function fmt(x) { return Number(x || 0).toLocaleString("en-US"); }
  /* the collection is big (hundreds of rows): after an action on ONE creature its row is patched in the
     cached list instead of throwing the whole list away */
  function patchCreature(cr) {
    var d = K.cache["profile/creatures/"], i, k;
    if (!d || !cr) return;
    for (i = 0; i < d.creatures.length; i++) {
      if (cr.active && d.creatures[i].id !== cr.id) d.creatures[i].active = false;
      if (d.creatures[i].id === cr.id) for (k in d.creatures[i]) if (cr[k] !== undefined) d.creatures[i][k] = cr[k];
    }
  }
  function keepPanel(d) { if (d && d.creature && d.parts) { d._at = Date.now(); panels[d.creature.id] = d; } }
  function panelOf(id) { var d = panels[id]; return d && Date.now() - d._at < 60000 ? d : null; }
  /* gold changes on every screen of the app; K.res is always the latest balance the server reported */
  function canPay(cost, fallback) { return K.res ? Number(K.res.coins) >= Number(cost) : !!fallback; }
  /* gear changed hands or a creature is gone: both cached lists are stale */
  function touched() { panels = {}; K.invalidate("profile/creatures/", "profile/equipment/"); }
  /* before → after (RTL: the chevron points at the new value) */
  function ba(before, after, cls) {
    return '<span class="cr-ba"><span>' + before + "</span>" + K.ic("chevron") + '<b class="' + (cls || "t-good") + '">' + after + "</b></span>";
  }
  function plus(x) { return '<span class="num">+' + fmt(x) + "</span>"; }
  function powerText(a, b) { return a === b ? "قدرت عوض نشد" : "قدرت از " + fmt(a) + " شد " + fmt(b); }
  function lv(x) { return '<span class="num">+' + Number(x) + "</span>"; }
  function cost(x) { return '<span class="cost">' + K.ic("coin") + K.short(x) + "</span>"; }
  function offBtn(cls, label, why) { return '<button class="btn ' + cls + ' cr-off" data-act="why" data-why="' + K.esc(why) + '">' + label + "</button>"; }
  function bindWhy(root) { K.on(root, "why", function (el) { K.haptic("err"); K.toast(el.dataset.why, "err"); }); }
  function xpBlock(c) {
    return '<div class="cr-xp"><div class="flex between xs"><span class="t-xp b">' + K.ic("xp") + " تجربه</span><span class=\"muted\">" +
      (c.maxed ? "به سقف سطح رسیده" : '<bdi class="num" dir="ltr">' + K.frac(c.xp, c.xp_need) + " XP</bdi>") + "</span></div>" + K.bar(c.maxed ? 1 : (c.xp_need ? c.xp / c.xp_need : 0), c.maxed ? "gold" : "") + "</div>";
  }
  /* the creature on top of every screen of this module: art, level against its ceiling, power */
  function creatureHead(c, extra, flash) {
    return '<div class="panel pad cr-head' + (flash ? " cr-flash" : "") + K.shadowCls(c) + '"><div class="fighter ' + c.rarity + K.shadowCls(c) + '"><img class="tile ' + c.rarity + '" src="' + c.img + '" alt=""><div class="grow"><div class="nm cut">' + K.esc(c.name) + "</div>" +
      '<div class="sm muted">' + K.stars(c.star) + ' سطح <bdi class="num" dir="ltr"><b style="color:var(--text)">' + Number(c.level) + "</b> / " + Number(c.max_level) + "</bdi></div></div>" +
      '<span class="pw">' + K.ic("power") + K.n(c.power) + "</span></div>" + (extra || "") + "</div>";
  }
  function itemRow(it, sub, right) {
    return '<img class="th cr-th c-' + it.rarity + '" loading="lazy" decoding="async" src="' + it.img + '" alt=""><span class="t"><span class="cut" style="display:block">' + K.esc(it.name) + ' <b class="c-' + it.rarity + '">' + lv(it.level) + "</b></span><small>" + sub + "</small></span>" + (right || "");
  }
  function itemSub(it) { return K.esc(K.rarLabel(it.rarity)) + (it.bonus ? " · " + K.esc(it.bonus) : "") + (it.on ? " · روی " + K.esc(it.on) : ""); }
  function rarChips(counts, current, act, allCount) {
    var order = (typeof K.equipRarityOrder === "function" ? K.equipRarityOrder() : (K.meta.rarity_order || []));
    var ro = order.slice().reverse().filter(function (r) { return counts[r]; });
    if (ro.length < 2) return "";
    return '<div class="row"><button class="chip ' + (current ? "" : "on") + '" data-act="' + act + '" data-r="">همه <span class="num">(' + fmt(allCount) + ")</span></button>" + ro.map(function (r) {
      return '<button class="chip ' + (current === r ? "on" : "c-" + r) + '" data-act="' + act + '" data-r="' + r + '">' + K.ic("gem") + K.esc(K.rarLabel(r)) + ' <span class="num">(' + fmt(counts[r]) + ")</span></button>";
    }).join("") + "</div>";
  }
  function moreBtn(left) { return '<button class="btn ghost block mt" data-act="more">نمایش بیشتر <span class="num">(' + fmt(left) + ")</span></button>"; }
  /* a "something good happened" sheet: {icon, title, text, big, chips:[html], rows:[[label, before, after]], button} */
  function celebrate(o) {
    K.sheet('<div class="grab"></div><div class="loot cr-cele' + (o.bad ? " bad" : "") + '">' +
      (o.gear ? '<img class="cr-ascended ' + o.gear.rarity + '" src="' + K.esc(K.sized(o.gear.img,"l")) + '" alt="' + K.esc(o.gear.name) + '">' : o.big != null ? '<div class="cr-big"><small>' + K.esc(o.bigLabel || "سطح") + "</small><b class=\"num\">" + o.big + "</b></div>" : '<div class="burst">' + K.ic(o.icon || "up") + "</div>") +
      "<h3>" + K.esc(o.title) + "</h3>" + (o.text ? "<p>" + K.esc(o.text) + "</p>" : "") +
      ((o.chips || []).length ? '<div class="items">' + o.chips.map(function (h) { return '<span class="it">' + h + "</span>"; }).join("") + "</div>" : "") + "</div>" +
      ((o.rows || []).length ? '<div class="pad" style="margin-top:12px"><div class="panel kv">' + o.rows.map(function (r) { return "<div><span>" + r[0] + "</span><span>" + ba(r[1], r[2]) + "</span></div>"; }).join("") + "</div></div>" : "") +
      '<div class="pad" style="margin-top:16px"><button class="btn primary block" data-close>' + K.esc(o.button || "عالیه") + "</button></div>", {onClose:o.onClose});
    K.haptic(o.bad ? "err" : "ok");
  }
  function levelUp(done, extraChips) {
    celebrate({ big: Number(done.level_after), title: "رسید به سطح " + done.level_after + "!", text: done.maxed ? "به سقف سطحش رسید. با ادغام و ستاره‌ی بالاتر، سقف هم بالا می‌ره." : "",
      chips: ['<span class="t-xp">' + K.ic("xp") + "</span>" + plus(done.xp) + " XP"].concat(extraChips || []),
      rows: [["سطح", K.n(done.level_before), K.n(done.level_after)], ["قدرت", K.n(done.power_before), K.n(done.power_after)]] });
  }
  /* GET creature/panel/ once per creature while it is fresh */
  function loadPanel(id) {
    return panelOf(id) ? Promise.resolve(panelOf(id)) : K.api.get("creature/panel/?id=" + Number(id)).then(function (d) { keepPanel(d); return d; });
  }

  // ═════════════════════════ body parts ═════════════════════════
  K.screen("cr_parts", {
    title: "ارتقای اندام‌ها", tab: "creatures",
    render: function (root, params) {
      return loadPanel(params.id).then(function (d) {
        if (d.steps.indexOf(step) < 0) step = d.steps[0];
        function card(p, flash) {
          var o = null, i, color = PART_COLOR[p.part] || "var(--accent)";
          for (i = 0; i < p.options.length; i++) if (p.options[i].step === step) o = p.options[i];
          var foot, stat, afford = o && canPay(o.cost, o.afford);
          if (p.maxed || !o) {
            stat = '<b class="num">' + K.n(p.stat_now) + "</b>";
            foot = '<span class="tag" style="color:var(--warn)">' + K.ic("lock") + "به سقف رسیده</span>" +
              '<span class="xs muted grow">' + (d.next_star ? "با " + K.n(d.next_star.star) + " ستاره سقف می‌شه " + K.n(d.next_star.part_cap) : "این آخرین سقف این هیولاست") + "</span>";
          } else {
            stat = ba(K.n(p.stat_now), K.n(o.stat_after));
            var label = K.ic("up") + "ارتقا <span class=\"num\">×" + o.buy + "</span>" + cost(o.cost);
            foot = '<span class="tag" style="color:var(--accent)">' + K.ic("power") + plus(o.power_gain) + "</span>" +
              '<span class="xs grow ' + (afford ? "muted" : "t-bad") + '">' + (afford ? (o.buy < o.step ? "فقط " + K.n(o.buy) + " سطح تا سقف مونده" : "") : "طلا کم داری") + "</span>" +
              (afford ? '<button class="btn gold sm" data-act="up" data-part="' + p.part + '">' + label + "</button>"
                        : offBtn("sm", label, "طلا کم داری — این ارتقا " + fmt(o.cost) + " طلا می‌خواد."));
          }
          return '<div class="panel cr-part' + (flash ? " cr-flash" : "") + '" style="--pc:' + color + '">' +
            '<div class="cr-part-top"><span class="ico-box" style="color:' + color + '">' + K.ic(PART_ICON[p.part] || "up") + "</span>" +
            '<div class="grow"><div class="b">' + K.esc(p.label) + '</div><div class="xs muted">سطح <b class="num" style="color:var(--text)">' + Number(p.level) + '</b> از <span class="num">' + Number(p.cap) + "</span></div></div>" +
            '<div class="cr-part-stat"><small>' + K.esc(p.stat_label) + "</small>" + stat + "</div></div>" +
            K.bar(p.cap ? p.level / p.cap : 0, p.maxed ? "gold" : "") +
            '<div class="cr-part-foot">' + foot + "</div></div>";
        }
        function draw(flashPart) {
          var c = d.creature;
          root.innerHTML = creatureHead(c, "", !!flashPart) +
            '<div class="seg mt">' + d.steps.map(function (s) { return '<button class="' + (s === step ? "on" : "") + '" data-act="step" data-s="' + s + '">هر بار <span class="num">×' + s + "</span></button>"; }).join("") + "</div>" +
            d.parts.map(function (p) { return card(p, p.part === flashPart); }).join("") +
            '<div class="callout mt">' + K.ic("info") + "<span>سقف هر اندام برای این هیولا <b>" + K.n(d.part_cap) + "</b> ـه و با طلا بالا می‌ره (انرژی نمی‌خواد). " +
            (d.next_star ? "هر ستاره‌ی بالاتر سقف رو بیشتر می‌کنه: با " + K.n(d.next_star.star) + " ستاره، اندام‌ها تا " + K.n(d.next_star.part_cap) + " و سطح تا " + K.n(d.next_star.max_level) + " می‌رن." : "این هیولا به آخرین ستاره رسیده.") + "</span></div>";
        }
        draw();
        bindWhy(root);
        K.on(root, "step", function (el) { K.haptic(); step = +el.dataset.s; draw(); });
        K.on(root, "up", function (el) {
          var part = el.dataset.part;
          K.api.post("creature/part/", { id: d.creature.id, part: part, count: step }, el).then(function (r) {
            var done = r.done, label = "";
            d = r; keepPanel(r); patchCreature(r.creature); draw(part); K.haptic("ok");
            d.parts.forEach(function (p) { if (p.part === part) label = p.label; });
            K.toast(label + " رسید به سطح " + done.new_level + " · قدرت +" + fmt(done.power_after - done.power_before), "ok");
          }).catch(noop);
        });
      });
    }
  });

  // ═════════════════════════ feeding (XP capsules) ═════════════════════════
  K.screen("cr_feed", {
    title: "تغذیه", tab: "creatures",
    render: function (root, params) {
      return K.api.get("creature/feed/?id=" + Number(params.id)).then(function (d) {
        function hint(p) { return !p ? "" : p.levels ? "می‌رسه به سطح " + K.n(p.level_after) : "+" + fmt(p.xp) + " XP"; }
        function draw(flash) {
          var c = d.creature, html;
          html = creatureHead(c, xpBlock(c) + (c.maxed ? "" : '<div class="xs muted" style="margin-top:6px">تا سقف سطح ' + K.n(c.xp_to_max) + " XP دیگه لازمه.</div>"), flash);
          if (c.maxed) html += '<div class="callout warn mt">' + K.ic("lock") + "<span>این هیولا به سقف سطحش رسیده — تغذیه بی‌فایده‌ست. اول با ادغام ستاره‌ش رو بالا ببر.</span></div>";
          else if (!d.total) html += '<div class="callout mt">' + K.ic("info") + "<span>هیچ غذایی برای تغذیه نداری. از «فروشگاه روزانه» بخر یا از جایزه‌ها بگیر. با «بلعیدن» هم می‌شه هیولاهای اضافه رو به XP تبدیل کرد.</span></div>";
          html += '<div class="h2">' + K.ic("food") + "غذاها</div>";
          html += d.capsules.map(function (row) {
            var can = !c.maxed && row.count > 0, color = TIER_COLOR[row.tier] || "var(--accent)";
            return '<div class="panel cr-cap' + (row.count ? "" : " cr-none") + '"><div class="cr-cap-top"><span class="ico-box" style="color:' + color + '">' + K.ic("food") + "</span>" +
              '<div class="grow"><div class="b">' + K.esc(row.label) + '</div><div class="xs t-xp">' + plus(row.xp) + " XP برای هر کدوم</div></div>" +
              '<div class="cr-cap-n"><b class="num">' + Number(row.count) + "</b><small>عدد</small></div></div>" +
              (can ? '<div class="cr-cap-btns"><div><button class="btn sm block" data-act="feed" data-kind="one" data-tier="' + row.tier + '">' + K.ic("plus") + 'یکی بده</button><small>' + hint(row.one) + "</small></div>" +
                     '<div><button class="btn sm block" data-act="feed" data-kind="allt" data-tier="' + row.tier + '">همه <span class="num">(' + Number(row.count) + ")</span></button><small>" +
                     (row.all ? (row.all.eaten < row.count ? K.n(row.all.eaten) + " تا می‌خوره · " : "") + hint(row.all) : "") + "</small></div></div>" : "") + "</div>";
          }).join("");
          if (d.all) {
            var a = d.all;
            html += '<div class="panel glow pad mt"><div class="b">' + K.ic("food") + " تغذیه با همه</div>" +
              '<div class="panel kv mt"><div><span>غذایی که می‌خوره</span><span>' + K.n(a.eaten) + " از " + K.n(d.total) + "</span></div>" +
              '<div><span>تجربه</span><span class="t-xp">' + plus(a.xp) + " XP</span></div>" +
              "<div><span>سطح</span><span>" + (a.levels ? ba(K.n(c.level), K.n(a.level_after)) : K.n(c.level)) + "</span></div>" +
              "<div><span>قدرت</span><span>" + (a.power_after !== c.power ? ba(K.n(c.power), K.n(a.power_after)) : K.n(c.power)) + "</span></div></div>" +
              '<button class="btn primary block mt" data-act="feed" data-kind="all">' + K.ic("food") + "تغذیه با همه</button>" +
              '<p class="note" style="margin-top:10px">بزرگ‌ها رو اول می‌ده و به سقف سطح که رسید متوقف می‌شه؛ هیچ غذایی هدر نمی‌ره.</p></div>';
          }
          root.innerHTML = html;
        }
        draw();
        K.on(root, "feed", function (el) {
          var body = { id: d.creature.id, kind: el.dataset.kind };
          if (el.dataset.tier) body.tier = el.dataset.tier;
          K.api.post("creature/feed/do/", body, el).then(function (r) {
            var done = r.done;
            d = r; delete panels[r.creature.id]; patchCreature(r.creature); draw(true);
            if (done.levels > 0) levelUp(done, [K.ic("food") + K.n(done.eaten) + " تا غذا"]);
            else { K.haptic("ok"); K.toast(done.eaten + " تا غذا خورد · +" + fmt(done.xp) + " XP", "ok"); }
            (done.missions || []).forEach(function (m) { K.toast("مأموریت «" + m + "» تکمیل شد!", "ok"); });
          }).catch(noop);
        });
      });
    }
  });

  // ═════════════════════════ devouring spare creatures ═════════════════════════
  K.screen("cr_devour", {
    title: "بلعیدن هیولا", tab: "creatures",
    render: function (root, params, ctx) {
      return K.api.get("creature/devour/?id=" + Number(params.id)).then(function (d) {
        /* x.why = reasons the player would regret losing it (game/valuable.py); x.own = about the kaiju
           itself, not only its rarity. sure: the ones said yes to; okRar: rarities said yes to once. */
        var sel = {}, sure = {}, okRar = {}, filt = "", el = "", q = "", hide = false, sort = "low", timer = null;
        var ro = K.meta.rarity_order, SORTS = { low: "کم‌ارزش اول", high: "XP بیشتر اول" };
        function chosen() { return d.candidates.filter(function (x) { return sel[x.id]; }); }
        function sumXp(list) { var s = 0; list.forEach(function (x) { s += x.xp; }); return s; }
        function tile(x) { return K.creatureTile(x, { attrs: 'data-act="tick"', sel: !!sel[x.id], flag: "+" + fmt(x.xp) + " XP" }).replace('class="tile ', 'class="tile ' + (x.why ? "cr-vip " : "")); }
        function shown() {
          var t = q.trim().toLowerCase();
          return d.candidates.filter(function (x) {
            return (!filt || x.rarity === filt) && (!el || x.element === el) && !(hide && x.why) &&
              (!t || String(x.name).toLowerCase().indexOf(t) >= 0 || String(x.species).toLowerCase().indexOf(t) >= 0);
          }).sort(function (a, b) {   // the valuable ones are always at the end
            var r = ro.indexOf(a.rarity) - ro.indexOf(b.rarity) || a.star - b.star || a.level - b.level;
            return (a.why ? 1 : 0) - (b.why ? 1 : 0) || (sort === "low" ? r : -r);
          });
        }
        function foot() {
          var list = chosen(), xp = sumXp(list), enough = xp >= d.need;
          return '<div class="flex between sm"><span class="muted">انتخاب‌شده: <b class="num" style="color:var(--text)">' + list.length + '</b></span><span class="' + (enough ? "t-good" : "t-xp") + ' b">' + plus(xp) + " XP" + (enough ? " · کافیه" : "") + "</span></div>" +
            K.bar(d.need ? xp / d.need : 0, enough ? "good" : "") +
            '<div class="btns mt"><button class="btn" data-act="' + (list.length ? "none" : "all") + '">' + (list.length ? "لغو انتخاب‌ها" : "انتخاب خودکار") + '</button><button class="btn danger" data-act="eat"' + (list.length ? "" : " disabled") + ">" + K.ic("jaws") + 'بلعیدن <span class="num">(' + list.length + ")</span></button></div>";
        }
        function draw(flash) {
          var c = d.creature, html;
          html = creatureHead(c, xpBlock(c) + (c.maxed ? "" : '<div class="xs muted" style="margin-top:6px">تا سقف سطح ' + K.n(d.need) + " XP دیگه لازمه.</div>"), flash);
          if (c.maxed || d.need <= 0) {
            root.innerHTML = html + K.state("lock", "به سقف سطحش رسیده", "این هیولا دیگه نمی‌تونه هیولا بخوره. برای ادامه‌ی رشد باید با ادغام ستاره‌ش رو بالا ببری تا سقف سطح بالاتر بره.");
            return;
          }
          if (!d.candidates.length) {
            root.innerHTML = html + K.state("claw", "هیولای آزادی نداری", "هیولای فعال و هیولاهایی که سر کار، توی غار یا مأموریت اعزامی‌ان رو نمی‌شه قربانی کرد.");
            return;
          }
          html += '<div class="callout warn mt">' + K.ic("warn") + "<span>هیولاهایی که تیک می‌زنی <b>برای همیشه حذف می‌شن</b> و XPشون به این هیولا می‌رسه. هرچی نایاب‌تر، XP بیشتر. «مهم» یعنی اساطیری‌ها و هیولایی که براش خرج کردی (تیم، تجهیزات، ستاره، سطح بالا)؛ انتخاب خودکار برشون نمی‌داره.</span></div>" +
            '<div class="h2">' + K.ic("jaws") + "قربانی‌ها</div>" +
            '<div class="cl-bar"><div class="search">' + K.ic("search") + '<input id="cr-dq" type="search" enterkeyhint="search" placeholder="جستجوی اسم هیولا" value="' + K.esc(q) + '" autocomplete="off" autocapitalize="off" spellcheck="false"></div>' +
            '<button class="cl-sort" data-act="sort">' + K.ic("swap") + "<span>" + SORTS[sort] + "</span></button></div>" +
            '<div id="cr-dchips"></div><div id="cr-dlist"></div><div class="cr-foot" id="cr-dfoot">' + foot() + "</div>";
          root.innerHTML = html;
          var box = root.querySelector("#cr-dq");
          box.oninput = function () { q = box.value; clearTimeout(timer); timer = setTimeout(drawList, 220); };
          box.onkeydown = function (ev) { if (ev.key === "Enter") box.blur(); };
          drawChips(); drawList();
        }
        function drawChips() {
          var counts = {}, els = {}, vip = 0;
          d.candidates.forEach(function (x) { counts[x.rarity] = (counts[x.rarity] || 0) + 1; els[x.element] = 1; if (x.why) vip++; });
          if (filt && !counts[filt]) filt = "";
          if (el && !els[el]) el = "";
          var keys = Object.keys(K.meta.elements).filter(function (k) { return els[k]; }), row = "";
          if (vip) row += '<button class="chip' + (hide ? " on" : "") + '" data-act="hide">' + K.ic("star") + 'پنهان کردن مهم‌ها <span class="num">(' + fmt(vip) + ")</span></button>";
          if (keys.length > 1) row += keys.map(function (k) {
            return '<button class="chip ' + (el === k ? "on" : "e-" + k) + '" data-act="elem" data-e="' + k + '">' + K.ic(K.EL_ICON[k]) + K.esc(K.elLabel(k)) + "</button>"; }).join("");
          var host = root.querySelector("#cr-dchips"), at = Array.prototype.map.call(host.children, function (r) { return r.scrollLeft; });
          host.innerHTML = rarChips(counts, filt, "filt", d.candidates.length) + (row ? '<div class="row">' + row + "</div>" : "");
          at.forEach(function (x, i) { if (host.children[i]) host.children[i].scrollLeft = x; });
        }
        function drawList() {
          var list = shown(), on = filt || el || q.trim() || hide, host = root.querySelector("#cr-dlist"); if (!host) return;
          host.innerHTML = '<div class="count"><span>' + K.n(list.length) + " هیولا</span>" + (on ? '<button class="clear" data-act="clear">' + K.ic("close") + "حذف فیلتر</button>" : "") + "</div>" +
            (list.length ? K.grid(list, tile, 60) : K.state("search", "چیزی پیدا نشد", "هیولایی با این فیلتر نداری."));
        }
        function refoot() { var f = root.querySelector("#cr-dfoot"); if (f) f.innerHTML = foot(); }
        draw();
        function refilter() { K.haptic(); drawChips(); drawList(); }
        K.on(root, "filt", function (b) { filt = b.dataset.r; refilter(); });
        K.on(root, "elem", function (b) { el = el === b.dataset.e ? "" : b.dataset.e; refilter(); });
        K.on(root, "hide", function () { hide = !hide; refilter(); });
        K.on(root, "sort", function (b) { K.haptic(); sort = sort === "low" ? "high" : "low"; b.querySelector("span").textContent = SORTS[sort]; drawList(); });
        K.on(root, "clear", function () { filt = el = q = ""; hide = false; root.querySelector("#cr-dq").value = ""; refilter(); });
        K.on(root, "none", function () { K.haptic(); sel = {}; drawList(); refoot(); });
        K.on(root, "tick", function (b) {
          var id = +b.dataset.creature, x = d.candidates.filter(function (c) { return c.id === id; })[0]; if (!x) return;
          function flip() { K.haptic(); b.classList.toggle("sel", !!sel[id]); refoot(); }
          if (sel[id]) { delete sel[id]; flip(); }
          else {
            // the bot's rule: nothing more once the ticked ones already reach the level cap
            if (sumXp(chosen()) >= d.need) { K.haptic("err"); K.toast("همین‌ها برای رسیدن به سقف سطح کافیه — بیشتر از این هدر می‌ره.", "err"); return; }
            if (chosen().length >= d.max_batch) { K.haptic("err"); K.toast("هر بار حداکثر " + d.max_batch + " هیولا رو می‌شه بلعید.", "err"); return; }
            if (!x.why || sure[id] || (!x.own && okRar[x.rarity])) { sel[id] = 1; flip(); return; }
            K.confirm({ title: "«" + x.name + "» مهمه، مطمئنی؟", danger: true, icon: "warn", ok: "آره، انتخابش کن", cancel: "نه",
              html: whyHtml([x]) + "<p>اگه خورده بشه دیگه برنمی‌گرده.</p>" }).then(function (yes) {
              if (!yes) return;
              sure[id] = 1; if (!x.own) okRar[x.rarity] = 1;
              sel[id] = 1; flip();
            });
          }
        });
        function whyHtml(list) {
          return '<div class="cr-eatlist vip">' + list.slice(0, 12).map(function (x) {
            return "<div><span class=\"c-" + x.rarity + '">' + K.ic("star") + '</span><span class="grow"><b>' + K.esc(x.name) + '</b><small class="muted">' + K.esc(x.why.join("، ")) + "</small></span></div>"; }).join("") +
            (list.length > 12 ? '<div class="muted">… و ' + K.n(list.length - 12) + " هیولای دیگه</div>" : "") + "</div>";
        }
        K.on(root, "all", function () {
          K.haptic();
          // like the bot's «انتخاب خودکار»: inside the open filter, the least valuable first, only up to the
          // level cap, and never a valuable one (a rarity the player filtered for is fine)
          var run = 0, n = 0, all = shown(), pool = all.filter(function (x) { return !x.why || (!x.own && filt === x.rarity); });
          if (!pool.length) { K.toast(all.length ? "هیولاهای این لیست مهمن؛ اگه می‌خوای، خودت تک‌تک انتخابشون کن." : "با این فیلتر هیولایی نیست.", "err"); return; }
          pool.sort(function (a, b) { return ro.indexOf(a.rarity) - ro.indexOf(b.rarity) || a.star - b.star || a.xp - b.xp; }).forEach(function (x) {
            if (run >= d.need || n >= d.max_batch) return;
            sel[x.id] = 1; run += x.xp; n++;
          });
          drawList(); refoot();
          K.toast(n + " هیولای کم‌ارزش انتخاب شد" + (pool.length < all.length ? "؛ مهم‌ها رو برنداشتم." : "؛ قبل از بلعیدن یه نگاه بنداز."), "ok");
        });
        K.on(root, "eat", function (btn) {
          var list = chosen(); if (!list.length) return;
          list.sort(function (a, b) { return ro.indexOf(b.rarity) - ro.indexOf(a.rarity) || b.star - a.star || b.xp - a.xp; });
          var vip = list.filter(function (x) { return x.why; }), rest = list.filter(function (x) { return !x.why; }), most = vip.length ? 4 : 8;
          K.confirm({ title: "بلعیدن " + list.length + " هیولا — مطمئنی؟", danger: true, icon: "jaws", ok: vip.length ? "آره، حتی مهم‌ها" : "آره، بلعیده بشن", cancel: "نه، برگرد",
            html: "<p>این هیولاها <b>برای همیشه حذف می‌شن</b> و تجربه‌شون به «" + K.esc(d.creature.name) + "» می‌رسه.</p>" +
              (vip.length ? '<p class="t-bad b">' + "مهم‌ها (" + K.n(vip.length) + " تا):</p>" + whyHtml(vip) : "") +
              (rest.length ? '<div class="cr-eatlist">' : "") + rest.slice(0, most).map(function (x) { return "<div><span class=\"c-" + x.rarity + '">' + K.ic("gem") + "</span><span class=\"grow cut\">" + K.esc(x.name) + '</span><span class="muted">' + K.n(x.star) + " ستاره · سطح " + K.n(x.level) + "</span></div>"; }).join("") +
              (rest.length > most ? '<div class="muted">… و ' + K.n(rest.length - most) + " هیولای دیگه</div>" : "") + (rest.length ? "</div>" : "") +
              '<div class="items"><span class="it t-xp">' + K.ic("xp") + '<span style="color:var(--text)">' + plus(sumXp(list)) + " XP</span></span></div>" }).then(function (yes) {
            if (!yes) return;
            K.api.post("creature/devour/do/", { id: d.creature.id, sacrifices: list.map(function (x) { return x.id; }), sure: vip.map(function (x) { return x.id; }) }, btn).then(function (r) {
              var done = r.done;
              d = r; sel = {}; sure = {}; touched();
              if (!ctx.alive()) return;
              draw(true);
              if (done.levels > 0) levelUp(done, [K.ic("jaws") + K.n(done.count) + " هیولا خورده شد"]);
              else { K.haptic("ok"); K.toast(done.count + " هیولا خورده شد · +" + fmt(done.xp) + " XP", "ok"); }
            }).catch(noop);
          });
        });
      });
    }
  });

  // ═════════════════════════ equipment on a creature ═════════════════════════
  K.screen("cr_gear", {
    title: "تجهیزات هیولا", tab: "creatures",
    render: function (root, params, ctx) {
      return K.api.get("creature/gear/?id=" + Number(params.id)).then(function (d) {
        function slotOf(name) { for (var i = 0; i < d.slots.length; i++) if (d.slots[i].slot === name) return d.slots[i]; return null; }
        var notes = [];   // why the last swap didn't add power (game/gear_note.py)
        function draw(flashSlot) {
          var filled = d.slots.filter(function (s) { return s.item; }).length;
          root.innerHTML = creatureHead(d.creature, '<div class="cr-slots-dots">' + d.slots.map(function (s) {
              return '<span class="' + (s.item ? "on c-" + s.item.rarity : "") + '">' + K.ic(K.SLOT_ICON[s.slot] || "chest") + "</span>"; }).join("") +
              '<span class="xs muted grow">' + K.n(filled) + " از " + K.n(d.slots.length) + " جایگاه پره</span></div>", flashSlot === "*") +
            notes.concat(d.cap_note && notes.indexOf(d.cap_note) < 0 ? [d.cap_note] : []).map(function (t) { return '<div class="callout mb">' + K.ic("info") + "<span>" + K.esc(t) + "</span></div>"; }).join("") +
            d.slots.map(function (s) {
              var it = s.item, n = s.all, icon = K.SLOT_ICON[s.slot] || "chest";
              var main = it
                ? '<button class="cr-slot-main" data-act="item" data-id="' + it.id + '"><img class="th cr-th c-' + it.rarity + '" src="' + it.img + '" alt=""><span class="grow"><small class="muted">' + K.ic(icon) + " " + K.esc(K.slotLabel(s.slot)) + "</small>" +
                  '<span class="b cut" style="display:block">' + K.esc(it.name) + ' <span class="c-' + it.rarity + '">' + lv(it.level) + "</span></span><small class=\"muted cut\" style=\"display:block\">" + K.esc(it.bonus) + "</small></span>" +
                  '<span class="cr-gain">' + K.ic("power") + plus(d.power - it.power_without) + "</span></button>"
                : '<div class="cr-slot-main"><span class="ico-box lg cr-empty">' + K.ic(icon) + '</span><span class="grow"><small class="muted">' + K.esc(K.slotLabel(s.slot)) + '</small><span class="b" style="display:block;color:var(--muted)">خالی</span>' +
                  '<small class="muted">' + (n ? K.n(n) + " تجهیزات برای این جایگاه داری" : "تجهیزاتی برای این جایگاه نداری") + "</small></span></div>";
              var btns = (n ? '<button class="btn sm ' + (it ? "" : "primary") + '" data-act="slot" data-slot="' + s.slot + '">' + K.ic(it ? "swap" : "plus") + (it ? "عوض کن" : "بپوشون") + ' <span class="num">(' + fmt(n) + ")</span></button>"
                            : offBtn("sm", K.ic("plus") + "بپوشون", "تجهیزات دیگه‌ای برای این جایگاه نداری. از باکس‌ها تجهیزات به‌دست بیار.")) +
                (it ? '<button class="btn sm ghost" data-act="off" data-id="' + it.id + '">' + K.ic("close") + "دربیار</button>" : "");
              return '<div class="panel cr-slot' + (s.slot === flashSlot ? " cr-flash" : "") + '">' + main + '<div class="btns">' + btns + "</div></div>";
            }).join("") +
            '<p class="note">عدد کنار هر تجهیزات یعنی الان چقدر به قدرت این هیولا اضافه کرده.</p>';
        }
        function apply(r, slot, text) { var before = d.power; d = r; notes = r.notes || []; touched(); if (!ctx.alive()) return; draw(slot); K.haptic("ok"); K.toast(text + " · " + powerText(before, r.power), "ok"); }
        /* the candidates of one slot: the best for this creature first, more pages and rarity tabs from the server */
        function openSlot(s) {
          var st = { rarity: "", list: s.candidates.slice(), total: s.total, busy: false };
          var box = K.sheet('<div class="grab"></div><div class="pad cr-sheet"><div class="ttl" style="font-size:18px">' + K.esc(K.slotLabel(s.slot)) + " برای " + K.esc(d.creature.name) + "</div>" +
            '<p class="lead" style="margin:4px 0 12px">بهترین‌ها برای این هیولا بالاترن. عدد سمت چپ یعنی قدرتش چقدر عوض می‌شه.</p><div class="cr-slot-list"></div></div>');
          var host = box.querySelector(".cr-slot-list");
          function paint() {
            host.innerHTML = rarChips(s.counts, st.rarity, "srar", s.all) +
              (st.list.length ? '<div class="panel list">' + st.list.map(function (it) {
                var diff = it.power_after - d.power;
                return '<button data-pick="' + it.id + '">' + itemRow(it, itemSub(it), '<span class="v ' + (diff > 0 ? "t-good" : diff < 0 ? "t-bad" : "muted") + '">' + K.ic("power") + ' <span class="num">' + (diff > 0 ? "+" : "") + fmt(diff) + "</span></span>") + "</button>";
              }).join("") + "</div>" : '<div class="sk" style="height:120px"></div>') +
              (st.total > st.list.length ? '<button class="btn ghost block mt' + (st.busy ? " busy" : "") + '" data-more>نمایش بیشتر <span class="num">(' + fmt(st.total - st.list.length) + ")</span></button>" : "");
          }
          function load(reset) {
            if (st.busy) return;
            st.busy = true; if (reset) st.list = []; paint();
            K.api.get("creature/gear/slot/?id=" + d.creature.id + "&slot=" + s.slot + "&skip=" + st.list.length + (st.rarity ? "&rarity=" + st.rarity : "")).then(function (r) {
              st.busy = false; st.list = st.list.concat(r.candidates); st.total = r.total; paint();
            }).catch(function (err) { st.busy = false; paint(); K.toast(err.message, "err"); });
          }
          paint();
          box.querySelector(".cr-sheet").addEventListener("click", function (ev) {
            var chip = ev.target.closest('[data-act="srar"]'), more = ev.target.closest("[data-more]"), b = ev.target.closest("[data-pick]");
            if (chip) { K.haptic(); st.rarity = chip.dataset.r; if (st.rarity) load(true); else { st.list = s.candidates.slice(); st.total = s.total; paint(); } return; }
            if (more) { load(false); return; }
            if (!b) return;
            var id = +b.dataset.pick, name = "";
            st.list.forEach(function (it) { if (it.id === id) name = it.name; });
            K.closeSheet();
            K.api.post("creature/equip/", { id: d.creature.id, item: id }).then(function (r) { apply(r, s.slot, name + " رو پوشید"); }).catch(noop);
          });
        }
        draw();
        bindWhy(root);
        K.on(root, "item", function (el) { K.go("item", { id: +el.dataset.id }); });
        K.on(root, "slot", function (el) { var s = slotOf(el.dataset.slot); if (s) openSlot(s); });
        K.on(root, "off", function (el) {
          K.api.post("creature/unequip/", { item: +el.dataset.id }, el).then(function (r) {
            if (r.slots) apply(r, "", r.item.name + " برگشت توی کوله"); else { touched(); ctx.reload(); }
          }).catch(noop);
        });
      });
    }
  });

  // ═════════════════════════ blacksmith: the list ═════════════════════════
  function risk(chance) {
    return chance > 0 ? '<span class="tag" style="color:var(--warn)">' + K.ic("warn") + 'شانس شکست <span class="num">' + Math.round(chance * 1000) / 10 + "%</span></span>"
                      : '<span class="tag" style="color:var(--good)">' + K.ic("shieldcheck") + "بدون ریسک</span>";
  }
  function smithHead(s) {
    var max = s.max, cap = s.cap;
    return '<div class="panel pad cr-smith"><span class="ico-box lg" style="color:var(--gold)">' + K.ic("anvil") + '</span><div class="grow"><div class="b">آهنگری سطح ' + K.n(s.level) + "</div>" +
      '<div class="xs muted">سقف فعلی تجهیزات: <b class="num" style="color:var(--text)">+' + Number(cap) + "</b>" + (cap < max ? " · آخرین سقف +" + Number(max) : " · آخرین سقف") + "</div>" +
      K.bar(max ? cap / max : 0, "gold") + "</div></div>";
  }
  K.screen("cr_forge", {
    title: "آهنگری", tab: "base",
    render: function (root) {
      return K.api.get("creature/forge/").then(function (d) {
        var shown = LIST_PAGE;
        K.on(root, "base", function () { K.tab("base"); });
        K.on(root, "open", function (el) { K.go("cr_item", { id: +el.dataset.id }); });
        K.on(root, "fslot", function (el) { K.haptic(); forgeSlot = el.dataset.slot; shown = LIST_PAGE; draw(); });
        K.on(root, "more", function () { shown += LIST_PAGE; draw(); });
        bindWs(root);
        if (!d.built) {
          root.innerHTML = K.state("hammer", "اول آهنگری رو بساز", "آهنگری رو از بخش ساختمون‌ها بساز تا بتونی تجهیزاتت رو ارتقا بدی.",
            '<button class="btn primary" data-act="base" style="margin-top:16px">' + K.ic("hall") + "رفتن به پایگاه</button>");
          return;
        }
        function draw() {
          var counts = d.counts || {}, list = d.items.filter(function (it) { return !forgeSlot || it.slot === forgeSlot; });
          var html = smithHead(d) + matsStrip(d.mats) + dustHint(d.mats) + wsTiles() +
            '<div class="callout mt">' + K.ic("info") + "<span>با <b>طلا</b> سطح تجهیزات رو بالا ببر. از یه سطحی به بعد ممکنه شکست بخوره: طلا (و از +21 خرده) خرج می‌شه ولی سطح بالا نمی‌ره. توی صفحه‌ی هر تجهیزات «نمونه‌ی مشابه» و «ترکیب هم‌نوع» هم هست.</span></div>" +
            '<div class="row mt"><button class="chip ' + (forgeSlot ? "" : "on") + '" data-act="fslot" data-slot="">همه <span class="num">(' + fmt(d.total) + ")</span></button>" +
            Object.keys(K.meta.slots).map(function (k) { return '<button class="chip ' + (forgeSlot === k ? "on" : "") + '" data-act="fslot" data-slot="' + k + '">' + K.ic(K.SLOT_ICON[k] || "chest") + K.esc(K.slotLabel(k)) + ' <span class="num">(' + fmt(counts[k] || 0) + ")</span></button>"; }).join("") + "</div>" +
            (d.total > d.items.length ? '<p class="note" style="margin:0 0 10px">از ' + K.n(d.total) + " تجهیزاتِ قابل ارتقا، بهترین‌های هر دسته نمایش داده می‌شن. بقیه رو از لیست تجهیزات باز کن.</p>" : "");
          if (!list.length) {
            html += d.items.length ? K.state("search", "چیزی توی این دسته نیست", "هیچ موردی برای ارتقا توی این دسته نداری.")
                  : d.owned ? K.state("anvil", "همه به سقف رسیدن", "همه‌ی تجهیزاتت به سقف فعلی (+" + d.cap + ") رسیدن. برای بالاتر، ساختمون آهنگری رو ارتقا بده.")
                  : K.state("chest", "تجهیزاتی نداری", "از باکس‌ها تجهیزات به‌دست بیار.");
          } else {
            html += '<div class="panel list">' + list.slice(0, shown).map(function (it) {
              var f = it.forge;
              return '<button data-act="open" data-id="' + it.id + '">' + itemRow(it, K.esc(K.slotLabel(it.slot)) + " · " + K.esc(K.rarLabel(it.rarity)) + (it.on ? " · روی " + K.esc(it.on) : "") + (f.fail_chance > 0 ? ' · <span class="t-warn">شکست ' + K.pct(f.fail_chance) + "</span>" : "") + (f.shards ? " · " + K.n(f.shards) + " خرده" : "") + (f.dust ? " · " + K.short(f.dust) + " خاکه" : ""),
                '<span class="v cr-price ' + (f.afford ? "t-coin" : "t-bad") + '">' + K.ic("coin") + K.short(f.cost) + '</span><span class="chev">' + K.ic("chevron") + "</span>") + "</button>";
            }).join("") + "</div>" + (list.length > shown ? moreBtn(list.length - shown) : "");
          }
          root.innerHTML = html;
        }
        draw();
      });
    }
  });

  // ═════════════════════════ blacksmith: one piece ═════════════════════════
  K.screen("cr_item", {
    title: "آهنگری", tab: "creatures",
    render: function (root, params, ctx) {
      return K.api.get("creature/item/?id=" + Number(params.id)).then(function (d) {
        var sel = {}, last = null, guard = false, fuseR = "", fuseShown = LIST_PAGE;
        function selected() { return Object.keys(sel).map(Number); }
        function guarded() { return guard && !!d.forge.guard; }
        function pct1(x) { return '<span class="num">' + Math.round(x * 1000) / 10 + "%</span>"; }
        // «محافظ کوره»: dust on this one try for half the fail chance
        function guardRow() {
          var g = d.forge.guard; if (!g) return "";
          return '<button class="cr-guard' + (guard ? " on" : "") + '" data-act="guard" aria-pressed="' + guard + '"><span class="cr-check">' + K.ic("check") + '</span><span class="grow"><b>محافظ کوره</b><small>شانس شکست از ' + pct1(d.forge.fail_chance) + " می‌شه " + pct1(g.fail_chance) + '. فقط همین تلاش؛ در هر صورت خرج می‌شه.</small></span><span class="ws-need ' + ((d.smith.mats.metal_dust || 0) >= g.dust ? "ok" : "no") + '">' + K.ic("mdust") + "<b>" + K.n(g.dust) + "</b></span></button>";
        }
        function forgeWhy() {
          var f = d.forge, s = d.smith;
          if (s.locked) return s.locked;
          if (!s.built) return "اول باید آهنگری رو از بخش ساختمون‌ها بسازی.";
          if (f.lock) return f.lock;
          if (f.at_max && f.ascended) return "این تجهیزات به آخرین سطحش (+" + f.cap + ") رسیده." + (d.ascend ? " قدم بعدی: تکامل." : "");
          if (f.at_max) return s.cap >= s.max ? "این تجهیزات به آخرین سطح (+" + s.max + ") رسیده." + (d.ascend ? " قدم بعدی: تکامل به تایتان." : "") : "به سقف فعلی (+" + s.cap + ") رسیده — برای بالاتر باید ساختمون آهنگری رو ارتقا بدی.";
          if (guarded() && f.guard.dust > (s.mats.metal_dust || 0)) return "خاکه کم داری — محافظ کوره " + fmt(f.guard.dust) + " خاکه می‌خواد. بدون محافظ هم می‌تونی ارتقا بدی.";
          if (!f.afford) return "طلا کم داری — این آهنگری " + fmt(f.cost) + " طلا می‌خواد.";
          if ((f.short || []).length) return "مواد کوره کم داری: " + f.short.map(function (k) { return MAT[k][1] + " " + fmt(f[k]); }).join("، ") + " لازمه. از «ذوب در کوره» و «تبدیل مواد» جمعش کن.";
          return "";
        }
        function stamp() {
          if (!last) return "";
          return last.success
            ? '<div class="cr-stamp ok">' + '<span class="cr-stamp-ic">' + K.ic("hammer") + "</span><div><b>ارتقای موفق! " + lv(last.level_after) + "</b><small>قدرت " + ba(K.n(last.power_before), K.n(last.power_after)) + "</small></div></div>"
            : '<div class="cr-stamp bad">' + '<span class="cr-stamp-ic">' + K.ic("close") + "</span><div><b>شکست خورد</b><small>" + K.n(last.cost) + " طلا" + (last.dust ? " و " + K.n(last.dust) + " خاکه" : "") + " سوخت و سطح بالا نرفت.</small></div></div>";
        }
        function draw() {
          var it = d.item, f = d.forge, s = d.smith, why = forgeWhy(), open = s.built && !f.at_max, html;
          ctx.setTitle(it.name);
          html = '<div class="panel cr-ihero ' + it.rarity + (last ? (last.success ? " cr-flash" : " cr-shake") : "") + '"><img src="' + it.img + '" alt=""><div class="grow"><div class="b cut">' + K.esc(it.name) + "</div>" +
            '<div class="cr-ilv"><b class="c-' + it.rarity + '">' + lv(it.level) + '</b><span class="muted num"> / +' + Number(f.ascended ? f.cap : (s.cap || s.max)) + "</span></div>" +
            K.bar(f.ascended ? it.level / f.cap : (s.max ? it.level / s.max : 0), "gold") +
            '<div class="xs muted cut" style="margin-top:6px">' + K.esc(K.slotLabel(it.slot)) + " · " + K.esc(K.rarLabel(it.rarity)) + " · " + (it.on ? "روی " + K.esc(it.on) : "توی کوله") + '</div></div><span class="pow"><b>' + K.n(it.power) + "</b><small>قدرت</small></span></div>";

          // ── forge with gold ──
          html += '<div class="h2">' + K.ic("hammer") + "ارتقا با طلا</div>" + '<div class="panel pad cr-forge">' + stamp();
          if (open) {
            html += '<div class="cr-lv"><span class="c-' + it.rarity + '">' + lv(it.level) + "</span>" + K.ic("chevron") + '<b class="t-good">' + lv(f.target_level) + "</b></div>" +
              '<div class="panel kv"><div><span>قدرت تجهیزات</span><span>' + ba(K.n(it.power), K.n(f.power_after)) + "</span></div>" +
              '<div><span>اثر الان</span><span class="sm">' + K.esc(it.bonus) + "</span></div>" +
              '<div><span>اثر بعد از ارتقا</span><span class="sm t-good">' + K.esc(f.bonus_after) + "</span></div>" +
              "<div><span>ریسک</span><span>" + risk(guarded() ? f.guard.fail_chance : f.fail_chance) + "</span></div>" +
              '<div><span>هزینه</span><span class="' + (f.afford ? "t-coin" : "t-bad") + '">' + K.ic("coin") + " " + K.n(f.cost) + "</span></div>" +
              ["shards", "dust", "cores"].filter(function (k) { return f[k]; }).map(function (k) {
                var have = s.mats[MAT[k][2]] || 0;
                return '<div><span>' + MAT[k][1] + '</span><span class="ws-need ' + (have >= f[k] ? "ok" : "no") + '">' + K.ic(MAT[k][0]) + " " + K.n(f[k]) + ' <small class="muted">(داری ' + K.short(have) + ")</small></span></div>";
              }).join("") + "</div>" + guardRow();
          }
          if (why) html += '<div class="callout warn mt">' + K.ic("lock") + "<span>" + K.esc(why) + "</span></div>";
          if (open) {
            var label = K.ic("hammer") + "ارتقا با طلا" + cost(f.cost);
            html += '<div class="mt">' + (why ? offBtn("lg block", label, why) : '<button class="btn gold lg block" data-act="forge">' + label + "</button>") + "</div>" +
              '<p class="note" style="margin-top:10px">' + (f.fail_chance > 0 ? (f.shards || f.dust ? "اگه شکست بخوره، طلا و مواد خرج می‌شه ولی سطح بالا نمی‌ره." : "اگه شکست بخوره، طلا خرج می‌شه ولی سطح بالا نمی‌ره. راه بی‌ریسک، ارتقا با نمونه‌ی مشابهه.") : "این سطح هیچ‌وقت شکست نمی‌خوره.") + "</p>";
          }
          html += "</div>";

          // ── next step: titan / cosmic, and the powers of an ascended piece ──
          if (d.ascend) {
            var A = d.ascend, kname = A.kind === "titan" ? "تایتان" : "کیهانی";
            html += '<div class="h2">' + K.ic("trident") + "تکامل به " + kname + "</div>" + '<div class="panel pad ws-next k-' + A.kind + '"><p class="lead" style="margin:0 0 10px">این تجهیزات آماده‌ی تکامله: با ' + K.n(A.need) + " تای دیگه از همین اسلات و همین سطح، " + kname + " می‌شه.</p>" +
              '<div class="flex between"><span class="sm">قربانی هم‌اسلات آماده: <b class="' + (A.have >= A.need ? "t-good" : "t-bad") + '">' + K.frac(A.have, A.need) + "</b></span>" +
              (A.have >= A.need ? '<button class="btn sm primary" data-act="ws-asc" data-id="' + it.id + '">' + K.ic("trident") + "تکامل</button>" : offBtn("sm", K.ic("trident") + "تکامل", "اول " + A.need + " تا قربانی هم‌اسلات با همین رده و سطح لازمه (پوشیده‌نشده).")) + "</div></div>";
          }
          if (d.perk_slots) {
            html += '<div class="h2">' + K.ic("rune") + "قدرت‌ها</div>" + '<div class="panel pad">' +
              (it.perks || []).map(function (l) { return '<div class="ws-pline">' + K.ic("rune") + "<span>" + K.esc(l) + "</span></div>"; }).join("") +
              '<button class="btn block mt" data-act="ws-perk" data-id="' + it.id + '">' + K.ic("rune") + "حکاکی و تقویت قدرت‌ها</button></div>";
          }

          // ── merge an identical piece ──
          if (d.merge && d.dupes.length) {
            var m = d.merge;
            html += '<div class="h2">' + K.ic("box") + "ارتقا با نمونه‌ی مشابه</div>" + '<div class="panel pad"><p class="lead" style="margin:0 0 10px">یه نمونه‌ی هم‌نوع (همین مدل و همین نایابی) مصرف می‌شه و این یکی <b>حتماً</b> یه سطح بالا می‌ره. بدون ریسک.</p>' +
              (m.cost != null ? '<div class="panel kv mb"><div><span>سطح</span><span>' + ba(lv(it.level), lv(f.target_level)) + "</span></div><div><span>هزینه</span><span class=\"" + (m.gold ? "t-bad" : "t-coin") + '">' + K.ic("coin") + " " + K.n(m.cost) + "</span></div></div>" : "") +
              (m.ok ? "" : '<div class="callout warn mb">' + K.ic("lock") + "<span>" + K.esc(m.why) + "</span></div>") +
              '<div class="panel list">' + d.dupes.map(function (x) {
                var b = m.ok ? '<span class="btn sm gold" style="pointer-events:none">مصرف کن</span>' : "";
                return "<" + (m.ok ? 'button data-act="merge" data-id="' + x.id + '"' : "div") + ">" + itemRow(x, x.on ? '<span class="t-warn">روی ' + K.esc(x.on) + "</span>" : "توی کوله", b) + "</" + (m.ok ? "button" : "div") + ">";
              }).join("") + "</div>" +
              (d.dupes_total > d.dupes.length ? '<p class="note" style="margin-top:10px">' + K.n(d.dupes_total) + " نمونه‌ی مشابه داری؛ کم‌ارزش‌ترین‌ها نمایش داده می‌شن.</p>" : "") + "</div>";
          }

          // ── same-slot fusion ──
          if (open && !s.locked && d.fuse.length) {
            var n = selected().length, list = d.fuse.filter(function (x) { return !fuseR || x.rarity === fuseR; });
            html += '<div class="h2">' + K.ic("link") + "ترکیب هم‌نوع</div>" + '<div class="panel pad"><p class="lead" style="margin:0 0 10px">تجهیزات قربانی رو تیک بزن — هر کدوم یه شانس جدا برای یه سطح بالاتره. قربانی هرچی نایاب‌تر باشه شانس موفقیت بیشتره. <b>در هر صورت قربانی مصرف می‌شه.</b></p>' +
              (d.fuse_gold ? '<div class="callout mb">' + K.ic("coin") + "<span>از +26 به بعد هر تلاش طلا هم می‌خواد: الان هر قربانی <b class=\"t-coin\">" + K.n(d.fuse_gold) + "</b> طلا" + (f.shards ? " و " + K.n(f.shards) + " خرده" : "") + ".</span></div>" : "") +
              rarChips(d.fuse_counts, fuseR, "frar", d.fuse_total) +
              '<div class="panel list cr-fuse">' + list.slice(0, fuseShown).map(function (x) {
                return '<button class="' + (sel[x.id] ? "on" : "") + '" data-act="tick" data-id="' + x.id + '"><span class="cr-check">' + K.ic("check") + "</span>" +
                  itemRow(x, K.esc(K.rarLabel(x.rarity)) + (x.on ? ' · <span class="t-warn">روی ' + K.esc(x.on) + "</span>" : ""), '<span class="v sm">' + K.pct(x.fail_chance) + ' <small class="muted">خطا</small></span>') + "</button>";
              }).join("") + "</div>" + (list.length > fuseShown ? moreBtn(list.length - fuseShown) : "") +
              (d.fuse_total > d.fuse.length ? '<p class="note" style="margin-top:10px">از ' + K.n(d.fuse_total) + " تجهیزاتِ هم‌نوع، کم‌ارزش‌ترین‌های هر نایابی نمایش داده می‌شن؛ بعد از هر ترکیب لیست تازه می‌شه.</p>" : "") +
              '<div class="btns mt"><button class="btn sm" data-act="fuse-all">' + (n ? "لغو همه" : "انتخاب همه") + '</button><button class="btn sm primary" data-act="fuse"' + (n ? "" : " disabled") + ">" + K.ic("link") + 'ترکیب منتخب <span class="num">(' + n + ")</span></button></div></div>";
          }
          root.innerHTML = html;
        }
        function refresh(r) { d = r; touched(); }
        draw();
        bindWhy(root);
        bindWs(root);
        K.on(root, "frar", function (el) { K.haptic(); fuseR = el.dataset.r; fuseShown = LIST_PAGE; draw(); });
        K.on(root, "more", function () { fuseShown += LIST_PAGE; draw(); });
        K.on(root, "guard", function () { K.haptic(); guard = !guard; last = null; draw(); });
        K.on(root, "forge", function (el) {
          K.api.post("creature/forge/do/", { item: d.item.id, guard: guarded() ? d.forge.target_level : 0 }, el).then(async function (r) {
            var before = d.item;
            refresh(r); last = r.done;
            if (ctx.alive() && ["titan","cosmic"].includes(before.rarity)) {
              await K.forgeShow(before, r.item, last);
            }
            if (!ctx.alive()) return;
            draw(); window.scrollTo(0, 0);
            if (last.success) { K.haptic("ok"); K.toast("ارتقای موفق! سطح +" + last.level_after, "ok"); }
            else { K.haptic("err"); K.toast("شکست خورد — " + fmt(last.cost) + " طلا سوخت.", "err"); }
          }).catch(noop);
        });
        K.on(root, "merge", function (el) {
          var id = +el.dataset.id, x = d.dupes.filter(function (q) { return q.id === id; })[0]; if (!x) return;
          K.confirm({ title: "این نمونه مصرف بشه؟", danger: true, ok: "مصرف کن", icon: "box",
            text: "«" + x.name + " +" + x.level + "»" + (x.on ? " (الان روی " + x.on + ")" : "") + " برای همیشه مصرف می‌شه و «" + d.item.name + "» می‌ره روی +" + d.forge.target_level + "." }).then(function (yes) {
            if (!yes) return;
            K.api.post("creature/merge/", { item: d.item.id, dupe: id }).then(function (r) {
              var done = r.done; refresh(r); last = null; sel = {};
              if (!ctx.alive()) return;
              draw();
              celebrate({ big: "+" + Number(done.level_after), bigLabel: "سطح تجهیزات", title: "ارتقا انجام شد!", chips: done.cost ? ['<span class="t-coin">' + K.ic("coin") + "</span>" + K.n(done.cost) + " طلا خرج شد"] : [],
                rows: [["سطح", lv(done.level_before), lv(done.level_after)], ["قدرت تجهیزات", K.n(done.power_before), K.n(done.power_after)]] });
            }).catch(noop);
          });
        });
        K.on(root, "tick", function (el) {
          var id = +el.dataset.id;
          if (!sel[id] && selected().length >= d.fuse_batch) { K.haptic("err"); K.toast("هر بار حداکثر " + d.fuse_batch + " قربانی.", "err"); return; }
          K.haptic(); if (sel[id]) delete sel[id]; else sel[id] = 1; draw();
        });
        K.on(root, "fuse-all", function () {
          K.haptic();
          if (selected().length) { sel = {}; draw(); return; }
          // like the bot: «انتخاب همه» never ticks gear a creature is wearing
          var pool = d.fuse.filter(function (x) { return !fuseR || x.rarity === fuseR; });
          var spare = pool.filter(function (x) { return !x.on_id; }).slice(0, d.fuse_batch);
          spare.forEach(function (x) { sel[x.id] = 1; });
          if (pool.some(function (x) { return x.on_id; })) K.toast("تجهیزاتِ روی هیولاها انتخاب نشد؛ اگه می‌خوای، دستی تیک بزن.", "err");
          fuseShown = Math.max(fuseShown, spare.length);
          draw();
        });
        K.on(root, "fuse", function (el) {
          var ids = selected(); if (!ids.length) return;
          var picked = d.fuse.filter(function (x) { return sel[x.id]; }), worn = picked.filter(function (x) { return x.on_id; }).length;
          var ro = K.meta.rarity_order, top = "";
          picked.forEach(function (x) { if (!top || ro.indexOf(x.rarity) > ro.indexOf(top)) top = x.rarity; });
          K.confirm({ title: "ترکیب انجام بشه؟", danger: true, ok: "ترکیب کن", icon: "link",
            text: ids.length + " تا تجهیزات قربانی می‌شن و چه موفق بشه چه نه، برنمی‌گردن." + (top ? " نایاب‌ترینشون: " + K.rarLabel(top) + "." : "") + (worn ? " " + worn + " تاشون الان روی هیولاهاته." : "") }).then(function (yes) {
            if (!yes) return;
            K.api.post("creature/fuse/", { item: d.item.id, sacrifices: ids }, el).then(function (r) {
              var done = r.done; refresh(r); last = null; sel = {};
              if (!ctx.alive()) return;
              draw();
              var up = done.level_after !== done.level_before;
              celebrate({ big: up ? "+" + Number(done.level_after) : null, bigLabel: "سطح تجهیزات", icon: "warn", bad: !done.successes, title: done.successes ? "ترکیب انجام شد" : "این بار نگرفت",
                text: done.capped ? "به سقف فعلی آهنگری رسید — برای بالاتر، ساختمون آهنگری رو ارتقا بده." : done.gold_short ? "طلا تموم شد — بقیه‌ی انتخاب‌ها دست‌نخورده موندن." : (done.successes ? "" : "هیچ‌کدوم از شانس‌ها نگرفت و سطح بالا نرفت."),
                chips: ['<span class="t-good">' + K.ic("check") + "</span>" + K.n(done.successes) + " موفق", '<span class="t-bad">' + K.ic("close") + "</span>" + K.n(done.fails) + " شکست", K.ic("box") + K.n(done.consumed) + " قربانی مصرف شد"],
                rows: up ? [["سطح", lv(done.level_before), lv(done.level_after)], ["قدرت تجهیزات", K.n(done.power_before), K.n(done.power_after)]] : [],
                button: "باشه" });
            }).catch(noop);
          });
        });
      });
    }
  });

  // ═════════════════════════ workshop: mats, furnace, ascension, powers ═════════════════════════
  /* api: workshop/* (telgame_site/mini/api/workshop.py) — the bot's melt_* / asc_* / perk_* */
  var MAT = { shards: ["mshard", "خرده‌ی ستاره", "star_shards", "خرده"], dust: ["mdust", "خاکه‌ی فلز", "metal_dust", "خاکه"],
              cores: ["mcore", "هسته‌ی ستاره", "star_cores", "هسته"], fragments: ["mfrag", "تکه‌ی کیهان", "cosmic_fragments", "تکه کیهان"],
              gold: ["coin", "طلا", "coins", "طلا"] };
  function matsStrip(m) {
    m = m || {};
    return '<div class="ws-mats">' + [["dust", m.metal_dust], ["shards", m.star_shards], ["cores", m.star_cores], ["fragments", m.cosmic_fragments]].map(function (x) {
      return '<span class="ws-mat m-' + x[0] + '">' + K.ic(MAT[x[0]][0]) + "<b class=\"num\">" + K.short(x[1] || 0) + "</b><small>" + MAT[x[0]][3] + "</small></span>";
    }).join("") + "</div>";
  }
  function dustHint(m) {
    return (m || {}).dust_ready ? '<button class="callout ws-hint mt" data-act="ws-conv">' + K.ic("mshard") + '<span class="grow">با خاکه‌ت همین الان می‌تونی <b class="num">' + K.n(m.dust_ready) + "</b> خرده بگیری.</span>" + K.ic("chevron") + "</button>" : "";
  }
  function wsTiles() {
    return '<div class="ws-tiles">' + [["ws-melt", "furnace", "ذوب در کوره", "تجهیزات اضافه ← مواد"], ["ws-conv", "mshard", "تبدیل مواد", "خاکه ← خرده ← هسته"],
      ["ws-asc", "trident", "تکامل", "تایتان و کیهانی"], ["ws-perks", "rune", "قدرت‌ها", "حکاکی و تقویت"]].map(function (t) {
      return '<button class="ws-tile" data-act="' + t[0] + '"><span class="ws-ti">' + K.ic(t[1]) + "</span><b>" + t[2] + "</b><small>" + t[3] + "</small></button>";
    }).join("") + "</div>" + guideBtn();
  }
  // owner 2026-12-06: titan/cosmic confused everybody → the full step-by-step guide one tap away
  function guideBtn() { return '<button class="btn block mt" data-act="ws-guide">' + K.ic("info") + "راهنمای کامل تایتان و کیهانی</button>"; }
  function bindWs(root) {
    K.on(root, "ws-guide", function () { K.go("so_topic", { id: "concepts:gear" }); });
    K.on(root, "ws-melt", function () { K.go("ws_melt", { tab: "melt" }); });
    K.on(root, "ws-conv", function () { K.go("ws_melt", { tab: "conv" }); });
    K.on(root, "ws-asc", function (el) { if (el.dataset.id) K.go("ws_ascpick", { base: +el.dataset.id }); else K.go("ws_ascend"); });
    K.on(root, "ws-perks", function () { K.go("ws_perks"); });
    K.on(root, "ws-perk", function (el) { K.go("ws_perk", { id: +el.dataset.id }); });
  }
  /* "need N, have M" chips for a cost object {gold, dust, shards, cores, fragments} */
  function needChips(cost, m, coins) {
    return '<div class="ws-needs">' + ["gold", "dust", "shards", "cores", "fragments"].filter(function (k) { return cost[k]; }).map(function (k) {
      var have = k === "gold" ? Number(coins || 0) : Number((m || {})[MAT[k][2]] || 0), ok = have >= cost[k];
      return '<span class="ws-need ' + (ok ? "ok" : "no") + '">' + K.ic(MAT[k][0]) + '<b class="num">' + K.short(cost[k]) + "</b><small>" + MAT[k][1] + (ok ? "" : " · داری " + K.short(have)) + "</small></span>";
    }).join("") + "</div>";
  }
  function wsDone(r) { touched(); K.invalidate("workshop/"); if (r && r.mats) K.wsMats = r.mats; }

  // ── furnace + conversions ──
  K.screen("ws_melt", {
    title: "کوره و مواد", tab: "base",
    render: function (root, params, ctx) {
      var tab = params.tab === "conv" ? "conv" : "melt";
      return K.api.get("workshop/melt/").then(function (d) {
        function draw() {
          var m = d.mats, h = matsStrip(m) +
            '<div class="seg mt"><button class="' + (tab === "melt" ? "on" : "") + '" data-act="t" data-t="melt">' + K.ic("furnace") + 'ذوب در کوره</button><button class="' + (tab === "conv" ? "on" : "") + '" data-act="t" data-t="conv">' + K.ic("mshard") + "تبدیل مواد</button></div>";
          if (tab === "melt") {
            var my = d.mythic || {};
            h += '<div class="callout">' + K.ic("info") + "<span>تجهیزاتِ پوشیده‌نشده ذوب می‌شن و خاکه‌ی فلز می‌دن؛ هر سطح بالاتر تا +" + K.n(d.level_cap) + " خاکه‌ی بیشتری داره. هر اساطیری " + K.n(d.mythic_shards) + " خرده‌ی ستاره هم می‌ده. تایتان و کیهانی ذوب نمی‌شن.</span></div>";
            if (my.spare) h += '<div class="callout mt' + (my.left ? "" : " warn") + '">' + K.ic(my.left ? "furnace" : "lock") + "<span>ذوب اساطیری امروز: " + K.frac(my.daily - my.left, my.daily) + " — هر روز حداکثر " + K.n(my.daily) + " تا، اول کم‌سطح‌ترها." + (my.left ? "" : " سقف امروز پر شده؛ فردا دوباره.") + "</span></div>";
            if (!d.groups.length) h += K.state("furnace", "چیزی برای ذوب نیست", "تجهیزات پوشیده‌نشده‌ای نداری.");
            else h += '<div class="panel list">' + d.groups.map(function (g) {
              return '<button data-act="melt" data-k="' + g.key + '"><span class="ico-box c-' + (g.key === "low" ? "rare" : g.key) + '">' + K.ic("furnace") + '</span><span class="t">' + K.esc(g.label) + ' <span class="num muted">(' + K.n(g.count) + ")</span><small>" +
                K.ic("mdust") + K.n(g.dust) + " خاکه" + (g.shards ? " · ~" + K.n(g.shards) + " خرده" : "") + (g.high ? ' · <span class="t-warn">' + K.n(g.high) + " تا بالای +25</span>" : "") + '</small></span><span class="chev">' + K.ic("chevron") + "</span></button>";
            }).join("") + "</div>" +
              '<div class="h2">' + K.ic("mdust") + "خاکه‌ی هر تجهیزات +1</div><div class=\"panel kv\">" + d.dust_table.map(function (r) { return "<div><span class=\"c-" + r.rarity + "\">" + K.esc(K.rarLabel(r.rarity)) + "</span><span class=\"num\">" + K.n(r.dust) + "</span></div>"; }).join("") + "</div>";
          } else {
            var dl = m.dust_converts_left, sl = m.shard_converts_left;
            var dMax = Math.min(dl, Math.floor(m.metal_dust / d.dust_per_shard)), sMax = Math.min(sl, Math.floor(m.star_shards / d.shards_per_core));
            h += conv("dust", "mdust", "mshard", "خاکه ← خرده", K.n(d.dust_per_shard) + " خاکه = 1 خرده", "امروز " + K.frac(d.dust_daily - dl, d.dust_daily) + " تبدیل", dMax, dl) +
                 conv("shard", "mshard", "mcore", "خرده ← هسته", K.n(d.shards_per_core) + " خرده = 1 هسته", "این هفته " + K.frac(d.core_weekly - sl, d.core_weekly) + " تبدیل", sMax, sl) +
                 '<p class="note">سقف تبدیل خاکه هر روز و سقف ساخت هسته هر هفته از نو پر می‌شه.</p>';
          }
          root.innerHTML = h;
        }
        function conv(kind, a, b, title, rate, used, max, left) {
          return '<div class="panel pad ws-conv"><div class="ws-cv"><span class="ico-box">' + K.ic(a) + "</span>" + K.ic("chevron") + '<span class="ico-box gold">' + K.ic(b) + '</span><div class="grow"><b>' + title + '</b><small class="muted">' + rate + " · " + used + "</small></div></div>" +
            '<div class="btns mt"><button class="btn sm" data-act="cv" data-k="' + kind + '" data-n="1"' + (max >= 1 ? "" : " disabled") + '>یک بار</button><button class="btn sm primary" data-act="cv" data-k="' + kind + '" data-n="' + max + '"' + (max > 1 ? "" : " disabled") + '>همه <span class="num">(' + K.n(max) + ")</span></button></div>" +
            (left ? "" : '<p class="note" style="margin-top:8px">سقف این دوره پر شده.</p>') + "</div>";
        }
        draw();
        K.on(root, "t", function (el) { K.haptic(); tab = el.dataset.t; draw(); });
        K.on(root, "cv", function (el) {
          K.api.post("workshop/convert/", { kind: el.dataset.k, times: +el.dataset.n }, el).then(function (r) {
            d = r; wsDone(r); if (!ctx.alive()) return; draw();
            K.haptic("ok"); K.toast(r.done.kind === "dust" ? K.n(r.done.times) + " خرده ساخته شد." : K.n(r.done.times) + " هسته ساخته شد.", "ok");
          }).catch(noop);
        });
        K.on(root, "melt", function (el) {
          var g = d.groups.filter(function (x) { return x.key === el.dataset.k; })[0]; if (!g) return;
          K.confirm({ title: "ذوب " + g.label + "؟", danger: true, ok: "ذوب کن", icon: "furnace",
            text: fmt(g.count) + " تجهیزات پوشیده‌نشده‌ی این دسته برای همیشه ذوب می‌شن و " + fmt(g.dust) + " خاکه" + (g.shards ? " و حدود " + fmt(g.shards) + " خرده" : "") + " می‌دن." + (g.key === "mythic" && (d.mythic || {}).spare > g.count ? " به خاطر سقف روزانه فقط " + fmt(g.count) + " تای کم‌سطح‌ترشون امروز ذوب می‌شن." : "") + (g.high ? " " + fmt(g.high) + " تاشون بالای +25 هستن (مثلاً پایه‌های تایتان) — اونا هم ذوب می‌شن!" : "") }).then(function (yes) {
            if (!yes) return;
            K.api.post("workshop/melt/do/", { group: g.key }).then(function (r) {
              d = r; wsDone(r); if (!ctx.alive()) return; draw();
              celebrate({ icon: "furnace", title: "ذوب شد!", chips: [K.ic("chest") + K.n(r.done.count) + " تجهیزات", K.ic("mdust") + K.n(r.done.dust) + " خاکه"].concat(r.done.shards ? [K.ic("mshard") + K.n(r.done.shards) + " خرده"] : []) });
            }).catch(noop);
          });
        });
      });
    }
  });

  // ── titan / cosmic ──
  K.screen("ws_ascend", {
    title: "تکامل", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("workshop/ascend/").then(function (d) {
        var kind = params.kind || "titan";
        function draw() {
          var k = d.kinds.filter(function (x) { return x.kind === kind; })[0], kn = kind === "titan" ? "تایتان" : "کیهانی", from = K.rarLabel(k.need_rarity);
          var h = matsStrip(d.mats) +
            '<div class="seg mt">' + d.kinds.map(function (x) { return '<button class="' + (x.kind === kind ? "on" : "") + '" data-act="k" data-k="' + x.kind + '">' + K.ic("trident") + (x.kind === "titan" ? "تایتان" : "کیهانی") + ' <span class="num">(' + K.n(x.total) + ")</span></button>"; }).join("") + "</div>" +
            '<div class="panel pad ws-asc k-' + kind + '"><div class="ws-asc-h"><span class="ws-ti">' + K.ic("trident") + '</span><div><b>تکامل به ' + kn + "</b><small>" + K.n(k.sacrifices + 1) + " تا " + K.esc(from) + " +" + k.need_level + " از یه اسلات ← یه " + kn + " +1</small></div></div>" +
            '<p class="lead" style="margin:10px 0">یکی پایه می‌شه (می‌تونه پوشیده باشه و قدرت‌ها و جاش می‌مونه) و ' + K.n(k.sacrifices) + " تای دیگه مصرف می‌شن. تکامل 100% موفقه و برنمی‌گرده.</p>" +
            needChips({ gold: k.gold, dust: k.dust, cores: k.cores, fragments: k.fragments }, d.mats, d.coins) + "</div>";
          if (d.level < d.need_level) h += '<div class="callout warn mt">' + K.ic("lock") + "<span>تکامل آهنگری سطح " + K.n(d.need_level) + " لازم داره (الان " + K.n(d.level) + ").</span></div>";
          h += '<div class="h2">' + K.ic("chest") + "پایه‌های آماده</div>";
          if (!k.bases.length) h += K.state("trident", "پایه‌ی آماده نداری", kind === "titan" ? "یه تجهیزات اساطیری رو توی آهنگری به +" + k.need_level + " برسون." : "یه تجهیزات تایتان رو به +" + k.need_level + " برسون.");
          else h += '<div class="panel list">' + k.bases.map(function (b) {
            return '<button data-act="base" data-id="' + b.id + '">' + itemRow(b, K.esc(K.slotLabel(b.slot)) + (b.on ? " · روی " + K.esc(b.on) : " · توی کوله"), '<span class="chev">' + K.ic("chevron") + "</span>") + "</button>";
          }).join("") + "</div>" + (k.total > k.bases.length ? '<p class="note">' + K.n(k.total) + " پایه داری؛ 30 تای اول نمایش داده می‌شن.</p>" : "");
          root.innerHTML = h + guideBtn();
        }
        draw();
        K.on(root, "ws-guide", function () { K.go("so_topic", { id: "concepts:gear" }); });
        K.on(root, "k", function (el) { K.haptic(); kind = el.dataset.k; draw(); });
        K.on(root, "base", function (el) { K.go("ws_ascpick", { base: +el.dataset.id }); });
      });
    }
  });
  K.screen("ws_ascpick", {
    title: "انتخاب قربانی", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("workshop/ascend/pick/?base=" + Number(params.base)).then(function (d) {
        var c = d.cfg, kn = c.kind === "titan" ? "تایتان" : "کیهانی", sel = {};
        // the cheapest spare pieces first (lowest id, like the bot), up to what is needed
        d.sacrifices.slice(0, c.sacrifices).forEach(function (x) { sel[x.id] = 1; });
        function picked() { return Object.keys(sel).map(Number); }
        function draw() {
          var b = d.base, n = picked().length, ok = n === c.sacrifices && !d.missing.length;
          var h = '<div class="panel cr-ihero ' + b.rarity + '"><img src="' + b.img + '" alt=""><div class="grow"><div class="b cut">' + K.esc(b.name) + '</div><div class="xs muted">' + K.esc(K.slotLabel(b.slot)) + " · " + K.esc(K.rarLabel(b.rarity)) + " +" + b.level + '</div><div class="ws-arrow">' + K.ic("trident") + ' <b class="c-' + c.kind + '">' + kn + " +1</b></div></div>" +
            '<span class="pow"><b>' + ba(K.n(b.power), K.n(d.power_after)) + "</b><small>قدرت</small></span></div>" +
            needChips({ gold: c.gold, dust: c.dust, cores: c.cores, fragments: c.fragments }, d.mats, d.coins);
          if (d.missing.length) h += '<div class="callout warn mt">' + K.ic("lock") + "<span>هنوز کم داری: " + d.missing.map(function (x) { return MAT[x.what][1] + " " + K.short(x.need - x.have); }).join("، ") + ".</span></div>";
          h += '<div class="h2">' + K.ic("box") + "قربانی‌ها " + '<span class="num muted">' + K.frac(n, c.sacrifices) + "</span></div>";
          if (!d.sacrifices.length) h += K.state("box", "قربانی آماده نداری", K.n(c.sacrifices) + " تا " + K.rarLabel(c.need_rarity) + " +" + c.need_level + " پوشیده‌نشده از همین اسلات لازمه.");
          else h += '<div class="panel list cr-fuse">' + d.sacrifices.map(function (x) {
            return '<button class="' + (sel[x.id] ? "on" : "") + '" data-act="tick" data-id="' + x.id + '"><span class="cr-check">' + K.ic("check") + "</span>" + itemRow(x, "توی کوله · #" + x.id) + "</button>";
          }).join("") + "</div>" + (d.total > d.sacrifices.length ? '<p class="note">از ' + K.n(d.total) + " تا، " + K.n(d.sacrifices.length) + " تای اول نمایش داده می‌شن.</p>" : "");
          h += '<div class="mt">' + (ok ? '<button class="btn gold lg block" data-act="go">' + K.ic("trident") + "تکامل به " + kn + "</button>"
                : offBtn("lg block", K.ic("trident") + "تکامل به " + kn, d.missing.length ? "مواد یا طلا کم داری." : "دقیقاً " + c.sacrifices + " قربانی انتخاب کن.")) + "</div>";
          root.innerHTML = h;
        }
        draw(); bindWhy(root);
        K.on(root, "tick", function (el) {
          var id = +el.dataset.id;
          if (!sel[id] && picked().length >= c.sacrifices) { K.haptic("err"); K.toast("فقط " + c.sacrifices + " قربانی لازمه.", "err"); return; }
          K.haptic(); if (sel[id]) delete sel[id]; else sel[id] = 1; draw();
        });
        K.on(root, "go", function (el) {
          K.confirm({ title: "تکامل به " + kn + "؟", danger: true, ok: "تکامل", icon: "trident",
            text: "«" + d.base.name + "» " + kn + " +1 می‌شه و " + c.sacrifices + " قربانی برای همیشه مصرف می‌شن. " + fmt(c.gold) + " طلا، " + fmt(c.dust) + " خاکه و " + fmt(c.cores) + " هسته" + (c.fragments ? " و " + c.fragments + " تکه‌ی کیهان" : "") + " خرج می‌شه." }).then(function (yes) {
            if (!yes) return;
            K.api.post("workshop/ascend/do/", { kind: c.kind, base: d.base.id, sacrifices: picked() }, el).then(async function (r) {
              wsDone(); K.invalidate("workshop/ascend/");
              var x = r.done;
              if (!ctx.alive()) return;
              await K.forgeShow(d.base, x.item, x);
              if (!ctx.alive()) return;
              celebrate({ gear:x.item, onClose:function () {
                if (ctx.alive()) K.go("ws_perk", { id: x.item.id });
              }, icon: "trident", title: "تکامل به " + kn + "!", text: "«" + x.item.name + "» حالا " + kn + " +1 ـه" + (x.still_equipped ? " و هنوز روی هیولاته." : ".") + " از «قدرت‌ها» براش قدرت حکاکی کن.",
                rows: [["قدرت تجهیزات", K.n(x.power_before), K.n(x.power_after)]], button: "عالیه" });
            }).catch(noop);
          });
        });
      });
    }
  });

  // ── powers (perks) ──
  var PERK_RC = { common: "common", rare: "rare", epic: "epic", legendary: "legendary" };
  K.screen("ws_perks", {
    title: "قدرت‌ها", tab: "base",
    render: function (root) {
      return K.api.get("workshop/perks/").then(function (d) {
        var h = matsStrip(d.mats);
        if (d.level < d.need_level) h += '<div class="callout warn mt">' + K.ic("lock") + "<span>قدرت‌ها آهنگری سطح " + K.n(d.need_level) + " لازم دارن (الان " + K.n(d.level) + ").</span></div>";
        h += '<div class="callout mt">' + K.ic("info") + "<span>فقط تایتان (" + K.n(d.slots.titan) + " جا) و کیهانی (" + K.n(d.slots.cosmic) + " جا) قدرت دارن. حکاکی، تقویت تا سطح III، بازحکاکی و ادغام سطح — همه با مواد کوره.</span></div>";
        if (!d.items.length) h += K.state("rune", "تجهیزات تایتان یا کیهانی نداری", "قدرت فقط روی این دو رده حکاکی می‌شه. یه اساطیری +30 رو تایتان کن.", '<button class="btn primary" data-act="ws-asc" style="margin-top:16px">' + K.ic("trident") + "رفتن به تکامل</button>");
        else h += '<div class="panel list">' + d.items.map(function (it) {
          return '<button data-act="ws-perk" data-id="' + it.id + '">' + itemRow(it, (it.perks.length ? it.perks.map(K.esc).join(" · ") : "بدون قدرت") + ' <span class="muted num">(' + K.frac(it.perks.length, it.slots) + ")</span>", '<span class="chev">' + K.ic("chevron") + "</span>") + "</button>";
        }).join("") + "</div>";
        if (d.guide) h += '<div class="h2">' + K.ic("doc") + "راهنمای قدرت‌ها</div>" + '<div class="panel pad ws-guide">' + K.esc(d.guide).replace(/\n/g, "<br>") + "</div>";
        root.innerHTML = h;
        bindWs(root);
      });
    }
  });
  K.screen("ws_perk", {
    title: "قدرت‌ها", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("workshop/perk/?id=" + Number(params.id)).then(function (d) {
        function pips(l) { var s = ""; for (var i = 1; i <= 3; i++) s += '<i class="' + (i <= l ? "on" : "") + '"></i>'; return '<span class="ws-pips">' + s + "</span>"; }
        function draw() {
          var it = d.item, h;
          ctx.setTitle(it.name);
          h = '<div class="panel cr-ihero ' + it.rarity + '"><img src="' + it.img + '" alt=""><div class="grow"><div class="b cut">' + K.esc(it.name) + '</div><div class="xs muted">' + K.esc(K.rarLabel(it.rarity)) + " +" + it.level + " · " + K.esc(K.slotLabel(it.slot)) + "</div></div>" +
            '<span class="pow"><b>' + K.n(it.power) + "</b><small>قدرت</small></span></div>" + matsStrip(d.mats);
          if (d.level < d.need_level) h += '<div class="callout warn mt">' + K.ic("lock") + "<span>قدرت‌ها آهنگری سطح " + K.n(d.need_level) + " لازم دارن (الان " + K.n(d.level) + ").</span></div>";
          h += '<div class="h2">' + K.ic("rune") + "جاهای قدرت</div>";
          h += '<div class="callout mb">' + K.ic("info") + "<span>هر قدرت چند درصد به قدرت هیولایی که این رو پوشیده اضافه می‌کنه (جمعاً حداکثر " + K.n(d.worn ? d.worn.cap_pct : 20) + "٪). " +
            (d.worn ? "«" + K.esc(d.item.on) + "» الان +" + K.n(d.worn.pct) + "٪ می‌گیره · قدرتش " + K.n(d.worn.power) + (d.worn.full ? "؛ به سقف رسیده و قدرت بیشتر اضافه نمی‌کنه" : "") + "."
                    : "الان تن هیچ هیولایی نیست، پس قدرتی اضافه نمی‌کنه.") + "</span></div>";
          h += d.slots.map(function (s) {
            if (s.empty) return '<div class="panel pad ws-slot empty"><div class="ws-sh"><span class="ws-ti">' + K.ic("plus") + '</span><div class="grow"><b>جای خالی ' + K.n(s.i + 1) + '</b><small class="muted">یه قدرت تصادفی سطح I حکاکی می‌شه</small></div></div>' +
              needChips(d.engrave, d.mats, d.coins) + '<button class="btn primary block mt" data-act="eng">' + K.ic("rune") + "حکاکی</button></div>";
            var lvUp = s.levelup ? needChips(s.levelup, d.mats, d.coins) + '<button class="btn gold block mt" data-act="lvl" data-i="' + s.i + '">' + K.ic("up") + "تقویت به سطح " + (s.lvl === 1 ? "II" : "III") + "</button>" : "";
            return '<div class="panel pad ws-slot r-' + (PERK_RC[s.rarity] || "legendary") + (s.hybrid ? " hyb" : "") + '"><div class="ws-sh"><span class="ws-ti">' + K.ic("rune") + '</span><div class="grow"><b>' + K.esc(s.label) + "</b>" + (s.hybrid ? "" : pips(s.lvl)) + '<small class="muted">' + K.esc(s.desc) + (s.pct ? " · قدرت +" + K.n(s.pct) + "٪" : "") + "</small>" +
              (s.twin ? '<small class="t-warn">' + K.esc(s.twin) + "</small>" : "") + "</div></div>" +
              lvUp + '<div class="btns mt"><button class="btn sm" data-act="mrg" data-i="' + s.i + '"' + (s.lvl >= 3 || s.hybrid ? " disabled" : "") + ">" + K.ic("link") + 'ادغام سطح</button><button class="btn sm danger" data-act="ref" data-i="' + s.i + '">' + K.ic("refresh") + "بازحکاکی</button></div></div>";
          }).join("");
          if (d.hybrid) h += '<div class="panel pad ws-slot hyb mt"><div class="ws-sh"><span class="ws-ti">' + K.ic("atom") + '</span><div class="grow"><b>ترکیب آماده: ' + K.esc(d.hybrid.name) + '</b><small class="muted">دو قدرت سطح III این تجهیزات یه قدرت دورگه می‌سازن.</small></div></div>' +
            needChips({ cores: d.hybrid.cores }, d.mats, d.coins) + '<button class="btn gold block mt" data-act="hyb">' + K.ic("atom") + "ترکیب قدرت‌ها</button></div>";
          root.innerHTML = h;
        }
        function act(body, el, msg) {
          return K.api.post("workshop/perk/do/", body, el).then(function (r) {
            d = r; wsDone(r); if (!ctx.alive()) return; draw();
            celebrate({ icon: "rune", title: msg(r.done), chips: [K.ic("rune") + K.esc(r.done.label)] });
          }).catch(noop);
        }
        draw();
        K.on(root, "eng", function (el) { act({ id: d.item.id, act: "engrave" }, el, function () { return "حکاکی شد!"; }); });
        K.on(root, "lvl", function (el) { act({ id: d.item.id, act: "level", slot: +el.dataset.i }, el, function () { return "قدرت تقویت شد!"; }); });
        K.on(root, "hyb", function (el) { act({ id: d.item.id, act: "hybrid" }, el, function (x) { return x.first ? "اولین کشف سرور!" : "قدرت دورگه ساخته شد!"; }); });
        K.on(root, "ref", function (el) {
          var i = +el.dataset.i, s = d.slots[i], others = d.slots.filter(function (x) { return !x.empty && x.i !== i; });
          var cost = { cores: d.reforge.cores, shards: d.reforge.shards, dust: d.reforge.dust };
          var lockHtml = d.can_lock && others.length ? '<div class="pad"><div class="sm muted mb">قفل یه قدرت دیگه (کیهانی، +' + d.lock_extra_core + " هسته):</div>" + '<div class="row"><button class="chip on" data-lock="">بدون قفل</button>' + others.map(function (o) { return '<button class="chip" data-lock="' + o.i + '">' + K.esc(o.label) + "</button>"; }).join("") + "</div></div>" : "";
          var box = K.sheet('<div class="grab"></div><div class="loot"><div class="burst" style="color:var(--bad);background:none;border-color:currentColor">' + K.ic("refresh") + "</div><h3>بازحکاکی «" + K.esc(s.label) + "»؟</h3><p>قدرت فعلی پاک می‌شه و یه قدرت تصادفی سطح I جاش میاد.</p></div>" +
            '<div class="pad">' + needChips(cost, d.mats, d.coins) + "</div>" + lockHtml + '<div class="pad btns" style="margin-top:12px"><button class="btn" data-close>نه</button><button class="btn danger" data-go>بازحکاکی</button></div>');
          var lock = "";
          [].forEach.call(box.querySelectorAll("[data-lock]"), function (b) { b.onclick = function () { lock = b.dataset.lock; [].forEach.call(box.querySelectorAll("[data-lock]"), function (x) { x.classList.toggle("on", x === b); }); }; });
          box.querySelector("[data-go]").onclick = function () { K.closeSheet(); act({ id: d.item.id, act: "reforge", slot: i, lock: lock }, el, function () { return "قدرت جدید!"; }); };
        });
        K.on(root, "mrg", function (el) {
          var i = +el.dataset.i, s = d.slots[i];
          K.api.get("workshop/perk/donors/?id=" + d.item.id).then(function (r) {
            var list = r.donors.filter(function (x) { return x.key === s.key; });
            var box = K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">ادغام سطح «' + K.esc(s.label) + '»</div><p class="lead" style="margin:4px 0 12px">یه تجهیز تایتان یا کیهانیِ پوشیده‌نشده با همین قدرت و همین سطح، کامل مصرف می‌شه و این قدرت یه سطح بالا می‌ره.</p>' +
              (list.length ? '<div class="panel list">' + list.map(function (x) { return '<button data-donor="' + x.id + '">' + itemRow(x, K.esc(x.label) + " ← " + K.esc(x.to), '<span class="v sm">' + K.ic("mdust") + K.short(x.dust) + "</span>") + "</button>"; }).join("") + "</div>"
                : K.state("link", "اهداکننده پیدا نشد", "تجهیز پوشیده‌نشده‌ای با همین قدرت و همین سطح نداری.")) + "</div>");
            [].forEach.call(box.querySelectorAll("[data-donor]"), function (b) {
              b.onclick = function () {
                var x = list.filter(function (q) { return q.id === +b.dataset.donor; })[0];
                K.closeSheet();
                K.confirm({ title: "ادغام انجام بشه؟", danger: true, ok: "ادغام", icon: "link", text: "«" + x.name + " +" + x.level + "» کامل مصرف می‌شه و " + fmt(x.dust) + " خاکه خرج می‌شه." }).then(function (yes) {
                  if (!yes) return;
                  K.api.post("workshop/perk/merge/", { id: d.item.id, donor: x.id, key: x.key }).then(function (r2) {
                    d = r2; wsDone(r2); if (!ctx.alive()) return; draw();
                    celebrate({ icon: "link", title: "سطح قدرت بالا رفت!", chips: [K.ic("rune") + K.esc(r2.done.label)] });
                  }).catch(noop);
                });
              };
            });
          }).catch(noop);
        });
      });
    }
  });

  // ═════════════════════════ rename (sheet) ═════════════════════════
  function renameSheet(c, ctx) {
    loadPanel(c.id).then(function (d) {
      var rn = d.rename, free = !rn.cost;
      var box = K.sheet('<div class="grab"></div><div class="pad cr-sheet"><div class="ttl" style="font-size:18px">اسم جدید برای ' + K.esc(c.name) + "</div>" +
        '<p class="lead" style="margin:4px 0 12px">اسم فقط نمایشیه؛ نژاد هیولا (' + K.esc(rn.species) + ") عوض نمی‌شه. حداکثر " + K.n(rn.max_len) + " حرف.</p>" +
        '<input class="input" id="cr-name" maxlength="' + Number(rn.max_len) + '" placeholder="مثلاً: شاه‌نیش" autocomplete="off">' +
        '<div class="callout mt ' + (free ? "good" : "") + '">' + K.ic(free ? "gift" : "gem") + "<span>" +
        (free ? "اولین تغییر نام این هیولا <b>رایگانه</b>. دفعه‌های بعد هر بار " + K.n(rn.step) + " الماس گرون‌تر می‌شه." : "هزینه‌ی این تغییر نام: <b class=\"t-diamond\">" + K.n(rn.cost) + " الماس</b> (هر بار " + K.n(rn.step) + " تا گرون‌تر می‌شه).") + "</span></div>" +
        '<button class="btn primary block mt" data-go>' + K.ic("pencil") + "ثبت اسم" + (free ? "" : '<span class="cost">' + K.ic("diamond") + K.n(rn.cost) + "</span>") + "</button></div>");
      var input = box.querySelector("#cr-name");
      function send(name, btn) {
        K.api.post("creature/rename/", { id: c.id, name: name }, btn).then(function (r) {
          K.closeSheet(); delete panels[c.id]; K.haptic("ok");
          // a nickname shows everywhere this creature does (collection, gear rows): refetch both lists
          K.invalidate("profile/creatures/", "profile/equipment/");
          K.toast("اسمش شد «" + r.name + "»" + (r.cost ? " · " + r.cost + " الماس کم شد" : ""), "ok");
          ctx.reload();
        }).catch(noop);
      }
      box.querySelector("[data-go]").onclick = function () {
        var name = input.value.trim(), btn = this;
        if (!name) { K.toast("یه اسم بنویس (خالی نباشه).", "err"); input.focus(); return; }
        if (free) { send(name, btn); return; }
        K.confirm({ title: "تغییر نام با الماس؟", icon: "gem", ok: "تأیید و ثبت", text: "اسم می‌شه «" + name + "» و " + rn.cost + " الماس کم می‌شه." }).then(function (yes) { if (yes) send(name); });
      };
    }).catch(function (err) { K.toast(err.message, "err"); });
  }

  // ═════════════════════════ the creature screen: upgrade paths ═════════════════════════
  /* One tappable tile per way of making THIS creature stronger. `d` (creature/panel/) arrives a moment
     after the screen: until then the tiles show what they are, afterwards what they would do now. */
  function path(act, icon, color, title, sub, lock, ready) {
    return '<button class="cr-path' + (lock ? " dim" : "") + (ready ? " ready" : "") + '" data-act="' + act + '" style="--pc:' + color + '"><span class="ico-box">' + K.ic(icon) + '</span><span class="grow"><b>' + title + "</b><small>" + sub + '</small></span><span class="chev">' + K.ic("chevron") + "</span></button>";
  }
  function openSkins(c, ctx) {
    K.api.get("creature/skins/?id=" + Number(c.id)).then(function (d) {
      var index = Math.max(0, d.items.findIndex(function (x) { return x.key === d.current; }));
      var box = K.sheet('<div class="grab"></div><div class="pad cr-sheet" data-closet></div>');
      var root = box.querySelector("[data-closet]");
      function button(act, label, style) {
        return '<button class="btn block mt ' + (style || "ghost") + '" data-skin="' + act + '">' + label + '</button>';
      }
      function freeLocked(x) { return !x.exclusive && !x.price && !x.owned && !d.free.ready; }
      function freeNeeds() {
        return '<div class="panel pad mt cr-free"><b>' + K.ic("lock") + ' قفله: اسکین رایگان مال هیولای کامله</b>' +
          '<p class="xs muted">وقتی این هیولا 5 ستاره و سطح آخرش بشه و نیش، بال‌ها، زره و غدد سمیش هم به سقف برسن، این اسکین رو رایگان می‌گیری و برای همیشه مال خودت می‌مونه.</p>' +
          d.free.rows.map(function (r) {
            var ok = r.have >= r.need;
            return '<div class="cr-free-row' + (ok ? " ok" : "") + '"><span>' + K.ic(ok ? "check" : "lock") + K.esc(r.name) + '</span><bdi class="num" dir="ltr">' + K.frac(r.have, r.need) + "</bdi></div>";
          }).join("") + "</div>";
      }
      function draw() {
        var item = d.items[index];
        root.innerHTML = '<div class="flex between" style="padding-inline-start:46px"><b>کمد ' + K.esc(d.species) + ' · ' +
          K.n(d.items.filter(function (i) { return i.owned; }).length) + ' از ' + K.n(d.items.length) + '</b><span>' + K.ic("diamond") + ' ' + K.n(d.balance) + '</span></div>' +
          '<div style="display:grid;grid-template-columns:repeat(' + d.items.length + ',1fr);gap:5px;margin:12px 0">' +
          d.items.map(function (x, i) {
            return '<button aria-label="' + K.esc(x.name) + '" data-skin="pick" data-index="' + i +
              '" style="position:relative;padding:0;border-radius:10px;overflow:hidden;border:2px solid ' +
              (i === index ? '#f5cb70' : x.exclusive ? '#d778ff' : '#354461') + '">' + (x.hidden ? '<span class="cr-soon">' + K.ic("lock") + "</span>" : '<img style="display:block;width:100%;aspect-ratio:1;object-fit:cover" src="' +
              K.esc(x.img) + '">') + (x.owned ? '<span style="position:absolute;bottom:0;right:0;background:#102234;color:#73ffcc">✓</span>' : freeLocked(x) ? '<span class="cr-tlock">' + K.ic("lock") + "</span>" : '') + '</button>';
          }).join('') + '</div>' +
          '<div class="sk-stage" style="--g:' + K.skinGlow(item.key) + '">' + (item.hidden ? '<span class="cr-soon big">' + K.ic("lock") + "<b>به‌زودی</b><small>هر هفته 3 اسکین انحصاری تازه عرضه می‌شه</small></span>" : '<img alt="' + K.esc(item.name) + '" src="' + K.esc(item.img) + '">' + K.skinFx(item.key)) + (item.owned ? K.serialTag(item.serial) : "") + '</div>' +
          '<div class="flex between"><button class="btn ghost" data-skin="prev">قبلی</button><b>' + item.name +
          '</b><button class="btn ghost" data-skin="next">بعدی</button></div>' +
          (item.exclusive ? '<div style="text-align:center;color:#e8aeff;margin-top:8px">✦ انحصاری ' + K.esc(d.species) + ' ✦</div>' : '') +
          '<p class="muted xs">فقط ظاهر عوض می‌شه. ' + (item.exclusive ? "انحصاری‌ها از هر سطحی پوشیده می‌شن." : "پوشیدن از سطح " + K.n(d.minimum) + ".") + '</p>' +
          (item.exclusive && !item.owned ? (item.sale && item.sale.open ? button("hall", "دیدن توی گالری · " + K.n(item.sale.price) + " تومان", "primary") : '<p class="muted">' + (item.hidden ? "این اسکین انحصاری هنوز عرضه نشده؛ وقتی نوبتش شد همین‌جا رو می‌شه." : "این اسکین فعلاً برای فروش نیست.") + "</p>") :
            freeLocked(item) ? freeNeeds() : !d.unlocked && !item.exclusive ? "" : item.key === d.current ? '<b class="t-good">✓ فعال</b>' :
            button("apply", item.owned ? "پوشیدن" : item.price ? "خرید و پوشیدن · " + K.ic("diamond") + " " + K.n(item.price) : "دریافت رایگان", "primary")) +
          (d.unlocked && item.price && !item.owned && d.shards >= item.craft ? button("make", "ساخت با " + K.n(item.craft) + " تکه") : "") +
          (d.current ? button("reset", "بازگشت به ظاهر اصلی") : "") + '<div data-confirm></div>' +
          '<div class="panel pad mt"><div class="flex between"><b>' + K.ic("skin_shard") + ' تکه‌های اسکین</b><span>' + K.n(d.shards) + (item.craft && !item.owned ? ' / ' + K.n(item.craft) : '') + '</span></div>' +
          (item.craft && !item.owned ? K.bar(Math.min(1,d.shards/item.craft), "gold", "thick") +
          (d.shards < item.craft ? '<p class="xs muted">' + K.n(item.craft-d.shards) + ' تکه تا ساخت · ' + K.n(Math.ceil((item.craft-d.shards)/d.daily)) + ' صندوق روزانه</p>' : '') : '') +
          (d.chest_open ? (d.available ? (d.fights >= d.fights_need ? button("chest", K.ic("gift") + " صندوق روزانه · " + K.n(d.daily) + " تکه") :
            '<p class="sm">' + K.ic("gift") + ' صندوق روزانه · ' + K.n(d.daily) + ' تکه</p>' + K.bar(d.fights / d.fights_need, "", "thick") + '<p class="xs muted">امروز ' + K.n(d.fights) + ' از ' + K.n(d.fights_need) + ' شکار یا نبرد آرنا</p>') : '<p>صندوق بعدی فردا باز می‌شه.</p>') : '<p class="xs muted">صندوق روزانه از سطح ' + K.n(d.chest_level) + ' باز می‌شه.</p>') +
          (d.rewarded ? '<p>' + K.ic("trophy") + ' جایزهٔ مجموعه دریافت شد</p>' : d.complete && d.unlocked ? button("reward","دریافت جایزه · " + K.ic("diamond") + " " + K.n(d.reward),"primary") :
          '<p class="xs muted">جایزهٔ تکمیل مجموعه · ' + K.n(d.reward) + ' الماس</p>') + '</div>';
      }
      function send(action, el) {
        var item = d.items[index];
        K.api.post("creature/skin/", {id:c.id, key:item.key, price:item.price, cost:item.craft, action:action}, el).then(function (state) {
          if (action === "chest" || action === "reward") {
            d = state;
            draw();
            K.toast(action === "chest" ? K.n(d.daily) + " تکه گرفتی" : "جایزهٔ مجموعه رو گرفتی", "ok");
            return;
          }
          K.closeSheet();
          delete panels[c.id];
          if (K.me && K.me.active && K.me.active.id === c.id) K.refreshMe(true).catch(noop);
          K.invalidate("profile/creatures/", "profile/equipment/", "creature/skins/", "creature/panel/");
          if (!item.owned && (action === "buy" || action === "craft")) {
            K.revealDrops([Object.assign({species:d.species}, item)]);
          } else K.toast("ظاهر ذخیره شد", "ok");
          ctx.reload();
        }).catch(noop);
      }
      root.onclick = function (e) {
        var el = e.target.closest("[data-skin]");
        if (!el) return;
        var a = el.dataset.skin, item = d.items[index], area = root.querySelector("[data-confirm]");
        if (a === "pick") { index = Number(el.dataset.index); draw(); return; }
        if (a === "hall") { K.closeSheet(); K.go("sk_hall", { key: item.key }); return; }
        if (a === "make") area.innerHTML = button("craft", "تأیید ساخت و پوشیدن · " + K.n(item.craft) + " تکه", "primary");
        else if (["chest","reward","craft"].includes(a)) send(a, el);
        else if (a === "prev" || a === "next") {
          index = (index + (a === "prev" ? -1 : 1) + d.items.length) % d.items.length;
          draw();
        } else if (a === "reset" || a === "buy") send(a, el);
        else if (a === "apply" && (item.owned || !item.price)) send(item.owned ? "equip" : "buy", el);
        else if (a === "apply") area.innerHTML = button("buy", "تأیید خرید " + item.name + " · " + K.ic("diamond") + " " + K.n(item.price), "primary");
        if (area.childNodes.length) area.scrollIntoView({block:"nearest"});
      };
      draw();
    }).catch(noop);
  }

  function pathsHtml(c, d) {
    var cr = d && d.creature, h = "", caps = 0, slots = Object.keys((K.meta && K.meta.slots) || {}).length || 4;
    if (d) d.capsules.forEach(function (x) { caps += x.count; });
    h += cr ? '<div class="panel pad cr-level"><div class="flex between"><span class="cr-level-n"><small>سطح</small><b class="num">' + Number(cr.level) + '</b><span class="num muted">/ ' + Number(cr.max_level) + "</span></span>" +
              (cr.maxed ? '<span class="tag" style="color:var(--gold)">' + K.ic("trophy") + "سقف سطح</span>" : '<span class="xs muted"><bdi class="num" dir="ltr">' + K.frac(cr.xp, cr.xp_need) + " XP</bdi></span>") + "</div>" +
              K.bar(cr.maxed ? 1 : (cr.xp_need ? cr.xp / cr.xp_need : 0), cr.maxed ? "gold" : "", "thick") +
              (cr.poison ? '<div class="xs muted" style="margin-top:8px">' + K.ic("venom") + " زهر: <b class=\"num\" style=\"color:var(--text)\">" + fmt(cr.poison) + "</b>" + (cr.base_power !== cr.power ? " · قدرت بدون پژوهش: <b class=\"num\" style=\"color:var(--text)\">" + fmt(cr.base_power) + "</b>" : "") + "</div>"
                         : cr.base_power !== cr.power ? '<div class="xs muted" style="margin-top:8px">قدرت بدون پژوهش: <b class="num" style="color:var(--text)">' + fmt(cr.base_power) + "</b></div>" : "") + "</div>"
            : '<div class="sk" style="height:74px"></div>';
    h += c.active ? "" : c.busy ? offBtn("block", K.ic("check") + "فعال کن", "این هیولا الان مشغوله — اول آزادش کن تا بتونی فعالش کنی.")
                                : '<button class="btn primary block" data-act="cr-active">' + K.ic("check") + "انتخاب به عنوان هیولای فعال</button>";
    h += '<div class="cr-paths">' +
      path("cr-feed", "food", "var(--xp)", "تغذیه", !cr ? "با غذا سطحش رو بالا ببر" : cr.maxed ? "به سقف سطح رسیده" : caps ? K.n(caps) + " غذا آماده داری" : "غذایی نداری", cr && (cr.maxed || !caps), cr && !cr.maxed && caps) +
      path("cr-parts", "organs", "var(--gold)", "اندام‌ها", !d ? "بال، زره، نیش و زهر" : d.parts.map(function (p) { return '<span class="cr-pl" style="color:' + (PART_COLOR[p.part] || "inherit") + '">' + K.ic(PART_ICON[p.part] || "up") + '<i class="num">' + Number(p.level) + "</i></span>"; }).join(""), false) +
      path("cr-gear", "chest", "var(--accent)", "تجهیزات", K.n((c.gear || []).length) + " از " + K.n(slots) + " جایگاه پره", false, (c.gear || []).length < slots) +
      path("cr-devour", "jaws", "var(--bad)", "بلعیدن", cr && cr.maxed ? "به سقف سطح رسیده" : "XP از هیولاهای اضافه", cr && cr.maxed) +
      "</div>";
    // what does not raise its power directly: one quiet row of three
    function more(act, icon, title, sub, cls) { return '<button class="cr-m ' + (cls || "") + '" data-act="' + act + '">' + K.ic(icon) + "<b>" + title + "</b><small>" + sub + "</small></button>"; }
    h += '<div class="cr-more">' + (d && d.has_skins ? more("cr-skins", "spark", "کمد اسکین", "ظاهر تازه", "skin") : "") +
      more("combat-book", "swords", "مهارت‌ها", "ترکیب نبرد") +
      more("cr-rename", "pencil", "تغییر نام", !d ? "اسم دلخواه" : d.rename.cost ? '<span class="t-diamond">' + K.ic("diamond") + K.n(d.rename.cost) + "</span>" : '<span class="t-good">رایگان</span>') + "</div>";
    return h;
  }

  // ═════════════════════════ a seat in the team ═════════════════════════
  /* The attack team is full and the new active kaiju is not in it: ask at once who leaves for it,
     in the attack or the defense team. One tap on a member and it is done (bot: team_place.py). */
  function placeSheet(c, offer) {
    var name = "«" + K.esc(c.name) + "»";
    function side(kind, list, icon, title, sub) {
      var low = list.slice().sort(function (x, y) { return x.power - y.power; }), weak = low[1] && low[0].power < low[1].power ? low[0].id : 0;
      return '<div class="cr-seat-h">' + K.ic(icon) + "<b>" + title + "</b><small>" + sub + "</small></div>" +
        list.map(function (m) {
          return '<button class="panel cr-seat' + (m.id === weak ? " weak" : "") + '" data-kind="' + kind + '" data-out="' + m.id + '">' +
            K.fighter(m, '<div class="cr-seat-s">' + K.elTag(m.element) + (m.id === weak ? " " + K.tag("ضعیف‌ترین", "var(--gold)") : "") + "</div>") +
            '<span class="cr-seat-go">' + K.ic("swap") + "بره بیرون</span></button>";
        }).join("");
    }
    var box = K.sheet('<div class="grab"></div><div class="pad">' +
      '<div class="ttl">کی جاش رو بده به ' + name + "؟</div>" +
      '<p class="lead cr-seat-l">هیولای فعالت شد، ولی تیم حمله‌ت پره و توی آرنا و سیاه‌چال فقط اعضای تیم می‌جنگن. یکی رو بزن تا بره بیرون و ' + name + " بیاد جاش.</p>" +
      '<div class="panel cr-seat-me">' + K.fighter(c, '<div class="cr-seat-s">' + K.elTag(c.element) + "</div>") + "</div>" +
      side("a", offer.attack, "swords", "تیم حمله", "خودت باهاش می‌جنگی") +
      (offer.defense ? side("d", offer.defense, "shield", "تیم دفاع", "وقتی بهت حمله کنن") +
        (offer.defense_free ? '<button class="btn block cr-seat-free" data-kind="d" data-out="0">' + K.ic("plus") + "جای خالی داره؛ بیاد توی تیم دفاع</button>" : "") : "") +
      '<button class="btn ghost block mt" data-close>فعلاً همین‌طور بمونه</button></div>'), busy = false;
    box.addEventListener("click", function (ev) {
      var b = ev.target.closest("[data-kind]");
      if (!b || busy) return;
      busy = true;
      K.api.post("creature/team-put/", { id: c.id, kind: b.dataset.kind, out: +b.dataset.out }, b).then(function (r) {
        K.closeSheet(); K.haptic("ok"); K.toast(r.note, "ok");
      }).catch(noop).finally(function () { busy = false; });
    });
  }

  // ═════════════════════════ entry points ═════════════════════════
  K.creatureActions.push({
    order: 10,
    render: function (c) { return '<div class="wide cr-hub" data-cr-hub="' + c.id + '">' + pathsHtml(c, panelOf(c.id)) + "</div>"; },
    bind: function (root, c, ctx) {
      bindWhy(root);
      K.on(root, "cr-active", function (el) {
        K.api.post("creature/activate/", { id: c.id }, el).then(function (r) {
          delete panels[c.id]; patchCreature(r.creature); K.haptic("ok"); if (!r.offer) K.toast(c.name + " هیولای فعالت شد.", "ok"); if (r.note) K.toast(r.note, "ok"); ctx.reload();
          if (r.offer) placeSheet(r.creature, r.offer);
        }).catch(noop);
      });
      K.on(root, "cr-feed", function () { K.go("cr_feed", { id: c.id }); });
      K.on(root, "cr-parts", function () { K.go("cr_parts", { id: c.id }); });
      K.on(root, "cr-gear", function () { K.go("cr_gear", { id: c.id }); });
      K.on(root, "cr-devour", function () { K.go("cr_devour", { id: c.id }); });
      K.on(root,"combat-book",()=>K.openAcademy(c.id));
      K.on(root, "cr-skins", function () { openSkins(c, ctx); });
      if (K.closetFor === c.id) { K.closetFor = 0; openSkins(c, ctx); }   // opened from «گالری اسکین‌ها»
      K.on(root, "cr-rename", function () { renameSheet(c, ctx); });
      if (!panelOf(c.id)) loadPanel(c.id).then(function (d) {
        var host = root.querySelector('[data-cr-hub="' + c.id + '"]');
        if (host && ctx.alive()) host.innerHTML = pathsHtml(c, d);
      }).catch(noop);   // the tiles work without the numbers
    }
  });

  K.itemActions.push({
    order: 10,
    render: function (e) {
      return (e.on_id ? '<button class="btn" data-act="cr-unequip">' + K.ic("close") + 'دربیار</button><button class="btn" data-act="cr-equip">' + K.ic("swap") + "بده به یکی دیگه</button>"
                      : '<button class="btn primary wide" data-act="cr-equip">' + K.ic("plus") + "بپوشون به یه هیولا</button>") +
        '<button class="btn gold wide" data-act="cr-smith">' + K.ic("hammer") + "آهنگری و ارتقا</button>";
    },
    bind: function (root, e, ctx) {
      K.on(root, "cr-unequip", function (el) {
        K.api.post("creature/unequip/", { item: e.id, brief: true }, el).then(function () { touched(); K.haptic("ok"); K.toast(e.name + " برگشت توی کوله.", "ok"); ctx.reload(); }).catch(noop);
      });
      K.on(root, "cr-equip", function () {
        K.pickCreature({ title: "روی کدوم هیولا؟", sub: "اگه اون هیولا توی این جایگاه چیزی پوشیده باشه، درمیاد و این جاش می‌ره.", exclude: e.on_id ? [e.on_id] : [] }).then(function (c) {
          if (!c) return;
          K.api.post("creature/equip/", { id: c.id, item: e.id, brief: true }).then(function (r) {
            touched(); K.haptic("ok"); K.toast(c.name + " «" + e.name + "» رو پوشید · " + powerText(c.power, r.power), "ok"); ctx.reload();
            if (r.notes && r.notes.length) K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">چرا قدرت این‌قدر شد؟</div>' +
              r.notes.map(function (t) { return '<div class="callout mt">' + K.ic("info") + "<span>" + K.esc(t) + "</span></div>"; }).join("") + '<button class="btn primary block mt" data-close>فهمیدم</button></div>');
          }).catch(noop);
        });
      });
      K.on(root, "cr-smith", function () { K.go("cr_item", { id: e.id }); });
    }
  });

  K.hub("base", { id: "forge", title: "آهنگری", sub: "ارتقای تجهیزات با طلا", icon: "hammer", color: "var(--gold)", go: "cr_forge", order: 45, hall: HALL_FORGE });
})(window.K);
