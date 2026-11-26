"""Build the sheet-diff viewer page.

The HTML/CSS/JS live as real files under ``revdiff/static``; this module only
injects the run data (diff result, image URLs) into the viewer template. The
rasters are served by the web server from disk, so the page weight is a few
KB instead of the tens of MB the base64-inline viewer used to be.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

_STATIC = Path(__file__).resolve().parent / "static"


def _read(name: str) -> str:
    return (_STATIC / name).read_text(encoding="utf-8")


def build_viewer_html(
    result: dict,
    img_a_url: str,
    img_b_url: str,
    tiles: dict,
    title: str,
    base_url: str = "/",
) -> str:
    """Render the sheet viewer page for one A/B comparison.

    ``img_a_url`` / ``img_b_url`` are URLs the web server serves the display
    rasters from (``a.png`` / ``b.png`` written next to diff.json).
    ``base_url`` makes the /static/ asset paths resolve when the viewer is
    served under /result/{id}/.
    """
    payload = {
        "result": result,
        "tiles": tiles,
        "wa": result["a"]["width"], "ha": result["a"]["height"],
        "wb": result["b"]["width"], "hb": result["b"]["height"],
    }
    # "</" must not appear literally inside a <script> block.
    diff_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    return (
        _read("viewer.html")
        .replace("__TITLE__", html.escape(title))
        .replace("__A_LABEL__", html.escape(result["a"]["label"]))
        .replace("__B_LABEL__", html.escape(result["b"]["label"]))
        .replace("__BASE__", base_url)
        .replace("__A_SRC__", img_a_url)
        .replace("__B_SRC__", img_b_url)
        .replace("__DIFF_JSON__", diff_json)
    )


def read_static(name: str) -> str:
    """Contents of one static asset, for servers that serve them inline."""
    return _read(name)
