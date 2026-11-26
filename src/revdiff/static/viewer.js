/* Sheet viewer: four ways to see the same comparison.
   "What changed" (default) shows the clean new sheet with numbered,
   colour-coded change boxes; Overlay/Side/Difference are the light-table
   tools for people who want them. Config lives in the inline DIFF payload. */
"use strict";

var CHANGES = DIFF.result.changes.filter(function (c) { return c.location; });
var NOTES = DIFF.result.changes.filter(function (c) { return !c.location; });
var W = Math.max(DIFF.wa, DIFF.wb), H = Math.max(DIFF.ha, DIFF.hb);

var KIND_COLORS = { removed: "#d4572b", added: "#1e8e5a",
                    moved: "#7c5cd6", changed: "#c2870e" };
/* human sentences — the label a first-time user reads */
var KIND_TITLES = {
  removed: "Removed",
  added: "New in Rev B",
  moved: "Moved",
  changed: "Edited"
};
var KIND_EXPLAINS = {
  removed: "This was in the previous revision and is gone in the new one.",
  added: "This did not exist in the previous revision — it is new work.",
  moved: "Same element, new position. The old and the new spot are joined by the dashed line.",
  changed: "Something was drawn here in both revisions, but differently."
};

var state = { scale: 1, tx: 0, ty: 0, mode: "what", tint: true,
              swap: false, flicker: null, flickShow: "a", selected: null,
              kinds: { removed: true, added: true, moved: true, changed: true } };

function esc(s) {
  return String(s).replace(/[&<>"]/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
  });
}

/* ---- panes: each holds the two rasters, a canvas and markers ---- */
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
  var markers = document.createElement("div");
  markers.className = "markers";
  world.appendChild(imgA); world.appendChild(imgB);
  world.appendChild(canvas); world.appendChild(pulse);
  world.appendChild(links); world.appendChild(markers);
  pane.appendChild(world);
  return { world: world, imgA: imgA, imgB: imgB, canvas: canvas,
           pulse: pulse, links: links, markers: markers };
}
var left = makeWorld(document.getElementById("pane-left"));
var right = makeWorld(document.getElementById("pane-right"));

/* ---- explanation strip ---- */
function renderExplain() {
  var counts = { removed: 0, added: 0, moved: 0, changed: 0 };
  CHANGES.forEach(function (c) {
    if (counts[c.kind] !== undefined) counts[c.kind]++;
  });
  var total = CHANGES.length;
  var parts = [];
  ["removed", "added", "moved", "changed"].forEach(function (k) {
    if (counts[k]) parts.push('<b style="color:' + KIND_COLORS[k] + '">' +
                              counts[k] + " " + k + "</b>");
  });
  document.getElementById("explainText").innerHTML = total
    ? "<b>" + total + " change" + (total > 1 ? "s" : "") + "</b> on this sheet: " +
      parts.join('<span class="sep">·</span>') +
      '. Click one in the list — or its number on the sheet — to jump to it.'
    : "<b>No changes on this sheet.</b> Both revisions are identical here.";
}

/* ---- the what-changed layer: numbered markers on each region ---- */
function drawMarkers(pane) {
  pane.markers.innerHTML = "";
  CHANGES.forEach(function (c, i) {
    if (!state.kinds[c.kind]) return;
    var l = c.location;
    var m = document.createElement("div");
    m.className = "change-marker" +
      (state.selected === i ? " selected" : "");
    m.textContent = i + 1;
    m.style.left = Math.max(12, l.x) + "px";
    m.style.top = Math.max(12, l.y) + "px";
    m.style.background = KIND_COLORS[c.kind] || "#97a5b5";
    m.setAttribute("data-i", i);
    pane.markers.appendChild(m);
  });
}

/* region outline + soft wash, coloured by kind */
function drawBoxes() {
  [left, right].forEach(function (pane) {
    var ctx = pane.canvas.getContext("2d");
    ctx.clearRect(0, 0, W, H);
    CHANGES.forEach(function (c) {
      if (!state.kinds[c.kind]) return;
      var l = c.location;
      var color = KIND_COLORS[c.kind];
      ctx.lineWidth = Math.max(2.5, 2.5 / state.scale);
      ctx.strokeStyle = color;
      ctx.strokeRect(l.x, l.y, l.x2 - l.x, l.y2 - l.y);
      ctx.fillStyle = color + "26";  /* 15% wash */
      ctx.fillRect(l.x, l.y, l.x2 - l.x, l.y2 - l.y);
    });
    if (state.mode === "diff") {  /* keep the pixel mask in Difference mode */
      var scale = DIFF.tiles.scale, tile = DIFF.tiles.tile;
      ctx.fillStyle = "rgba(120,120,120,0.25)";
      DIFF.tiles.hot.forEach(function (t) {
        ctx.fillRect(t[0] * tile * scale, t[1] * tile * scale,
                     tile * scale, tile * scale);
      });
    }
  });
}

/* ---- moved elements: dashed line from old position to new ---- */
function movedPartners() {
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
    if (!state.kinds.moved || state.mode === "side") return;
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

/* ---- layers per mode ---- */
function applyLayers() {
  var mode = state.mode;
  var tools = document.getElementById("viewmodes");
  tools.style.display = (mode === "what" || mode === "diff") ? "none" : "flex";

  var visA = mode === "what" ? false : document.getElementById("vis-a").checked;
  var visB = mode === "what" ? true : document.getElementById("vis-b").checked;
  var opA = mode === "what" ? 0 : document.getElementById("op-a").value / 100;
  var opB = mode === "what" ? 1 : document.getElementById("op-b").value / 100;
  if (mode === "diff") { opA = 0; opB = 0; }
  if (state.flicker) {
    visA = state.flickShow === "a"; visB = state.flickShow === "b";
    opA = 1; opB = 1;
  }
  var side = mode === "side";
  [left, right].forEach(function (pane, index) {
    var inRight = index === 1;
    var showA = side ? !inRight : visA;
    var showB = side ? inRight : visB;
    pane.imgA.style.display = showA ? "block" : "none";
    pane.imgB.style.display = showB ? "block" : "none";
    pane.imgA.style.opacity = side ? 1 : opA;
    pane.imgB.style.opacity = side ? 1 : opB;
    if (mode === "what") {
      /* the new sheet reads normally; the old one hides underneath */
      pane.imgA.className = "";
      pane.imgB.className = "sheet-b-clean";
      pane.imgB.style.zIndex = 1;
      pane.imgA.style.zIndex = 0;
    } else if (mode === "diff") {
      pane.imgA.className = ""; pane.imgB.className = "";
    } else {
      var tintOn = state.tint && !state.flicker && !side;
      pane.imgA.className = (tintOn ? "tinted-a " : "") + (side ? "" : "blend");
      pane.imgB.className = (tintOn ? "tinted-b " : "") + (side ? "" : "blend");
      pane.imgB.style.zIndex = state.swap ? 1 : 2;
      pane.imgA.style.zIndex = state.swap ? 2 : 1;
    }
    pane.canvas.style.zIndex = 4;
  });
  document.getElementById("pane-right").style.display = side ? "block" : "none";
  var tagLeft = document.getElementById("tag-left");
  tagLeft.textContent = side ? "A" : "";
  tagLeft.className = "tag swatch-a";
  /* numbered markers only make sense on the readable sheet */
  [left, right].forEach(function (pane) {
    pane.markers.style.display = (mode === "what") ? "block" : "none";
  });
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
    ? "<b>" + CHANGES.length + " change" + (CHANGES.length > 1 ? "s" : "") +
      "</b> — " + esc(bits.join(", "))
    : "<b>No changes detected.</b>";
}
function renderChips() {
  var html = "";
  ["removed", "added", "moved", "changed"].forEach(function (kind) {
    var n = CHANGES.filter(function (c) { return c.kind === kind; }).length;
    if (!n && !state.kinds[kind]) return;
    html += '<button class="' + kind + (state.kinds[kind] ? " active" : "") +
      '" data-kind="' + kind + '" title="' +
      esc(KIND_EXPLAINS[kind]) + '">' + kind + " (" + n + ")</button>";
  });
  var box = document.getElementById("kindchips");
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll("button"), function (btn) {
    btn.addEventListener("click", function () {
      var kind = btn.getAttribute("data-kind");
      state.kinds[kind] = !state.kinds[kind];
      renderChips(); renderList(); drawBoxes(); drawMovedLinks();
      drawMarkers(left); drawMarkers(right);
    });
  });
}
function renderList() {
  var html = "";
  CHANGES.forEach(function (c, i) {
    if (!state.kinds[c.kind]) return;
    html += '<div class="row' + (state.selected === i ? " sel" : "") +
      '" data-i="' + i + '"><span class="num">' + (i + 1) + '</span>' +
      '<span class="kind ' + c.kind + '">' + KIND_TITLES[c.kind] + "</span>" +
      '<span class="what">region ' + (i + 1) + " on the sheet</span></div>";
  });
  NOTES.forEach(function (c) {
    html += '<div class="row"><span class="kind metadata">note</span>' +
      '<span class="what">' + esc(c.label) + "</span></div>";
  });
  var list = document.getElementById("list");
  list.innerHTML = html || '<div class="row">Nothing to list.</div>';
  Array.prototype.forEach.call(list.querySelectorAll("[data-i]"), function (row) {
    row.addEventListener("click", function () {
      zoomTo(Number(row.getAttribute("data-i")));
    });
  });
}

/* ---- tooltip glued to the cursor + detail docked in the sidebar ---- */
var tip = document.getElementById("tip");
var detail = document.getElementById("detail");
var stage = document.getElementById("stage");

function tipFor(c, i) {
  return '<span class="t-kind" style="color:' + KIND_COLORS[c.kind] + '">' +
         (i + 1) + ". " + KIND_TITLES[c.kind] + "</span> — " +
         esc(KIND_EXPLAINS[c.kind]);
}

/* hover a numbered marker: tooltip follows the cursor */
stage.addEventListener("pointermove", function (e) {
  if (pan) { tip.classList.remove("on"); return; }
  var hit = e.target.closest && e.target.closest(".change-marker");
  if (hit && state.mode === "what") {
    var i = Number(hit.getAttribute("data-i"));
    tip.innerHTML = tipFor(CHANGES[i], i);
    tip.classList.add("on");
    tip.style.left = (e.clientX + 14) + "px";
    tip.style.top = (e.clientY - 10) + "px";
  } else {
    tip.classList.remove("on");
  }
});
stage.addEventListener("pointerleave", function () {
  tip.classList.remove("on");
});

function showDetail(index) {
  var c = CHANGES[index];
  detail.innerHTML =
    '<div class="d-head"><span class="d-num" style="background:' +
    KIND_COLORS[c.kind] + '">' + (index + 1) + '</span>' +
    '<span style="color:' + KIND_COLORS[c.kind] + '">' +
    KIND_TITLES[c.kind] + '</span>' +
    '<button class="d-close" title="clear selection">×</button></div>' +
    '<div class="d-body">' + esc(KIND_EXPLAINS[c.kind]) + "</div>";
  detail.classList.add("on");
  detail.querySelector(".d-close").addEventListener("click", function () {
    detail.classList.remove("on");
    state.selected = null;
    renderList(); drawMarkers(left); drawMarkers(right);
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
    void p.pulse.offsetWidth;
    p.pulse.classList.add("on");
  });
  renderList(); render(); drawBoxes(); drawMovedLinks();
  drawMarkers(left); drawMarkers(right);
  /* the explanation is docked in the sidebar: same place, same size,
     whatever the zoom level */
  showDetail(index);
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
    if (state.mode !== "what") { detail.classList.remove("on");
                                 tip.classList.remove("on"); }
  });
});

/* legend terms explain themselves on hover too */
Array.prototype.forEach.call(
  document.querySelectorAll("#toolbar .legend .key"), function (key) {
    key.addEventListener("pointerenter", function () {
      tip.innerHTML = esc(key.getAttribute("data-tip"));
      tip.classList.add("on");
    });
    key.addEventListener("pointermove", function (e) {
      tip.style.left = (e.clientX + 14) + "px";
      tip.style.top = (e.clientY - 10) + "px";
    });
    key.addEventListener("pointerleave", function () {
      tip.classList.remove("on");
    });
  });

/* ---- zoom / pan ---- */
stage.addEventListener("wheel", function (e) {
  e.preventDefault();
  var factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
  var rect = stage.getBoundingClientRect();
  var mx = e.clientX - rect.left, my = e.clientY - rect.top;
  if (state.mode === "side") mx = mx % (rect.width / 2);
  state.tx = mx - (mx - state.tx) * factor;
  state.ty = my - (my - state.ty) * factor;
  state.scale = Math.min(20, Math.max(0.02, state.scale * factor));
  applyTransform(); drawBoxes();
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
  applyTransform(); drawBoxes();
}
document.getElementById("fit").addEventListener("click", fitView);
window.addEventListener("resize", fitView);

renderExplain(); renderCounts(); renderChips(); renderList();
render(); fitView(); drawBoxes(); drawMovedLinks();
drawMarkers(left); drawMarkers(right);
