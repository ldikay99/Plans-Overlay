---
name: plans-overlay
description: >-
  Compare two revisions of construction drawings and see exactly what
  changed. Single sheets: one command renders both revisions, pixel-diffs
  them into changed-region rectangles, each classified by what happened (removed =
  red, added = green, moved = purple with a connector, changed = amber),
  and writes an HTML overlay viewer (red/blue tint, opacity sliders,
  flicker, side-by-side and difference modes, zoom/pan, click-to-zoom
  change list with kind chips) plus a diff.json report. Whole drawing sets:
  a local upload page pairs the two sets by the sheet number in each title
  block (handles added, removed and reordered sheets), and pages through
  the overlay sheet by sheet, with a manual picker to overlay any sheet of
  A against any sheet of B. Use when the user wants to diff drawing
  revisions or bulletins, compare two PDFs or two drawing sets, see what
  changed between rev A and rev B, overlay old and new drawings, or review
  redlines/as-builts against an earlier issue. PDF inputs only.
  Python 3.9+; deps: pymupdf.
license: MIT
---

# Plans Overlay — Drawing Revision Overlay Diff

*Based on drawing-rev-diff by the [qcdatabase.ai](https://qcdatabase.ai) team (MIT).*

One command turns two PDF drawing revisions into a light-table overlay you
can manipulate — and an auditable change report. Every changed region is
classified the way git classifies a diff: **removed** (red, only in the old
revision), **added** (green, only in the new one), **moved** (purple, same
shape at a new position — the viewer draws a connector between the two spots)
or **changed** (amber, edited in place). The `diff.json` report is the
machine-readable record of what changed, in the same vocabulary.

## Read these references before acting

| Reference | Read it for |
|---|---|
| `references/diff_schema.md` | The `revdiff/1` change report format, the change kinds and the coordinate space. |
| `references/viewer_guide.md` | What every viewer control does and how to fix noisy results. |

## Scripts

| Script | Does |
|---|---|
| `scripts/diff.py` | Compare two PDFs (or a directory holding two) into `diff.html` + `diff.json` + `summary.txt` + rasters. |
| `tests/smoke_test.py` | End-to-end check of the CLI and the upload server; run after setup. |
| `scripts/serve.py` | Local web UI (127.0.0.1:8765): upload two drawing sets (multi-page PDFs) in the browser and page through the sheet-by-sheet overlay diff (prev/next, slider, arrow keys). Use when the user wants to pick the files themselves or compare a whole set. |

## Setup (first use on a machine)

```bash
python -m venv .venv && .venv/bin/pip install pymupdf     # Windows: .venv\Scripts\pip
.venv/bin/python tests/smoke_test.py                         # must end "All checks passed."
```

Use the venv's python for every command below. If `import pymupdf` fails,
install it before doing anything else.

## Whole drawing sets — the upload page (preferred for sets / bulletins)

When the user wants to compare two drawing *sets* (multi-page PDFs, e.g.
Bulletin 1 vs Bulletin 2), or wants to pick the files themselves, start the
local server **in the background** (it runs until stopped) and give the user
the URL:

```bash
python scripts/serve.py --open            # http://127.0.0.1:8765 (use --port N if busy)
```

Tell the user to put the **older** set in Rev A (red) and the **newer** set
in Rev B (blue). What they get:

- sheets paired by the sheet number read from each title block
  (`revdiff.sheets`), so added / removed / reordered sheets stay aligned;
  added and removed sheets are listed with a preview; unnumbered pages
  (covers, scanned sheets) pair by position and are flagged to double-check;
- Prev / Next, slider, ← → keys, "changed ◀◀ / ▶▶" jumps, a sheet strip
  coloured by severity, per-sheet `diff.json` and an all-sheets `summary.txt`;
- in the sheet viewer, every region carries its colour kind: red = removed,
  green = added, purple = moved (with old↔new connector), amber = changed;
  the kind chips filter outlines, connectors and the change list at once;
- **Pick sheets**: dropdowns of every page of A and of B with filter boxes,
  to overlay any sheet of A against any sheet of B;
- **⇄ Swap A/B** (also suggested automatically when the PDF dates look reversed).

Results live in a temp folder and are deleted when the server stops; the
server only listens on 127.0.0.1. You can read a finished run yourself at
`http://127.0.0.1:8765/result/<id>/status.json` and `.../summary.txt` —
each processed page's status also lists the change `kinds` found on it.

## Quick start

```bash
python scripts/diff.py revA.pdf revB.pdf                # -> ./revdiff_out/
python scripts/diff.py drawings_dir -o out --open       # two PDFs in a folder; open viewer
python scripts/diff.py A.pdf B.pdf --page 2 --json-only # report only, page 2
```

Outputs: `diff.html` (the overlay viewer, referencing `a.png`/`b.png` in the
same folder), `diff.json` (`revdiff/1` schema), `summary.txt` (also printed to
stdout — read it to report findings without opening the viewer).

## How it works

Each revision is rendered twice with pymupdf: a display raster (default 200
DPI) served next to the viewer and a grayscale diff raster (default 150 DPI).
The diff rasters are compared on a 16 px tile grid; tiles whose mean absolute
intensity delta exceeds the threshold merge (8-connected) into changed-region
rectangles. `revdiff.classify` then looks inside each region: ink only in A =
`removed`, ink only in B = `added`, and when both sides have ink, near-twin
cluster signatures at different positions = `moved` (the viewer connects the
two spots); everything else is `changed`. Regions are ranked high/medium/low
by score tertiles. Byte-identical files short-circuit to "no change". B is
rendered at a compensating DPI when page sizes differ so the overlays line
up; aspect-ratio and page-count mismatches are reported as `metadata` changes.

## Tuning

| Flag | When |
|---|---|
| `--threshold` (default 12) | Raise to 20-30 for scanned/noisy drawings that report changes everywhere. |
| `--dpi` (default 150) | Lower to 100 for very large sheets (faster, coarser regions). |
| `--render-dpi` (default 200) | Raise for crisper zoomed viewing (bigger rasters). |
| `--page N` / `--page-b M` | Compare page N of A (against page M of B; default the same page). |
| `--tile` (default 16) | Smaller tiles = tighter region boxes, slower diff. |

## Limits

- **PDF inputs only** in this build.
- A moved element can occasionally classify as `changed` when the shape
  changes too much between positions; the connector is only drawn between
  regions classified as `moved`.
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
