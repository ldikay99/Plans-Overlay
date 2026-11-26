"""Pure-Python tile-based pixel diff between two grayscale rasters.

The two rasters are compared on a tile grid (default 16 px tiles): each
tile's mean absolute intensity delta is computed with byte-slice arithmetic,
tiles above the threshold are "hot", and 8-connected hot tiles merge into
padded changed-region rectangles. No numpy — at diff DPI (default 150) a
D-size sheet is a few thousand tiles and finishes in a couple of seconds.
"""

from __future__ import annotations

DEFAULT_TILE = 16
DEFAULT_THRESHOLD = 12  # mean abs delta (0-255) above which a tile is hot

# 256x256 lookup: absolute difference of two bytes, used via translate-free
# indexing in the inner loop.
_ABS = [[abs(a - b) for b in range(256)] for a in range(256)]


def tile_deltas(
    a: dict, b: dict, tile: int = DEFAULT_TILE
) -> tuple[int, int, list[list[float]]]:
    """Mean abs delta per tile. Rasters are dicts from raster.render_page(gray=True).

    Compares the overlapping region when dimensions differ (caller warns).
    Returns (cols, rows, deltas[row][col]).
    """
    width = min(a["width"], b["width"])
    height = min(a["height"], b["height"])
    cols = (width + tile - 1) // tile
    rows = (height + tile - 1) // tile
    sa, sb = a["samples"], b["samples"]
    stride_a, stride_b = a["stride"], b["stride"]
    abs_lut = _ABS

    deltas = [[0.0] * cols for _ in range(rows)]
    for ty in range(rows):
        y0 = ty * tile
        y1 = min(y0 + tile, height)
        row_out = deltas[ty]
        for tx in range(cols):
            x0 = tx * tile
            x1 = min(x0 + tile, width)
            total = 0
            for y in range(y0, y1):
                ra = sa[y * stride_a + x0 : y * stride_a + x1]
                rb = sb[y * stride_b + x0 : y * stride_b + x1]
                if ra == rb:  # identical slices compare in C; most tiles hit this
                    continue
                total += sum(abs_lut[pa][pb] for pa, pb in zip(ra, rb))
            row_out[tx] = total / ((x1 - x0) * (y1 - y0))
    return cols, rows, deltas


def hot_tiles(deltas: list[list[float]], threshold: float) -> set[tuple[int, int]]:
    return {
        (tx, ty)
        for ty, row in enumerate(deltas)
        for tx, value in enumerate(row)
        if value > threshold
    }


def merge_regions(
    hot: set[tuple[int, int]], deltas: list[list[float]], tile: int, pad: int = 1
) -> list[dict]:
    """Merge 8-connected hot tiles into region dicts in diff-pixel coords."""
    regions = []
    remaining = set(hot)
    while remaining:
        seed = remaining.pop()
        component = {seed}
        frontier = [seed]
        while frontier:
            cx, cy = frontier.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    neighbor = (cx + dx, cy + dy)
                    if neighbor in remaining:
                        remaining.discard(neighbor)
                        component.add(neighbor)
                        frontier.append(neighbor)
        xs = [t[0] for t in component]
        ys = [t[1] for t in component]
        score = sum(deltas[ty][tx] for tx, ty in component) / len(component)
        regions.append({
            "x": (min(xs) - pad) * tile,
            "y": (min(ys) - pad) * tile,
            "x2": (max(xs) + 1 + pad) * tile,
            "y2": (max(ys) + 1 + pad) * tile,
            "tiles": len(component),
            "score": round(score, 1),
        })
    regions.sort(key=lambda r: (-r["score"] * r["tiles"], r["y"], r["x"]))
    return regions


def severities(regions: list[dict]) -> None:
    """Assign high/medium/low in place by score tertiles (spec: pixel mode)."""
    if not regions:
        return
    scores = sorted(r["score"] for r in regions)
    lo = scores[len(scores) // 3]
    hi = scores[(2 * len(scores)) // 3]
    for region in regions:
        if region["score"] >= hi:
            region["severity"] = "high"
        elif region["score"] >= lo:
            region["severity"] = "medium"
        else:
            region["severity"] = "low"
