"""Classify each changed region the way git classifies a diff hunk.

Every region produced by ``pixdiff.merge_regions`` covers pixels that differ
between revision A and revision B. The diff engine only knows *that* they
differ; this module looks *inside* the region to say what happened, using the
two grayscale rasters that were compared:

- ``removed``: ink in A, almost none in B  -> the element was deleted
- ``added``:   ink in B, almost none in A   -> the element is new
- ``moved``:  similar ink on both sides but displaced (an A-side cluster has
  a near-twin somewhere else in the region, or in another region)
- ``changed``: ink on both sides that does not match -> edited in place

Ink is the fraction of pixels darker than ``INK`` (paper is bright, lines and
text are dark). Cluster matching is a coarse 8-px block signature comparison,
deliberately cheap: the goal is "is this the same shape a bit further over",
not exact correlation.
"""

from __future__ import annotations

INK = 160          # gray level below which a pixel counts as drawn content
INK_ONLY_ONE = 0.30  # side ink share below which the other side "wins"
MOVED_SIMILARITY = 0.70  # signature match above which two clusters are twins
BLOCK = 8          # signature block size in diff pixels


def _ink_share(raster: dict, region: dict) -> float:
    """Fraction of dark pixels inside the region, clipped to the raster."""
    width, height = raster["width"], raster["height"]
    samples, stride = raster["samples"], raster["stride"]
    x = max(0, region["x"]); y = max(0, region["y"])
    x2 = min(width, region["x2"]); y2 = min(height, region["y2"])
    if x2 <= x or y2 <= y:
        return 0.0
    dark = total = 0
    for py in range(y, y2):
        row = samples[py * stride + x: py * stride + x2]
        dark += sum(1 for v in row if v < INK)
        total += len(row)
    return dark / total if total else 0.0


def _clusters(raster: dict, region: dict) -> list[dict]:
    """Split a region's dark pixels into 8-connected ink clusters.

    A moved element usually yields one compact cluster per side; coarse
    nearest-neighbour bonding keeps this linear and cheap.
    """
    width, height = raster["width"], raster["height"]
    samples, stride = raster["samples"], raster["stride"]
    x = max(0, region["x"]); y = max(0, region["y"])
    x2 = min(width, region["x2"]); y2 = min(height, region["y2"])
    if x2 <= x or y2 <= y:
        return []
    points: list[tuple[int, int]] = []
    for py in range(y, y2):
        base = py * stride
        row = samples[base + x: base + x2]
        for i, v in enumerate(row):
            if v < INK:
                points.append((x + i, py))
    if not points:
        return []
    clusters: list[dict] = []
    bond = 6  # px: pixels closer than this belong to the same element
    for px, py in points:
        best = None
        for c in clusters:
            if abs(c["cx"] - px) <= bond and abs(c["cy"] - py) <= bond:
                if best is None or c["n"] > best["n"]:
                    best = c
        if best is None:
            clusters.append({"x": px, "y": py, "x2": px, "y2": py,
                             "cx": px, "cy": py, "n": 1})
        else:
            best["x"] = min(best["x"], px); best["y"] = min(best["y"], py)
            best["x2"] = max(best["x2"], px); best["y2"] = max(best["y2"], py)
            best["cx"] = (best["cx"] * best["n"] + px) / (best["n"] + 1)
            best["cy"] = (best["cy"] * best["n"] + py) / (best["n"] + 1)
            best["n"] += 1
    return [c for c in clusters if c["n"] >= 24]  # ignore specks


def _signature(raster: dict, cluster: dict) -> list[int]:
    """Coarse density signature of a cluster: 4x4 grid of dark-pixel counts."""
    width, height = raster["width"], raster["height"]
    samples, stride = raster["samples"], raster["stride"]
    w = max(1, cluster["x2"] - cluster["x"]); h = max(1, cluster["y2"] - cluster["y"])
    step_x = max(1, w // 4); step_y = max(1, h // 4)
    sig = []
    for gy in range(4):
        for gx in range(4):
            x0 = int(cluster["x"] + gx * w / 4); x1 = int(cluster["x"] + (gx + 1) * w / 4)
            y0 = int(cluster["y"] + gy * h / 4); y1 = int(cluster["y"] + (gy + 1) * h / 4)
            x0 = max(0, min(width, x0)); x1 = max(0, min(width, max(x1, x0 + 1)))
            y0 = max(0, min(height, y0)); y1 = max(0, min(height, max(y1, y0 + 1)))
            dark = 0
            for py in range(y0, y1):
                row = samples[py * stride + x0: py * stride + x1]
                dark += sum(1 for v in row if v < INK)
            sig.append(dark)
    scale = max(sig) or 1
    return [min(9, v * 9 // scale) for v in sig]  # 0-9 buckets, size-invariant


def _similar(a: list[int], b: list[int]) -> float:
    """1 - mean abs difference / 9; two identical signatures score 1.0."""
    return 1.0 - sum(abs(x - y) for x, y in zip(a, b)) / (9.0 * len(a))


def classify_region(
    gray_a: dict, gray_b: dict, region: dict
) -> tuple[str, str]:
    """(kind, human label) for one region. Kinds: removed/added/moved/changed."""
    ink_a = _ink_share(gray_a, region)
    ink_b = _ink_share(gray_b, region)
    only_a = ink_b < INK_ONLY_ONE * max(ink_a, 1e-9) and ink_a > 2 * ink_b
    only_b = ink_a < INK_ONLY_ONE * max(ink_b, 1e-9) and ink_b > 2 * ink_a
    if only_a and ink_a < 0.02:
        only_a = False  # a speck on one side is noise, not a deletion
    if only_b and ink_b < 0.02:
        only_b = False
    if only_a and not only_b:
        return "removed", "deleted in Rev B (only in A)"
    if only_b and not only_a:
        return "added", "new in Rev B (not in A)"

    # Ink on both sides: a displaced near-twin cluster means the element moved.
    clusters_a = _clusters(gray_a, region)
    clusters_b = _clusters(gray_b, region)
    if clusters_a and clusters_b:
        for ca in clusters_a:
            sa = _signature(gray_a, ca)
            for cb in clusters_b:
                if _similar(sa, _signature(gray_b, cb)) >= MOVED_SIMILARITY:
                    dx = abs(ca["cx"] - cb["cx"]); dy = abs(ca["cy"] - cb["cy"])
                    if dx + dy > 3:  # coincident twins mean "changed in place"
                        return "moved", "moved element (similar shape, new position)"
    return "changed", "changed region"


def classify_regions(
    gray_a: dict, gray_b: dict, regions: list[dict]
) -> None:
    """Set region["kind"] and region["kind_label"] in place."""
    for region in regions:
        kind, label = classify_region(gray_a, gray_b, region)
        region["kind"] = kind
        region["kind_label"] = label
