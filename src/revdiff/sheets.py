"""Read sheet numbers from title blocks and pair two drawing sets by sheet.

Drawing sets rarely keep the same page order between issues: sheets are
added, removed, or moved. Pairing page N with page N then compares the wrong
sheets for everything after the first insertion. This module reads each
page's sheet number (e.g. ``A-216.00``, ``E-110``, ``S2.01``) and pairs the
sets by that number instead.

Detection, per page: every text span (and every joined text line) that looks
like a sheet number is a candidate. The set's dominant *shape* (letters ->
``A``, digits -> ``9``, e.g. ``A-999.99``) is learned from each page's
largest-font candidate, then each page takes its largest candidate with a
dominant shape. Title-block sheet numbers are the biggest text of that shape
on a sheet, while detail tags and references are small.

Pairing: an order-preserving alignment (difflib) over the two sequences of
sheet numbers; sheets present in both sets but moved are paired too.
Unnumbered pages (covers, scanned sheets with no text layer) pair by position
within the same aligned gap; anything left is "added" or "removed".
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from pathlib import Path

from .raster import _fitz

# Letter prefix (1-3, optional discipline digit/dot forms like S2.01 below),
# separator, number with optional decimal part and optional suffix letter.
SHEET_RE = re.compile(r"^[A-Z]{1,3}[-. ]?\d{1,4}(?:[.-]\d{1,3})?[A-Z]?$")
# Pages where fewer than this share of sheets has a number fall back to order.
MIN_NUMBERED_SHARE = 0.5


def _shape(text: str) -> str:
    """Format of a sheet number: "DM-101.00" and "A-216.00" both -> "A-9.9"."""
    return re.sub(r"9+", "9", re.sub(r"A+", "A",
                  re.sub(r"\d", "9", re.sub(r"[A-Z]", "A", text))))


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text.strip().upper())


def _page_candidates(page) -> list[tuple[float, str]]:
    """(font size, text) for every sheet-number-looking span or line."""
    found = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            for span in spans:
                size = round(span["size"], 1)
                text = _normalize(span["text"])
                if SHEET_RE.match(text):
                    found.append((size, text))
                else:  # "SHEET A-101", "DWG NO. A-101"
                    for word in span["text"].split():
                        word = _normalize(word)
                        if SHEET_RE.match(word):
                            found.append((size, word))
            if len(spans) > 1:  # numbers split across spans: "A-" + "216.00"
                text = _normalize("".join(s["text"] for s in spans))
                if SHEET_RE.match(text):
                    found.append((round(max(s["size"] for s in spans), 1), text))
    return found


def read_sheet_numbers(path: Path) -> list[str | None]:
    """Sheet number of every page (None when no number could be read)."""
    fitz = _fitz()
    with fitz.open(str(path)) as doc:
        per_page = [_page_candidates(page) for page in doc]
    tops = [max(c)[1] for c in per_page if c]
    if not tops:
        return [None] * len(per_page)
    shape_counts = Counter(_shape(t) for t in tops)
    # Keep every format that heads at least two pages (sets mix "A-101" and
    # "A-101A"); a one-off is more likely a stray detail tag.
    shapes = {s for s, n in shape_counts.items() if n >= 2} or \
        {shape_counts.most_common(1)[0][0]}
    numbers: list[str | None] = []
    for cands in per_page:
        good = [c for c in cands if _shape(c[1]) in shapes]
        numbers.append(max(good)[1] if good else None)
    return numbers


def _keys(numbers: list[str | None]) -> list[str]:
    """Unique keys for alignment: repeated numbers get #2, #3...; None -> ''."""
    seen: Counter = Counter()
    keys = []
    for n in numbers:
        if n is None:
            keys.append("")
            continue
        seen[n] += 1
        keys.append(n if seen[n] == 1 else f"{n}#{seen[n]}")
    return keys


def pair_sheets(nums_a: list[str | None], nums_b: list[str | None]) -> list[dict]:
    """Pair pages of A with pages of B by sheet number.

    Returns items in reading order of the new set (B), with sheets removed
    from A slotted in where they used to be. Each item:
        {"a": 1-based page or None, "b": 1-based page or None,
         "sheet": sheet number or None,
         "how": "number" | "moved" | "order" | "position" | "added" | "removed"}

    "order"    both pages unnumbered, paired by position in the same gap.
    "position" one page unnumbered (e.g. a scanned sheet with no text layer),
               paired with the numbered page in the same slot of the other set.
    """
    keys_a, keys_b = _keys(nums_a), _keys(nums_b)
    matcher = difflib.SequenceMatcher(None, keys_a, keys_b, autojunk=False)
    opcodes = matcher.get_opcodes()

    # Sheets that moved: same number in a gap of A and a gap of B.
    gap_a = {keys_a[i]: i for tag, i1, i2, _, _ in opcodes if tag != "equal"
             for i in range(i1, i2) if keys_a[i]}
    moved_b_to_a = {}
    for tag, _, _, j1, j2 in opcodes:
        if tag == "equal":
            continue
        for j in range(j1, j2):
            if keys_b[j] and keys_b[j] in gap_a:
                moved_b_to_a[j] = gap_a.pop(keys_b[j])
    moved_a = set(moved_b_to_a.values())

    items: list[dict] = []
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                how = "number" if keys_a[i] else "order"
                items.append({"a": i + 1, "b": j + 1, "sheet": nums_a[i], "how": how})
            continue
        rest_a = [i for i in range(i1, i2) if i not in moved_a]
        rest_b = [j for j in range(j1, j2) if j not in moved_b_to_a]
        un_a = [i for i in rest_a if not keys_a[i]]
        un_b = [j for j in rest_b if not keys_b[j]]
        num_a = [i for i in rest_a if keys_a[i]]
        num_b = [j for j in rest_b if keys_b[j]]
        b_to_a: dict[int, tuple[int, str]] = {}
        # unnumbered <-> unnumbered, then unnumbered <-> numbered, in order.
        for j, i in zip(un_b, un_a):
            b_to_a[j] = (i, "order")
        for j, i in zip(num_b, un_a[len(un_b):]):
            b_to_a[j] = (i, "position")
        for j, i in zip(un_b[len(un_a):], num_a):
            b_to_a[j] = (i, "position")
        used_a = {i for i, _ in b_to_a.values()}
        for i in rest_a:
            if i not in used_a:
                items.append({"a": i + 1, "b": None, "sheet": nums_a[i],
                              "how": "removed"})
        for j in range(j1, j2):
            if j in moved_b_to_a:
                items.append({"a": moved_b_to_a[j] + 1, "b": j + 1,
                              "sheet": nums_b[j], "how": "moved"})
            elif j in b_to_a:
                i, how = b_to_a[j]
                items.append({"a": i + 1, "b": j + 1,
                              "sheet": nums_b[j] or nums_a[i], "how": how})
            else:
                items.append({"a": None, "b": j + 1, "sheet": nums_b[j],
                              "how": "added"})
    return items


def plan_pairs(path_a: Path, path_b: Path, mode: str = "auto") -> dict:
    """Pairing plan for two sets. mode: "auto" (by number when readable) or "order"."""
    fitz = _fitz()
    with fitz.open(str(path_a)) as doc:
        count_a = doc.page_count
    with fitz.open(str(path_b)) as doc:
        count_b = doc.page_count

    nums_a = nums_b = None
    method = "order"
    if mode == "auto":
        nums_a, nums_b = read_sheet_numbers(path_a), read_sheet_numbers(path_b)
        share_a = sum(n is not None for n in nums_a) / max(1, count_a)
        share_b = sum(n is not None for n in nums_b) / max(1, count_b)
        if min(share_a, share_b) >= MIN_NUMBERED_SHARE:
            method = "number"

    if method == "number":
        items = pair_sheets(nums_a, nums_b)
    else:
        items = []
        for k in range(max(count_a, count_b)):
            a = k + 1 if k < count_a else None
            b = k + 1 if k < count_b else None
            sheet = None
            if nums_a or nums_b:
                sheet = (nums_b[k] if b and nums_b else None) or \
                    (nums_a[k] if a and nums_a else None)
            how = "order" if a and b else ("removed" if a else "added")
            items.append({"a": a, "b": b, "sheet": sheet, "how": how})

    warnings = []
    if method == "number":
        for label, nums in (("A", nums_a), ("B", nums_b)):
            dups = sorted(n for n, c in Counter(n for n in nums if n).items() if c > 1)
            if dups:
                warnings.append(f"Sheet number(s) repeated in {label}: "
                                f"{', '.join(dups)} (paired in order of appearance)")
        unread = [it for it in items if it["how"] in ("order", "position")]
        if unread:
            warnings.append(f"{len(unread)} page(s) without a readable sheet number "
                            "were paired by position \u2014 double-check them")
    elif mode == "auto":
        warnings.append("Sheet numbers could not be read on most pages; "
                        "sheets were paired by page order")
    return {"method": method, "items": items, "warnings": warnings,
            "pages_a": count_a, "pages_b": count_b}
