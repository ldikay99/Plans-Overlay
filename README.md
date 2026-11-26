# Plans Overlay

Compare two revisions of a construction drawing set and see exactly what changed — sheet by sheet, in a light-table overlay viewer you can run locally in the browser.

Based on [drawing_rev_diff](https://github.com/ProcessQualitySolutions/drawing_rev_diff) by the qcdatabase.ai team (MIT), extended with a local upload UI for whole multi-page drawing sets.

## Original tool: drawing-rev-diff — Drawing Revision Overlay Diff

*Developed by the [qcdatabase.ai](https://qcdatabase.ai) team.*

An AI-agent **skill** (Claude Code / Claude Agent SDK) that compares two
revisions of a construction drawing PDF and shows exactly what changed. One
command produces:

- **`diff.html`** — a throwaway, self-contained overlay viewer: rev A tinted
  red, rev B tinted blue over a light-table multiply blend, per-layer opacity
  sliders, flicker/blink mode, side-by-side and difference views, wheel
  zoom/drag pan, and a ranked change list that zooms to each region.
- **`diff.json`** — a structured `revdiff/1` change report (regions in
  display-pixel coordinates, severity-ranked).
- **`summary.txt`** — the plain-text change list.

Detection is a pure-Python tile-based pixel diff over pymupdf rasters — no
numpy, no Pillow, no chart or diff libraries.

## Quick start

```bash
pip install pymupdf
python scripts/diff.py examples/pdf_pair -o out --open
```

### Upload UI (whole drawing sets)

Prefer the browser? Start the local upload page, drop the previous set as
rev A and the new set as rev B, and click **Compare**:

```bash
python scripts/serve.py --open          # http://127.0.0.1:8765
```

Every page is compared against the same page number in the other set (same
pipeline as `diff.py`). The result page shows one sheet at a time in the
overlay viewer with **Prev / Next** buttons, a slider, arrow keys (← →),
"changed ◀◀ / ▶▶" jumps that skip unchanged sheets, and a sheet strip coloured
by severity (red = high, orange = changes, green = none, purple = sheet only
in one set). Sheets are processed in the background; jumping ahead moves that
sheet to the front of the queue. Downloads: per-sheet `diff.json` and an
all-sheets `summary.txt`. Binds to localhost only; results are cleared when
the server stops.

See `SKILL.md` for the agent-facing instructions, `references/diff_schema.md`
for the report format, and `references/viewer_guide.md` for the viewer
controls.

## License

MIT.

## Repository

[github.com/ProcessQualitySolutions/drawing_rev_diff](https://github.com/ProcessQualitySolutions/drawing_rev_diff)
