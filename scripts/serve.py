"""Local web UI: upload two drawing sets in the browser and page through the diff.

Usage:
    python serve.py                 # http://127.0.0.1:8765
    python serve.py --port 9000 --open

Serves an upload page with two drop zones (rev A = older set, rev B = newer
set). Sheets are paired by the sheet number read from each title block
(``revdiff.sheets``), so added, removed and moved sheets do not throw the rest
of the set out of step; page order is the fallback. Each pair goes through the
same pipeline as ``diff.py``. The result page shows one sheet at a time in
the overlay viewer, with previous/next buttons, a slider, a clickable sheet
strip coloured by how much changed, arrow-key navigation, and a Swap A/B
button for sets uploaded the wrong way round.

Pages are processed in the background, in order; jumping to a page that is
not ready yet moves it to the front of the queue. Each run lives in a
temporary directory removed when the server stops. Binds to localhost only.
Standard library + pymupdf.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import html
import base64
import io
import json
import mmap
import os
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

from revdiff import RevDiffError, pixdiff, raster, sheets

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


def parse_upload(content_type: str, rfile, length: int,
                 spool_dir: Path) -> tuple[dict, dict]:
    """Stream a multipart/form-data body to disk and split it into parts.

    Returns ({field: str}, {field: (filename, path_on_disk)}). Uploads are
    drawing sets of 100+ MB, so nothing is held in memory: the body is
    spooled to a file in 1 MB chunks and the parts are located with mmap.
    """
    match = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', content_type, re.I)
    if not content_type.lower().startswith("multipart/form-data") or not match:
        raise UploadError("expected a multipart/form-data upload")
    delim = b"--" + (match.group(1) or match.group(2)).encode("latin-1")
    spool_dir.mkdir(parents=True, exist_ok=True)
    spool = spool_dir / f"{uuid.uuid4().hex}.upload"
    fields: dict = {}
    files: dict = {}
    try:
        with spool.open("wb") as fh:
            remaining = length
            while remaining:
                chunk = rfile.read(min(1 << 20, remaining))
                if not chunk:
                    raise UploadError("the upload was interrupted")
                fh.write(chunk)
                remaining -= len(chunk)
        with spool.open("rb") as fh, \
                mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            pos = mm.find(delim)
            if pos < 0:
                raise UploadError("malformed upload")
            while True:
                pos += len(delim)
                if mm[pos:pos + 2] == b"--":  # closing delimiter
                    break
                if mm[pos:pos + 2] == b"\r\n":
                    pos += 2
                head_end = mm.find(b"\r\n\r\n", pos)
                if head_end < 0:
                    raise UploadError("malformed upload")
                headers = mm[pos:head_end].decode("utf-8", "replace")
                start = head_end + 4
                stop = mm.find(b"\r\n" + delim, start)
                if stop < 0:
                    raise UploadError("malformed upload (truncated)")
                name = re.search(r'\bname="([^"]*)"', headers)
                filename = re.search(r'\bfilename="([^"]*)"', headers)
                if name and filename:
                    if stop > start:
                        part = spool_dir / f"{uuid.uuid4().hex}.part"
                        with part.open("wb") as out:
                            for off in range(start, stop, 1 << 22):
                                out.write(mm[off:min(off + (1 << 22), stop)])
                        files[name.group(1)] = (filename.group(1), part)
                elif name:
                    fields[name.group(1)] = mm[start:stop].decode(
                        "utf-8", "replace").strip()
                pos = stop + 2
    except Exception:
        for _, part in files.values():
            part.unlink(missing_ok=True)
        raise
    finally:
        spool.unlink(missing_ok=True)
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

def _pdf_date(path: Path) -> str:
    """Best-effort PDF modification/creation date as YYYYMMDDHHmmSS ('' if none)."""
    fitz = raster._fitz()
    with fitz.open(str(path)) as doc:
        meta = doc.metadata or {}
    for key in ("modDate", "creationDate"):
        digits = re.sub(r"\D", "", (meta.get(key) or ""))[:14]
        if len(digits) >= 8:
            return digits
    return ""


class Run:
    def __init__(self, run_id: str, path_a: Path, path_b: Path, options: dict):
        self.id = run_id
        self.dir = RUNS_ROOT / run_id
        self.path_a, self.path_b = path_a, path_b
        self.options = options
        self.title = options["title"] or f"{path_a.stem} vs {path_b.stem}"
        # Reading every title block takes ~10-20 s on a large set: do it in
        # the background and show a "preparing" page meanwhile.
        self.ready = threading.Event()
        self.prep_error: str | None = None
        threading.Thread(target=self._prepare, name=f"run-{run_id[:8]}",
                         daemon=True).start()

    def _prepare(self) -> None:
        try:
            self._plan()
        except Exception as exc:
            self.prep_error = f"could not read the PDFs: {exc}"
            self.ready.set()
            return
        self.ready.set()
        self._work()

    def _plan(self) -> None:
        path_a, path_b, options = self.path_a, self.path_b, self.options
        plan = sheets.plan_pairs(path_a, path_b, options["match"])
        self.method = plan["method"]
        self.items = plan["items"]
        self.warnings = list(plan["warnings"])
        self.pages_a, self.pages_b = plan["pages_a"], plan["pages_b"]
        self.nums_a, self.nums_b = plan["nums_a"], plan["nums_b"]
        self.custom_lock = threading.Lock()
        date_a, date_b = _pdf_date(path_a), _pdf_date(path_b)
        if date_a and date_b and date_a[:8] > date_b[:8]:
            self.warnings.insert(0, "Rev A looks newer than Rev B (PDF dates "
                                    f"{date_a[:8]} vs {date_b[:8]}) \u2014 if so, "
                                    "use Swap A/B so red = old and blue = new")
        self.count = len(self.items)
        self.pages = [{"state": "pending"} for _ in range(self.count)]
        self.done = [threading.Event() for _ in range(self.count)]
        self.wanted: list[int] = []
        self.cv = threading.Condition()

    def out_dir(self, page: int) -> Path:
        return self.dir / "out" / f"p{page}"

    def label(self, page: int) -> str:
        item = self.items[page - 1]
        return item["sheet"] or f"sheet {page} (no number)"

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

    # -- one pair ----------------------------------------------------------
    def _render_single(self, path: Path, page_no: int, out: Path) -> None:
        """Preview of a sheet that exists in one set only."""
        with DIFF_LOCK:
            png = raster.render_page(path, page_no, 110, gray=False)["png"]
        out.mkdir(parents=True, exist_ok=True)
        (out / "sheet.png").write_bytes(png)

    def _compute(self, page: int) -> dict:
        item = self.items[page - 1]
        out = self.out_dir(page)
        try:
            if item["b"] is None:
                self._render_single(self.path_a, item["a"], out)
                return {"state": "only-a"}
            if item["a"] is None:
                self._render_single(self.path_b, item["b"], out)
                return {"state": "only-b"}
            args = argparse.Namespace(
                inputs=[self.path_a, self.path_b], out=out,
                page=item["a"], page_b=item["b"], set_mode=True,
                tile=pixdiff.DEFAULT_TILE, json_only=False, open=False,
                title=f"{self.title} \u2014 {self.label(page)}",
                threshold=self.options["threshold"], dpi=self.options["dpi"],
                render_dpi=self.options["render_dpi"],
            )
            with DIFF_LOCK, contextlib.redirect_stdout(io.StringIO()):
                diff_cli.run(args)
            result = json.loads((out / "diff.json").read_text(encoding="utf-8"))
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

    def custom(self, page_a: int, page_b: int) -> Path:
        """Diff any page of A against any page of B (cached). Returns its out dir."""
        out = self.dir / "custom" / f"a{page_a}_b{page_b}"
        with self.custom_lock:
            if not (out / "diff.html").is_file():
                name_a = self.nums_a[page_a - 1] or f"p{page_a}"
                name_b = self.nums_b[page_b - 1] or f"p{page_b}"
                args = argparse.Namespace(
                    inputs=[self.path_a, self.path_b], out=out,
                    page=page_a, page_b=page_b, set_mode=True,
                    tile=pixdiff.DEFAULT_TILE, json_only=False, open=False,
                    title=f"{self.title} \u2014 A {name_a} vs B {name_b}",
                    threshold=self.options["threshold"], dpi=self.options["dpi"],
                    render_dpi=self.options["render_dpi"],
                )
                with DIFF_LOCK, contextlib.redirect_stdout(io.StringIO()):
                    diff_cli.run(args)
        return out

    def status(self) -> dict:
        return {
            "title": self.title,
            "a": self.path_a.name, "b": self.path_b.name,
            "pages_a": self.pages_a, "pages_b": self.pages_b,
            "method": self.method, "warnings": self.warnings,
            "count": self.count, "items": self.items, "pages": self.pages,
            "nums_a": self.nums_a, "nums_b": self.nums_b,
        }

    def combined_summary(self) -> str:
        lines = [f"drawing-rev-diff set comparison: {self.title}",
                 f"A: {self.path_a.name} ({self.pages_a} pages)",
                 f"B: {self.path_b.name} ({self.pages_b} pages)",
                 f"Sheets paired by: {self.method}"]
        lines += [f"NOTE: {w}" for w in self.warnings]
        lines.append("")
        for page, (item, info) in enumerate(zip(self.items, self.pages), start=1):
            where = f"A p{item['a'] or '-'} / B p{item['b'] or '-'}"
            head = f"===== {self.label(page)}  ({where}, paired by {item['how']}) ====="
            state = info["state"]
            lines.append(head)
            if state == "done":
                summary = self.out_dir(page) / "summary.txt"
                lines.append(summary.read_text(encoding="utf-8").rstrip())
            elif state == "only-a":
                lines.append("REMOVED: only in A")
            elif state == "only-b":
                lines.append("ADDED: only in B")
            elif state == "error":
                lines.append(f"ERROR: {info['error']}")
            else:
                lines.append("(not processed yet)")
            lines.append("")
        return "\n".join(lines)


def start_run(fields: dict, files: dict) -> Run:
    """files: {field: (filename, path_on_disk)} from parse_upload."""
    for key, label in (("rev_a", "Rev A"), ("rev_b", "Rev B")):
        if key not in files:
            raise UploadError(f"{label}: choose a PDF file")
        with files[key][1].open("rb") as fh:
            if not fh.read(1024).lstrip().startswith(b"%PDF"):
                raise UploadError(f"{label}: {files[key][0]} is not a PDF")
    options = {
        "threshold": _number(fields, "threshold", pixdiff.DEFAULT_THRESHOLD, 1, 255),
        "dpi": _number(fields, "dpi", raster.DEFAULT_DIFF_DPI, 36, 300),
        "render_dpi": _number(fields, "render_dpi", raster.DEFAULT_RENDER_DPI, 50, 300),
        "title": fields.get("title") or None,
        "match": "order" if fields.get("match") == "order" else "auto",
    }
    run_id = uuid.uuid4().hex
    paths = []
    for key, sub in (("rev_a", "a"), ("rev_b", "b")):
        filename, part = files[key]
        target = RUNS_ROOT / run_id / sub / _safe_name(filename, f"rev_{sub}")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, target)
        paths.append(target)
    return _launch(run_id, paths[0], paths[1], options)


def _launch(run_id: str, path_a: Path, path_b: Path, options: dict) -> Run:
    try:
        run = Run(run_id, path_a, path_b, options)
    except Exception as exc:
        shutil.rmtree(RUNS_ROOT / run_id, ignore_errors=True)
        raise UploadError(f"could not open the PDFs: {exc}") from None
    with RUNS_LOCK:
        RUNS[run_id] = run
    return run


def swap_run(run: Run) -> Run:
    """New run with the same two files, A and B exchanged."""
    run_id = uuid.uuid4().hex
    paths = []
    for src, sub in ((run.path_b, "a"), (run.path_a, "b")):
        target = RUNS_ROOT / run_id / sub / src.name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src, target)
        except OSError:
            shutil.copy2(src, target)
        paths.append(target)
    options = dict(run.options)  # a custom title stays; the default is rebuilt
    return _launch(run_id, paths[0], paths[1], options)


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
  #bar { height: 6px; background: #dde2e6; border-radius: 3px; margin-top: 12px;
         overflow: hidden; display: none; }
  #bar.on { display: block; }
  #bar div { height: 100%; width: 0; background: #1f618d; transition: width .2s; }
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
  <p class="note">Sheets are paired by the sheet number in each title block
    (A-101, E-110&hellip;), so added, removed or reordered sheets are handled.
    Put the <b>older</b> set in Rev A and the <b>newer</b> set in Rev B.</p>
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
      <label>Match sheets by
        <select name="match" style="font:inherit;padding:5px 8px;border:1px solid #b6bec4;border-radius:5px">
          <option value="auto" selected>Sheet number (recommended)</option>
          <option value="order">Page order</option>
        </select></label>
      <label>Title (optional)
        <input type="text" name="title" maxlength="120"></label>
    </div>
  </details>
  <div class="actions">
    <button type="submit" id="go">Compare</button>
    <span id="status"></span>
  </div>
  <div id="bar"><div></div></div>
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
var form = document.getElementById("form");
form.addEventListener("submit", function (e) {
  var go = document.getElementById("go");
  var msg = document.getElementById("status");
  var bar = document.getElementById("bar");
  go.disabled = true;
  go.textContent = "Uploading\u2026";
  msg.textContent = "Uploading both sets\u2026";
  if (!window.XMLHttpRequest || !window.FormData) return;  /* plain form post */
  e.preventDefault();
  function mb(n) { return (n / 1048576).toFixed(0); }
  var xhr = new XMLHttpRequest();
  xhr.open("POST", form.getAttribute("action"));
  bar.classList.add("on");
  xhr.upload.onprogress = function (ev) {
    if (!ev.lengthComputable) return;
    var pct = Math.round(ev.loaded * 100 / ev.total);
    bar.firstElementChild.style.width = pct + "%";
    msg.textContent = "Uploading\u2026 " + pct + "% (" + mb(ev.loaded) + " of " +
      mb(ev.total) + " MB)";
  };
  xhr.upload.onload = function () {
    bar.firstElementChild.style.width = "100%";
    msg.textContent = "Upload complete \u2014 opening the comparison\u2026";
  };
  xhr.onload = function () {
    if (xhr.status === 200 && xhr.responseURL &&
        xhr.responseURL.indexOf("/result/") >= 0) {
      window.location.href = xhr.responseURL;
    } else {  /* validation error: show the server's page with its message */
      document.open(); document.write(xhr.responseText); document.close();
    }
  };
  xhr.onerror = function () {
    go.disabled = false; go.textContent = "Compare"; bar.classList.remove("on");
    msg.textContent = "Upload failed \u2014 is the Plans Overlay server still running?";
  };
  xhr.send(new FormData(form));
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
  #nav button.active { background: #f0b429; color: #22303d; border-color: #f0b429; }
  #slider { flex: 1; min-width: 160px; accent-color: #f0b429; }
  #pageLabel { font-variant-numeric: tabular-nums; min-width: 190px;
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
  #warn { font-size: 12px; background: #5a4a14; color: #ffe8a3; border-radius: 4px;
          padding: 3px 8px; display: none; }
  #warn.on { display: block; }
  #swapForm { display: inline; margin: 0; }
  #pick { display: none; }
  #pick.on { display: flex; }
  #pick .sa { color: #ff8a7a; font-weight: 700; }
  #pick .sb { color: #8cc4f0; font-weight: 700; }
  #pick input { font: inherit; width: 110px; padding: 2px 6px; border-radius: 4px;
                border: 1px solid #5b6d7c; background: #1b2631; color: #fff; }
  #pick select { font: inherit; max-width: 230px; padding: 2px 4px; border-radius: 4px;
                 border: 1px solid #5b6d7c; background: #1b2631; color: #fff; }
  #modeTag { display: none; background: #f0b429; color: #22303d; font-weight: 700;
             border-radius: 4px; padding: 1px 8px; }
  #modeTag.on { display: inline; }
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
      <form id="swapForm" method="post" action="swap">
        <button type="submit" title="Re-run with Rev A and Rev B exchanged">&#8644; Swap A/B</button>
      </form>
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
    <button id="pickToggle" title="Choose any sheet of A and any sheet of B to overlay">&#128269; Pick sheets</button>
    <span id="modeTag">MANUAL PAIR</span>
  </div>
  <div class="line" id="pick">
    <span class="sa">A</span>
    <input id="fa" type="search" placeholder="filter A&hellip;" autocomplete="off">
    <select id="sa" title="Sheet from Rev A"></select>
    <span>vs</span>
    <span class="sb">B</span>
    <input id="fb" type="search" placeholder="filter B&hellip;" autocomplete="off">
    <select id="sb" title="Sheet from Rev B"></select>
    <button id="pickGo">Overlay</button>
    <button id="pickBack" title="Return to the automatically matched sheets">Back to matched</button>
  </div>
  <div id="warn"></div>
  <div id="strip"></div>
  <div class="line legend">
    <span><i style="background:#e2533f"></i>high-severity changes</span>
    <span><i style="background:#d68a1a"></i>changes</span>
    <span><i style="background:#5e8f6a"></i>no changes</span>
    <span><i style="background:#9b6bc9"></i>sheet added / removed</span>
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
var INIT_MANUAL = __INIT_MANUAL__;
var runStatus = null;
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
    cell.title = sheetName(idx + 1) + " \u2014 " + describe(idx + 1);
  });
  document.getElementById("progress").textContent = done < COUNT
    ? "Processed " + done + " / " + COUNT + " sheets…"
    : "All " + COUNT + " sheets processed";
  buildPickers();
  if (manual) return;
  var it = runStatus.items[current - 1];
  var how = { number: "by sheet number", moved: "by sheet number (moved)",
              order: "by position", position: "by position \u2014 number unreadable, check it",
              added: "", removed: "" }[it.how];
  document.getElementById("pageInfo").textContent =
    "A p" + (it.a || "\u2013") + " \u2194 B p" + (it.b || "\u2013") +
    (how ? " \u00b7 paired " + how : "") + " \u00b7 " + describe(current);
  document.getElementById("pageLabel").textContent =
    sheetName(current) + " \u00b7 " + current + " of " + COUNT;
  var warn = document.getElementById("warn");
  var notes = runStatus.warnings.slice();
  if (runStatus.method === "order") notes.unshift("Sheets paired by page order.");
  warn.textContent = notes.length ? "\u26a0 " + notes.join("  \u00b7  ") : "";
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

var manual = null;  /* {a, b} while a hand-picked pair is shown */

function go(p) {
  p = Math.max(1, Math.min(COUNT, p));
  current = p;
  manual = null;
  document.getElementById("modeTag").classList.remove("on");
  syncPickers();
  slider.value = p;
  document.getElementById("pageLabel").textContent =
    (runStatus ? sheetName(p) + " \u00b7 " : "Sheet ") + p + " of " + COUNT;
  document.getElementById("prev").disabled = p <= 1;
  document.getElementById("next").disabled = p >= COUNT;
  document.getElementById("jsonLink").href = "p/" + p + "/diff.json";
  history.replaceState(null, "", "?p=" + p);
  loading.textContent = "Loading " + (runStatus ? sheetName(p) : "sheet " + p) + "\u2026";
  loading.classList.add("on");
  frame.src = "p/" + p;
  paintStrip();
}

/* ---- manual pair picker ---- */
var pickersBuilt = false;
function optionLabel(page, num) {
  return "p" + page + " \u00b7 " + (num || "(no number)");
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
    "Manual pair \u00b7 A p" + a + " \u2194 B p" + b +
    " \u00b7 use Prev/Next or Back to matched to return to the set";
  document.getElementById("jsonLink").href = "custom.json?a=" + a + "&b=" + b;
  history.replaceState(null, "", "?a=" + a + "&b=" + b);
  loading.textContent = "Overlaying A " + na + " on B " + nb + "\u2026";
  loading.classList.add("on");
  frame.src = "custom?a=" + a + "&b=" + b;
  Array.prototype.forEach.call(strip.children, function (c) { c.classList.remove("cur"); });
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
    (runStatus ? sheetName(v) + " \u00b7 " : "Sheet ") + v + " of " + COUNT;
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
  loading.textContent = "Re-running with A and B swapped\u2026";
  loading.classList.add("on");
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
  body.img { flex-direction: column; justify-content: flex-start; padding: 16px;
             gap: 14px; height: auto; min-height: 100vh; box-sizing: border-box; }
  img { max-width: 100%; background: #fff; box-shadow: 0 2px 10px rgba(0,0,0,.12); }
</style></head><body class="__CLS__"><div><h2>__HEAD__</h2>__BODY__</div>__IMG__
__NAV__</body></html>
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


def preparing_page(run: Run) -> bytes:
    body = (f"Reading the sheet numbers of {run.path_a.name} and "
            f"{run.path_b.name} to pair the sheets. Large sets take 10\u201330 "
            "seconds; this page opens the comparison by itself.")
    page = notice_page("Preparing the comparison\u2026", body)
    refresh = '<meta http-equiv="refresh" content="1">'
    return page.replace(b"<head>", b"<head>" + refresh.encode(), 1)


def set_page(run: Run, start: int, manual: tuple[int, int] | None = None) -> bytes:
    init = json.dumps({"a": manual[0], "b": manual[1]}) if manual else "null"
    page = (
        SET_TEMPLATE
        .replace("__TITLE__", html.escape(run.title))
        .replace("__COUNT__", str(run.count))
        .replace("__START__", str(start))
        .replace("__INIT_MANUAL__", init)
    )
    return page.encode("utf-8")


def notice_page(head: str, body: str, png: Path | None = None) -> bytes:
    img = ""
    if png is not None and png.is_file():
        data = base64.b64encode(png.read_bytes()).decode("ascii")
        img = f'<img alt="sheet preview" src="data:image/png;base64,{data}">'
    return (NOTICE_TEMPLATE
            .replace("__CLS__", "img" if img else "")
            .replace("__HEAD__", html.escape(head))
            .replace("__BODY__", html.escape(body))
            .replace("__IMG__", img)
            .replace("__NAV__", NAV_FORWARD)).encode("utf-8")


def sheet_page(run: Run, page: int) -> bytes:
    name = run.label(page)
    if not run.wait(page):
        return notice_page("Still processing",
                           f"{name} is taking unusually long. Try again shortly.")
    item, info = run.items[page - 1], run.pages[page - 1]
    state = info["state"]
    preview = run.out_dir(page) / "sheet.png"
    if state == "only-a":
        return notice_page(f"{name} was removed in Rev B",
                           f"It is page {item['a']} of {run.path_a.name} and has no "
                           f"matching sheet in {run.path_b.name}.", preview)
    if state == "only-b":
        return notice_page(f"{name} was added in Rev B",
                           f"It is page {item['b']} of {run.path_b.name} and has no "
                           f"matching sheet in {run.path_a.name}.", preview)
    if state == "error":
        return notice_page(f"{name} could not be compared", info["error"])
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

    @staticmethod
    def _pair(run: Run, query: dict) -> tuple[int, int] | None:
        """(page_a, page_b) from ?a=&b= when both are valid pages."""
        try:
            a, b = int(query["a"][0]), int(query["b"][0])
        except (KeyError, ValueError, IndexError):
            return None
        if 1 <= a <= run.pages_a and 1 <= b <= run.pages_b:
            return a, b
        return None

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
        if rest in ([], [""]) and not url.path.endswith("/"):
            return self._send(HTTPStatus.MOVED_PERMANENTLY, b"", "text/plain",
                              {"Location": url.path + "/"})
        if not run.ready.is_set():
            if rest in ([], [""]):
                return self._html(preparing_page(run))
            return self._send(HTTPStatus.SERVICE_UNAVAILABLE, b"still preparing",
                              "text/plain", {"Retry-After": "1"})
        if run.prep_error:
            return self._html(upload_page(run.prep_error), HTTPStatus.BAD_REQUEST)
        if rest in ([], [""]):
            query = parse_qs(url.query)
            try:
                start = int(query.get("p", ["1"])[0])
            except ValueError:
                start = 1
            manual = self._pair(run, query)
            return self._html(set_page(run, max(1, min(run.count, start)), manual))
        if rest in (["custom"], ["custom.json"]):
            pair = self._pair(run, parse_qs(url.query))
            if pair is None:
                return self._send(HTTPStatus.BAD_REQUEST, b"a and b must be valid pages",
                                  "text/plain")
            try:
                out = run.custom(*pair)
            except Exception as exc:
                return self._html(notice_page("Could not overlay these sheets", str(exc)))
            if rest == ["custom.json"]:
                return self._send(HTTPStatus.OK, (out / "diff.json").read_bytes(),
                                  "application/json; charset=utf-8")
            text = (out / "diff.html").read_text(encoding="utf-8")
            return self._html(text.replace("</body>", NAV_FORWARD + "</body>", 1)
                              .encode("utf-8"))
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
        path = urlsplit(self.path).path
        parts = path.strip("/").split("/")
        if (len(parts) == 3 and parts[0] == "result" and parts[2] == "swap"
                and RUN_ID_RE.match(parts[1])):
            with RUNS_LOCK:
                run = RUNS.get(parts[1])
            if run is None:
                return self._not_found()
            try:
                new = swap_run(run)
            except UploadError as exc:
                return self._html(upload_page(str(exc)), HTTPStatus.BAD_REQUEST)
            return self._send(HTTPStatus.SEE_OTHER, b"", "text/plain",
                              {"Location": f"/result/{new.id}/"})
        if path != "/compare":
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
        files: dict = {}
        try:
            fields, files = parse_upload(self.headers.get("Content-Type", ""),
                                         self.rfile, length, RUNS_ROOT / "uploads")
            run = start_run(fields, files)
        except (UploadError, RevDiffError) as exc:
            for _, part in files.values():
                part.unlink(missing_ok=True)
            return self._html(upload_page(str(exc)), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            for _, part in files.values():
                part.unlink(missing_ok=True)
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
