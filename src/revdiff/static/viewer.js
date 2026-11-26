/* Sheet viewer behaviour: layers, zoom/pan, git-diff kind chips, zoom-to-region. */
"use strict";

var CHANGES = DIFF.result.changes.filter(function (c) { return c.location; });
var W = Math.max(DIFF.wa, DIFF.wb), H = Math.max(DIFF.ha, DIFF.hb);

var KIND_COLORS = { removed: "#e5534b", added: "#57ab5a",
                    moved: "#a371f7", changed: "#daaa3f" };

var state = { scale: 1, tx: 0, ty: 0, mode: "overlay", tint: true,
              swap: false, flicker: null, flickShow: "a", selected: null,
              kinds: { removed: true, added: true, moved: true, changed: true } };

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
  imgA.src = IMG_A; imgA.width = DIFF.wa; imgA.height = DIFF.ha;
  var imgB = document.createElement("img");
  imgB.src = IMG_B; imgB.width = DIFF.wb; imgB.height = DIFF.hb;
  var canvas = document.createElement("canvas");
  canvas.width = W; canvas.height = H;
  var pulse = document.createElement("div");
  pulse.id = "pulse";
  var links = document.createElement("div");
  links.className = "moved-links";
  world.appendChild(imgA); world.appendChild(imgB);
  world.appendChild(canvas); world.appendChild(pulse); world.appendChild(links);
  pane.appendChild(world);
  return { world: world, imgA: imgA, imgB: imgB, canvas: canvas,
           pulse: pulse, links: links };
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
    CHANGES.forEach(function (c) {
      if (c.kind === "metadata" || !state.kinds[c.kind]) return;
      var l = c.location;
      ctx.lineWidth = Math.max(2, 2 / state.scale);
      ctx.strokeStyle = KIND_COLORS[c.kind] || "#6b7a86";
      ctx.strokeRect(l.x, l.y, l.x2 - l.x, l.y2 - l.y);
    });
  });
}

/* ---- moved elements: dashed line from old position to new ---- */
function movedPartners() {
  /* pair each moved region with its closest moved neighbour: the old and the
     new position of the same element are the two nearest moved regions */
  var moved = CHANGES.filter(function (c) { return c.kind === "moved"; });
  var used = {}, pairs = [];
  moved.forEach(function (c, i) {
    if (used[i]) return;
    var best = -1, bestD = Infinity;
    var l = c.location;
    moved.forEach(function (o, j) {
      if (i === j || used[j]) return;
      var m = o.location;
      var d = Math.abs((l.x + l.x2) / 2 - (m.x + m.x2) / 2) +
              Math.abs((l.y + l.y2) / 2 - (m.y + m.y2) / 2);
      if (d < bestD) { bestD = d; best = j; }
    });
    if (best >= 0) { used[i] = used[best] = true;
                     pairs.push([c, moved[best]]); }
  });
  return pairs;
}

function drawMovedLinks() {
  [left, right].forEach(function (pane) {
    pane.links.innerHTML = "";
    movedPartners().forEach(function (pair) {
      var a = pair[0].location, b = pair[1].location;
      var ax = (a.x + a.x2) / 2, ay = (a.y + a.y2) / 2;
      var bx = (b.x + b.x2) / 2, by = (b.y + b.y2) / 2;
      var len = Math.hypot(bx - ax, by - ay);
      if (len < 4) return;
      var angle = Math.atan2(by - ay, bx - ax);
      var div = document.createElement("div");
      div.className = "moved-link";
      div.style.left = ax + "px"; div.style.top = ay + "px";
      div.style.width = len + "px";
      div.style.transform = "rotate(" + angle + "rad)";
      pane.links.appendChild(div);
    });
  });
}

function applyLayers() {
  var visA = document.getElementById("vis-a").checked;
  var visB = document.getElementById("vis-b").checked;
  var opA = document.getElementById("op-a").value / 100;
  var opB = document.getElementById("op-b").value / 100;
  if (state.mode === "diff") { opA = Math.min(opA, 0.2); opB = Math.min(opB, 0.2); }
  if (state.flicker) {
    visA = state.flickShow === "a"; visB = state.flickShow === "b";
    opA = 1; opB = 1;
  }
  var side = state.mode === "side";
  [left, right].forEach(function (pane, index) {
    var inRight = index === 1;
    var showA = side ? !inRight : visA;
    var showB = side ? inRight : visB;
    pane.imgA.style.display = showA ? "block" : "none";
    pane.imgB.style.display = showB ? "block" : "none";
    pane.imgA.style.opacity = side ? 1 : opA;
    pane.imgB.style.opacity = side ? 1 : opB;
    var tintOn = state.tint && !state.flicker && !side;
    pane.imgA.className = (tintOn ? "tinted-a " : "") + (side ? "" : "blend");
    pane.imgB.className = (tintOn ? "tinted-b " : "") + (side ? "" : "blend");
    pane.imgB.style.zIndex = state.swap ? 1 : 2;
    pane.imgA.style.zIndex = state.swap ? 2 : 1;
    pane.canvas.style.zIndex = 3;
    pane.links.style.display =
      (state.kinds.moved && !side) ? "block" : "none";
  });
  document.getElementById("pane-right").style.display = side ? "block" : "none";
  var tagLeft = document.getElementById("tag-left");
  tagLeft.textContent = side ? "A" : "";
  tagLeft.className = "tag swatch-a";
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
  ["removed", "added", "moved", "changed"].forEach(function (kind) {
    var n = CHANGES.filter(function (c) { return c.kind === kind; }).length;
    if (!n && !state.kinds[kind]) return;
    html += '<button class="' + kind + (state.kinds[kind] ? " active" : "") +
      '" data-kind="' + kind + '">' + kind + " (" + n + ")</button>";
  });
  var box = document.getElementById("kindchips");
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll("button"), function (btn) {
    btn.addEventListener("click", function () {
      var kind = btn.getAttribute("data-kind");
      state.kinds[kind] = !state.kinds[kind];
      renderChips(); renderList(); drawHighlights(); drawMovedLinks();
    });
  });
}
function renderList() {
  var html = "";
  CHANGES.forEach(function (c, i) {
    if (c.kind !== "metadata" && !state.kinds[c.kind]) return;
    html += '<div class="row' + (state.selected === i ? " sel" : "") +
      '" data-i="' + i + '"><span class="kind ' + c.kind + '">' +
      c.kind + "</span>" + esc(c.label) + "</div>";
  });
  DIFF.result.changes.forEach(function (c) {
    if (c.location) return;
    html += '<div class="row"><span class="kind metadata">note</span>' +
      esc(c.label) + "</div>";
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
["vis-a", "vis-b", "op-a", "op-b", "tint"].forEach(function (id) {
  document.getElementById(id).addEventListener("input", function () {
    state.tint = document.getElementById("tint").checked;
    render();
  });
});
var swapBtn = document.getElementById("swapBtn");
swapBtn.addEventListener("click", function () {
  state.swap = !state.swap;
  swapBtn.textContent = state.swap ? "B on top" : "A on top";
  render();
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
render(); fitView(); drawHighlights(); drawMovedLinks();
