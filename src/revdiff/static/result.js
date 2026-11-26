/* Set viewer behaviour: strip, polling, navigation, manual pair picker.
   Config comes from window.REVDIFF, set inline by the server-rendered page. */
"use strict";

var COUNT = window.REVDIFF.count;
var START = window.REVDIFF.start;
var INIT_MANUAL = window.REVDIFF.manual;
var runStatus = null;
var manual = null;  /* {a, b} while a hand-picked pair is shown */
var current = START;
var slider = document.getElementById("slider");
var frame = document.getElementById("frame");
var loading = document.getElementById("loading");
var strip = document.getElementById("strip");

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
      return s.changes ? s.changes + " changed region(s)" +
        (s.high ? ", " + s.high + " high" : "") : "no changes";
    case "only-a": return "REMOVED in B (only in A)";
    case "only-b": return "ADDED in B (not in A)";
    case "error": return "error: " + s.error;
    case "running": return "processing…";
    default: return "queued";
  }
}

function paintStrip() {
  if (!runStatus) return;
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
    ? "Processed " + done + " / " + COUNT + " sheets…"
    : "All " + COUNT + " sheets processed";
  buildPickers();
  if (manual) return;
  var it = runStatus.items[current - 1];
  var how = { number: "by sheet number", moved: "by sheet number (moved)",
              order: "by position", position: "by position — number unreadable, check it",
              added: "", removed: "" }[it.how];
  document.getElementById("pageInfo").textContent =
    "A p" + (it.a || "–") + " ↔ B p" + (it.b || "–") +
    (how ? " · paired " + how : "") + " · " + describe(current);
  document.getElementById("pageLabel").textContent =
    sheetName(current) + " · " + current + " of " + COUNT;
  var warn = document.getElementById("warn");
  var notes = runStatus.warnings.slice();
  if (runStatus.method === "order") notes.unshift("Sheets paired by page order.");
  warn.textContent = notes.length ? "⚠ " + notes.join("  ·  ") : "";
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
      if (INIT_MANUAL) {  /* reloaded on a hand-picked pair */
        var init = INIT_MANUAL; INIT_MANUAL = null;
        document.getElementById("pick").classList.add("on");
        document.getElementById("pickToggle").classList.add("active");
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

function go(p) {
  p = Math.max(1, Math.min(COUNT, p));
  current = p;
  manual = null;
  document.getElementById("modeTag").classList.remove("on");
  syncPickers();
  slider.value = p;
  document.getElementById("pageLabel").textContent =
    (runStatus ? sheetName(p) + " · " : "Sheet ") + p + " of " + COUNT;
  document.getElementById("prev").disabled = p <= 1;
  document.getElementById("next").disabled = p >= COUNT;
  document.getElementById("jsonLink").href = "p/" + p + "/diff.json";
  history.replaceState(null, "", "?p=" + p);
  loading.textContent = "Loading " + (runStatus ? sheetName(p) : "sheet " + p) + "…";
  loading.classList.add("on");
  frame.src = "p/" + p;
  paintStrip();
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
    e.stopPropagation();  /* typing must not page through the set */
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
  document.getElementById("modeTag").classList.add("on");
  document.getElementById("pageLabel").textContent = "A " + na + "  vs  B " + nb;
  document.getElementById("pageInfo").textContent =
    "Manual pair · A p" + a + " ↔ B p" + b +
    " · use Prev/Next or Back to matched to return to the set";
  document.getElementById("jsonLink").href = "custom.json?a=" + a + "&b=" + b;
  history.replaceState(null, "", "?a=" + a + "&b=" + b);
  loading.textContent = "Overlaying A " + na + " on B " + nb + "…";
  loading.classList.add("on");
  frame.src = "custom?a=" + a + "&b=" + b;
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
document.getElementById("pickBack").addEventListener("click", function () { go(current); });

frame.addEventListener("load", function () {
  if (frame.src) loading.classList.remove("on");
});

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

/* Slider: update the label while dragging, load the sheet on release. */
slider.addEventListener("input", function () {
  var v = Number(slider.value);
  document.getElementById("pageLabel").textContent =
    (runStatus ? sheetName(v) + " · " : "Sheet ") + v + " of " + COUNT;
});
slider.addEventListener("change", function () { go(Number(slider.value)); });

function onKey(key) {
  if (key === "ArrowLeft") step(-1);
  else if (key === "ArrowRight") step(1);
}
document.addEventListener("keydown", function (e) {
  if (e.target === slider) return;  /* the slider handles its own arrows */
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault(); onKey(e.key);
  }
});
/* Arrow keys pressed while the viewer iframe has focus are forwarded here. */
window.addEventListener("message", function (e) {
  if (e.origin === location.origin && e.data && e.data.revdiffNav) {
    onKey(e.data.revdiffNav);
  }
});

document.getElementById("swapForm").addEventListener("submit", function () {
  loading.textContent = "Re-running with A and B swapped…";
  loading.classList.add("on");
});

go(current);
refresh();
