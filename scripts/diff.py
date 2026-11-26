"""Compare two PDF drawing revisions: overlay diff viewer + change report.

Usage:
    python diff.py revA.pdf revB.pdf [-o out_dir]
    python diff.py DIR                     # DIR holding exactly two PDFs (A = older mtime)
    python diff.py A.pdf B.pdf --page 2 --dpi 100 --threshold 20

Outputs into the -o directory (default ./revdiff_out):
    diff.html    self-contained layer-manipulating overlay viewer
    diff.json    structured change report (schema revdiff/1)
    summary.txt  plain-text change list (also printed)

This build compares PDFs only. Requires pymupdf (pip install pymupdf).
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

import _bootstrap  # noqa: F401

from revdiff import RevDiffError, model, pixdiff, raster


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
    out_dir = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    page_a = args.page
    page_b = getattr(args, "page_b", None) or args.page
    sha_a, sha_b = raster.sha256_file(path_a), raster.sha256_file(path_b)
    changes: list[dict] = []
    identical = sha_a == sha_b and page_a == page_b

    pages_a = raster.pdf_info(path_a)[0]
    pages_b = raster.pdf_info(path_b)[0]
    if not 1 <= page_a <= pages_a or not 1 <= page_b <= pages_b:
        raise RevDiffError(
            f"page out of range (A p{page_a} of {pages_a}, B p{page_b} of {pages_b})"
        )
    # Size the compared pages themselves: sets often mix sheet sizes.
    wa_pt, ha_pt = raster.page_size(path_a, page_a)
    wb_pt, hb_pt = raster.page_size(path_b, page_b)

    # Match B's pixel width to A's at both DPIs so overlays line up.
    width_ratio = wa_pt / wb_pt if wb_pt else 1.0
    aspect_a = ha_pt / wa_pt if wa_pt else 1.0
    aspect_b = hb_pt / wb_pt if wb_pt else 1.0
    aspect_mismatch = abs(aspect_a - aspect_b) / aspect_a > 0.01 if aspect_a else False

    display_a = raster.render_page(path_a, page_a, args.render_dpi, gray=False)
    display_b = raster.render_page(path_b, page_b, args.render_dpi * width_ratio,
                                   gray=False)

    if identical:
        changes.append(model.metadata_change(
            len(changes) + 1, "files are byte-identical (same sha256)", "low"))
        regions, hot, cols_rows = [], set(), (0, 0)
    else:
        gray_a = raster.render_page(path_a, page_a, args.dpi, gray=True)
        gray_b = raster.render_page(path_b, page_b, args.dpi * width_ratio,
                                    gray=True)
        cols, rows, deltas = pixdiff.tile_deltas(gray_a, gray_b, args.tile)
        cols_rows = (cols, rows)
        hot = pixdiff.hot_tiles(deltas, args.threshold)
        regions = pixdiff.merge_regions(hot, deltas, args.tile)
        pixdiff.severities(regions)

    if aspect_mismatch:
        changes.append(model.metadata_change(
            len(changes) + 1,
            f"page aspect ratios differ (A {wa_pt:.0f}x{ha_pt:.0f} pt, "
            f"B {wb_pt:.0f}x{hb_pt:.0f} pt); only the overlapping region was compared",
            "medium"))
    if pages_a != pages_b and not getattr(args, "set_mode", False):
        changes.append(model.metadata_change(
            len(changes) + 1,
            f"page counts differ (A {pages_a}, B {pages_b}); "
            f"compared A p{page_a} with B p{page_b}",
            "medium"))

    scale = args.render_dpi / args.dpi  # diff px -> display px
    for region in regions:
        changes.append(model.region_change(len(changes) + 1, region, scale))

    label_a = f"{path_a.name} p{page_a}"
    label_b = f"{path_b.name} p{page_b}"
    result = model.build_result(
        a=model.rev_meta(label_a, path_a, sha_a,
                         display_a["width"], display_a["height"]),
        b=model.rev_meta(label_b, path_b, sha_b,
                         display_b["width"], display_b["height"]),
        changes=changes,
        raster={"diff_dpi": args.dpi, "render_dpi": args.render_dpi,
                "tile": args.tile, "threshold": args.threshold,
                "space": "display pixels", "tile_grid": list(cols_rows)},
    )

    model.write_json(result, out_dir / "diff.json")
    summary = model.summary_text(result)
    (out_dir / "summary.txt").write_text(summary, encoding="utf-8")
    print(summary, end="")

    if not args.json_only:
        from revdiff import viewer

        tiles = {"tile": args.tile, "scale": scale,
                 "hot": sorted([tx, ty] for tx, ty in hot)}
        html = viewer.build_viewer_html(
            result, display_a["png"], display_b["png"], tiles,
            args.title or f"{path_a.stem} vs {path_b.stem}",
        )
        html_path = out_dir / "diff.html"
        html_path.write_text(html, encoding="utf-8")
        print(f"Wrote {html_path} ({html_path.stat().st_size // 1024} KiB)")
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
    parser.add_argument("--tile", type=int, default=pixdiff.DEFAULT_TILE,
                        help="diff tile size in pixels (default 16)")
    parser.add_argument("--threshold", type=float,
                        default=pixdiff.DEFAULT_THRESHOLD,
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
