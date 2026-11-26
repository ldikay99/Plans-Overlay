"""PDF rasterization via pymupdf (lazy import).

Each revision is rendered twice: a display raster (embedded in the HTML
viewer) and a lower-DPI diff raster (pixel comparison). Raw grayscale pixel
access uses the Pixmap sample buffer directly — no numpy, no Pillow.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from . import RevDiffError

DEFAULT_DIFF_DPI = 150
DEFAULT_RENDER_DPI = 200


def _fitz():
    try:
        import fitz  # type: ignore  # pymupdf
    except ImportError as exc:
        raise RevDiffError(
            "pymupdf is required to compare PDF drawings: pip install pymupdf"
        ) from exc
    return fitz


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pdf_info(path: Path) -> tuple[int, float, float]:
    """(page_count, width_pt, height_pt) of the first page, as displayed."""
    fitz = _fitz()
    with fitz.open(str(path)) as doc:
        page = doc[0]
        return doc.page_count, float(page.rect.width), float(page.rect.height)


def page_size(path: Path, page_no: int) -> tuple[float, float]:
    """(width_pt, height_pt) of one 1-based page, as displayed."""
    fitz = _fitz()
    with fitz.open(str(path)) as doc:
        if not 1 <= page_no <= doc.page_count:
            raise RevDiffError(
                f"{path.name}: page {page_no} out of range (1-{doc.page_count})"
            )
        rect = doc[page_no - 1].rect
        return float(rect.width), float(rect.height)


def render_page(path: Path, page_no: int, dpi: float, gray: bool) -> dict:
    """Render one page. Returns width/height plus raw samples or PNG bytes.

    gray=True  -> {"width", "height", "stride", "samples"}  (1 byte/pixel)
    gray=False -> {"width", "height", "png"}                (RGB PNG bytes)
    """
    fitz = _fitz()
    with fitz.open(str(path)) as doc:
        if not 1 <= page_no <= doc.page_count:
            raise RevDiffError(
                f"{path.name}: page {page_no} out of range (1-{doc.page_count})"
            )
        page = doc[page_no - 1]
        colorspace = fitz.csGRAY if gray else fitz.csRGB
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom),
                              colorspace=colorspace, alpha=False)
        out = {"width": pix.width, "height": pix.height}
        if gray:
            out["stride"] = pix.stride
            out["samples"] = bytes(pix.samples)
        else:
            out["png"] = pix.tobytes("png")
        return out
