---
name: drawing-rev-diff
description: >-
  Compare two revisions of a construction drawing PDF and see exactly what
  changed: one command renders both revisions, pixel-diffs them into ranked
  changed-region rectangles, and writes a throwaway self-contained HTML
  overlay viewer with layer tools (red/blue tint, per-layer opacity sliders,
  flicker/blink, side-by-side and difference modes, zoom/pan, click-to-zoom
  change list) plus a structured diff.json change report and a plain-text
  summary. Use when the user wants to diff drawing revisions, compare two
  PDFs of a drawing, see what changed between rev A and rev B, overlay old
  and new drawings, or review redlines/as-builts against an earlier issue.
  PDF inputs only in this build. Python 3.10+; deps: pymupdf.
license: MIT
---

# drawing-rev-diff — Drawing Revision Overlay Diff

*Developed by the [qcdatabase.ai](https://qcdatabase.ai) team.*

One command turns two PDF drawing revisions into a light-table overlay you
can manipulate — and an auditable change report. The viewer is a throwaway
single HTML file (both rasters embedded, zero dependencies to open); the
`diff.json` report is the machine-readable record of what changed.

## Read these references before acting

| Reference | Read it for |
|---|---|
| `references/diff_schema.md` | The `revdiff/1` change report format and its coordinate space. |
| `references/viewer_guide.md` | What every viewer control does and how to fix noisy results. |

## Scripts

| Script | Does |
|---|---|
| `scripts/diff.py` | Compare two PDFs (or a directory holding two) into `diff.html` + `diff.json` + `summary.txt`. |
| `scripts/serve.py` | Local web UI (127.0.0.1:8765): upload two drawing sets (multi-page PDFs) in the browser and page through the sheet-by-sheet overlay diff (prev/next, slider, arrow keys). Use when the user wants to pick the files themselves or compare a whole set. |

## Quick start

```bash
python scripts/diff.py revA.pdf revB.pdf                # -> ./revdiff_out/
python scripts/diff.py drawings_dir -o out --open       # two PDFs in a folder; open viewer
python scripts/diff.py A.pdf B.pdf --page 2 --json-only # report only, page 2
```

Outputs: `diff.html` (the overlay viewer), `diff.json` (`revdiff/1` schema),
`summary.txt` (also printed to stdout — read it to report findings without
opening the viewer).

## How it works

Each revision is rendered twice with pymupdf: a display raster (default 200
DPI) embedded in the viewer and a grayscale diff raster (default 150 DPI).
The diff rasters are compared on a 16 px tile grid; tiles whose mean absolute
intensity delta exceeds the threshold merge (8-connected) into changed-region
rectangles, ranked high/medium/low by score tertiles. Byte-identical files
short-circuit to "no change". B is rendered at a compensating DPI when page
sizes differ so the overlays line up; aspect-ratio and page-count mismatches
are reported as `metadata` changes.

## Tuning

| Flag | When |
|---|---|
| `--threshold` (default 12) | Raise to 20-30 for scanned/noisy drawings that report changes everywhere. |
| `--dpi` (default 150) | Lower to 100 for very large sheets (faster, coarser regions). |
| `--render-dpi` (default 200) | Raise for crisper zoomed viewing (bigger HTML file). |
| `--page N` | Compare a specific sheet of multi-page PDFs. |
| `--tile` (default 16) | Smaller tiles = tighter region boxes, slower diff. |

## Limits

- **PDF inputs only** in this build. The `revdiff/1` schema already reserves
  `added/removed/moved/changed` kinds for future structured modes (.weldb
  revision grids, .zipmap item diffs).
- Severity ranks changes within one comparison, not across drawings.
- Sheets with different aspect ratios are compared over the overlapping
  region only, with a `metadata` warning.

## Worked example

`examples/pdf_pair/` ships a synthetic two-revision vessel drawing (rev B
moves nozzle N1, adds nozzle N2, deletes a note, and reissues the title
block). `examples/make_examples.py` regenerates it.

```bash
python scripts/diff.py examples/pdf_pair -o out
```
