/* One-page set viewer: strip + navigation on top, the diff viewer below.
   Config from window.REVDIFF; the viewer payload for the current sheet is
   fetched from SHEET_URL (a view.json endpoint carrying the result, the tile
   mask and the raster URLs). */
"use strict";

var COUNT = window.REVDIFF.count;
var START = window.REVDIFF.start;
var INIT_MANUAL = window.REVDIFF.manual;
var runStatus = null;
var manual = null;  /* {a, b} while a hand-picked pair is shown */
var current = START;
var strip = document.getElementById("strip");

function esc(s) {
  return String(s).replace(/[&<>"]/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
  });
}

for (var i = 1; i <= COUNT; i++) {
  var cell = document.createElement("div");
  cell.setAttribute("data-p", i);
  cell.title = "Sheet " + i;
  cell.addEventListener("click", function () {
    go(Number(this.getAttribute("data-p")));
  });
  strip.appendChild(cell);
}

function hasChanges(p) {
  var s = runStatus && runStatus.pages[p - 1];
  return !!s && ((s.state === "done" && s.changes > 0) ||
                 s.state === "only-a" || s.state === "only-b");
}

function sheetName(p) {
  var it = runStatus && runStatus.items[p - 1];
  return it && it.sheet ? it.sheet : "Sheet " + p;
}

function describe(p) {
  var s = runStatus && runStatus.pages[p - 1];
  if (!s) return "";
  switch (s.state) {
    case "done":
      if (s.identical) return "identical";
      return s.changes ? s.changes + " change" + (s.changes > 1 ? "s" : "") +
        (s.high ? ", " + s.high + " high" : "") : "no changes";
    case "only-a": return "only in A (no match in B)";
    case "only-b": return "new in B (not in A)";
    case "error": return "error: " + s.error;
    case "running": return "processing…";
    default: return "queued";
  }
}

function paintStrip() {
  if (!runStatus) return;
  if (window.__pendingSingle && !manual) {
    var P = window.__pendingSingle; window.__pendingSingle = null;
    showSingleSheet(P);
  }
  var done = 0;
  Array.prototype.forEach.call(strip.children, function (cell, idx) {
    var s = runStatus.pages[idx], cls = "";
    if (s.state === "running") cls = "running";
    else if (s.state === "done") cls = s.high ? "hi" : (s.changes ? "chg" : "done");
    else if (s.state === "only-a" || s.state === "only-b") cls = "only";
    else if (s.state === "error") cls = "error";
    if (s.state !== "pending" && s.state !== "running") done++;
    if (idx + 1 === current && !manual) cls += " cur";
    cell.className = cls;
    cell.title = sheetName(idx + 1) + " — " + describe(idx + 1);
  });
  document.getElementById("progress").textContent = done < COUNT
    ? done + " / " + COUNT : "all " + COUNT + " processed";
  buildPickers();
  if (manual) return;
  var it = runStatus.items[current - 1];
  var how = { number: "paired by sheet number",
              moved: "paired by number (sheet moved)",
              order: "paired by page order",
              position: "paired by position — check it",
              added: "new in B", removed: "not in B" }[it.how];
  document.getElementById("pageInfo").textContent =
    "A p" + (it.a || "–") + " / B p" + (it.b || "–") +
    (how ? " · " + how : "") + " · " + describe(current);
  document.getElementById("pageTitle").textContent = sheetName(current);
  document.getElementById("jsonLink").href = "p/" + current + "/diff.json";
  var warn = document.getElementById("warn");
  var notes = runStatus.warnings.slice();
  if (runStatus.method === "order") notes.unshift("Sheets paired by page order.");
  warn.innerHTML = notes.length
    ? "note: " + esc(notes[0]) +
      (notes.length > 1
        ? ' <span class="more">+' + (notes.length - 1) + " more</span>" +
          '<span class="fold"> · ' + notes.slice(1).map(esc).join(" · ") + "</span>"
        : "")
    : "";
  warn.classList.toggle("on", notes.length > 0);
  var anyBefore = false, anyAfter = false;
  for (var p = 1; p <= COUNT; p++) {
    if (!hasChanges(p)) continue;
    if (p < current) anyBefore = true;
    if (p > current) anyAfter = true;
  }
  document.getElementById("prevChg").disabled = !anyBefore;
  document.getElementById("nextChg").disabled = !anyAfter;
}

function refresh() {
  fetch("status.json", { cache: "no-store" })
    .then(function (r) { return r.json(); })
    .then(function (s) {
      runStatus = s; paintStrip();
      if (INIT_MANUAL) {
        var init = INIT_MANUAL; INIT_MANUAL = null;
        document.getElementById("pick").classList.add("on");
        document.getElementById("sa").value = init.a;
        document.getElementById("sb").value = init.b;
        overlayPicked();
      }
      var busy = s.pages.some(function (p) {
        return p.state === "pending" || p.state === "running";
      });
      if (busy) setTimeout(refresh, 1000);
    })
    .catch(function () { setTimeout(refresh, 3000); });
}

/* ---- manual pair picker ---- */
var pickersBuilt = false;
function optionLabel(page, num) {
  return "p" + page + " · " + (num || "(no number)");
}
function fillSelect(sel, nums, filter, keep) {
  var f = (filter || "").trim().toUpperCase();
  sel.innerHTML = "";
  nums.forEach(function (num, idx) {
    var label = optionLabel(idx + 1, num);
    if (f && label.toUpperCase().indexOf(f) < 0) return;
    var opt = document.createElement("option");
    opt.value = idx + 1; opt.textContent = label;
    sel.appendChild(opt);
  });
  if (!sel.options.length) {
    var none = document.createElement("option");
    none.value = ""; none.textContent = "no match"; none.disabled = true;
    sel.appendChild(none);
  }
  if (keep && sel.querySelector('option[value="' + keep + '"]')) sel.value = keep;
}
function buildPickers() {
  if (pickersBuilt || !runStatus) return;
  pickersBuilt = true;
  fillSelect(document.getElementById("sa"), runStatus.nums_a, "", null);
  fillSelect(document.getElementById("sb"), runStatus.nums_b, "", null);
  syncPickers();
}
function syncPickers() {
  if (!pickersBuilt) return;
  var it = runStatus.items[current - 1];
  var sa = document.getElementById("sa"), sb = document.getElementById("sb");
  if (it.a && sa.querySelector('option[value="' + it.a + '"]')) sa.value = it.a;
  if (it.b && sb.querySelector('option[value="' + it.b + '"]')) sb.value = it.b;
}
["a", "b"].forEach(function (side) {
  var input = document.getElementById("f" + side);
  var sel = document.getElementById("s" + side);
  input.addEventListener("input", function () {
    fillSelect(sel, runStatus["nums_" + side], input.value, sel.value);
  });
  input.addEventListener("keydown", function (e) {
    e.stopPropagation();
    if (e.key === "Enter") { e.preventDefault(); overlayPicked(); }
  });
  sel.addEventListener("keydown", function (e) { e.stopPropagation(); });
});
function overlayPicked() {
  var a = Number(document.getElementById("sa").value);
  var b = Number(document.getElementById("sb").value);
  if (!a || !b) return;
  manual = { a: a, b: b };
  var na = runStatus.nums_a[a - 1] || "p" + a, nb = runStatus.nums_b[b - 1] || "p" + b;
  document.getElementById("pageTitle").textContent = "A " + na + " vs B " + nb;
  document.getElementById("pageInfo").textContent =
    "manual pair · A p" + a + " / B p" + b;
  document.getElementById("jsonLink").href = "custom.json?a=" + a + "&b=" + b;
  history.replaceState(null, "", "?a=" + a + "&b=" + b);
  loadViewer("custom.json/view?a=" + a + "&b=" + b);
  Array.prototype.forEach.call(strip.children, function (c) {
    c.classList.remove("cur");
  });
}
document.getElementById("pickToggle").addEventListener("click", function () {
  var row = document.getElementById("pick");
  row.classList.toggle("on");
  this.classList.toggle("active", row.classList.contains("on"));
  buildPickers();
  if (row.classList.contains("on")) document.getElementById("fa").focus();
});
document.getElementById("pickGo").addEventListener("click", overlayPicked);
document.getElementById("pickBack").addEventListener("click", function () {
  manual = null;
  go(current);
});
document.getElementById("warn").addEventListener("click", function () {
  this.classList.toggle("open");
});

/* ---- navigation ---- */
function go(p) {
  p = Math.max(1, Math.min(COUNT, p));
  current = p;
  manual = null;
  syncPickers();
  document.getElementById("prev").disabled = p <= 1;
  document.getElementById("next").disabled = p >= COUNT;
  history.replaceState(null, "", "?p=" + p);
  paintStrip();
  loadViewer("p/" + p + "/view.json");
}
function step(delta) { go(current + delta); }
function jumpChanged(dir) {
  for (var p = current + dir; p >= 1 && p <= COUNT; p += dir) {
    if (hasChanges(p)) return go(p);
  }
}
document.getElementById("prev").addEventListener("click", function () { step(-1); });
document.getElementById("next").addEventListener("click", function () { step(1); });
document.getElementById("prevChg").addEventListener("click", function () { jumpChanged(-1); });
document.getElementById("nextChg").addEventListener("click", function () { jumpChanged(1); });
document.addEventListener("keydown", function (e) {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
  if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
});
document.getElementById("swapForm").addEventListener("submit", function () {});

/* ---- the viewer, embedded in this same page ---- */
var KIND_COLORS = { removed: "#d4572b", added: "#1e8e5a",
                    moved: "#7c5cd6", changed: "#c2870e" };
var KIND_TITLES = { removed: "Removed", added: "New in Rev B",
                    moved: "Moved", changed: "Edited" };
var KIND_EXPLAINS = {
  removed: "This was in the previous revision and is gone in the new one.",
  added: "This did not exist in the previous revision — it is new work.",
  moved: "Same element, new position. Old and new spot are joined by the dashed line.",
  changed: "Something was drawn here in both revisions, but differently."
};

var left = makeWorld(document.getElementById("pane-left"));
var right = makeWorld(document.getElementById("pane-right"));
var vstate = { loaded: false, single: false, scale: 1, tx: 0, ty: 0,
               mode: "what", tint: true, swap: false, flicker: null,
               flickShow: "a", selected: null,
               kinds: { removed: true, added: true, moved: true, changed: true } };
var CHANGES = [], NOTES = [], W = 0, H = 0, TILES = null;

function makeWorld(pane) {
  var world = document.createElement("div");
  world.className = "world";
  var imgA = document.createElement("img");
  var imgB = document.createElement("img");
  var canvas = document.createElement("canvas");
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

var stage = document.getElementById("stage");
var tip = document.getElementById("tip");
var detail = document.getElementById("detail");

function tipFor(c, i) {
  return '<span class="t-kind" style="color:' + KIND_COLORS[c.kind] + '">' +
         (i + 1) + ". " + KIND_TITLES[c.kind] + "</span> — " +
         esc(KIND_EXPLAINS[c.kind]);
}

function loadViewer(url) {
  fetch(url, { cache: "no-store" })
    .then(function (r) {
      if (!r.ok) throw new Error("sheet not comparable (" + r.status + ")");
      return r.json();
    })
    .then(function (P) {
      if (P.single) {
        if (runStatus) { showSingleSheet(P); return; }
        /* status.json has not arrived yet; retry once it has (refresh
           re-paints and go() is not re-run, so hook into paintStrip) */
        window.__pendingSingle = P;
        return;
      }
      if (P.error) throw new Error(P.error);
      applyPayload(P);
    })
    .catch(function (err) {
      vstate.loaded = false;
      CHANGES = []; NOTES = [];
      document.getElementById("counts").innerHTML =
        '<span style="cursor:default">' + esc(String(err.message || err)) +
        "</span>";
      document.getElementById("kindchips").innerHTML = "";
      document.getElementById("list").innerHTML = "";
    });
}

/* a sheet that exists in only one revision: show it alone, big */
function showSingleSheet(P) {
  vstate.loaded = false;
  CHANGES = []; NOTES = [];
  var it = runStatus.items[current - 1];
  var only_a = P.single === "only-a";
  var png = "p/" + current + "/sheet.png";
  document.getElementById("counts").innerHTML =
    '<b>' + esc(sheetName(current)) + (only_a
      ? " exists only in Rev A</b> — no matching sheet number in Rev B."
      : " is new in Rev B</b> — it was not in Rev A.");
  document.getElementById("kindchips").innerHTML = "";
  document.getElementById("list").innerHTML =
    '<div class="row" style="cursor:default"><span class="what">' +
    esc(only_a
      ? "The sheet itself is shown; use Pick sheets to overlay it against any sheet of B."
      : "The sheet itself is shown; use Pick sheets to overlay it against any sheet of A.") +
    "</span></div>";
  [left, right].forEach(function (pane) {
    pane.markers.innerHTML = ""; pane.links.innerHTML = "";
    pane.canvas.getContext("2d").clearRect(0, 0, pane.canvas.width, pane.canvas.height);
    pane.imgA.style.display = "none";
    pane.imgA.removeAttribute("src");
  });
  var img = left.imgB;
  img.className = "sheet-b-clean";
  img.style.display = "block"; img.style.opacity = 1; img.style.zIndex = 1;
  vstate.single = true;
  img.onload = function () {
    W = img.naturalWidth; H = img.naturalHeight;
    left.world.style.width = W + "px"; left.world.style.height = H + "px";
    left.canvas.width = W; left.canvas.height = H;
    fitView();
  };
  img.src = png;
  document.getElementById("pane-right").style.display = "none";
}

function applyPayload(P) {
  CHANGES = P.result.changes.filter(function (c) { return c.location; });
  NOTES = P.result.changes.filter(function (c) { return !c.location; });
  W = Math.max(P.wa, P.wb); H = Math.max(P.ha, P.hb);
  TILES = P.tiles;
  vstate.loaded = true;
  vstate.single = false;
  vstate.selected = null;
  [left, right].forEach(function (pane) {
    pane.imgA.src = P.img_a; pane.imgA.width = P.wa; pane.imgA.height = P.ha;
    pane.imgB.src = P.img_b; pane.imgB.width = P.wb; pane.imgB.height = P.hb;
    pane.world.style.width = W + "px"; pane.world.style.height = H + "px";
    pane.canvas.width = W; pane.canvas.height = H;
  });
  renderExplain(); renderChips(); renderList();
  render(); fitView(); drawBoxes(); drawMovedLinks();
  drawMarkers(left); drawMarkers(right);
}

function renderExplain() {
  var counts = { removed: 0, added: 0, moved: 0, changed: 0 };
  CHANGES.forEach(function (c) {
    if (counts[c.kind] !== undefined) counts[c.kind]++;
  });
  var parts = [];
  ["removed", "added", "moved", "changed"].forEach(function (k) {
    if (counts[k]) parts.push('<b style="color:' + KIND_COLORS[k] + '">' +
                              counts[k] + " " + k + "</b>");
  });
  document.getElementById("counts").innerHTML = CHANGES.length
    ? "<b>" + CHANGES.length + " change" + (CHANGES.length > 1 ? "s" : "") +
      "</b> on this sheet: " + parts.join(" · ")
    : "<b>No changes</b> — both revisions are identical here.";
}

function drawMarkers(pane) {
  pane.markers.innerHTML = "";
  if (vstate.mode !== "what" || !vstate.loaded) return;
  CHANGES.forEach(function (c, i) {
    if (!vstate.kinds[c.kind]) return;
    var l = c.location;
    var m = document.createElement("div");
    m.className = "change-marker" + (vstate.selected === i ? " selected" : "");
    m.textContent = i + 1;
    m.style.left = Math.max(12, l.x) + "px";
    m.style.top = Math.max(12, l.y) + "px";
    m.style.background = KIND_COLORS[c.kind] || "#97a5b5";
    m.setAttribute("data-i", i);
    pane.markers.appendChild(m);
  });
}

function drawBoxes() {
  if (!vstate.loaded) return;
  [left, right].forEach(function (pane) {
    var ctx = pane.canvas.getContext("2d");
    ctx.clearRect(0, 0, W, H);
    CHANGES.forEach(function (c) {
      if (!vstate.kinds[c.kind]) return;
      var l = c.location;
      var color = KIND_COLORS[c.kind];
      ctx.lineWidth = Math.max(2.5, 2.5 / vstate.scale);
      ctx.strokeStyle = color;
      ctx.strokeRect(l.x, l.y, l.x2 - l.x, l.y2 - l.y);
      ctx.fillStyle = color + "26";
      ctx.fillRect(l.x, l.y, l.x2 - l.x, l.y2 - l.y);
    });
    if (vstate.mode === "diff" && TILES) {
      var tile = TILES.tile, sc = TILES.scale;
      ctx.fillStyle = "rgba(120,120,120,0.25)";
      TILES.hot.forEach(function (hv) {
        ctx.fillRect(hv[0] * tile * sc, hv[1] * tile * sc, tile * sc, tile * sc);
      });
    }
  });
}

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
  if (!vstate.loaded) return;
  [left, right].forEach(function (pane) {
    pane.links.innerHTML = "";
    if (!vstate.kinds.moved || vstate.mode === "side") return;
    movedPartners().forEach(function (pair) {
      var a = pair[0].location, b = pair[1].location;
      var ax = (a.x + a.x2) / 2, ay = (a.y + a.y2) / 2;
      var bx = (b.x + b.x2) / 2, by = (b.y + b.y2) / 2;
      var len = Math.hypot(bx - ax, by - ay);
      if (len < 4) return;
      var div = document.createElement("div");
      div.className = "moved-link";
      div.style.left = ax + "px"; div.style.top = ay + "px";
      div.style.width = len + "px";
      div.style.transform = "rotate(" + Math.atan2(by - ay, bx - ax) + "rad)";
      pane.links.appendChild(div);
    });
  });
}

function applyLayers() {
  var mode = vstate.mode;
  var tools = document.getElementById("viewmodes");
  tools.style.display = (mode === "what" || mode === "diff") ? "none" : "flex";
  var visA = mode === "what" ? false : document.getElementById("vis-a").checked;
  var visB = mode === "what" ? true : document.getElementById("vis-b").checked;
  var opA = mode === "what" ? 0 : document.getElementById("op-a").value / 100;
  var opB = mode === "what" ? 1 : document.getElementById("op-b").value / 100;
  if (mode === "diff") { opA = 0; opB = 0; }
  if (vstate.flicker) {
    visA = vstate.flickShow === "a"; visB = vstate.flickShow === "b";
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
      pane.imgA.className = "";
      pane.imgB.className = "sheet-b-clean";
      pane.imgB.style.zIndex = 1; pane.imgA.style.zIndex = 0;
    } else if (mode === "diff") {
      pane.imgA.className = ""; pane.imgB.className = "";
    } else {
      var tintOn = vstate.tint && !vstate.flicker && !side;
      pane.imgA.className = (tintOn ? "tinted-a " : "") + (side ? "" : "blend");
      pane.imgB.className = (tintOn ? "tinted-b " : "") + (side ? "" : "blend");
      pane.imgB.style.zIndex = vstate.swap ? 1 : 2;
      pane.imgA.style.zIndex = vstate.swap ? 2 : 1;
    }
    pane.canvas.style.zIndex = 4;
  });
  document.getElementById("pane-right").style.display = side ? "block" : "none";
  var tagLeft = document.getElementById("tag-left");
  tagLeft.textContent = side ? "A" : "";
  tagLeft.className = "tag swatch-a";
}

function applyTransform() {
  [left, right].forEach(function (pane) {
    pane.world.style.transform = "translate(" + vstate.tx + "px," + vstate.ty +
      "px) scale(" + vstate.scale + ")";
  });
}
function render() { applyLayers(); applyTransform(); }

function renderChips() {
  var html = "";
  ["removed", "added", "moved", "changed"].forEach(function (kind) {
    var n = CHANGES.filter(function (c) { return c.kind === kind; }).length;
    if (!n && !vstate.kinds[kind]) return;
    html += '<button class="' + kind + (vstate.kinds[kind] ? " active" : "") +
      '" data-kind="' + kind + '" title="' + esc(KIND_EXPLAINS[kind]) +
      '">' + kind + " (" + n + ")</button>";
  });
  var box = document.getElementById("kindchips");
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll("button"), function (btn) {
    btn.addEventListener("click", function () {
      var kind = btn.getAttribute("data-kind");
      vstate.kinds[kind] = !vstate.kinds[kind];
      renderChips(); renderList(); drawBoxes(); drawMovedLinks();
      drawMarkers(left); drawMarkers(right);
    });
  });
}

function renderList() {
  var html = "";
  CHANGES.forEach(function (c, i) {
    if (!vstate.kinds[c.kind]) return;
    html += '<div class="row' + (vstate.selected === i ? " sel" : "") +
      '" data-i="' + i + '"><span class="num">' + (i + 1) + '</span>' +
      '<span class="kind ' + c.kind + '">' + KIND_TITLES[c.kind] +
      "</span></div>";
  });
  NOTES.forEach(function (c) {
    html += '<div class="row"><span class="kind metadata">note</span>' +
      '<span class="what">' + esc(c.label) + "</span></div>";
  });
  var list = document.getElementById("list");
  list.innerHTML = html || '<div class="row" style="cursor:default">No changes.</div>';
  Array.prototype.forEach.call(list.querySelectorAll("[data-i]"), function (row) {
    row.addEventListener("click", function () {
      zoomTo(Number(row.getAttribute("data-i")));
    });
  });
}

function showDetail(index) {
  var c = CHANGES[index];
  detail.innerHTML =
    '<div class="d-head"><span class="d-num" style="background:' +
    KIND_COLORS[c.kind] + '">' + (index + 1) + '</span>' +
    '<span style="color:' + KIND_COLORS[c.kind] + '">' +
    KIND_TITLES[c.kind] + '</span>' +
    '<button class="d-close" title="clear">×</button></div>' +
    '<div class="d-body">' + esc(KIND_EXPLAINS[c.kind]) + "</div>";
  detail.classList.add("on");
  detail.querySelector(".d-close").addEventListener("click", function () {
    detail.classList.remove("on");
    vstate.selected = null;
    renderList(); drawMarkers(left); drawMarkers(right);
  });
}

function zoomTo(index) {
  if (!vstate.loaded) return;
  vstate.selected = index;
  var c = CHANGES[index], l = c.location;
  var pane = document.getElementById("pane-left");
  var pw = pane.clientWidth, ph = pane.clientHeight;
  var rw = Math.max(40, l.x2 - l.x), rh = Math.max(40, l.y2 - l.y);
  vstate.scale = Math.min(6, Math.min(pw / rw, ph / rh) * 0.55);
  vstate.tx = pw / 2 - (l.x + rw / 2) * vstate.scale;
  vstate.ty = ph / 2 - (l.y + rh / 2) * vstate.scale;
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
  showDetail(index);
}

/* toolbar wiring */
["vis-a", "vis-b", "op-a", "op-b", "tint"].forEach(function (id) {
  document.getElementById(id).addEventListener("input", function () {
    vstate.tint = document.getElementById("tint").checked;
    render();
  });
});
var swapBtn = document.getElementById("swapBtn");
swapBtn.addEventListener("click", function () {
  vstate.swap = !vstate.swap;
  swapBtn.textContent = vstate.swap ? "B on top" : "A on top";
  render();
});
var flickerBtn = document.getElementById("flicker");
function toggleFlicker() {
  if (vstate.flicker) {
    clearInterval(vstate.flicker); vstate.flicker = null;
    flickerBtn.classList.remove("active");
  } else {
    vstate.flicker = setInterval(function () {
      vstate.flickShow = vstate.flickShow === "a" ? "b" : "a"; applyLayers();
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
    vstate.mode = btn.getAttribute("data-mode");
    Array.prototype.forEach.call(modeBox.querySelectorAll("button"),
      function (other) { other.classList.remove("active"); });
    btn.classList.add("active");
    render(); fitView(); drawMarkers(left); drawMarkers(right);
    if (vstate.mode !== "what") { detail.classList.remove("on");
                                  tip.classList.remove("on"); }
  });
});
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

/* zoom / pan / hover */
stage.addEventListener("wheel", function (e) {
  e.preventDefault();
  if (!vstate.loaded) return;
  var factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
  var rect = stage.getBoundingClientRect();
  var mx = e.clientX - rect.left, my = e.clientY - rect.top;
  if (vstate.mode === "side") mx = mx % (rect.width / 2);
  vstate.tx = mx - (mx - vstate.tx) * factor;
  vstate.ty = my - (my - vstate.ty) * factor;
  vstate.scale = Math.min(20, Math.max(0.02, vstate.scale * factor));
  applyTransform(); drawBoxes();
}, { passive: false });
var pan = null;
stage.addEventListener("pointerdown", function (e) {
  if (e.target.closest && e.target.closest(".change-marker")) return;
  pan = { x: e.clientX - vstate.tx, y: e.clientY - vstate.ty };
  stage.classList.add("panning");
  stage.setPointerCapture(e.pointerId);
});
stage.addEventListener("pointermove", function (e) {
  if (pan) {
    vstate.tx = e.clientX - pan.x; vstate.ty = e.clientY - pan.y;
    applyTransform();
    tip.classList.remove("on");
    return;
  }
  var hit = e.target.closest && e.target.closest(".change-marker");
  if (hit && vstate.mode === "what" && vstate.loaded) {
    var i = Number(hit.getAttribute("data-i"));
    tip.innerHTML = tipFor(CHANGES[i], i);
    tip.classList.add("on");
    tip.style.left = (e.clientX + 14) + "px";
    tip.style.top = (e.clientY - 10) + "px";
  } else {
    tip.classList.remove("on");
  }
});
stage.addEventListener("pointerup", function (e) {
  var hit = e.target.closest && e.target.closest(".change-marker");
  if (hit && vstate.loaded) {
    zoomTo(Number(hit.getAttribute("data-i")));
  }
  pan = null; stage.classList.remove("panning");
});
stage.addEventListener("pointerleave", function () {
  tip.classList.remove("on");
});

function fitView() {
  if (!vstate.loaded && !vstate.single) return;
  var pane = document.getElementById("pane-left");
  var pad = 24;
  vstate.scale = Math.min((pane.clientWidth - pad) / W,
                          (pane.clientHeight - pad) / H);
  vstate.tx = (pane.clientWidth - W * vstate.scale) / 2;
  vstate.ty = (pane.clientHeight - H * vstate.scale) / 2;
  applyTransform(); drawBoxes();
}
document.getElementById("fit").addEventListener("click", fitView);
window.addEventListener("resize", fitView);

go(current);
refresh();
