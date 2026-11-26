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
      "kind": "moved",                       // see kinds below
      "severity": "high",                     // high | medium | low
      "location": { "x": 768, "y": 277, "x2": 896, "y2": 469 },  // display px; null for metadata
      "label": "moved element (similar shape, new position) (10 tiles, score 45.1)",
      "score": 45.1                           // mean tile intensity delta 0-255; null for metadata
    }
  ],
  "summary": { "moved": 4, "removed": 2, "added": 2 }   // count per kind
}
```

## Change kinds

Regions are classified git-diff style by `revdiff.classify`:

| kind | Meaning | How it is detected |
|---|---|---|
| `removed` | ink in A, none in B — the element was deleted | ink share inside the region is one-sided |
| `added` | ink in B, none in A — the element is new | ink share inside the region is one-sided |
| `moved` | same shape at a new position | both sides have ink; a near-twin cluster signature (≥70% similar) sits elsewhere in the region |
| `changed` | ink on both sides that does not match | anything else: edited text, modified geometry |
| `region-changed` | legacy kind from earlier builds | accepted when reading old reports; no longer emitted |
| `metadata` | a file-level observation: identical files, differing page counts, aspect-ratio mismatch | always emitted |

At **set level** (the `items` of `status.json` and the combined summary), the
pairing itself reports `added` / `removed` / `moved` sheets with a `how`
field: `number`, `moved`, `order`, `position`.

## Severity

Pixel mode assigns severity by score tertiles across the regions found in one
run: the top third of scores is `high`, the middle `medium`, the bottom `low`.
Severity therefore ranks changes *within* a comparison; it is not calibrated
across different drawing pairs.

## Coordinate space

`location` rectangles are in **display raster pixels** of revision A's render
(`render_dpi`), top-left origin, y down — the same space the viewer images
(`a.png` / `b.png`, served next to `diff.json`) use, so a consumer can draw the
boxes straight onto those rasters or its own render at the same DPI.
Pixel-diff detection runs at `diff_dpi` and regions are scaled up by
`render_dpi / diff_dpi`.
