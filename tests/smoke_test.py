"""End-to-end smoke test: run it after installing to confirm everything works.

    python tests/smoke_test.py

Builds two small drawing sets where rev B inserts a new sheet in the middle
and changes two sheets, then checks the CLI (diff.py) and the upload server
(serve.py): sheet-number pairing, git-diff change classification
(removed/added/moved/changed), the manual A/B picker, Swap A/B, the combined
summary, and rejection of a non-PDF upload. Uses only the standard library +
pymupdf. Exit code 0 = all good.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAILURES: list[str] = []


def check(cond: bool, what: str) -> None:
    print(("  ok   " if cond else "  FAIL ") + what)
    if not cond:
        FAILURES.append(what)


def make_sets(folder: Path) -> tuple[Path, Path]:
    import pymupdf

    def sheet(doc, number: str, extra: str = "") -> None:
        page = doc.new_page(width=1224, height=792)
        page.draw_rect(pymupdf.Rect(20, 20, 1204, 772), width=2)
        for i in range(8):
            page.draw_line((100 + i * 120, 150), (100 + i * 120, 650), width=1)
        page.draw_rect(pymupdf.Rect(300, 300, 500, 450), width=1.5)
        page.insert_text((1040, 750), number, fontsize=22)  # title block
        page.insert_text((1040, 715), "PROJECT 123", fontsize=9)
        if extra == "door":
            page.draw_rect(pymupdf.Rect(700, 300, 900, 500), width=2)
            page.insert_text((710, 290), "NEW DOOR D-12", fontsize=14)
        if extra == "note":
            page.insert_text((150, 700), "REV 2 - DIM 12'-6\" FIELD VERIFY", fontsize=14)

    a, b = pymupdf.open(), pymupdf.open()
    for n in ("A-101", "A-102", "A-103", "A-104"):
        sheet(a, n)
    sheet(b, "A-101")
    sheet(b, "A-105")            # inserted sheet: shifts everything after it
    sheet(b, "A-102", "door")    # changed
    sheet(b, "A-103")            # unchanged
    sheet(b, "A-104", "note")    # changed
    path_a, path_b = folder / "set_A_old.pdf", folder / "set_B_new.pdf"
    a.save(path_a)
    b.save(path_b)
    return path_a, path_b


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def post_files(url: str, files: dict, fields: dict | None = None):
    boundary = uuid.uuid4().hex
    body = b""
    for name, value in (fields or {}).items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f'name="{name}"\r\n\r\n{value}\r\n').encode()
    for name, path in files.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; "
                 f'filename="{path.name}"\r\nContent-Type: application/pdf\r\n\r\n'
                 ).encode() + path.read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:  # follows the 303
            return resp.status, resp.geturl(), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, url, err.read()


def get(url: str, timeout: float = 300):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def wait_ready(base: str) -> dict:
    for _ in range(600):
        code, body = get(base + "status.json")
        if code == 200:
            status = json.loads(body)
            if all(p["state"] not in ("pending", "running") for p in status["pages"]):
                return status
        time.sleep(0.5)
    raise RuntimeError("comparison did not finish in time")


def main() -> int:
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        print("pymupdf is not installed: pip install pymupdf")
        return 1
    print(f"Python {sys.version.split()[0]}, pymupdf {pymupdf.__version__}")
    work = Path(tempfile.mkdtemp(prefix="plans_overlay_test_"))
    path_a, path_b = make_sets(work)

    print("CLI (scripts/diff.py)")
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "diff.py"),
         str(ROOT / "examples" / "pdf_pair" / "revA.pdf"),
         str(ROOT / "examples" / "pdf_pair" / "revB.pdf"),
         "-o", str(work / "cli")], capture_output=True, text=True)
    check(out.returncode == 0, "diff.py runs on the bundled example")
    check((work / "cli" / "diff.html").is_file(), "diff.py writes diff.html")
    report = json.loads((work / "cli" / "diff.json").read_text(encoding="utf-8"))
    check(len(report["changes"]) > 0, "example pair has detected changes")
    kinds = {c["kind"] for c in report["changes"] if c["location"]}
    check("removed" in kinds and "added" in kinds and "moved" in kinds,
          f"example classified git-diff style (found: {sorted(kinds)})")
    check((work / "cli" / "a.png").is_file() and
          (work / "cli" / "b.png").is_file(), "rasters written next to the report")
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "diff.py"), str(path_a), str(path_b),
         "--page", "2", "--page-b", "3", "--json-only", "-o", str(work / "cli2")],
        capture_output=True, text=True)
    check(out.returncode == 0 and "added" in out.stdout,
          "diff.py --page-b compares A p2 with B p3 and classifies the door as added")

    print("Upload server (scripts/serve.py)")
    port = free_port()
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "serve.py"), "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    root = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(100):
            try:
                if get(root, 2)[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
        code, body = get(root)
        check(code == 200 and b"Plans Overlay" in body, "upload page loads")
        check(get(root + "static/base.css")[0] == 200, "static assets served")

        code, final, _ = post_files(root + "compare", {"rev_a": path_a, "rev_b": path_b})
        check(code == 200 and "/result/" in final, "upload redirects to the result")
        base = final.split("?")[0]
        status = wait_ready(base)
        by_sheet = {it["sheet"]: (it, pg) for it, pg in zip(status["items"], status["pages"])}
        check(status["method"] == "number", "sheets paired by sheet number")
        check(by_sheet.get("A-105", ({}, {}))[0].get("how") == "added",
              "inserted sheet A-105 reported as added")
        it, pg = by_sheet.get("A-102", ({}, {}))
        check(it.get("a") == 2 and it.get("b") == 3,
              "A-102 paired across the shift (A p2 <-> B p3)")
        check(pg.get("changes", 0) > 0, "A-102 change detected")
        check("added" in pg.get("kinds", []), "A-102 new door classified as added")
        check(by_sheet.get("A-104", ({}, {}))[1].get("changes", 0) > 0,
              "A-104 change detected")
        check("added" in by_sheet.get("A-104", ({}, {}))[1].get("kinds", []),
              "A-104 new note classified as added")
        check(by_sheet.get("A-103", ({}, {}))[1].get("changes") == 0,
              "A-103 unchanged")
        check(by_sheet.get("A-101", ({}, {}))[1].get("changes") == 0,
              "A-101 unchanged")
        code, body = get(base)
        check(code == 200 and b"Plans Overlay" in body, "set viewer page loads")
        code, body = get(base + "p/3")
        check(code == 200 and b"kindchips" in body, "sheet viewer loads")
        check(get(base + "p/3/a.png")[0] == 200, "sheet raster served by URL")
        code, body = get(base + "custom?a=1&b=5")
        check(code == 200 and b"A-101" in body and b"A-104" in body,
              "manual pair A-101 vs A-104 renders")
        check(get(base + "custom?a=99&b=1")[0] == 400, "invalid manual pair rejected")
        code, summary = get(base + "summary.txt")
        check(code == 200 and b"ADDED" in summary, "combined summary lists the added sheet")
        req = urllib.request.Request(base + "swap", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            swapped = resp.geturl().split("?")[0]
        swapped_status = wait_ready(swapped)
        check(swapped_status["a"] == path_b.name and
              any(it["how"] == "removed" for it in swapped_status["items"]),
              "Swap A/B re-runs with the sets exchanged")
        bad = work / "notes.pdf"
        bad.write_text("not really a pdf")
        code, _, body = post_files(root + "compare", {"rev_a": bad, "rev_b": path_b})
        check(code == 400 and b"is not a PDF" in body, "non-PDF upload rejected")
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()

    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) FAILED")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
