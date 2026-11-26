# Viewer guide

The sheet viewer runs as a plain HTML/CSS/JS page served by the local server
(`scripts/serve.py`), or as `diff.html` written by the CLI next to its rasters.
The rasters ride along as `a.png` / `b.png` next to `diff.json`, referenced by
URL — the page itself weighs a few KB.

## The git-diff contract

Every change is coloured by **what happened**, the same convention everywhere
(legend, chips, list rows, region outlines):

| Colour | kind | Meaning |
|---|---|---|
| red | `removed` | element deleted in Rev B |
| green | `added` | element new in Rev B |
| purple | `moved` | same shape at a new position — old and new spot are joined by a dashed connector |
| amber | `changed` | edited in place |

## Layers

Inside one zoomable canvas:

1. **A** — revision A's raster, tinted red (configurable stacking; the
   **A on top / B on top** button flips which revision draws over the other).
2. **B** — revision B's raster, tinted blue.
3. **highlights** — the magenta hot-tile mask plus kind-coloured outlines
   around each merged change region, and purple connectors for moved elements.

With tint on, both rasters multiply-blend over white: linework common to both
revisions goes dark, strokes only in A stay red, strokes only in B stay blue —
the classic light-table overlay effect.

## Toolbar

| Control | Does |
|---|---|
| A / B checkboxes + sliders | Per-layer visibility and opacity (A 100%, B 60% by default). |
| tint | Toggle the red/blue recoloring (off = original colors). |
| A on top / B on top | Which revision draws on top of the other. |
| flicker | Blink A and B at 500 ms — small changes pop. **Spacebar** toggles it too. |
| Overlay / Side-by-side / Difference | Overlay = stacked layers. Side-by-side = A left, B right, one shared zoom/pan. Difference = rasters dimmed to 20%, highlights full strength. |
| Fit | Reset the view to fit the sheet. |

## Sidebar

The kind chips (`removed (n)`, `added (n)`, `moved (n)`, `changed (n)`) filter
the region outlines, the connectors and the list at once. Rows are ranked by
severity and impact; click one to zoom to that region and pulse its outline.
Metadata observations (identical files, aspect mismatch, page count
differences) are listed unclickably at the bottom.

## Navigation

Mouse wheel zooms about the cursor; drag pans; both panes stay in sync in
side-by-side mode. On the set page, ← / → step through sheets and **changed
◀◀ / ▶▶** jump to the next sheet that differs.

## When results look wrong

- **Everything is a change** on scanned/rasterized drawings: scanner noise —
  rerun with a higher threshold (e.g. 20–30) or a lower diff DPI.
- **A moved element shows as two changes**: the connector did not find twins —
  lower the DPI slightly (big elements signature-match better) or check that
  the sheets really are the same drawing.
- **Aspect-ratio mismatch warning**: the sheets are different shapes; only the
  overlapping region was compared and alignment may be off.
- **Wrong sheets compared**: use the Pick sheets control on the set page to
  overlay any sheet of A with any sheet of B.
