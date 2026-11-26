"""Regenerate the synthetic two-revision example drawing pair (needs pymupdf).

The shipped revA.pdf / revB.pdf in pdf_pair/ were produced by this script.
Rev B differs from rev A by: one moved line, one added circle (a new nozzle),
one deleted note, and a changed revision block — a small but representative
mix of geometry and text changes for the diff engine to find.

Usage: python make_examples.py
"""

from __future__ import annotations

from pathlib import Path

import fitz  # pymupdf

OUT = Path(__file__).resolve().parent / "pdf_pair"
PAGE = fitz.paper_rect("letter-l")  # 792 x 612 pt landscape


def draw_common(page: fitz.Page) -> None:
    shape = page.new_shape()
    # border + title block
    shape.draw_rect(fitz.Rect(20, 20, 772, 592))
    shape.draw_rect(fitz.Rect(552, 532, 772, 592))
    shape.finish(width=1.2, color=(0, 0, 0))
    shape.commit()
    page.insert_text((560, 550), "DWG V-1417  VESSEL SHELL", fontsize=10)
    # vessel shell: two long horizontal seams and three circumferential welds
    shape = page.new_shape()
    shape.draw_rect(fitz.Rect(120, 160, 620, 400))
    for x in (245, 370, 495):
        shape.draw_line(fitz.Point(x, 160), fitz.Point(x, 400))
    shape.finish(width=1.5, color=(0, 0, 0))
    shape.commit()
    for i, x in enumerate((245, 370, 495), start=1):
        page.insert_text((x - 12, 150), f"CW-{i}", fontsize=9)
    page.insert_text((120, 430), "LONG SEAM LS-1", fontsize=9)


def make_rev_a() -> None:
    doc = fitz.open()
    page = doc.new_page(width=PAGE.width, height=PAGE.height)
    draw_common(page)
    page.insert_text((560, 566), "REV A  2026-05-02", fontsize=10)
    # nozzle N1 on top of the shell
    shape = page.new_shape()
    shape.draw_line(fitz.Point(300, 160), fitz.Point(300, 110))
    shape.draw_line(fitz.Point(285, 110), fitz.Point(315, 110))
    shape.finish(width=1.5, color=(0, 0, 0))
    shape.commit()
    page.insert_text((290, 100), "N1", fontsize=9)
    # a note that rev B deletes
    page.insert_text((120, 470), "NOTE 3: FIELD VERIFY SADDLE LOCATION", fontsize=9)
    doc.save(OUT / "revA.pdf")
    doc.close()


def make_rev_b() -> None:
    doc = fitz.open()
    page = doc.new_page(width=PAGE.width, height=PAGE.height)
    draw_common(page)
    page.insert_text((560, 566), "REV B  2026-07-19", fontsize=10)
    # nozzle N1 moved 80 pt to the right
    shape = page.new_shape()
    shape.draw_line(fitz.Point(380, 160), fitz.Point(380, 110))
    shape.draw_line(fitz.Point(365, 110), fitz.Point(395, 110))
    shape.finish(width=1.5, color=(0, 0, 0))
    shape.commit()
    page.insert_text((370, 100), "N1", fontsize=9)
    # new nozzle N2: circle on the right head
    shape = page.new_shape()
    shape.draw_circle(fitz.Point(575, 280), 22)
    shape.finish(width=1.5, color=(0, 0, 0))
    shape.commit()
    page.insert_text((567, 284), "N2", fontsize=9)
    # NOTE 3 deleted in rev B
    doc.save(OUT / "revB.pdf")
    doc.close()


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    make_rev_a()
    make_rev_b()
    print(f"wrote {OUT / 'revA.pdf'} and {OUT / 'revB.pdf'}")
