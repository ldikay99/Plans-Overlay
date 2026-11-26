"""Regenerate a realistic multi-sheet drawing set for the demo.

Rev A: two dense architectural sheets (floor plan with walls, doors, windows,
dimension strings, grid bubbles, room labels, notes; reflected ceiling plan
with a tile grid, fixtures and diffusers).
Rev B: the same set after a real revision cycle — a door moved down the wall,
two ceiling fixtures merged into one, a window resized, a note deleted, a
dimension edited, revision clouds added. Dense enough to stand in for a real
construction set when testing the viewer.

Usage: python make_examples.py
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

OUT = Path(__file__).resolve().parent / "pdf_pair"
# D-size portrait (24x36 in) in points; paper_rect("arch-d") is not
# recognised by every pymupdf build, so the rect is explicit.
PAGE = pymupdf.Rect(0, 0, 576, 864)


def text(page, xy, s, size=8, bold=False):
    page.insert_text(xy, s, fontsize=size, fontname="hebo" if bold else "helv")


def walls(page, rects):
    for r in rects:
        page.draw_rect(r, width=2.2)


def dimension(page, x0, x1, y, label):
    page.draw_line((x0, y - 8), (x0, y + 8), width=0.7)
    page.draw_line((x1, y - 8), (x1, y + 8), width=0.7)
    page.draw_line((x0, y), (x1, y), width=0.7)
    text(page, ((x0 + x1) / 2 - 18, y - 3), label, 7)


def door(page, x, y, length, vertical=True):
    """door leaf + swing arc, hinged at (x, y)."""
    shape = page.new_shape()
    if vertical:
        shape.draw_line((x, y), (x, y - length))
        shape.draw_curve((x, y - length), (x + length, y - length), (x + length, y))
    else:
        shape.draw_line((x, y), (x - length, y))
        shape.draw_curve((x - length, y), (x - length, y - length), (x, y - length))
    shape.finish(width=1.2)
    shape.commit()


def border(page, sheet_no, title, rev):
    page.draw_rect(pymupdf.Rect(18, 18, PAGE.width - 18, PAGE.height - 18), width=1.2)
    tb = pymupdf.Rect(PAGE.width - 168, PAGE.height - 108, PAGE.width - 18, PAGE.height - 18)
    page.draw_rect(tb, width=1)
    text(page, (tb.x0 + 8, tb.y0 + 22), title, 11, bold=True)
    # the sheet number is the largest text, like a real title block
    text(page, (tb.x0 + 8, tb.y0 + 46), f"SHEET {sheet_no}", 20, bold=True)
    text(page, (tb.x0 + 8, tb.y0 + 58), f"REV {rev}  ISSUED FOR REVIEW", 8)
    text(page, (tb.x0 + 8, tb.y0 + 74), "PROJECT 1417  BLDG A", 8)
    text(page, (tb.x0 + 8, tb.y0 + 88), "SCALE 1:50", 8)
    # grid bubbles along the top
    for i in range(8):
        x = 40 + i * 70
        page.draw_circle((x, 40), 9)
        text(page, (x - 4, 43), chr(65 + i), 8)
        page.draw_line((x, 49), (x, PAGE.height - 60), width=0.5)
    # general notes block
    text(page, (30, PAGE.height - 150), "GENERAL NOTES", 9, bold=True)
    for i, n in enumerate([
        "1. ALL DIMENSIONS TO FACE OF STUD.",
        "2. VERIFY ALL DIMENSIONS IN FIELD.",
        "3. COORDINATE OPENINGS WITH MEP.",
        "4. PROVIDE 2HR RATED ASSEMBLY AT CORR.",
        "5. SEALANTS PER SPEC 07 92 00.",
        "6. SCHEDULES REFER TO SHEET A-600.",
    ]):
        text(page, (30, PAGE.height - 136 + i * 12), n, 7)


def draw_plan(page, rev: str) -> None:
    border(page, "A-101", "FLOOR PLAN - LEVEL 1", rev)
    walls(page, [
        pymupdf.Rect(60, 90, 560, 120),    # top wall band
        pymupdf.Rect(60, 700, 560, 730),   # bottom wall band
        pymupdf.Rect(60, 90, 90, 730),     # left
        pymupdf.Rect(530, 90, 560, 730),   # right
        pymupdf.Rect(280, 90, 310, 400),   # vertical partition
        pymupdf.Rect(60, 400, 310, 428),   # horizontal partition
    ])
    for y in (200, 300, 500, 600):
        walls(page, [pymupdf.Rect(90, y, 280, y + 14)])
        walls(page, [pymupdf.Rect(310, y + 100, 530, y + 114)])
    door(page, 140, 130, 36)
    door(page, 240, 730, 34, vertical=False)
    if rev == "A":
        door(page, 370, 130, 40)            # original position
    else:
        door(page, 370, 230, 40)           # REV B: door moved down the wall
    # windows along the top band
    for i in range(6):
        x = 120 + i * 70
        w = 40 if (rev == "B" and i == 3) else 30
        page.draw_rect(pymupdf.Rect(x, 98, x + w, 112), width=1)
        text(page, (x + 4, 108), f"W{i+1}", 6)
    text(page, (120, 160), "CONF 101", 10, bold=True)
    text(page, (120, 172), "12'-0\" x 14'-0\"", 7)
    text(page, (330, 160), "OPEN OFFICE", 10, bold=True)
    text(page, (330, 172), "28'-0\" x 22'-0\"" if rev == "A" else "28'-6\" x 22'-0\"", 7)
    # desk grid (density)
    for row in range(4):
        for col in range(4):
            x, y = 330 + col * 48, 480 + row * 50
            page.draw_rect(pymupdf.Rect(x, y, x + 30, y + 16), width=0.7)
            page.draw_circle((x + 38, y + 8), 7, width=0.7)
    # plumbing
    for i in range(5):
        page.draw_circle((100 + i * 40, 640), 10, width=0.8)
        page.draw_line((90 + i * 40, 640), (110 + i * 40, 640), width=0.4)
    dimension(page, 60, 280, 750, "22'-0\"")
    dimension(page, 280, 560, 750, "22'-0\"")
    dimension(page, 60, 560, 770, "40'-0\"" if rev == "A" else "40'-6\"")
    if rev == "B":  # revision clouds
        page.draw_rect(pymupdf.Rect(340, 200, 460, 260), width=0.9)
        text(page, (410, 250), "R1", 9, bold=True)
        page.draw_rect(pymupdf.Rect(340, 460, 460, 560), width=0.9)
        text(page, (410, 550), "R2", 9, bold=True)
    if rev == "A":  # note deleted in B
        text(page, (330, 660), "NOTE 12: CONFIRM CEILING TYPE AT OFFICE", 8)
    # wall hatch (density)
    for y in range(95, 118, 4):
        page.draw_line((62, y), (558, y), width=0.25)
        page.draw_line((62, y + 605), (558, y + 605), width=0.25)


def draw_reflect(page, rev: str) -> None:
    border(page, "A-102", "REFLECTED CEILING PLAN", rev)
    for x in range(60, 560, 20):
        page.draw_line((x, 90), (x, 730), width=0.3)
    for y in range(90, 730, 20):
        page.draw_line((60, y), (560, y), width=0.3)
    for row in range(8):
        for col in range(10):
            x, y = 75 + col * 50, 110 + row * 76
            w, h = (26, 10) if (row + col) % 2 else (12, 26)
            page.draw_rect(pymupdf.Rect(x, y, x + w, y + h), width=0.8)
    for i in range(6):
        x, y = 110 + (i % 3) * 150, 200 + (i // 3) * 240
        page.draw_circle((x, y), 13, width=0.8)
        page.draw_line((x - 13, y), (x + 13, y), width=0.5)
        text(page, (x - 6, y + 24), f"SD-{i+1}", 6)
    if rev == "A":  # two fixtures merged into one in B
        page.draw_rect(pymupdf.Rect(90, 680, 190, 690), width=0.8)
        page.draw_rect(pymupdf.Rect(210, 680, 310, 690), width=0.8)
    else:
        page.draw_rect(pymupdf.Rect(90, 680, 240, 690), width=0.8)
    text(page, (100, 96), "CEILING GRID 2x2 ACT", 7)
    text(page, (100, 748), "Fixture schedule per sheet A-600", 7)


def make_set(path: str, rev: str) -> None:
    doc = pymupdf.open()
    draw_plan(doc.new_page(width=PAGE.width, height=PAGE.height), rev)
    draw_reflect(doc.new_page(width=PAGE.width, height=PAGE.height), rev)
    doc.save(path)
    doc.close()


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    make_set(str(OUT / "revA.pdf"), "A")
    make_set(str(OUT / "revB.pdf"), "B")
    print(f"wrote {OUT / 'revA.pdf'} and {OUT / 'revB.pdf'}")
