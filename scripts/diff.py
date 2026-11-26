"""Compare two PDF drawing revisions: overlay diff viewer + change report.

Usage:
    python diff.py revA.pdf revB.pdf [-o out_dir]
    python diff.py DIR                     # DIR holding exactly two PDFs (A = older mtime)
    python diff.py A.pdf B.pdf --page 2 --dpi 100 --threshold 20

Outputs into the -o directory (default ./revdiff_out):
    diff.html    link-based viewer (open next to a.png/b.png, or serve via serve.py)
    diff.json    structured change report (schema revdiff/1)
    summary.txt  plain-text change list (also printed)
    a.png/b.png  display rasters the viewer references

All comparison logic lives in revdiff.compare; this is the CLI wrapper.
Requires pymupdf (pip install pymupdf).
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

import _bootstrap  # noqa: F401

from revdiff import RevDiffError, compare, model, raster, viewer


def _resolve_inputs(paths: list[Path]) -> tuple[Path, Path]:
    if len(paths) == 1 and paths[0].is_dir():
        pdfs = sorted(paths[0].glob("*.pdf"), key=lambda p: p.stat().st_mtime)
        if len(pdfs) != 2:
            raise RevDiffError(
                f"{paths[0]}: expected exactly two PDFs, found {len(pdfs)}"
            )
        return pdfs[0], pdfs[1]
    if len(paths) != 2:
        raise RevDiffError("pass two PDF files, or one directory holding two")
    for path in paths:
        if not path.is_file():
            raise RevDiffError(f"{path}: file not found")
        if path.suffix.lower() != ".pdf":
            raise RevDiffError(
                f"{path.name}: only PDF inputs are supported in this build"
            )
    return paths[0], paths[1]


def run(args: argparse.Namespace) -> int:
    path_a, path_b = _resolve_inputs(args.inputs)
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    page_a = args.page
    page_b = getattr(args, "page_b", None) or args.page
    opts = compare.Options(dpi=args.dpi, render_dpi=args.render_dpi,
                           tile=args.tile, threshold=args.threshold,
                           title=args.title or "")
    report = compare.compare_pages(path_a, path_b, page_a, page_b, opts)
    result = report.result

    model.write_json(result, out_dir / "diff.json")
    summary = model.summary_text(result)
    (out_dir / "summary.txt").write_text(summary, encoding="utf-8")
    print(summary, end="")

    if not args.json_only:
        (out_dir / "a.png").write_bytes(report.png_a)
        (out_dir / "b.png").write_bytes(report.png_b)
        title = opts.title or f"{path_a.stem} vs {path_b.stem}"
        html = viewer.build_viewer_html(result, "a.png", "b.png",
                                        report.tiles, title)
        html_path = out_dir / "diff.html"
        html_path.write_text(html, encoding="utf-8")
        print(f"Wrote {html_path}")
        if args.open:
            webbrowser.open(html_path.resolve().as_uri())
    print(f"Wrote {out_dir / 'diff.json'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("inputs", nargs="+", type=Path,
                        help="two PDF files, or one directory holding two")
    parser.add_argument("-o", "--out", type=Path, default=Path("revdiff_out"))
    parser.add_argument("--page", type=int, default=1,
                        help="1-based page to compare (default 1)")
    parser.add_argument("--page-b", type=int, default=None,
                        help="page of B to compare against --page of A "
                             "(default: same as --page)")
    parser.add_argument("--dpi", type=float, default=raster.DEFAULT_DIFF_DPI,
                        help="pixel-diff resolution (default 150; lower = faster)")
    parser.add_argument("--render-dpi", type=float,
                        default=raster.DEFAULT_RENDER_DPI,
                        help="display raster resolution in the viewer (default 200)")
    parser.add_argument("--tile", type=int,
                        default=compare.Options().tile,
                        help="diff tile size in pixels (default 16)")
    parser.add_argument("--threshold", type=float,
                        default=compare.Options().threshold,
                        help="mean tile delta 0-255 to count as changed "
                             "(default 12; raise for noisy scans)")
    parser.add_argument("--title", default=None)
    parser.add_argument("--json-only", action="store_true",
                        help="skip the HTML viewer")
    parser.add_argument("--open", action="store_true",
                        help="open the viewer in the default browser")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except RevDiffError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
