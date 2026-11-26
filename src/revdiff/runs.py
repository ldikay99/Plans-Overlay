"""Run registry: one Run per uploaded comparison, worked page by page.

Reused from the original serve.py: priority scheduling on a Condition
variable (a page the user asks for jumps the queue) plus the pymupdf-wide
lock, since pymupdf is not documented as thread-safe.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import threading
import uuid
from pathlib import Path

from . import compare, pixdiff, raster, sheets

PAGE_WAIT_SECONDS = 900
RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# Serialize all pymupdf work across runs.
DIFF_LOCK = threading.Lock()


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
    """Two uploaded sets, diffed sheet by sheet in a background worker."""

    def __init__(self, run_id: str, path_a: Path, path_b: Path, options: dict,
                 runs_root: Path):
        self.id = run_id
        self.dir = runs_root / run_id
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
                                    f"{date_a[:8]} vs {date_b[:8]}) — if so, "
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

    def _compare_pair(self, out: Path, page_a: int, page_b: int,
                      title: str) -> dict:
        opts = compare.Options(
            dpi=self.options["dpi"], render_dpi=self.options["render_dpi"],
            threshold=self.options["threshold"], title=title,
        )
        with DIFF_LOCK:
            report = compare.compare_pages(self.path_a, self.path_b,
                                           page_a, page_b, opts)
            compare.write_report(report, out)
        return report.result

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
            result = self._compare_pair(out, item["a"], item["b"],
                                        f"{self.title} — {self.label(page)}")
        except Exception as exc:  # one bad sheet must not stop the set
            return {"state": "error", "error": str(exc) or exc.__class__.__name__}
        regions = [c for c in result["changes"] if c["location"]]
        return {
            "state": "done",
            "changes": len(regions),
            "high": sum(1 for c in regions if c["severity"] == "high"),
            "kinds": sorted({c["kind"] for c in regions}),
            "identical": any(c["kind"] == "metadata"
                             and "byte-identical" in c["label"]
                             for c in result["changes"]),
        }

    def custom(self, page_a: int, page_b: int) -> Path:
        """Diff any page of A against any page of B (cached). Returns its out dir."""
        out = self.dir / "custom" / f"a{page_a}_b{page_b}"
        with self.custom_lock:
            if not (out / "diff.json").is_file():
                name_a = self.nums_a[page_a - 1] or f"p{page_a}"
                name_b = self.nums_b[page_b - 1] or f"p{page_b}"
                self._compare_pair(out, page_a, page_b,
                                   f"{self.title} — A {name_a} vs B {name_b}")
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


class RunStore:
    """Owns the run registry and the directory runs live in."""

    def __init__(self, root: Path):
        self.root = root
        self.runs: dict[str, Run] = {}
        self.lock = threading.Lock()

    def get(self, run_id: str) -> Run | None:
        with self.lock:
            return self.runs.get(run_id)

    def valid_id(self, run_id: str) -> bool:
        return bool(RUN_ID_RE.match(run_id))

    def launch(self, run_id: str, path_a: Path, path_b: Path,
               options: dict) -> Run:
        try:
            run = Run(run_id, path_a, path_b, options, self.root)
        except Exception as exc:
            shutil.rmtree(self.root / run_id, ignore_errors=True)
            raise ValueError(f"could not open the PDFs: {exc}") from None
        with self.lock:
            self.runs[run_id] = run
        return run

    def new_id(self) -> str:
        return uuid.uuid4().hex

    def swap(self, run: Run) -> Run:
        """New run with the same two files, A and B exchanged."""
        run_id = self.new_id()
        paths = []
        for src, sub in ((run.path_b, "a"), (run.path_a, "b")):
            target = self.root / run_id / sub / src.name
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(src, target)
            except OSError:
                shutil.copy2(src, target)
            paths.append(target)
        options = dict(run.options)  # a custom title stays; default is rebuilt
        return self.launch(run_id, paths[0], paths[1], options)
