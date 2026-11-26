"""The library-level comparison pipeline, shared by the CLI and the server.

``compare_pages`` turns two PDF pages into a ``revdiff/1`` result dict plus
raster artifacts. It never prints and never touches argparse: the CLI
(``scripts/diff.py``) wraps it for humans, the server (``revdiff.server``)
calls it directly for each sheet pair.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import RevDiffError, classify, model, pixdiff, raster


@dataclass
class Options:
    """Tuning knobs for one comparison; defaults match the CLI flags."""

    dpi: float = raster.DEFAULT_DIFF_DPI          # pixel-diff resolution
    render_dpi: float = raster.DEFAULT_RENDER_DPI  # viewer raster resolution
    tile: int = pixdiff.DEFAULT_TILE
    threshold: float = pixdiff.DEFAULT_THRESHOLD
    title: str = ""


@dataclass
class Report:
    """Everything one A/B page comparison produces."""

    result: dict                      # revdiff/1 JSON structure
    png_a: bytes = b""                 # viewer rasters (RGB PNG)
    png_b: bytes = b""
    tiles: dict = field(default_factory=dict)  # {"tile", "scale", "hot"}


def compare_pages(
    path_a: Path, path_b: Path, page_a: int, page_b: int,
    opts: Options | None = None,
) -> Report:
    """Compare one page of A against one page of B.

    Raises ``RevDiffError`` for unreadable files or out-of-range pages.
    """
    opts = opts or Options()
    sha_a, sha_b = raster.sha256_file(path_a), raster.sha256_file(path_b)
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

    display_a = raster.render_page(path_a, page_a, opts.render_dpi, gray=False)
    display_b = raster.render_page(path_b, page_b, opts.render_dpi * width_ratio,
                                   gray=False)

    changes: list[dict] = []
    if identical:
        changes.append(model.metadata_change(
            len(changes) + 1, "files are byte-identical (same sha256)", "low"))
        regions, hot, cols_rows = [], set(), (0, 0)
        gray_a = gray_b = None
    else:
        gray_a = raster.render_page(path_a, page_a, opts.dpi, gray=True)
        gray_b = raster.render_page(path_b, page_b, opts.dpi * width_ratio,
                                    gray=True)
        cols, rows, deltas = pixdiff.tile_deltas(gray_a, gray_b, opts.tile)
        cols_rows = (cols, rows)
        hot = pixdiff.hot_tiles(deltas, opts.threshold)
        regions = pixdiff.merge_regions(hot, deltas, opts.tile)
        pixdiff.severities(regions)
        classify.classify_regions(gray_a, gray_b, regions)

    if aspect_mismatch:
        changes.append(model.metadata_change(
            len(changes) + 1,
            f"page aspect ratios differ (A {wa_pt:.0f}x{ha_pt:.0f} pt, "
            f"B {wb_pt:.0f}x{hb_pt:.0f} pt); only the overlapping region was compared",
            "medium"))
    if pages_a != pages_b:
        changes.append(model.metadata_change(
            len(changes) + 1,
            f"page counts differ (A {pages_a}, B {pages_b}); "
            f"compared A p{page_a} with B p{page_b}",
            "medium"))

    scale = opts.render_dpi / opts.dpi  # diff px -> display px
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
        raster={"diff_dpi": opts.dpi, "render_dpi": opts.render_dpi,
                "tile": opts.tile, "threshold": opts.threshold,
                "space": "display pixels", "tile_grid": list(cols_rows)},
    )
    tiles = {"tile": opts.tile, "scale": scale,
             "hot": sorted([tx, ty] for tx, ty in hot)}
    return Report(result=result, png_a=display_a["png"], png_b=display_b["png"],
                  tiles=tiles)


def write_report(report: Report, out_dir: Path) -> None:
    """Write diff.json, summary.txt, tiles.json and the rasters into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    result = report.result
    model.write_json(result, out_dir / "diff.json")
    (out_dir / "summary.txt").write_text(model.summary_text(result),
                                         encoding="utf-8")
    (out_dir / "tiles.json").write_text(json.dumps(report.tiles),
                                         encoding="utf-8")
    (out_dir / "a.png").write_bytes(report.png_a)
    (out_dir / "b.png").write_bytes(report.png_b)
