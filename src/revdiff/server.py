"""Local web server: upload two drawing sets, page through the diff.

Usage:
    python scripts/serve.py                 # http://127.0.0.1:8765
    python scripts/serve.py --port 9000 --open

Route map (all under http://127.0.0.1:<port>):

    GET  /                      upload page (static/index.html)
    GET  /static/*              shared CSS/JS assets
    POST /compare               multipart upload -> 303 to /result/{id}/
    GET  /result/{id}/          set viewer (static/result.html + status.json)
    GET  /result/{id}/status.json          per-sheet progress (polled)
    GET  /result/{id}/summary.txt          combined plain-text report
    GET  /result/{id}/p/{n}                sheet viewer page
    GET  /result/{id}/p/{n}/diff.json      revdiff/1 report for sheet n
    GET  /result/{id}/p/{n}/a.png|b.png    display rasters
    GET  /result/{id}/custom?a=&b=         manual pair viewer (cached)
    POST /result/{id}/swap                 re-run with A/B exchanged

Responsibilities: this module owns HTTP routing only. Upload parsing lives
in ``revdiff.upload``, run scheduling in ``revdiff.runs``, the comparison
pipeline in ``revdiff.compare``. Binds to localhost only.
Standard library + pymupdf.
"""

from __future__ import annotations

import argparse
import atexit
import html
import json
import shutil
import signal
import sys
import tempfile
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import RevDiffError, pixdiff, raster, runs, sheets, upload, viewer
from .upload import UploadError, safe_name

MAX_UPLOAD_BYTES = 600 * 1024 * 1024  # both sets together

STORE = runs.RunStore(Path(tempfile.mkdtemp(prefix="revdiff_runs_")))
atexit.register(shutil.rmtree, STORE.root, True)

CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
}


# --------------------------------------------------------------------------
# Small HTML pages (upload errors, preparing, single-sheet notices)
# --------------------------------------------------------------------------

def _page(body: str, title: str = "Plans Overlay") -> bytes:
    return (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>"
        f"<link rel='stylesheet' href='/static/base.css'>"
        f"<style>body{{height:100vh;display:flex;align-items:center;"
        f"justify-content:center;}}</style></head><body>{body}</body></html>"
    ).encode("utf-8")


def error_page(error: str) -> bytes:
    block = f'<div class="notice"><div class="error-box">' \
            f"{html.escape(error)}</div>" \
            f'<p><a href="/">← Try again</a></p></div>'
    return _page(block, "Plans Overlay — error")


def notice_page(head: str, body: str, img_url: str | None = None) -> bytes:
    """A full-page explanation; with an image the sheet fills the screen."""
    if img_url:
        block = (
            f'<div class="notice" style="max-width:none;width:100%;height:100%;'
            f'border-radius:0;display:flex;flex-direction:column;padding:16px">'
            f'<h2 style="margin:0 0 6px">{html.escape(head)}</h2>'
            f"<p style='color:#9aa8b8;font-size:13.5px;margin:0 0 10px'>"
            f"{html.escape(body)}</p>"
            f'<img alt="sheet" src="{img_url}" '
            f'style="flex:1;min-height:0;width:100%;object-fit:contain;'
            f'background:#fff;border-radius:8px"></div>'
        )
        # the notice layout centers a card; with the image we drop the centering
        page = _page(block, f"{head} — Plans Overlay")
        return page.replace(
            b"align-items:center;justify-content:center;",
            b"align-items:stretch;padding:0;", 1)
    block = (f'<div class="notice"><h2 style="margin:0 0 10px">'
             f"{html.escape(head)}</h2>"
             f"<p style='color:#9aa8b8;font-size:14px'>{html.escape(body)}"
             f"</p></div>")
    page = _page(block, f"{head} — Plans Overlay")
    refresh = b"<meta http-equiv='refresh' content='1'>"
    return page.replace(b"<head>", b"<head>" + refresh, 1)


def _nav_forward() -> str:
    """Forward arrow keys from this page to the enclosing set page."""
    return """<script>
document.addEventListener("keydown", function (e) {
  if ((e.key === "ArrowLeft" || e.key === "ArrowRight") &&
      !(e.target && e.target.type === "range") && window.parent !== window) {
    e.preventDefault();
    window.parent.postMessage({ revdiffNav: e.key }, location.origin);
  }
});
</script>"""


# --------------------------------------------------------------------------
# The upload page and the set page are static files with a few placeholders
# --------------------------------------------------------------------------

def render_upload_page(error: str = "") -> bytes:
    block = f'<div class="error-box">{html.escape(error)}</div>' if error else ""
    return (
        viewer.read_static("index.html")
        .replace("__ERROR__", block)
        .replace("__THRESHOLD__", f"{pixdiff.DEFAULT_THRESHOLD:g}")
        .replace("__DPI__", f"{raster.DEFAULT_DIFF_DPI:g}")
        .replace("__RENDER_DPI__", f"{raster.DEFAULT_RENDER_DPI:g}")
    ).encode("utf-8")


def render_set_page(run: runs.Run, start: int,
                    manual: tuple[int, int] | None = None) -> bytes:
    init = json.dumps({"a": manual[0], "b": manual[1]}) if manual else "null"
    return (
        viewer.read_static("result.html")
        .replace("__TITLE__", html.escape(run.title))
        .replace("__COUNT__", str(run.count))
        .replace("__START__", str(start))
        .replace("__INIT_MANUAL__", init)
    ).encode("utf-8")


def viewer_payload(run: runs.Run, out: Path, img_a: str,
                   img_b: str) -> dict:
    """The JSON the one-page viewer fetches for the sheet on screen."""
    result = json.loads((out / "diff.json").read_text(encoding="utf-8"))
    tiles = json.loads((out / "tiles.json").read_text(encoding="utf-8"))
    return {
        "result": result,
        "tiles": tiles,
        "wa": result["a"]["width"], "ha": result["a"]["height"],
        "wb": result["b"]["width"], "hb": result["b"]["height"],
        "img_a": img_a, "img_b": img_b,
    }


def render_sheet_page(run: runs.Run, page: int) -> bytes:
    """The viewer for one sheet; waits for it if still queued."""
    name = run.label(page)
    if not run.wait(page):
        return notice_page("Still processing",
                           f"{name} is taking unusually long. Try again shortly.")
    item, info = run.items[page - 1], run.pages[page - 1]
    state = info["state"]
    out = run.out_dir(page)
    run_base = f"/result/{run.id}/"
    if state == "only-a":
        return notice_page(f"{name} exists only in Rev A",
                           f"It is page {item['a']} of {run.path_a.name} and has "
                           f"no matching sheet number in {run.path_b.name}, so "
                           "there is nothing to compare it against. Here is "
                           "the sheet itself:",
                           f"{run_base}p/{page}/sheet.png")
    if state == "only-b":
        return notice_page(f"{name} is new in Rev B",
                           f"It is page {item['b']} of {run.path_b.name} and was "
                           f"not in {run.path_a.name}, so there is nothing to "
                           "compare it against. Here is the sheet itself:",
                           f"{run_base}p/{page}/sheet.png")
    if state == "error":
        return notice_page(f"{name} could not be compared", info["error"])
    result = json.loads((out / "diff.json").read_text(encoding="utf-8"))
    tiles = json.loads((out / "tiles.json").read_text(encoding="utf-8"))
    page_html = viewer.build_viewer_html(
        result, f"{run_base}p/{page}/a.png", f"{run_base}p/{page}/b.png", tiles,
        f"{run.title} — {name}", base_url="/",
    )
    return (page_html + _nav_forward()).encode("utf-8")


def render_custom_page(run: runs.Run, page_a: int, page_b: int) -> bytes:
    out = run.custom(page_a, page_b)
    result = json.loads((out / "diff.json").read_text(encoding="utf-8"))
    tiles = json.loads((out / "tiles.json").read_text(encoding="utf-8"))
    name_a = run.nums_a[page_a - 1] or f"p{page_a}"
    name_b = run.nums_b[page_b - 1] or f"p{page_b}"
    run_base = f"/result/{run.id}/"
    page_html = viewer.build_viewer_html(
        result, f"{run_base}custom.json/a.png?a={page_a}&b={page_b}",
        f"{run_base}custom.json/b.png?a={page_a}&b={page_b}", tiles,
        f"{run.title} — A {name_a} vs B {name_b}", base_url="/",
    )
    return (page_html + _nav_forward()).encode("utf-8")


# --------------------------------------------------------------------------
# Run creation from an upload
# --------------------------------------------------------------------------

def start_run(fields: dict, files: dict) -> runs.Run:
    """files: {field: (filename, path_on_disk)} from upload.parse_upload."""
    for key, label in (("rev_a", "Rev A"), ("rev_b", "Rev B")):
        if key not in files:
            raise UploadError(f"{label}: choose a PDF file")
        with files[key][1].open("rb") as fh:
            if not fh.read(1024).lstrip().startswith(b"%PDF"):
                raise UploadError(f"{label}: {files[key][0]} is not a PDF")
    options = {
        "threshold": upload.number(fields, "threshold",
                                   pixdiff.DEFAULT_THRESHOLD, 1, 255),
        "dpi": upload.number(fields, "dpi", raster.DEFAULT_DIFF_DPI, 36, 300),
        "render_dpi": upload.number(fields, "render_dpi",
                                    raster.DEFAULT_RENDER_DPI, 50, 300),
        "title": fields.get("title") or None,
        "match": "order" if fields.get("match") == "order" else "auto",
    }
    run_id = STORE.new_id()
    paths = []
    for key, sub in (("rev_a", "a"), ("rev_b", "b")):
        filename, part = files[key]
        target = STORE.root / run_id / sub / safe_name(filename, f"rev_{sub}")
        target.parent.mkdir(parents=True, exist_ok=True)
        import os
        os.replace(part, target)
        paths.append(target)
    return STORE.launch(run_id, paths[0], paths[1], options)


# --------------------------------------------------------------------------
# HTTP routing
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "plans-overlay"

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
    def _pair(run: runs.Run, query: dict) -> tuple[int, int] | None:
        """(page_a, page_b) from ?a=&b= when both are valid pages."""
        try:
            a, b = int(query["a"][0]), int(query["b"][0])
        except (KeyError, ValueError, IndexError):
            return None
        if 1 <= a <= run.pages_a and 1 <= b <= run.pages_b:
            return a, b
        return None

    def _serve_static(self, name: str) -> None:
        static_root = viewer.read_static  # namespace clarity
        try:
            text = static_root(name)
        except FileNotFoundError:
            return self._not_found()
        ctype = CONTENT_TYPES.get(Path(name).suffix, "text/plain")
        self._send(HTTPStatus.OK, text.encode("utf-8"), ctype)

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        if url.path in ("/", "/index.html"):
            return self._html(render_upload_page())
        if url.path.startswith("/static/"):
            name = url.path[len("/static/"):]
            if "/" in name or ".." in name:
                return self._not_found()
            return self._serve_static(name)

        parts = url.path.strip("/").split("/")
        if len(parts) < 2 or parts[0] != "result" or not STORE.valid_id(parts[1]):
            return self._not_found()
        run = STORE.get(parts[1])
        if run is None:
            return self._html(render_upload_page(
                "That comparison is no longer available (results are cleared "
                "when the server restarts)."), HTTPStatus.NOT_FOUND)
        rest = parts[2:]

        if rest in ([], [""]) and not url.path.endswith("/"):
            return self._send(HTTPStatus.MOVED_PERMANENTLY, b"", "text/plain",
                              {"Location": url.path + "/"})
        if not run.ready.is_set():
            if rest in ([], [""]):
                body = (f"Reading the sheet numbers of {run.path_a.name} and "
                        f"{run.path_b.name} to pair the sheets. Large sets take "
                        "10–30 seconds; this page opens the comparison by "
                        "itself.")
                return self._html(notice_page("Preparing the comparison…", body))
            return self._send(HTTPStatus.SERVICE_UNAVAILABLE, b"still preparing",
                              "text/plain", {"Retry-After": "1"})
        if run.prep_error:
            return self._html(render_upload_page(run.prep_error),
                              HTTPStatus.BAD_REQUEST)

        if rest in ([], [""]):
            query = parse_qs(url.query)
            try:
                start = int(query.get("p", ["1"])[0])
            except ValueError:
                start = 1
            manual = self._pair(run, query)
            return self._html(render_set_page(
                run, max(1, min(run.count, start)), manual))

        if rest in (["custom"], ["custom.json"], ["custom.json", "view"]):
            pair = self._pair(run, parse_qs(url.query))
            if pair is None:
                return self._send(HTTPStatus.BAD_REQUEST,
                                  b"a and b must be valid pages", "text/plain")
            try:
                out = run.custom(*pair)
                base = f"/result/{run.id}/custom.json/"
                if url.path.endswith("/a.png") or url.path.endswith("/b.png"):
                    which = "a.png" if url.path.endswith("/a.png") else "b.png"
                    target = out / which
                    if target.is_file():
                        return self._send(HTTPStatus.OK, target.read_bytes(),
                                          "image/png")
                    return self._not_found()
                if rest == ["custom.json", "view"]:
                    payload = viewer_payload(
                        run, out,
                        f"{base}a.png?a={pair[0]}&b={pair[1]}",
                        f"{base}b.png?a={pair[0]}&b={pair[1]}")
                    return self._send(HTTPStatus.OK, json.dumps(payload).encode(),
                                      "application/json")
                if rest == ["custom.json"]:
                    return self._send(HTTPStatus.OK,
                                      (out / "diff.json").read_bytes(),
                                      "application/json; charset=utf-8")
                return self._html(render_custom_page(run, *pair))
            except Exception as exc:
                return self._html(notice_page("Could not overlay these sheets",
                                               str(exc)))

        if rest == ["status.json"]:
            return self._send(HTTPStatus.OK,
                              json.dumps(run.status()).encode(),
                              "application/json")
        if rest == ["summary.txt"]:
            return self._send(HTTPStatus.OK, run.combined_summary().encode("utf-8"),
                              "text/plain; charset=utf-8")

        if len(rest) in (2, 3, 4) and rest[0] == "p" and rest[1].isdigit():
            page = int(rest[1])
            if not 1 <= page <= run.count:
                return self._not_found()
            out = run.out_dir(page)
            if len(rest) == 2:
                return self._html(render_sheet_page(run, page))
            if len(rest) == 3 and rest[2] == "view.json":
                run.wait(page)
                info = run.pages[page - 1]
                if info["state"] == "error":
                    return self._send(HTTPStatus.OK,
                                      json.dumps({"error": info["error"]}).encode(),
                                      "application/json")
                if info["state"] in ("only-a", "only-b"):
                    return self._send(HTTPStatus.OK,
                                      json.dumps({"single": info["state"]}).encode(),
                                      "application/json")
                if (out / "diff.json").is_file():
                    payload = viewer_payload(
                        run, out,
                        f"/result/{run.id}/p/{page}/a.png",
                        f"/result/{run.id}/p/{page}/b.png")
                    return self._send(HTTPStatus.OK,
                                      json.dumps(payload).encode(),
                                      "application/json")
                return self._send(HTTPStatus.SERVICE_UNAVAILABLE,
                                  b"still processing", "text/plain",
                                  {"Retry-After": "1"})
            if len(rest) == 3 and rest[2] == "diff.json":
                run.wait(page)
                target = out / "diff.json"
                if target.is_file():
                    return self._send(HTTPStatus.OK, target.read_bytes(),
                                      "application/json; charset=utf-8")
            if len(rest) == 3 and rest[2] in ("a.png", "b.png", "sheet.png"):
                run.wait(page)
                target = out / rest[2]
                if target.is_file():
                    return self._send(HTTPStatus.OK, target.read_bytes(),
                                      "image/png")
        return self._not_found()

    do_HEAD = do_GET

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        parts = path.strip("/").split("/")
        if (len(parts) == 3 and parts[0] == "result" and parts[2] == "swap"
                and STORE.valid_id(parts[1])):
            run = STORE.get(parts[1])
            if run is None:
                return self._not_found()
            try:
                new = STORE.swap(run)
            except ValueError as exc:
                return self._html(render_upload_page(str(exc)),
                                  HTTPStatus.BAD_REQUEST)
            return self._send(HTTPStatus.SEE_OTHER, b"", "text/plain",
                              {"Location": f"/result/{new.id}/"})
        if path != "/compare":
            return self._not_found()
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return self._html(render_upload_page("Empty upload."),
                              HTTPStatus.BAD_REQUEST)
        if length > MAX_UPLOAD_BYTES:
            self.close_connection = True
            limit = MAX_UPLOAD_BYTES // (1024 * 1024)
            return self._html(render_upload_page(
                f"Upload too large (limit {limit} MB)."),
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        files: dict = {}
        try:
            fields, files = upload.parse_upload(
                self.headers.get("Content-Type", ""), self.rfile, length,
                STORE.root / "uploads")
            run = start_run(fields, files)
        except (UploadError, RevDiffError) as exc:
            for _, part in files.values():
                part.unlink(missing_ok=True)
            return self._html(render_upload_page(str(exc)),
                              HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            for _, part in files.values():
                part.unlink(missing_ok=True)
            self.log_error("upload failed: %r", exc)
            return self._html(render_upload_page(f"Upload failed: {exc}"),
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
    print(f"Plans Overlay on {url}  (Ctrl+C to stop)", flush=True)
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
