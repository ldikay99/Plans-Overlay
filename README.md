# Plans Overlay

Compare two revisions of a construction drawing set and see exactly what changed — sheet by sheet, in a light-table overlay viewer you can run locally in the browser.

Based on [drawing_rev_diff](https://github.com/ProcessQualitySolutions/drawing_rev_diff) by the qcdatabase.ai team (MIT), extended with a local upload UI for whole multi-page drawing sets.

## Getting started

You need Python 3.9 or newer.

```bash
git clone https://github.com/lauriyis21-creator/Plans-Overlay.git
cd Plans-Overlay
python3 -m venv .venv
.venv/bin/pip install pymupdf            # Windows: .venv\Scripts\pip install pymupdf
.venv/bin/python tests/smoke_test.py     # should end with "All checks passed."
.venv/bin/python scripts/serve.py --open # opens http://127.0.0.1:8765
```

Drop the **older** set in **Rev A** (red) and the **newer** set in **Rev B**
(blue), click **Compare**. Stop the server with Ctrl+C.

To use it as a Claude skill, unzip `plans_overlay.skill` into
`~/.claude/skills/` (Claude Code) or upload it under Settings → Capabilities →
Skills (claude.ai), and ask Claude to "compare these two drawing sets".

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

Sheets are **paired by sheet number**, read from each title block
(`A-216.00`, `E-110`, `S2.01`…), so sheets added, removed or reordered between
issues don't throw the rest of the set out of step:

- same number in both sets → compared, even if it moved to another page;
- only in the new set → shown as **added** (with a preview), only in the old
  set → **removed**;
- pages without a readable number (covers, scanned sheets with no text layer)
  are paired by position within the same gap and flagged to double-check;
- repeated sheet numbers are flagged.

If most pages have no readable number it falls back to page order (also
selectable under **Options**). Put the older set in Rev A; if the PDF dates
suggest they're reversed you get a warning and a **⇄ Swap A/B** button.

The result page shows one sheet at a time in the overlay viewer with
**Prev / Next** buttons, a slider, arrow keys (← →), "changed ◀◀ / ▶▶" jumps
that skip unchanged sheets, and a sheet strip coloured by severity (red =
high, orange = changes, green = none, purple = added/removed). 
**🔍 Pick sheets** opens a manual picker: every page of set A in one dropdown
and every page of set B in another (labelled with page and sheet number, each
with a filter box — type `A-21` to narrow it), so you can overlay any sheet of
A against any sheet of B; **Back to matched** returns to the automatic
pairing. Manual pairs are cached and keep their URL (`?a=44&b=46`) on reload.

Sheets are
processed in the background; jumping ahead moves that sheet to the front of
the queue. Downloads: per-sheet `diff.json` and an
all-sheets `summary.txt`. Binds to localhost only; results are cleared when
the server stops.

See `SKILL.md` for the agent-facing instructions, `references/diff_schema.md`
for the report format, and `references/viewer_guide.md` for the viewer
controls.

## License

MIT.

## Repository

[github.com/ProcessQualitySolutions/drawing_rev_diff](https://github.com/ProcessQualitySolutions/drawing_rev_diff)
