# diff.html viewer guide

The viewer is a throwaway single file: both revision rasters, the change
report, and the hot-tile mask are embedded, so it opens anywhere with no
server and no network.

## Layers

Three layers stack inside one zoomable canvas:

1. **A** — revision A's raster, tinted red.
2. **B** — revision B's raster, tinted blue.
3. **highlights** — the magenta hot-tile mask plus severity-colored outlines
   around each merged change region.

With tint on, both rasters multiply-blend over white: linework common to both
revisions goes dark, strokes only in A stay red, strokes only in B stay blue —
the classic light-table overlay effect.

## Toolbar

| Control | Does |
|---|---|
| A / B / highlights checkboxes + sliders | Per-layer visibility and opacity (defaults A 100%, B 60%, highlights 80%). |
| tint | Toggle the red/blue recoloring (off = original colors). |
| swap | Swap the A/B stacking order. |
| flicker | Blink A and B at 500 ms — small changes pop. **Spacebar** toggles it too. |
| Overlay / Side-by-side / Difference | Overlay = stacked layers. Side-by-side = A left, B right, one shared zoom/pan. Difference = rasters dimmed to 20%, highlights full strength. |
| Fit | Reset the view to fit the sheet. |

## Sidebar

Change regions ranked by severity and impact. Click a row to zoom to that
region and pulse its outline; the high/medium/low chips filter the list and
the outlines. Metadata observations (identical files, aspect mismatch, page
count differences) are listed unclickably at the bottom.

## Navigation

Mouse wheel zooms about the cursor; drag pans; both panes stay in sync in
side-by-side mode.

## When results look wrong

- **Everything is a change** on scanned/rasterized drawings: scanner noise —
  rerun with a higher `--threshold` (e.g. 20-30) or lower `--dpi`.
- **Aspect-ratio mismatch warning**: the sheets are different shapes; only the
  overlapping region was compared and alignment may be off.
- **Wrong sheet compared**: multi-page sets need `--page N`.
