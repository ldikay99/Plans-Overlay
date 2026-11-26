# Plans Overlay

**Drop in two revisions of a drawing set and watch every change get drawn in colour.**

Red for what was taken out. Green for what is new. Violet for what moved —
with a connector between the old and new spot. Amber for what was edited in
place. The same way a code review paints deleted lines red and new lines
green, Plans Overlay reads the drawing for you: you don't interpret the diff,
you just look at it.

![The viewer in action](docs/screenshot-viewer.png)

Plans Overlay pairs every sheet by its title-block number (A-101 ↔ A-101,
even when sheets were inserted, removed or reordered), ranks the changes by
severity, and lets you zoom straight to each one from the list — overlay,
side by side, pure difference, or flicker. No more squinting at two PDFs
stacked on top of each other, or flipping tabs to spot what the engineer
"only tweaked a little".

| Colour | Meaning |
|---|---|
| red | element **removed** in the new revision |
| green | element **added** in the new revision |
| violet | element **moved** — same shape at a new position, old and new spot connected |
| amber | element **changed** in place |

## Quick start

You need Python 3.9 or newer and one dependency.

```bash
git clone https://github.com/ldikay99/Plans-Overlay.git
cd Plans-Overlay
pip install pymupdf
python tests/smoke_test.py      # ends with "All checks passed."
python scripts/serve.py --open  # opens http://127.0.0.1:8765
```

Drop the **older** set in **Rev A** and the **newer** set in **Rev B**, click
**Compare revisions**. Stop the server with Ctrl+C.

![The upload page](docs/screenshot-upload.png)

### CLI instead of the browser

```bash
python scripts/diff.py old-set.pdf new-set.pdf -o out
```

writes `diff.html` (viewer), `diff.json` (structured `revdiff/1` report),
`summary.txt` (plain-text change list) and the display rasters into `out/`.

## What it detects

- **Sheet-level**: added sheets, removed sheets, moved sheets (reordered
  numbering), sheets with unreadable numbers — all reported before you even
  look at the drawings.
- **Sheet contents**: geometry and text changes, classified per region as
  removed / added / moved / changed, ranked high / medium / low by pixel
  severity, with zoom-to-region from the change list.
- **File-level**: byte-identical sets, page-count mismatches, aspect-ratio
  mismatches, and "Rev A looks newer than Rev B" warnings from the PDF dates.

Detection is a pure-Python tile-based pixel diff over pymupdf rasters — no
numpy, no Pillow, no chart or diff libraries — and the web UI is plain
HTML/CSS/JS with no build step.

## How it works

![Architecture](docs/architecture.svg)

The package reads as the pipeline it is — each module owns one thing:

| Module | Responsibility |
|---|---|
| `revdiff/sheets` | read sheet numbers from title blocks, pair the two sets |
| `revdiff/raster` | PDF → pixels (pymupdf, lazy import) |
| `revdiff/pixdiff` | tile-grid pixel diff, hot tiles, merged regions |
| `revdiff/classify` | colour classification of each region (the heart of it) |
| `revdiff/model` | the `revdiff/1` report schema |
| `revdiff/compare` | the library-level pipeline (CLI and server share it) |
| `revdiff/upload` | multipart upload parsing (spool + mmap, zero memory pressure) |
| `revdiff/runs` | per-comparison state, priority scheduling of background work |
| `revdiff/server` | HTTP routing only |
| `revdiff/static` | the frontend: plain files, no build, no npm |

`classify` looks inside each changed region before calling it a change: it
measures the ink on both sides (removed has ink only in A, added only in B),
and when both sides have ink it compares coarse cluster signatures — a
near-twin at a different position means the element **moved**, and the viewer
draws a connector between the old and new spot.

## Options

On the upload page (Advanced options), or as CLI flags:

- **Threshold** — mean tile delta that counts as changed. Raise it for noisy
  scans (default 12).
- **Diff DPI** — resolution of the comparison raster. Lower = faster
  (default 150).
- **Viewer DPI** — resolution of the display raster (default 200).
- **Match sheets by** — sheet number (recommended) or page order.
- **Title** — a name for the comparison.

In the viewer: per-layer visibility and opacity, red/blue tinting, "A on top /
B on top" stacking control, flicker (or spacebar), side by side, difference
mode, and filter chips per change type.

## Claude skill

`plans_overlay.skill` packages this as a Claude skill: unzip it into
`~/.claude/skills/` (Claude Code) or upload it under Settings → Capabilities →
Skills (claude.ai), then ask Claude to "compare these two drawing sets".

## Credits

Based on [drawing_rev_diff](https://github.com/ProcessQualitySolutions/drawing_rev_diff)
by the qcdatabase.ai team (MIT), extended with a local upload UI for whole
multi-page sets, colour-coded change classification, and a rebuilt viewer.
