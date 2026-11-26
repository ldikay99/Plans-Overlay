# The revdiff/1 change report schema (diff.json)

```jsonc
{
  "schema": "revdiff/1",
  "generated": "2026-08-27T15:26:48",
  "mode": "pdf",                       // this build emits "pdf" only
  "a": { "label": "revA.pdf p1", "source": "path", "sha256": "…",
         "width": 2200, "height": 1700 },   // display raster pixels
  "b": { … },
  "raster": {
    "diff_dpi": 150, "render_dpi": 200,     // comparison vs display resolution
    "tile": 16, "threshold": 12,            // diff parameters used
    "space": "display pixels",              // coordinate space of locations
    "tile_grid": [138, 107]                 // diff tile columns x rows
  },
  "changes": [
    {
      "id": "c001",
      "kind": "region-changed",             // see kinds below
      "severity": "high",                   // high | medium | low
      "location": { "x": 768, "y": 277, "x2": 896, "y2": 469 },  // display px; null for metadata
      "label": "changed region (10 tiles, score 45.1)",
      "score": 45.1                         // mean tile intensity delta 0-255; null for metadata
    }
  ],
  "summary": { "region-changed": 8 }        // count per kind
}
```

## Change kinds

| kind | Meaning | Emitted by this build |
|---|---|---|
| `region-changed` | A rectangular area of the raster differs between revisions. | yes (pixel diff) |
| `metadata` | A file-level observation: identical files, differing page counts, aspect-ratio mismatch. | yes |
| `added` / `removed` / `moved` / `changed` | Structured item-level changes. | **reserved** for future structured modes (.weldb grid diff, .zipmap item diff) so downstream consumers can already handle them |

## Severity

Pixel mode assigns severity by score tertiles across the regions found in one
run: the top third of scores is `high`, the middle `medium`, the bottom `low`.
Severity therefore ranks changes *within* a comparison; it is not calibrated
across different drawing pairs.

## Coordinate space

`location` rectangles are in **display raster pixels** of revision A's render
(`render_dpi`), top-left origin, y down — the same space the embedded viewer
images use, so a consumer can draw the boxes straight onto `diff.html`'s
rasters or its own render at the same DPI. Pixel-diff detection runs at
`diff_dpi` and regions are scaled up by `render_dpi / diff_dpi`.
