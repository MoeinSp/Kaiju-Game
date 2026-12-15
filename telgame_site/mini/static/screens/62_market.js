/* «کیمیاگری» — hub slot formerly black market. Back end: api/market.py */
(function (K) {
  "use strict";

  K.addIcons({
    gavel: '<path d="m13.500 4.500 6 6M11 7l6 6M15.500 6.500l-9 9M4 20h9M12.500 3.500l-2.500 2.500M20.500 11.500 18 14"/>',
    flask: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3"/>'
  });

  K.hub("more", {
    id: "market", title: "کیمیاگری", sub: "قربانی هیولا و تجهیز برای جایزه‌ی شانسی",
    icon: "flask", color: "var(--accent-2)", go: "mk_market", order: 12, hall: 4
  });

  var SIZE_LABEL = { 3: "مُهر خرد", 6: "مُهر آذر", 10: "مُهر سیمرغ" };
  var SIZE_BLURB = { 3: "۳ قربانی · سقف ۵۵", 6: "۶ قربانی · سقف ۸۰", 10: "۱۰ قربانی · سقف ۱۰۰" };
  var BAND = { D: "D", C: "C", B: "B", A: "A", S: "S", SS: "SS" };

  function labelOf(d, n) {
    return (d.labels && d.labels[n]) || SIZE_LABEL[n];
  }
  function blurbOf(d, n) {
    return (d.blurbs && d.blurbs[n]) || SIZE_BLURB[n];
  }
  function ticketLine(d) {
    return [3, 6, 10].map(function (n) {
      return '<div><span>' + K.esc(labelOf(d, n)) +
        ' <small class="muted">' + K.esc(blurbOf(d, n)) + "</small></span>" +
        '<span class="num">' + K.n(d.tickets[n] || 0) +
        " / " + K.n((d.caps && d.caps[n]) || 0) + "</span></div>";
    }).join("");
  }

  K.screen("mk_market", {
    title: "کیمیاگری", tab: "more",
    render: function (root) {
      return K.api.get("market/").then(function (d) {
        var h = '<div class="pad">';
        if (d.img) h += '<div class="hero"><img src="' + K.esc(d.img) + '" alt=""/></div>';
        if (d.disabled) {
          h += '<div class="ttl">کیمیاگری</div><p class="lead"><b>فعلاً خاموشه.</b></p>' +
            '<p class="sm muted">' + K.esc(d.message || "") + "</p>";
          if (d.unopened) {
            h += '<button class="btn ghost mt grow" data-open="1">جعبه‌های مزایده‌ی قبلی (' + K.n(d.unopened) + ")</button>";
          }
          h += "</div>";
          root.innerHTML = h;
          var openOnly = root.querySelector("[data-open]");
          if (openOnly) {
            openOnly.onclick = function () {
              K.api.post("market/open/", {}, openOnly).then(function (o) {
                K.toast(o.count ? ("باز شد: " + o.lines.join(" · ")) : "جعبه‌ای نبود", o.count ? "ok" : "err");
                K.reload();
              }).catch(function (e) { K.toast(e.message, "err"); });
            };
          }
          return;
        }
        h += '<p class="lead">هیولا و تجهیز آزاد رو قربانی کن؛ امتیاز می‌گیری و جایزه‌ی شانسی می‌بری.</p>';
        if (d.note) h += '<p class="sm muted">' + K.esc(d.note) + "</p>";
        h += '<div class="panel kv">' + ticketLine(d) +
          '<div><span>دی‌ان‌ای</span><span class="num">' + K.n(d.dna) + "</span></div></div>";
        if (d.buffs && d.buffs.length) {
          h += '<div class="h2">بوست‌ها</div><div class="panel list">';
          d.buffs.forEach(function (b) {
            h += '<div><span class="t">' + K.esc(b.label) +
              (b.charges ? ' <small>×' + b.charges + "</small>" : "") + "</span></div>";
          });
          h += "</div>";
        }
        h += '<div class="col gap mt">';
        [3, 6, 10].forEach(function (n) {
          var disabled = !(d.tickets[n] > 0);
          h += '<button class="btn ' + (disabled ? "ghost" : "primary") + '" data-size="' + n + '"' +
            (disabled ? " disabled" : "") + ">" + K.esc(labelOf(d, n)) +
            " ×" + K.n(d.tickets[n] || 0) + "</button>";
        });
        h += "</div>";
        if (d.unopened) {
          h += '<button class="btn ghost mt grow" data-open="1">جعبه‌های مزایده‌ی قبلی (' + K.n(d.unopened) + ")</button>";
        }
        h += "</div>";
        root.innerHTML = h;
        root.querySelectorAll("[data-size]").forEach(function (b) {
          b.onclick = function () { K.go("mk_rite", { size: +b.dataset.size }); };
        });
        var openBtn = root.querySelector("[data-open]");
        if (openBtn) {
          openBtn.onclick = function () {
            K.api.post("market/open/", {}, openBtn).then(function (o) {
              K.toast(o.count ? ("باز شد: " + o.lines.join(" · ")) : "جعبه‌ای نبود", o.count ? "ok" : "err");
              K.reload();
            }).catch(function (e) { K.toast(e.message, "err"); });
          };
        }
      });
    }
  });

  K.screen("mk_rite", {
    title: "آیین کیمیا", tab: "more",
    render: function (root, params) {
      var size = +(params.size || 3);
      if ([3, 6, 10].indexOf(size) < 0) size = 3;
      var tab = "creature", picks = [], items = [];

      function keyOf(p) { return p.kind + ":" + p.id; }
      function selected() {
        var s = {};
        picks.forEach(function (p) { s[keyOf(p)] = true; });
        return s;
      }
      function body() {
        var sel = selected();
        var h = '<div class="pad"><div class="ttl">' + SIZE_LABEL[size] +
          ' · <span class="num">' + picks.length + "/" + size + "</span></div>";
        h += '<div class="seg mt"><button data-tab="creature" class="' + (tab === "creature" ? "on" : "") +
          '">هیولا</button><button data-tab="equipment" class="' + (tab === "equipment" ? "on" : "") +
          '">تجهیزات</button></div>';
        h += '<div class="panel list mt">';
        if (!items.length) h += '<div class="muted sm">چیزی برای قربانی نیست.</div>';
        items.forEach(function (it) {
          var on = !!sel[it.kind + ":" + it.id];
          h += '<button class="panel ar-pick' + (on ? " on" : "") + '" data-id="' + it.id +
            '" data-kind="' + it.kind + '"><span class="t">' + (on ? "✅ " : "☐ ") +
            '<b class="num">+' + Number(it.score).toFixed(2) + "</b> " + K.esc(it.label) +
            '<small class="muted"> ' + K.esc(it.detail) + "</small></span></button>";
        });
        h += "</div>";
        if (picks.length === size) {
          h += '<button class="btn primary grow mt" data-preview="1">پیش‌نمایش و اجرا</button>';
        }
        h += '<button class="btn ghost grow mt" data-back="1">بازگشت</button></div>';
        return h;
      }
      function wire() {
        root.querySelectorAll("[data-tab]").forEach(function (b) {
          b.onclick = function () { tab = b.dataset.tab; load(); };
        });
        root.querySelectorAll("[data-kind]").forEach(function (b) {
          b.onclick = function () {
            var kind = b.dataset.kind, id = +b.dataset.id, k = kind + ":" + id;
            var idx = picks.findIndex(function (p) { return keyOf(p) === k; });
            if (idx >= 0) picks.splice(idx, 1);
            else {
              if (picks.length >= size) { K.toast("حداکثر " + size + " ورودی", "err"); return; }
              picks.push({ kind: kind, id: id });
            }
            root.innerHTML = body();
            wire();
          };
        });
        var prev = root.querySelector("[data-preview]");
        if (prev) prev.onclick = function () { doPreview(prev); };
        var back = root.querySelector("[data-back]");
        if (back) back.onclick = function () { K.go("mk_market"); };
      }
      function load() {
        return K.api.get("market/candidates/?tab=" + tab).then(function (d) {
          items = d.items || [];
          root.innerHTML = body();
          wire();
        });
      }
      function doPreview(btn) {
        K.api.post("market/preview/", { size: size, picks: picks }, btn).then(function (p) {
          var rg = p.ranges || {};
          function span(key, label) {
            var r = rg[key] || {};
            return label + " " + K.n(r.lo || 0) + "–" + K.n(r.hi || 0);
          }
          var msg = "امتیاز " + Number(p.score).toFixed(2) + " / " + p.score_cap +
            " · برچسب " + (BAND[p.band] || p.band) +
            "\n" + span("gold", "طلا") +
            "\n" + span("dna", "دی‌ان‌ای") +
            "\n" + span("diamonds", "الماس") +
            "\n" + span("dust", "خاکه") +
            "\n+ یک جایزه‌ی ویژه" +
            "\nهزینه " + K.n(p.dna_cost) + " دی‌ان‌ای (موجودی " + K.n(p.dna_have) + ")" +
            "\nورودی‌ها می‌سوزند. ادامه؟";
          if (!confirm(msg)) return;
          return K.api.post("market/perform/", { size: size, picks: picks }, btn).then(function (r) {
            K.haptic("ok");
            K.toast("جایزه: " + r.reward_text, "ok");
            K.go("mk_market");
          });
        }).catch(function (e) { K.toast(e.message, "err"); });
      }
      return load();
    }
  });
})(window.K);
