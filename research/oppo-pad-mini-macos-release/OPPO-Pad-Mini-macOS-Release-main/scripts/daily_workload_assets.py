#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Deterministic, zero-network local HTML/CSS/JS stress fixtures for OPD2515
120 Hz fluency, backdrop-blur composition, and multi-tab workload testing.

All fixtures are 100% self-contained single HTML files (zero external URLs,
deterministic PRNG, reproducible DOM/GPU load) deployed into a temporary
directory on the tablet and opened directly via `file://` in Safari or any
Chromium/WebKit browser.
"""
from __future__ import annotations

from typing import Dict

FIXTURE_NAMES = ("scroll_feed.html", "glass_dashboard.html", "multitab_worker.html", "video_4k60.html")


def _scroll_feed_html() -> str:
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>OPD2515 Deterministic 120Hz Scroll Feed</title>
<style>
  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0;
    font: 14px/1.45 -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
    background: #0f131a; color: #e8edf5;
  }
  header {
    position: sticky; top: 0; z-index: 20;
    display: flex; justify-content: space-between; align-items: center;
    padding: 12px 20px;
    background: rgba(20, 26, 36, 0.72);
    -webkit-backdrop-filter: blur(22px) saturate(160%);
    backdrop-filter: blur(22px) saturate(160%);
    border-bottom: 1px solid rgba(255,255,255,0.10);
  }
  .pill {
    padding: 4px 10px; border-radius: 999px;
    background: rgba(52,152,219,0.22); border: 1px solid rgba(52,152,219,0.45);
    font-variant-numeric: tabular-nums; font-size: 12px;
  }
  main {
    max-width: 1100px; margin: 0 auto; padding: 14px 16px 80px;
    display: grid; grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
    gap: 14px;
  }
  .card {
    background: linear-gradient(155deg, rgba(31,39,53,0.96), rgba(22,27,38,0.96));
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 14px; padding: 14px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.28);
  }
  .row { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
  .av {
    width: 38px; height: 38px; border-radius: 50%; flex: 0 0 auto;
    display: grid; place-items: center; font-weight: 700; color: #fff;
  }
  .meta { font-size: 12px; color: #9aa6ba; }
  .thumb {
    width: 100%; height: 118px; border-radius: 10px; margin: 10px 0;
    position: relative; overflow: hidden;
  }
  .badge {
    position: absolute; right: 8px; bottom: 8px;
    padding: 3px 8px; border-radius: 8px; font-size: 11px;
    background: rgba(15,19,26,0.58);
    -webkit-backdrop-filter: blur(12px);
    backdrop-filter: blur(12px);
    border: 1px solid rgba(255,255,255,0.18);
  }
  .tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .tag {
    font-size: 11px; padding: 2px 8px; border-radius: 6px;
    background: rgba(255,255,255,0.06); color: #c4d0e3;
  }
</style>
</head>
<body>
<header>
  <strong>OPD2515 Scroll Stress Feed (Deterministic Local)</strong>
  <div style="display:flex;gap:8px;align-items:center">
    <span id="fps" class="pill">FPS: --</span>
    <span id="p99" class="pill">P99: -- ms</span>
    <span id="cards" class="pill">Cards: 0</span>
  </div>
</header>
<main id="feed"></main>
<script>
(function() {
  const qs = new URLSearchParams(location.search);
  const count = Math.min(2400, Math.max(200, parseInt(qs.get('cards') || '900', 10)));
  const jsMs = Math.min(8, Math.max(0, parseFloat(qs.get('js_ms') || '1.2')));
  const autoScroll = qs.get('autoscroll') === '1';

  // Deterministic LCG PRNG (Numerical Recipes)
  let seed = 0x51a7f319;
  function rnd() { seed = (Math.imul(1664525, seed) + 1013904223) >>> 0; return seed / 4294967296; }

  const pal = ['#e74c3c','#f39c12','#2ecc71','#3498db','#9b59b6','#1abc9c','#e84393','#00b894'];
  const tags = ['metal','dpu13','120hz','scroll','webview','compose','thermal','scheduler','ddr','ufs'];
  const feed = document.getElementById('feed');
  const frag = document.createDocumentFragment();

  for (let i = 0; i < count; i++) {
    const c1 = pal[i % pal.length];
    const c2 = pal[(i * 3 + 2) % pal.length];
    const card = document.createElement('article');
    card.className = 'card';
    const score = (80 + Math.floor(rnd() * 400) / 10).toFixed(1);
    const t1 = tags[i % tags.length], t2 = tags[(i + 3) % tags.length], t3 = tags[(i + 7) % tags.length];
    card.innerHTML =
      '<div class="row">' +
        '<div class="av" style="background:linear-gradient(135deg,' + c1 + ',' + c2 + ')">#' + (i % 99) + '</div>' +
        '<div><div><strong>Card Item #' + i + ' · Composite Layer</strong></div>' +
        '<div class="meta">Deterministic frame workload · index=' + i + ' · metric=' + score + '</div></div>' +
      '</div>' +
      '<div class="thumb" style="background:linear-gradient(' + ((i * 29) % 360) + 'deg,' + c1 + '44,' + c2 + '88)">' +
        '<svg width="100%" height="100%" viewBox="0 0 320 118" preserveAspectRatio="none">' +
          '<path d="M0,' + (40 + (i % 50)) + ' Q90,' + (10 + (i * 7 % 80)) + ' 180,' + (60 + (i * 5 % 45)) + ' T320,' + (30 + (i * 11 % 60)) + '" fill="none" stroke="' + c1 + '" stroke-width="3"/>' +
          '<circle cx="' + (40 + (i * 17 % 240)) + '" cy="' + (25 + (i * 13 % 70)) + '" r="18" fill="' + c2 + '" fill-opacity="0.45"/>' +
        '</svg>' +
        '<span class="badge">blur·' + score + 'ms</span>' +
      '</div>' +
      '<p style="margin:6px 0 0;color:#b8c4d8;font-size:12.5px">Multi-layer text + SVG + translucent badge stress node simulating heavy social/documentation feeds under concurrent CPU/RAM pressure.</p>' +
      '<div class="tags"><span class="tag">' + t1 + '</span><span class="tag">' + t2 + '</span><span class="tag">' + t3 + '</span></div>';
    frag.appendChild(card);
  }
  feed.appendChild(frag);
  document.getElementById('cards').textContent = 'Cards: ' + count;

  // Lightweight rAF pacing & optional bounded JS work per frame
  const dts = [];
  let last = performance.now();
  let lastHud = last;
  let dir = 1;
  function tick(now) {
    const dt = now - last;
    last = now;
    if (dt > 0 && dt < 500) {
      dts.push(dt);
      if (dts.length > 240) dts.shift();
    }
    if (jsMs > 0) {
      const end = performance.now() + jsMs;
      let acc = 0;
      while (performance.now() < end) acc += Math.sqrt(now + acc);
      window.__opdAcc = acc;
    }
    if (autoScroll) {
      window.scrollBy(0, dir * 18);
      if (window.scrollY + window.innerHeight >= document.body.scrollHeight - 40) dir = -1;
      if (window.scrollY <= 10) dir = 1;
    }
    if (now - lastHud >= 500 && dts.length >= 10) {
      const sorted = dts.slice().sort((a, b) => a - b);
      const mean = dts.reduce((a, b) => a + b, 0) / dts.length;
      const p99 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.99))];
      document.getElementById('fps').textContent = 'FPS: ' + (1000 / mean).toFixed(1);
      document.getElementById('p99').textContent = 'P99: ' + p99.toFixed(1) + ' ms';
      lastHud = now;
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
})();
</script>
</body>
</html>
"""


def _glass_dashboard_html() -> str:
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>OPD2515 Glass & Canvas Composition Stress</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin:0; height:100%; overflow:hidden; background:#0b1019; color:#eef3fa; font:13px/1.4 -apple-system,sans-serif; }
  #bg { position:fixed; inset:0; width:100%; height:100%; }
  .grid {
    position:relative; z-index:2; height:100%; padding:18px;
    display:grid; grid-template-columns:repeat(3, 1fr); grid-template-rows:repeat(2, 1fr); gap:16px;
  }
  .glass {
    border-radius:18px; padding:16px;
    background:rgba(24, 32, 48, 0.38);
    -webkit-backdrop-filter: blur(28px) saturate(180%);
    backdrop-filter: blur(28px) saturate(180%);
    border:1px solid rgba(255,255,255,0.16);
    box-shadow:0 14px 38px rgba(0,0,0,0.35);
    display:flex; flex-direction:column; justify-content:space-between;
  }
  .glass canvas { width:100%; height:120px; display:block; }
  .val { font-size:26px; font-weight:700; font-variant-numeric:tabular-nums; }
</style>
</head>
<body>
<canvas id="bg"></canvas>
<div class="grid" id="grid"></div>
<script>
(function() {
  const bg = document.getElementById('bg');
  const ctx = bg.getContext('2d');
  const grid = document.getElementById('grid');
  const panels = [];
  for (let i = 0; i < 6; i++) {
    const el = document.createElement('section');
    el.className = 'glass';
    el.innerHTML = '<div><strong>Backdrop Layer #' + (i + 1) + '</strong></div>' +
      '<canvas width="360" height="120"></canvas>' +
      '<div class="val" id="v' + i + '">--</div>';
    grid.appendChild(el);
    panels.push({ cv: el.querySelector('canvas'), val: el.querySelector('.val') });
  }
  function resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    bg.width = Math.floor(innerWidth * dpr);
    bg.height = Math.floor(innerHeight * dpr);
  }
  addEventListener('resize', resize);
  resize();

  let frame = 0, last = performance.now();
  function draw(now) {
    const dt = now - last; last = now; frame++;
    const w = bg.width, h = bg.height;
    ctx.fillStyle = '#0b1019';
    ctx.fillRect(0, 0, w, h);
    for (let i = 0; i < 14; i++) {
      const ang = now * 0.0007 * (1 + (i % 4) * 0.25) + i * 0.8;
      const cx = w * (0.5 + 0.36 * Math.cos(ang));
      const cy = h * (0.5 + 0.36 * Math.sin(ang * 1.3));
      const r = Math.min(w, h) * (0.12 + (i % 3) * 0.05);
      const g = ctx.createRadialGradient(cx, cy, r * 0.05, cx, cy, r);
      g.addColorStop(0, 'hsla(' + ((i * 27 + frame) % 360) + ',85%,60%,0.85)');
      g.addColorStop(1, 'hsla(' + ((i * 27 + frame) % 360) + ',85%,40%,0)');
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();
    }
    for (let i = 0; i < panels.length; i++) {
      const pctx = panels[i].cv.getContext('2d');
      pctx.clearRect(0, 0, 360, 120);
      pctx.strokeStyle = 'hsl(' + ((i * 55 + frame) % 360) + ',85%,68%)';
      pctx.lineWidth = 2.5;
      pctx.beginPath();
      for (let x = 0; x <= 360; x += 8) {
        const y = 60 + 42 * Math.sin((x * 0.03) + now * 0.004 + i);
        if (x === 0) pctx.moveTo(x, y); else pctx.lineTo(x, y);
      }
      pctx.stroke();
      if ((frame & 7) === 0) {
        panels[i].val.textContent = (dt > 0 ? (1000 / dt).toFixed(1) : '--') + ' fps · f=' + frame;
      }
    }
    requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
})();
</script>
</body>
</html>
"""


def _multitab_worker_html() -> str:
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>OPD2515 Background SPA Worker</title>
<style>
  body { margin:0; padding:18px; background:#11161f; color:#dce4f0; font:13px/1.5 ui-monospace,Menlo,monospace; }
  .box { padding:12px; border-radius:10px; background:#192130; border:1px solid #2b3850; margin-bottom:10px; }
</style>
</head>
<body>
<div class="box"><strong>OPD2515 Multi-Tab SPA Background Stressor</strong></div>
<div class="box" id="stat">initializing...</div>
<div id="dom"></div>
<script>
(function() {
  const qs = new URLSearchParams(location.search);
  const memMb = Math.min(256, Math.max(8, parseInt(qs.get('mem_mb') || '64', 10)));
  const workMs = Math.min(30, Math.max(1, parseInt(qs.get('work_ms') || '8', 10)));
  const intervalMs = Math.min(500, Math.max(16, parseInt(qs.get('interval_ms') || '50', 10)));
  // Retain deterministic typed-array pages to emulate multi-tab browser heap
  const chunks = [];
  for (let i = 0; i < memMb; i++) {
    const b = new Uint32Array(262144); // 1 MiB
    for (let j = 0; j < b.length; j += 1024) b[j] = (i * 131 + j) >>> 0;
    chunks.push(b);
  }
  let ticks = 0;
  const dom = document.getElementById('dom');
  setInterval(function() {
    ticks++;
    const end = performance.now() + workMs;
    let s = 0;
    const buf = chunks[ticks % chunks.length];
    while (performance.now() < end) {
      for (let k = 0; k < 2048; k++) s = (s + buf[(k * 61 + ticks) & 262143]) | 0;
    }
    document.getElementById('stat').textContent =
      'ticks=' + ticks + ' heap=' + memMb + 'MB work=' + workMs + 'ms/' + intervalMs + 'ms checksum=' + (s >>> 0);
    if ((ticks % 4) === 0) {
      dom.textContent = 'mutation-' + ticks + ' ' + new Date().toISOString();
    }
  }, intervalMs);
})();
</script>
</body>
</html>
"""


def _video_4k60_html() -> str:
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>OPD2515 4K60 VPU Decode + Scroll Player</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: #0b0e14; color: #e8edf5; font: 14px/1.45 -apple-system, sans-serif; }
  .sticky-player {
    position: sticky; top: 0; z-index: 10; background: #000;
    border-bottom: 1px solid rgba(255,255,255,0.12);
  }
  video { display: block; width: 100%; max-height: 46vh; object-fit: contain; background: #000; }
  .hud {
    display: flex; justify-content: space-between; padding: 8px 16px;
    background: rgba(16,22,32,0.82); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
    font-variant-numeric: tabular-nums; font-size: 12px;
  }
  main { padding: 14px 16px 80px; display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }
  .card { background: #18202e; border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; padding: 12px; }
</style>
</head>
<body>
<div class="sticky-player">
  <video id="v" src="v2_4k60.mp4" autoplay loop muted playsinline></video>
  <div class="hud">
    <strong>4K60 H.264 VPU Hardware Decode + Concurrent Feed</strong>
    <span id="stat">init...</span>
  </div>
</div>
<main id="feed"></main>
<script>
(function() {
  const feed = document.getElementById('feed');
  const frag = document.createDocumentFragment();
  for (let i = 0; i < 400; i++) {
    const d = document.createElement('div');
    d.className = 'card';
    d.innerHTML = '<strong>Concurrent Comment #' + i + '</strong><p style="margin:6px 0 0;color:#9aa6ba">Scrolling feed below active 4K60 hardware video decode stream.</p>';
    frag.appendChild(d);
  }
  feed.appendChild(frag);
  const v = document.getElementById('v');
  const st = document.getElementById('stat');
  v.play().catch(function(){});
  setInterval(function() {
    const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : null;
    st.textContent = q
      ? ('t=' + v.currentTime.toFixed(1) + 's total=' + q.totalVideoFrames + ' dropped=' + q.droppedVideoFrames + ' ' + v.videoWidth + 'x' + v.videoHeight)
      : ('t=' + v.currentTime.toFixed(1) + 's ' + v.videoWidth + 'x' + v.videoHeight);
  }, 500);
})();
</script>
</body>
</html>
"""


def get_fixture_files() -> Dict[str, str]:
    """Return mapping of `{filename: html_content}` for all built-in local fixtures."""
    return {
        "scroll_feed.html": _scroll_feed_html(),
        "glass_dashboard.html": _glass_dashboard_html(),
        "multitab_worker.html": _multitab_worker_html(),
        "video_4k60.html": _video_4k60_html(),
    }
