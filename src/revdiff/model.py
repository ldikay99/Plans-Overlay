"""The unified diff result: the ``revdiff/1`` JSON schema.

Documented for humans in ``references/diff_schema.md``. Pixel regions are
classified git-diff style by ``revdiff.classify``: ``removed`` (only in A),
``added`` (only in B), ``moved`` (same shape, new position) or ``changed``
(edited in place). ``region-changed`` remains accepted when reading older
reports; ``metadata`` entries carry file-level notes.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path

SCHEMA = "revdiff/1"


def rev_meta(label: str, source: Path, sha256: str, width: int, height: int) -> dict:
    return {"label": label, "source": str(source), "sha256": sha256,
            "width": width, "height": height}


def region_change(index: int, region: dict, scale: float) -> dict:
    """One pixel-diff region as a change entry, scaled to display pixels."""
    kind = region.get("kind", "changed")
    label = region.get(
        "kind_label",
        f"changed region ({region['tiles']} tiles, score {region['score']})",
    )
    detail = f"{region['tiles']} tiles, score {region['score']}"
    return {
        "id": f"c{index:03d}",
        "kind": kind,
        "severity": region["severity"],
        "location": {
            "x": round(region["x"] * scale),
            "y": round(region["y"] * scale),
            "x2": round(region["x2"] * scale),
            "y2": round(region["y2"] * scale),
        },
        "label": f"{label} ({detail})",
        "score": region["score"],
    }


def metadata_change(index: int, label: str, severity: str = "low") -> dict:
    return {"id": f"c{index:03d}", "kind": "metadata", "severity": severity,
            "location": None, "label": label, "score": None}


def build_result(a: dict, b: dict, changes: list[dict], raster: dict) -> dict:
    counts: dict[str, int] = {}
    for change in changes:
        counts[change["kind"]] = counts.get(change["kind"], 0) + 1
    return {
        "schema": SCHEMA,
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "mode": "pdf",
        "a": a,
        "b": b,
        "raster": raster,
        "changes": changes,
        "summary": counts,
    }


def write_json(result: dict, path: Path) -> None:
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False),
                    encoding="utf-8")


def summary_text(result: dict) -> str:
    lines = [
        f"drawing-rev-diff {result['generated']}",
        f"A: {result['a']['label']}  ({result['a']['sha256'][:12]})",
        f"B: {result['b']['label']}  ({result['b']['sha256'][:12]})",
    ]
    if not result["changes"]:
        lines.append("No changes detected.")
    else:
        counts = ", ".join(f"{v} {k}" for k, v in result["summary"].items())
        lines.append(f"{len(result['changes'])} change(s): {counts}")
        for change in result["changes"]:
            loc = change["location"]
            where = f" at ({loc['x']},{loc['y']})-({loc['x2']},{loc['y2']})" if loc else ""
            lines.append(
                f"  [{change['severity'].upper():6}] {change['kind']}{where}: {change['label']}"
            )
    return "\n".join(lines) + "\n"
