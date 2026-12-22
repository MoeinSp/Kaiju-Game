/* Local diagnostic panel. No samples, URLs or player information leave the device. */
(function (K) {
  "use strict";
  var panel, frame = 0, last = 0, start = 0, samples = [], latency, baseline = 0;
  function tick(now) {
    if (!panel || document.hidden) return;
    if (!last) start = now;
    else if (now > last) samples.push(now - last);
    last = now;
    if (now - start >= 1000 && samples.length) {
      var sorted = samples.slice().sort(function (a,b) { return a-b; });
      var period = Math.max(1000/240, sorted[Math.floor(sorted.length * .2)]);
      baseline = baseline ? Math.min(baseline, period) : period;
      var missed = samples.reduce(function (n, dt) { return n + Math.max(0, Math.round(dt / baseline) - 1); }, 0);
      panel.textContent = Math.round(samples.length * 1000 / (now-start)) + " FPS   |   API " +
        (latency == null ? "–" : latency + " ms") + "   |   افت تقریبی " + missed;
      samples.length = 0; start = now;
    }
    frame = requestAnimationFrame(tick);
  }
  function resume() {
    cancelAnimationFrame(frame);
    last = baseline = 0; samples.length = 0;
    if (panel && !document.hidden) frame = requestAnimationFrame(tick);
  }
  function toggle(on) {
    if (on === !!panel) return;
    if (on) {
      panel = document.createElement("div");
      panel.className = "kl-perf"; panel.dir = "ltr"; panel.textContent = "FPS …";
      document.body.appendChild(panel);
      K.noteLatency = function (ms) { latency = Math.round(ms); };
    } else {
      panel.remove(); panel = null; K.noteLatency = null; latency = null;
    }
    resume();
    try { localStorage.setItem("klPerf", on ? "1" : "0"); } catch (_) {}
  }
  K.perfOn = function () { return !!panel; };
  K.setPerf = toggle;
  document.addEventListener("visibilitychange", resume);
  try { if (localStorage.getItem("klPerf") === "1") toggle(true); } catch (_) {}
})(window.K);
