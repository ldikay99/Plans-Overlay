"""Build the throwaway self-contained HTML diff viewer.

Single file, zero dependencies to open: both revision rasters ride along as
base64 data URIs, the diff result and hot-tile mask as embedded JSON, and all
interaction is vanilla JS. Layer tools: per-layer visibility and opacity,
red/blue tinting (CSS multiply blend), flicker, overlay / side-by-side /
difference modes, wheel zoom, drag pan, and a ranked change sidebar that
zooms to a region on click.
"""

from __future__ import annotations

import base64
import html
import json


def build_viewer_html(
    result: dict,
    png_a: bytes,
    png_b: bytes,
    tiles: dict,
    title: str,
) -> str:
    """tiles = {"tile": px, "scale": display_px_per_diff_px, "hot": [[tx,ty],...]}"""
    payload = {
        "result": result,
        "tiles": tiles,
        "wa": result["a"]["width"], "ha": result["a"]["height"],
        "wb": result["b"]["width"], "hb": result["b"]["height"],
    }
    # "</" must not appear literally inside a <script> block.
    diff_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    return (
        VIEWER_TEMPLATE
        .replace("__TITLE__", html.escape(title))
        .replace("__A_LABEL__", html.escape(result["a"]["label"]))
        .replace("__B_LABEL__", html.escape(result["b"]["label"]))
        .replace("__PNG_A__", base64.b64encode(png_a).decode("ascii"))
        .replace("__PNG_B__", base64.b64encode(png_b).decode("ascii"))
        .replace("__DIFF_JSON__", diff_json)
    )


VIEWER_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ — drawing rev diff</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, sans-serif; height: 100vh;
         display: flex; flex-direction: column; background: #f4f4f2; }
  header { padding: 6px 14px; background: #22303d; color: #fff;
           display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
  header h1 { font-size: 15px; margin: 0; }
  header .sub { font-size: 12px; opacity: 0.75; }
  #toolbar { padding: 6px 14px; background: #eceff1; border-bottom: 1px solid #ccc;
             display: flex; gap: 16px; align-items: center; flex-wrap: wrap;
             font-size: 12.5px; }
  #toolbar .group { display: flex; gap: 8px; align-items: center; }
  #toolbar label { display: flex; gap: 4px; align-items: center; cursor: pointer;
                   user-select: none; white-space: nowrap; }
  #toolbar input[type=range] { width: 70px; }
  #toolbar button { font: inherit; padding: 2px 10px; border: 1px solid #b6bec4;
                    border-radius: 4px; background: #fff; cursor: pointer; }
  #toolbar button.active { background: #1f618d; color: #fff; border-color: #1f618d; }
  .swatch-a { color: #c0392b; font-weight: 700; }
  .swatch-b { color: #1f618d; font-weight: 700; }
  #main { flex: 1; display: flex; min-height: 0; }
  #stage { flex: 1; overflow: hidden; cursor: grab; background: #d9d9d4;
           position: relative; display: flex; }
  #stage.panning { cursor: grabbing; }
  .pane { flex: 1; overflow: hidden; position: relative; }
  .pane + .pane { border-left: 2px solid #8898a5; }
  .pane .tag { position: absolute; top: 6px; left: 8px; z-index: 4;
               font-size: 11px; font-weight: 700; background: rgba(255,255,255,.85);
               padding: 1px 8px; border-radius: 8px; }
  .world { position: absolute; top: 0; left: 0; transform-origin: 0 0;
           background: #fff; }
  .world img { position: absolute; top: 0; left: 0; display: block; }
  .world img.tinted-a { filter: grayscale(1) brightness(1.02) sepia(1)
                        saturate(8) hue-rotate(-50deg); }
  .world img.tinted-b { filter: grayscale(1) brightness(1.02) sepia(1)
                        saturate(8) hue-rotate(175deg); }
  .world img.blend { mix-blend-mode: multiply; }
  .world canvas { position: absolute; top: 0; left: 0; }
  #pulse { position: absolute; border: 3px solid #d35400; border-radius: 3px;
           pointer-events: none; display: none; }
  #pulse.on { display: block; animation: pulse 1.2s ease-out 3; }
  @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(211,84,0,.7); }
                     100% { box-shadow: 0 0 0 18px rgba(211,84,0,0); } }
  #hint { position: absolute; bottom: 8px; left: 10px; font-size: 11px;
          color: #555; z-index: 4; }
  aside { width: 300px; border-left: 1px solid #ccc; background: #fff;
          display: flex; flex-direction: column; min-height: 0; }
  #counts { padding: 8px 12px; font-size: 12.5px; border-bottom: 1px solid #ddd; }
  #sevchips { padding: 6px 12px; display: flex; gap: 6px; border-bottom: 1px solid #ddd; }
  #sevchips button { font-size: 11px; border-radius: 10px; padding: 1px 9px;
                     border: 1px solid #b6bec4; background: #f2f4f5; cursor: pointer; }
  #sevchips button.active { color: #fff; }
  #sevchips button.active.high { background: #c0392b; border-color: #c0392b; }
  #sevchips button.active.medium { background: #9a5b00; border-color: #9a5b00; }
  #sevchips button.active.low { background: #6b7a86; border-color: #6b7a86; }
  #list { flex: 1; overflow-y: auto; }
  #list .row { padding: 5px 12px; font-size: 12.5px; cursor: pointer;
               border-bottom: 1px solid #f0f0ee; }
  #list .row:hover { background: #eef3f7; }
  #list .row.sel { background: #dbe8f3; }
  .sev { display: inline-block; width: 52px; font-size: 10.5px; font-weight: 700;
         text-align: center; border-radius: 8px; color: #fff; margin-right: 6px; }
  .sev.high { background: #c0392b; } .sev.medium { background: #9a5b00; }
  .sev.low { background: #6b7a86; }
</style></head><body>
<header>
  <h1>__TITLE__</h1>
  <span class="sub"><span class="swatch-a">A __A_LABEL__</span> vs
    <span class="swatch-b">B __B_LABEL__</span></span>
</header>
<div id="toolbar">
  <span class="group">
    <label class="swatch-a"><input type="checkbox" id="vis-a" checked> A</label>
    <input type="range" id="op-a" min="0" max="100" value="100">
    <label class="swatch-b"><input type="checkbox" id="vis-b" checked> B</label>
    <input type="range" id="op-b" min="0" max="100" value="60">
    <label><input type="checkbox" id="vis-h" checked> highlights</label>
    <input type="range" id="op-h" min="0" max="100" value="80">
  </span>
  <span class="group">
    <label><input type="checkbox" id="tint" checked> tint</label>
    <button id="swap" title="swap A/B stacking order">swap</button>
    <button id="flicker" title="blink A/B (spacebar)">flicker</button>
  </span>
  <span class="group" id="modes">
    <button data-mode="overlay" class="active">Overlay</button>
    <button data-mode="side">Side-by-side</button>
    <button data-mode="diff">Difference</button>
  </span>
  <span class="group"><button id="fit">Fit</button></span>
</div>
<div id="main">
  <div id="stage">
    <div class="pane" id="pane-left"><span class="tag" id="tag-left"></span></div>
    <div class="pane" id="pane-right" style="display:none">
      <span class="tag swatch-b">B</span></div>
    <span id="hint">wheel = zoom &nbsp; drag = pan &nbsp; space = flicker</span>
  </div>
  <aside>
    <div id="counts"></div>
    <div id="sevchips"></div>
    <div id="list"></div>
  </aside>
</div>
<script>
"use strict";
var DIFF = __DIFF_JSON__;
var URI_A = "data:image/png;base64,__PNG_A__";
var URI_B = "data:image/png;base64,__PNG_B__";
var CHANGES = DIFF.result.changes.filter(function (c) { return c.location; });
var W = Math.max(DIFF.wa, DIFF.wb), H = Math.max(DIFF.ha, DIFF.hb);

var state = { scale: 1, tx: 0, ty: 0, mode: "overlay", tint: true,
              swap: false, flicker: null, flickShow: "a", selected: null,
              sev: { high: true, medium: true, low: true } };

function esc(s) {
  return String(s).replace(/[&<>"]/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
  });
}

/* ---- build the two panes; each holds a world with A, B, canvas, pulse ---- */
function makeWorld(pane) {
  var world = document.createElement("div");
  world.className = "world";
  world.style.width = W + "px"; world.style.height = H + "px";
  var imgA = document.createElement("img");
  imgA.src = URI_A; imgA.width = DIFF.wa; imgA.height = DIFF.ha;
  var imgB = document.createElement("img");
  imgB.src = URI_B; imgB.width = DIFF.wb; imgB.height = DIFF.hb;
  var canvas = document.createElement("canvas");
  canvas.width = W; canvas.height = H;
  var pulse = document.createElement("div");
  pulse.id = "pulse";
  world.appendChild(imgA); world.appendChild(imgB);
  world.appendChild(canvas); world.appendChild(pulse);
  pane.appendChild(world);
  return { world: world, imgA: imgA, imgB: imgB, canvas: canvas, pulse: pulse };
}
var left = makeWorld(document.getElementById("pane-left"));
var right = makeWorld(document.getElementById("pane-right"));

function drawHighlights() {
  [left, right].forEach(function (pane) {
    var ctx = pane.canvas.getContext("2d");
    ctx.clearRect(0, 0, W, H);
    var scale = DIFF.tiles.scale, tile = DIFF.tiles.tile;
    ctx.fillStyle = "rgba(214,32,214,0.30)";
    DIFF.tiles.hot.forEach(function (t) {
      ctx.fillRect(t[0] * tile * scale, t[1] * tile * scale,
                   tile * scale, tile * scale);
    });
    var colors = { high: "#c0392b", medium: "#9a5b00", low: "#6b7a86" };
    CHANGES.forEach(function (c) {
      if (!state.sev[c.severity]) return;
      var l = c.location;
      ctx.lineWidth = Math.max(2, 2 / state.scale);
      ctx.strokeStyle = colors[c.severity] || "#6b7a86";
      ctx.strokeRect(l.x, l.y, l.x2 - l.x, l.y2 - l.y);
    });
  });
}

function applyLayers() {
  var visA = document.getElementById("vis-a").checked;
  var visB = document.getElementById("vis-b").checked;
  var visH = document.getElementById("vis-h").checked;
  var opA = document.getElementById("op-a").value / 100;
  var opB = document.getElementById("op-b").value / 100;
  var opH = document.getElementById("op-h").value / 100;
  if (state.mode === "diff") { opA = Math.min(opA, 0.2); opB = Math.min(opB, 0.2); opH = 1; }
  if (state.flicker) {
    visA = state.flickShow === "a"; visB = state.flickShow === "b";
    opA = 1; opB = 1;
  }
  var side = state.mode === "side";
  [left, right].forEach(function (pane, index) {
    var inRight = index === 1;
    var showA = side ? !inRight : visA;
    var showB = side ? inRight : visB;
    if (!side) { showA = visA; showB = visB; }
    pane.imgA.style.display = showA ? "block" : "none";
    pane.imgB.style.display = showB ? "block" : "none";
    pane.imgA.style.opacity = side ? 1 : opA;
    pane.imgB.style.opacity = side ? 1 : opB;
    var tintOn = state.tint && !state.flicker;
    pane.imgA.className = (tintOn ? "tinted-a " : "") + (side ? "" : "blend");
    pane.imgB.className = (tintOn ? "tinted-b " : "") + (side ? "" : "blend");
    pane.imgB.style.zIndex = state.swap ? 1 : 2;
    pane.imgA.style.zIndex = state.swap ? 2 : 1;
    pane.canvas.style.zIndex = 3;
    pane.canvas.style.display = visH ? "block" : "none";
    pane.canvas.style.opacity = opH;
  });
  document.getElementById("pane-right").style.display = side ? "block" : "none";
  document.getElementById("tag-left").textContent = side ? "A" : "";
  document.getElementById("tag-left").className = "tag swatch-a";
}

function applyTransform() {
  [left, right].forEach(function (pane) {
    pane.world.style.transform = "translate(" + state.tx + "px," + state.ty +
      "px) scale(" + state.scale + ")";
  });
}
function render() { applyLayers(); applyTransform(); }

/* ---- sidebar ---- */
function renderCounts() {
  var s = DIFF.result.summary, bits = [];
  Object.keys(s).forEach(function (k) { bits.push(s[k] + " " + k); });
  document.getElementById("counts").innerHTML = CHANGES.length
    ? "<b>" + DIFF.result.changes.length + " change(s)</b> — " + esc(bits.join(", "))
    : "<b>No changes detected.</b>";
}
function renderChips() {
  var html = "";
  ["high", "medium", "low"].forEach(function (sev) {
    var n = CHANGES.filter(function (c) { return c.severity === sev; }).length;
    html += '<button class="' + sev + (state.sev[sev] ? " active" : "") +
      '" data-sev="' + sev + '">' + sev + " (" + n + ")</button>";
  });
  var box = document.getElementById("sevchips");
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll("button"), function (btn) {
    btn.addEventListener("click", function () {
      var sev = btn.getAttribute("data-sev");
      state.sev[sev] = !state.sev[sev];
      renderChips(); renderList(); drawHighlights();
    });
  });
}
function renderList() {
  var html = "";
  CHANGES.forEach(function (c, i) {
    if (!state.sev[c.severity]) return;
    html += '<div class="row' + (state.selected === i ? " sel" : "") +
      '" data-i="' + i + '"><span class="sev ' + c.severity + '">' +
      c.severity + "</span>" + esc(c.label) + "</div>";
  });
  DIFF.result.changes.forEach(function (c) {
    if (c.location) return;
    html += '<div class="row"><span class="sev ' + c.severity + '">' +
      c.severity + "</span>" + esc(c.label) + "</div>";
  });
  var list = document.getElementById("list");
  list.innerHTML = html || '<div class="row">Nothing to list.</div>';
  Array.prototype.forEach.call(list.querySelectorAll("[data-i]"), function (row) {
    row.addEventListener("click", function () {
      zoomTo(Number(row.getAttribute("data-i")));
    });
  });
}
function zoomTo(index) {
  state.selected = index;
  var c = CHANGES[index], l = c.location;
  var pane = document.getElementById("pane-left");
  var pw = pane.clientWidth, ph = pane.clientHeight;
  var rw = Math.max(40, l.x2 - l.x), rh = Math.max(40, l.y2 - l.y);
  state.scale = Math.min(6, Math.min(pw / rw, ph / rh) * 0.55);
  state.tx = pw / 2 - (l.x + rw / 2) * state.scale;
  state.ty = ph / 2 - (l.y + rh / 2) * state.scale;
  [left, right].forEach(function (p) {
    p.pulse.style.left = l.x + "px"; p.pulse.style.top = l.y + "px";
    p.pulse.style.width = (l.x2 - l.x) + "px";
    p.pulse.style.height = (l.y2 - l.y) + "px";
    p.pulse.classList.remove("on");
    void p.pulse.offsetWidth;  /* restart the animation */
    p.pulse.classList.add("on");
  });
  renderList(); render(); drawHighlights();
}

/* ---- toolbar wiring ---- */
["vis-a", "vis-b", "vis-h", "op-a", "op-b", "op-h", "tint"].forEach(function (id) {
  document.getElementById(id).addEventListener("input", function () {
    state.tint = document.getElementById("tint").checked;
    render();
  });
});
document.getElementById("swap").addEventListener("click", function () {
  state.swap = !state.swap; render();
});
var flickerBtn = document.getElementById("flicker");
function toggleFlicker() {
  if (state.flicker) {
    clearInterval(state.flicker); state.flicker = null;
    flickerBtn.classList.remove("active");
  } else {
    state.flicker = setInterval(function () {
      state.flickShow = state.flickShow === "a" ? "b" : "a"; applyLayers();
    }, 500);
    flickerBtn.classList.add("active");
  }
  render();
}
flickerBtn.addEventListener("click", toggleFlicker);
document.addEventListener("keydown", function (e) {
  if (e.code === "Space" && e.target === document.body) {
    e.preventDefault(); toggleFlicker();
  }
});
var modeBox = document.getElementById("modes");
Array.prototype.forEach.call(modeBox.querySelectorAll("button"), function (btn) {
  btn.addEventListener("click", function () {
    state.mode = btn.getAttribute("data-mode");
    Array.prototype.forEach.call(modeBox.querySelectorAll("button"),
      function (other) { other.classList.remove("active"); });
    btn.classList.add("active");
    render(); fitView();
  });
});

/* ---- zoom / pan (about the cursor, shared across panes) ---- */
var stage = document.getElementById("stage");
stage.addEventListener("wheel", function (e) {
  e.preventDefault();
  var factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
  var rect = stage.getBoundingClientRect();
  var mx = e.clientX - rect.left, my = e.clientY - rect.top;
  if (state.mode === "side") mx = mx % (rect.width / 2);
  state.tx = mx - (mx - state.tx) * factor;
  state.ty = my - (my - state.ty) * factor;
  state.scale = Math.min(20, Math.max(0.02, state.scale * factor));
  applyTransform(); drawHighlights();
}, { passive: false });
var pan = null;
stage.addEventListener("pointerdown", function (e) {
  pan = { x: e.clientX - state.tx, y: e.clientY - state.ty };
  stage.classList.add("panning");
  stage.setPointerCapture(e.pointerId);
});
stage.addEventListener("pointermove", function (e) {
  if (!pan) return;
  state.tx = e.clientX - pan.x; state.ty = e.clientY - pan.y;
  applyTransform();
});
stage.addEventListener("pointerup", function () {
  pan = null; stage.classList.remove("panning");
});
function fitView() {
  var pane = document.getElementById("pane-left");
  var pad = 24;
  state.scale = Math.min((pane.clientWidth - pad) / W,
                         (pane.clientHeight - pad) / H);
  state.tx = (pane.clientWidth - W * state.scale) / 2;
  state.ty = (pane.clientHeight - H * state.scale) / 2;
  applyTransform(); drawHighlights();
}
document.getElementById("fit").addEventListener("click", fitView);
window.addEventListener("resize", fitView);

renderCounts(); renderChips(); renderList();
render(); fitView(); drawHighlights();
</script></body></html>
"""
