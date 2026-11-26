"""Local web UI: upload two drawing sets in the browser and page through the diff.

Usage:
    python serve.py                 # http://127.0.0.1:8765
    python serve.py --port 9000 --open

Serves an upload page with two drop zones (rev A = older set, rev B = newer
set). Every page is compared against the same page number in the other set,
using the same pipeline as ``diff.py``. The result page shows one sheet at a
time in the overlay viewer, with previous/next buttons, a slider, a clickable
sheet strip coloured by how much changed, and arrow-key navigation.

Pages are processed in the background, in order; jumping to a page that is
not ready yet moves it to the front of the queue. Each run lives in a
temporary directory removed when the server stops. Binds to localhost only.
Standard library + pymupdf.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import email.parser
import email.policy
import html
import io
import json
import re
import shutil
import signal
import sys
import tempfile
import threading
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import _bootstrap  # noqa: F401
import diff as diff_cli

from revdiff import RevDiffError, pixdiff, raster

MAX_UPLOAD_BYTES = 600 * 1024 * 1024  # both sets together
PAGE_WAIT_SECONDS = 900
RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")

RUNS_ROOT = Path(tempfile.mkdtemp(prefix="revdiff_runs_"))
atexit.register(shutil.rmtree, RUNS_ROOT, True)
# pymupdf is not documented as thread-safe, and diff.run prints to stdout:
# serialize all diff work across runs.
DIFF_LOCK = threading.Lock()
RUNS: dict[str, "Run"] = {}
RUNS_LOCK = threading.Lock()


class UploadError(Exception):
    """A user-facing problem with the submitted form."""


# --------------------------------------------------------------------------
# Upload parsing
# --------------------------------------------------------------------------

def _safe_name(filename: str, fallback: str) -> str:
    name = Path(filename or "").name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    if not name.lower().endswith(".pdf"):
        name = (name or fallback) + ".pdf"
    return name


def parse_form(content_type: str, body: bytes) -> tuple[dict, dict]:
    """Parse multipart/form-data into ({field: str}, {field: (filename, bytes)})."""
    if not content_type.lower().startswith("multipart/form-data"):
        raise UploadError("expected a multipart/form-data upload")
    head = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
    if not message.is_multipart():
        raise UploadError("malformed upload")
    fields, files = {}, {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        payload = part.get_payload(decode=True) or b""
        filename = part.get_filename()
        if filename is not None:
            if payload:
                files[name] = (filename, payload)
        else:
            fields[name] = payload.decode("utf-8", "replace").strip()
    return fields, files


def _number(fields: dict, key: str, default: float, low: float, high: float) -> float:
    raw = fields.get(key, "")
    if raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise UploadError(f"{key}: not a number ({raw!r})") from None
    if not low <= value <= high:
        raise UploadError(f"{key}: must be between {low:g} and {high:g}")
    return value


# --------------------------------------------------------------------------
# A comparison run: two uploaded sets, diffed page by page in the background
# --------------------------------------------------------------------------

class Run:
    def __init__(self, run_id: str, path_a: Path, path_b: Path, options: dict):
        self.id = run_id
        self.dir = path_a.parent.parent
        self.path_a, self.path_b = path_a, path_b
        self.options = options
        self.pages_a = raster.pdf_info(path_a)[0]
        self.pages_b = raster.pdf_info(path_b)[0]
        self.count = max(self.pages_a, self.pages_b)
        self.pages = [{"state": "pending"} for _ in range(self.count)]
        self.done = [threading.Event() for _ in range(self.count)]
        self.wanted: list[int] = []
        self.cv = threading.Condition()
        self.title = options["title"] or f"{path_a.stem} vs {path_b.stem}"
        threading.Thread(target=self._work, name=f"run-{run_id[:8]}",
                         daemon=True).start()

    def out_dir(self, page: int) -> Path:
        return self.dir / "out" / f"p{page}"

    # -- scheduling --------------------------------------------------------
    def request(self, page: int) -> None:
        """Move a page to the front of the queue."""
        with self.cv:
            if self.pages[page - 1]["state"] == "pending":
                self.wanted.append(page)
                self.cv.notify()

    def wait(self, page: int) -> bool:
        self.request(page)
        return self.done[page - 1].wait(PAGE_WAIT_SECONDS)

    def _next_page(self) -> int | None:
        with self.cv:
            while self.wanted:
                page = self.wanted.pop()
                if self.pages[page - 1]["state"] == "pending":
                    break
            else:
                page = next((i + 1 for i, p in enumerate(self.pages)
                             if p["state"] == "pending"), None)
            if page is not None:
                self.pages[page - 1] = {"state": "running"}
            return page

    def _work(self) -> None:
        while True:
            page = self._next_page()
            if page is None:
                return
            self.pages[page - 1] = self._compute(page)
            self.done[page - 1].set()

    # -- one page ----------------------------------------------------------
    def _compute(self, page: int) -> dict:
        if page > self.pages_a:
            return {"state": "only-b"}
        if page > self.pages_b:
            return {"state": "only-a"}
        args = argparse.Namespace(
            inputs=[self.path_a, self.path_b], out=self.out_dir(page), page=page,
            tile=pixdiff.DEFAULT_TILE, json_only=False, open=False,
            title=f"{self.title} — sheet {page}", **{
                k: v for k, v in self.options.items() if k != "title"},
        )
        try:
            with DIFF_LOCK, contextlib.redirect_stdout(io.StringIO()):
                diff_cli.run(args)
            result = json.loads((args.out / "diff.json").read_text(encoding="utf-8"))
        except Exception as exc:  # one bad sheet must not stop the set
            return {"state": "error", "error": str(exc) or exc.__class__.__name__}
        regions = [c for c in result["changes"] if c["location"]]
        return {
            "state": "done",
            "changes": len(regions),
            "high": sum(1 for c in regions if c["severity"] == "high"),
            "identical": any(c["kind"] == "metadata" and "byte-identical" in c["label"]
                             for c in result["changes"]),
        }

    def status(self) -> dict:
        return {
            "title": self.title,
            "a": self.path_a.name, "b": self.path_b.name,
            "pages_a": self.pages_a, "pages_b": self.pages_b,
            "count": self.count, "pages": self.pages,
        }

    def combined_summary(self) -> str:
        lines = [f"drawing-rev-diff set comparison: {self.title}",
                 f"A: {self.path_a.name} ({self.pages_a} pages)",
                 f"B: {self.path_b.name} ({self.pages_b} pages)", ""]
        for page, info in enumerate(self.pages, start=1):
            state = info["state"]
            if state == "done":
                summary = self.out_dir(page) / "summary.txt"
                lines.append(f"===== Sheet {page} =====")
                lines.append(summary.read_text(encoding="utf-8").rstrip())
            elif state == "only-a":
                lines.append(f"===== Sheet {page} =====\nonly in A (removed in B)")
            elif state == "only-b":
                lines.append(f"===== Sheet {page} =====\nonly in B (added in B)")
            elif state == "error":
                lines.append(f"===== Sheet {page} =====\nERROR: {info['error']}")
            else:
                lines.append(f"===== Sheet {page} =====\n(not processed yet)")
            lines.append("")
        return "\n".join(lines)


def start_run(fields: dict, files: dict) -> Run:
    for key, label in (("rev_a", "Rev A"), ("rev_b", "Rev B")):
        if key not in files:
            raise UploadError(f"{label}: choose a PDF file")
        if not files[key][1].lstrip()[:5].startswith(b"%PDF"):
            raise UploadError(f"{label}: {files[key][0]} is not a PDF")
    options = {
        "threshold": _number(fields, "threshold", pixdiff.DEFAULT_THRESHOLD, 1, 255),
        "dpi": _number(fields, "dpi", raster.DEFAULT_DIFF_DPI, 36, 300),
        "render_dpi": _number(fields, "render_dpi", raster.DEFAULT_RENDER_DPI, 50, 300),
        "title": fields.get("title") or None,
    }
    run_id = uuid.uuid4().hex
    paths = []
    for key, sub in (("rev_a", "a"), ("rev_b", "b")):
        filename, data = files[key]
        target = RUNS_ROOT / run_id / sub / _safe_name(filename, f"rev_{sub}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        paths.append(target)
    try:
        run = Run(run_id, paths[0], paths[1], options)
    except Exception as exc:
        shutil.rmtree(RUNS_ROOT / run_id, ignore_errors=True)
        raise UploadError(f"could not open the PDFs: {exc}") from None
    with RUNS_LOCK:
        RUNS[run_id] = run
    return run


# --------------------------------------------------------------------------
# HTML
# --------------------------------------------------------------------------

PAGE_STYLE = """
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, sans-serif; background: #f4f4f2;
         color: #22303d; }
  header { padding: 10px 20px; background: #22303d; color: #fff; }
  header h1 { font-size: 16px; margin: 0; }
  header p { font-size: 12px; margin: 2px 0 0; opacity: .75; }
  main { max-width: 880px; margin: 28px auto; padding: 0 16px; }
  .drops { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
  @media (max-width: 640px) { .drops { grid-template-columns: 1fr; } }
  .drop { position: relative; border: 2px dashed #b6bec4; border-radius: 10px;
          background: #fff; padding: 28px 16px; text-align: center;
          cursor: pointer; transition: border-color .15s, background .15s; }
  .drop:hover, .drop.over { border-color: #1f618d; background: #eef3f7; }
  .drop.filled { border-style: solid; }
  .drop.a.filled { border-color: #c0392b; }
  .drop.b.filled { border-color: #1f618d; }
  .drop input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
  .drop .tag { font-weight: 700; font-size: 15px; }
  .drop.a .tag { color: #c0392b; }
  .drop.b .tag { color: #1f618d; }
  .drop .hint { font-size: 12px; color: #6b7a86; margin-top: 6px; }
  .drop .file { font-size: 13px; margin-top: 10px; word-break: break-all;
                font-weight: 600; min-height: 1.2em; }
  .note { font-size: 12.5px; color: #4a5a68; margin-top: 14px; }
  details { margin-top: 18px; background: #fff; border: 1px solid #dde2e6;
            border-radius: 8px; padding: 10px 14px; font-size: 13px; }
  summary { cursor: pointer; font-weight: 600; }
  .opts { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
          gap: 12px; margin-top: 12px; }
  .opts label { display: flex; flex-direction: column; gap: 4px; font-size: 12px;
                color: #4a5a68; }
  .opts input { font: inherit; padding: 5px 8px; border: 1px solid #b6bec4;
                border-radius: 5px; }
  .actions { margin-top: 20px; display: flex; align-items: center; gap: 14px; }
  button { font: inherit; font-weight: 600; padding: 9px 22px; border: 0;
           border-radius: 6px; background: #1f618d; color: #fff; cursor: pointer; }
  button:disabled { opacity: .55; cursor: progress; }
  #status { font-size: 13px; color: #4a5a68; }
  .error { background: #fdecea; border: 1px solid #e6b0aa; color: #922b21;
           border-radius: 8px; padding: 10px 14px; margin-bottom: 18px;
           font-size: 13px; }
"""

UPLOAD_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Drawing Rev Diff</title>
<style>__STYLE__</style></head><body>
<header><h1>Drawing Rev Diff</h1>
<p>Upload two revisions of a drawing set to see what changed, sheet by sheet.</p></header>
<main>
__ERROR__
<form id="form" method="post" action="/compare" enctype="multipart/form-data">
  <div class="drops">
    <label class="drop a" id="drop-a">
      <input type="file" name="rev_a" accept="application/pdf,.pdf" required>
      <div class="tag">Rev A &mdash; previous set</div>
      <div class="hint">Drop a PDF here or click to choose</div>
      <div class="file"></div>
    </label>
    <label class="drop b" id="drop-b">
      <input type="file" name="rev_b" accept="application/pdf,.pdf" required>
      <div class="tag">Rev B &mdash; new set</div>
      <div class="hint">Drop a PDF here or click to choose</div>
      <div class="file"></div>
    </label>
  </div>
  <p class="note">Every page is compared against the same page number in the
    other set, so both PDFs should have their sheets in the same order.</p>
  <details>
    <summary>Options</summary>
    <div class="opts">
      <label>Threshold (raise for noisy scans)
        <input type="number" name="threshold" min="1" max="255" step="1"
               value="__THRESHOLD__"></label>
      <label>Diff DPI (lower = faster)
        <input type="number" name="dpi" min="36" max="300" value="__DPI__"></label>
      <label>Viewer DPI (lower = faster)
        <input type="number" name="render_dpi" min="50" max="300"
               value="__RENDER_DPI__"></label>
      <label>Title (optional)
        <input type="text" name="title" maxlength="120"></label>
    </div>
  </details>
  <div class="actions">
    <button type="submit" id="go">Compare</button>
    <span id="status"></span>
  </div>
</form>
</main>
<script>
"use strict";
document.querySelectorAll(".drop").forEach(function (drop) {
  var input = drop.querySelector("input");
  var label = drop.querySelector(".file");
  function show() {
    var f = input.files[0];
    label.textContent = f ? f.name : "";
    drop.classList.toggle("filled", !!f);
  }
  input.addEventListener("change", show);
  ["dragenter", "dragover"].forEach(function (ev) {
    drop.addEventListener(ev, function () { drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    drop.addEventListener(ev, function () { drop.classList.remove("over"); });
  });
  show();
});
document.getElementById("form").addEventListener("submit", function () {
  var go = document.getElementById("go");
  go.disabled = true;
  go.textContent = "Uploading…";
  document.getElementById("status").textContent =
    "Uploading both sets — large sets take a moment.";
});
window.addEventListener("pageshow", function () {
  var go = document.getElementById("go");
  go.disabled = false; go.textContent = "Compare";
  document.getElementById("status").textContent = "";
});
</script></body></html>
"""

SET_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ — drawing rev diff</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; }
  body { font-family: system-ui, sans-serif; display: flex; flex-direction: column;
         background: #f4f4f2; color: #22303d; }
  #nav { background: #22303d; color: #fff; padding: 6px 14px 4px;
         display: flex; flex-direction: column; gap: 5px; }
  .line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
          font-size: 12.5px; }
  .line h1 { font-size: 14px; margin: 0; margin-right: 6px; }
  .line a { color: #fff; }
  .line .spacer { margin-left: auto; display: flex; gap: 12px; }
  #nav button { font: inherit; font-weight: 600; padding: 3px 12px;
                border: 1px solid #5b6d7c; border-radius: 4px; background: #33475a;
                color: #fff; cursor: pointer; }
  #nav button:hover:not(:disabled) { background: #3f5970; }
  #nav button:disabled { opacity: .4; cursor: default; }
  #slider { flex: 1; min-width: 160px; accent-color: #f0b429; }
  #pageLabel { font-variant-numeric: tabular-nums; min-width: 110px;
               text-align: center; font-weight: 600; }
  #pageInfo { opacity: .85; }
  #strip { display: flex; gap: 1px; height: 12px; }
  #strip div { flex: 1; min-width: 2px; border-radius: 2px; cursor: pointer;
               background: #4b5d6c; }
  #strip div.running { background: #8aa1b3; animation: blink 1s infinite; }
  #strip div.done { background: #5e8f6a; }
  #strip div.chg { background: #d68a1a; }
  #strip div.hi { background: #e2533f; }
  #strip div.only { background: #9b6bc9; }
  #strip div.error { background: #111; }
  #strip div.cur { outline: 2px solid #f0b429; outline-offset: 1px; }
  @keyframes blink { 50% { opacity: .45; } }
  .legend { font-size: 11px; opacity: .8; display: flex; gap: 10px; flex-wrap: wrap; }
  .legend i { display: inline-block; width: 9px; height: 9px; border-radius: 2px;
              margin-right: 3px; vertical-align: -1px; }
  #stage { flex: 1; position: relative; min-height: 0; }
  #frame { position: absolute; inset: 0; width: 100%; height: 100%; border: 0;
           background: #d9d9d4; }
  #loading { position: absolute; inset: 0; display: none; align-items: center;
             justify-content: center; background: rgba(244,244,242,.85);
             font-size: 14px; color: #22303d; z-index: 2; }
  #loading.on { display: flex; }
</style></head><body>
<div id="nav">
  <div class="line">
    <h1>__TITLE__</h1>
    <span id="pageInfo"></span>
    <span class="spacer">
      <a href="/">&larr; New comparison</a>
      <a id="jsonLink" href="#" download>diff.json (sheet)</a>
      <a href="summary.txt" download>summary.txt (all sheets)</a>
    </span>
  </div>
  <div class="line">
    <button id="prev" title="Previous sheet (←)">&#9664; Prev</button>
    <input type="range" id="slider" min="1" max="__COUNT__" value="1">
    <button id="next" title="Next sheet (→)">Next &#9654;</button>
    <span id="pageLabel"></span>
    <button id="prevChg" title="Previous sheet with changes">&#9664;&#9664; changed</button>
    <button id="nextChg" title="Next sheet with changes">changed &#9654;&#9654;</button>
  </div>
  <div id="strip"></div>
  <div class="line legend">
    <span><i style="background:#e2533f"></i>high-severity changes</span>
    <span><i style="background:#d68a1a"></i>changes</span>
    <span><i style="background:#5e8f6a"></i>no changes</span>
    <span><i style="background:#9b6bc9"></i>only in one set</span>
    <span><i style="background:#4b5d6c"></i>not processed yet</span>
    <span id="progress" style="margin-left:auto"></span>
  </div>
</div>
<div id="stage">
  <iframe id="frame" title="sheet viewer"></iframe>
  <div id="loading"></div>
</div>
<script>
"use strict";
var COUNT = __COUNT__;
var current = __START__;
var status = null;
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
  var s = status && status.pages[p - 1];
  return !!s && ((s.state === "done" && s.changes > 0) ||
                 s.state === "only-a" || s.state === "only-b");
}

function describe(p) {
  var s = status && status.pages[p - 1];
  if (!s) return "";
  switch (s.state) {
    case "done":
      if (s.identical) return "identical";
      return s.changes ? s.changes + " changed region(s)" +
        (s.high ? ", " + s.high + " high" : "") : "no changes";
    case "only-a": return "only in A (removed in B)";
    case "only-b": return "only in B (added in B)";
    case "error": return "error: " + s.error;
    case "running": return "processing…";
    default: return "queued";
  }
}

function paintStrip() {
  if (!status) return;
  var done = 0;
  Array.prototype.forEach.call(strip.children, function (cell, idx) {
    var s = status.pages[idx], cls = "";
    if (s.state === "running") cls = "running";
    else if (s.state === "done") cls = s.high ? "hi" : (s.changes ? "chg" : "done");
    else if (s.state === "only-a" || s.state === "only-b") cls = "only";
    else if (s.state === "error") cls = "error";
    if (s.state !== "pending" && s.state !== "running") done++;
    if (idx + 1 === current) cls += " cur";
    cell.className = cls;
    cell.title = "Sheet " + (idx + 1) + " — " + describe(idx + 1);
  });
  document.getElementById("progress").textContent = done < COUNT
    ? "Processed " + done + " / " + COUNT + " sheets…"
    : "All " + COUNT + " sheets processed";
  document.getElementById("pageInfo").textContent =
    status.a + " (" + status.pages_a + " p) vs " + status.b +
    " (" + status.pages_b + " p) · sheet " + current + ": " + describe(current);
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
      status = s; paintStrip();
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
  slider.value = p;
  document.getElementById("pageLabel").textContent = "Sheet " + p + " of " + COUNT;
  document.getElementById("prev").disabled = p <= 1;
  document.getElementById("next").disabled = p >= COUNT;
  document.getElementById("jsonLink").href = "p/" + p + "/diff.json";
  history.replaceState(null, "", "?p=" + p);
  loading.textContent = "Loading sheet " + p + "…";
  loading.classList.add("on");
  frame.src = "p/" + p;
  paintStrip();
}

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
  document.getElementById("pageLabel").textContent =
    "Sheet " + slider.value + " of " + COUNT;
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

go(current);
refresh();
</script></body></html>
"""

NOTICE_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
  body { margin: 0; height: 100vh; display: flex; align-items: center;
         justify-content: center; font-family: system-ui, sans-serif;
         background: #d9d9d4; color: #22303d; }
  div { background: #fff; padding: 22px 30px; border-radius: 10px;
        max-width: 560px; text-align: center; font-size: 14px;
        box-shadow: 0 2px 10px rgba(0,0,0,.08); }
  h2 { margin: 0 0 8px; font-size: 17px; }
</style></head><body><div><h2>__HEAD__</h2>__BODY__</div>__NAV__</body></html>
"""

# Forward arrow keys from the per-sheet viewer to the set page.
NAV_FORWARD = """<script>
document.addEventListener("keydown", function (e) {
  if ((e.key === "ArrowLeft" || e.key === "ArrowRight") &&
      !(e.target && e.target.type === "range") && window.parent !== window) {
    e.preventDefault();
    window.parent.postMessage({ revdiffNav: e.key }, location.origin);
  }
});
</script>"""


def upload_page(error: str = "") -> bytes:
    block = f'<div class="error">{html.escape(error)}</div>' if error else ""
    page = (
        UPLOAD_TEMPLATE
        .replace("__STYLE__", PAGE_STYLE)
        .replace("__ERROR__", block)
        .replace("__THRESHOLD__", f"{pixdiff.DEFAULT_THRESHOLD:g}")
        .replace("__DPI__", f"{raster.DEFAULT_DIFF_DPI:g}")
        .replace("__RENDER_DPI__", f"{raster.DEFAULT_RENDER_DPI:g}")
    )
    return page.encode("utf-8")


def set_page(run: Run, start: int) -> bytes:
    page = (
        SET_TEMPLATE
        .replace("__TITLE__", html.escape(run.title))
        .replace("__COUNT__", str(run.count))
        .replace("__START__", str(start))
    )
    return page.encode("utf-8")


def notice_page(head: str, body: str) -> bytes:
    return (NOTICE_TEMPLATE
            .replace("__HEAD__", html.escape(head))
            .replace("__BODY__", html.escape(body))
            .replace("__NAV__", NAV_FORWARD)).encode("utf-8")


def sheet_page(run: Run, page: int) -> bytes:
    if not run.wait(page):
        return notice_page("Still processing",
                           f"Sheet {page} is taking unusually long. Try again shortly.")
    info = run.pages[page - 1]
    state = info["state"]
    if state == "only-a":
        return notice_page(f"Sheet {page} is only in Rev A",
                           f"{run.path_a.name} has {run.pages_a} pages; "
                           f"{run.path_b.name} has {run.pages_b}. "
                           "This sheet was removed (or the sets are not in the same order).")
    if state == "only-b":
        return notice_page(f"Sheet {page} is only in Rev B",
                           f"{run.path_b.name} has {run.pages_b} pages; "
                           f"{run.path_a.name} has {run.pages_a}. "
                           "This sheet was added (or the sets are not in the same order).")
    if state == "error":
        return notice_page(f"Sheet {page} could not be compared", info["error"])
    text = (run.out_dir(page) / "diff.html").read_text(encoding="utf-8")
    return text.replace("</body>", NAV_FORWARD + "</body>", 1).encode("utf-8")


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "revdiff-serve"

    def _send(self, status: int, body: bytes, content_type: str,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _html(self, body: bytes, status: int = HTTPStatus.OK) -> None:
        self._send(status, body, "text/html; charset=utf-8")

    def _not_found(self) -> None:
        self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        if url.path in ("/", "/index.html"):
            return self._html(upload_page())
        parts = url.path.strip("/").split("/")
        if len(parts) < 2 or parts[0] != "result" or not RUN_ID_RE.match(parts[1]):
            return self._not_found()
        with RUNS_LOCK:
            run = RUNS.get(parts[1])
        if run is None:
            return self._html(upload_page("That comparison is no longer available "
                                          "(results are cleared when the server "
                                          "restarts)."), HTTPStatus.NOT_FOUND)
        rest = parts[2:]
        if rest in ([], [""]):
            if not url.path.endswith("/"):  # keep relative links working
                return self._send(HTTPStatus.MOVED_PERMANENTLY, b"", "text/plain",
                                  {"Location": url.path + "/"})
            try:
                start = int(parse_qs(url.query).get("p", ["1"])[0])
            except ValueError:
                start = 1
            return self._html(set_page(run, max(1, min(run.count, start))))
        if rest == ["status.json"]:
            return self._send(HTTPStatus.OK, json.dumps(run.status()).encode(),
                              "application/json")
        if rest == ["summary.txt"]:
            return self._send(HTTPStatus.OK, run.combined_summary().encode("utf-8"),
                              "text/plain; charset=utf-8")
        if len(rest) in (2, 3) and rest[0] == "p" and rest[1].isdigit():
            page = int(rest[1])
            if not 1 <= page <= run.count:
                return self._not_found()
            if len(rest) == 2:
                return self._html(sheet_page(run, page))
            if rest[2] == "diff.json":
                run.wait(page)
                target = run.out_dir(page) / "diff.json"
                if target.is_file():
                    return self._send(HTTPStatus.OK, target.read_bytes(),
                                      "application/json; charset=utf-8")
        return self._not_found()

    do_HEAD = do_GET

    def do_POST(self) -> None:  # noqa: N802
        if urlsplit(self.path).path != "/compare":
            return self._not_found()
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return self._html(upload_page("Empty upload."), HTTPStatus.BAD_REQUEST)
        if length > MAX_UPLOAD_BYTES:
            self.close_connection = True
            limit = MAX_UPLOAD_BYTES // (1024 * 1024)
            return self._html(upload_page(f"Upload too large (limit {limit} MB)."),
                              HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        body = self.rfile.read(length)
        try:
            fields, files = parse_form(self.headers.get("Content-Type", ""), body)
            run = start_run(fields, files)
        except (UploadError, RevDiffError) as exc:
            return self._html(upload_page(str(exc)), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.log_error("upload failed: %r", exc)
            return self._html(upload_page(f"Upload failed: {exc}"),
                              HTTPStatus.INTERNAL_SERVER_ERROR)
        self._send(HTTPStatus.SEE_OTHER, b"", "text/plain",
                   {"Location": f"/result/{run.id}/"})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true",
                        help="open the upload page in the default browser")
    args = parser.parse_args(argv)

    try:
        raster._fitz()
    except RevDiffError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    # Exit cleanly on SIGTERM too, so atexit removes the temporary runs dir.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    httpd.daemon_threads = True
    url = f"http://127.0.0.1:{args.port}/"
    print(f"drawing-rev-diff UI on {url}  (Ctrl+C to stop)", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
