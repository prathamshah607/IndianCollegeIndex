"""
check/check_second_extraction.py - check (c) of the accuracy plan: read the high-risk tables a second, independent way
and compare every value with what the parser stored.

High-risk tables: Sanctioned (Approved) Intake; every "Placement & higher studies" table (intake, admitted,
lateral entry, graduating, placed, median salary, higher studies); capital and operational expenditure.

Second reader: poppler's `pdftotext -layout` (the parser uses pdfplumber/pdfminer and table borders). Each text
line is split into cells on runs of 2+ spaces. A line is a data row when its first cell matches a stored row label
of that section (in order, each used once; a short label like "Full Time" only under its own sub-heading) and it
has as many further cells as that row has stored columns (or as it has filled columns: blank cells vanish from text).
Cells are compared in column order: numbers as numbers (leading number of the cell, commas removed), "-"/NA as
empty, years as text.

Every stored value in these tables ends up as one of:
    agree        second reader found the same value in the same row and column
    disagree     second reader found a different value                      -> c_disagree.csv (review)
    unchecked    second reader could not lay out that row (wrapped label, merged cells...) -> c_unchecked.csv

Use:  python check/check_second_extraction.py [--years 2019] [--jobs 8] [--rest]
Writes nirf_data/accuracy/c_disagree.csv, c_unchecked.csv, c_summary.txt
--rest checks the largest remaining tables instead (Ph.D, sponsored research, consultancy, PCS facilities,
student strength) and writes c2_*.
"""
import argparse
import csv
import html
import json
import re
import subprocess
import sys
import time
from collections import Counter, OrderedDict
from functools import partial
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build"))
from build_dataset import parsed_fingerprint  # noqa: E402

ROOT = Path("nirf_data")
OUT = ROOT / "accuracy"
TARGET = re.compile(r"sanctioned \(approved\) intake|placement & higher studies|"
                    r"utilised amount for the (capital|operational) expenditure", re.I)
# --rest: the largest tables outside the high-risk set (the 20 fields with most values all sit in these)
REST = re.compile(r"^ph\.d student details|sponsored research details|consultancy project details|"
                  r"pcs facilities|total actual student strength", re.I)


def is_other(sec):
    """--others: every table not in the high-risk set or REST."""
    return not (TARGET.search(sec) or REST.search(sec))


NULLS = {"", "-", "--", "na", "n/a", "nil", "none", "not applicable"}
YEARLIKE = re.compile(r"^(19|20)\d{2}(-\d{2,4})?$")    # layout only: header rows of years
RANGE = re.compile(r"^(19|20)\d{2}-\d{2,4}$")
# A cell is a number only when it is nothing but a number, optionally followed by words in brackets.
# Written separately from parse_nirf.value() on purpose (v0.11): v0.10 copied the parser's rule that a bare
# 4-digit number is a year, so both readers made the same mistake and "agreed".
WHOLE = re.compile(r"^(-?\d+(?:\.\d+)?)\s*(?:\(.*)?$", re.S)
RECORD = re.compile(r"row \d+")
DATE = re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.](19|20)\d{2}$")


def is_date(t):
    return bool(DATE.match(t.strip()))


def cells_at(line):
    """Cells of a layout line (runs of 2+ spaces separate cells), with their start column."""
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]


def squash(s):
    return re.sub(r"[^a-z0-9]", "", str(s).casefold())


def cell_value(tok):
    """Independent of parse_nirf.value(): what the cell says, as a comparable value."""
    t = tok.strip()
    if t.casefold() in NULLS:
        return None
    if RANGE.match(t):
        return t
    m = WHOLE.match(t.replace(",", ""))
    if m:
        n = float(m.group(1))
        return int(n) if n.is_integer() else n
    return re.sub(r"\s+", " ", t)


def same(a, b):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    return squash(a) == squash(b)


NUMBERED = re.compile(r"^\d{1,2}\.\s*[A-Z]")    # "1. What ...", "5.Which ..."
PLACEHOLDER = re.compile(r"^\s*\(\d+\)$")    # " (2)": an unnamed spacer column, always empty


def page_lines(pdf):
    """Words of every page with their boxes (pdftotext -bbox), grouped into text lines: [[(x0, x1, text)], ...]
    per page, top to bottom."""
    out = subprocess.run(["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, text=True, timeout=120).stdout
    pages = []
    for pg in re.findall(r"<page[^>]*>(.*?)</page>", out, re.S):
        rows = {}
        for x0, y0, x1, t in re.findall(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="[\d.]+">(.*?)</word>', pg):
            rows.setdefault(round(float(y0)), []).append((float(x0), float(x1), html.unescape(t)))
        pages.append([sorted(rows[y]) for y in sorted(rows)])
    return pages


def columns_by_position(pages, label, names, tokens):
    """Which of the columns `names` each value in `tokens` sits under, from word positions on the page: the
    nearest column-name centre, using the closest line above the row (or at the foot of the previous page) that
    holds every column name. None if the row or such a header line cannot be found, or if two copies of the row
    disagree."""
    if not all(len(n.split()) == 1 for n in names) or not all(len(t.split()) == 1 for t in tokens):
        return None
    want = squash(label)
    answers = set()
    for p, lines in enumerate(pages):
        for i, line in enumerate(lines):
            if len(line) <= len(tokens) or [w[2] for w in line[-len(tokens):]] != tokens:
                continue
            lead = squash(" ".join(w[2] for w in line[:-len(tokens)]))
            if not lead or not want.startswith(lead):
                continue
            above = lines[:i][::-1] + (pages[p - 1][::-1] if p else [])
            head = next((h for h in above if all(any(w[2] == n for w in h) for n in names)), None)
            if head is None:
                return None
            centre = {n: next((w[0] + w[1]) / 2 for w in head if w[2] == n) for n in names}
            answers.add(tuple(min(names, key=lambda n: abs(centre[n] - (w[0] + w[1]) / 2))
                              for w in line[-len(tokens):]))
    return answers.pop() if len(answers) == 1 else None


def check_file(json_path, target=None):
    target = target or TARGET
    jp = Path(json_path)
    pdf = ROOT / "pdfs" / jp.parent.parent.name / jp.parent.name / (jp.stem + ".pdf")
    rec = json.loads(jp.read_text(encoding="utf-8"))
    year, cat, nid = rec["ranking_year"], jp.parent.name, rec["nirf_id"] or jp.stem
    fid = (year, cat, nid)

    # stored rows of the target sections, in table order: section -> row -> [(col, value)]
    stored = OrderedDict()
    for key, v in rec["fields"].items():
        sec, row, col = (key.split(" | ", 2) + ["", ""])[:3]
        if (target(sec) if callable(target) else target.search(sec)):
            stored.setdefault(sec, OrderedDict()).setdefault(row, []).append((col, v))
    if not stored:
        return fid, Counter(), [], []

    text = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"],
                          capture_output=True, text=True, timeout=120).stdout
    headings = {squash(s): s for s in rec["sections"]}
    current, lines_of = None, {}
    for line in text.splitlines():
        s = squash(line)
        if s in headings and (len(line) - len(line.lstrip()) <= 2 or len(s) >= 20):
            # headings start at the left margin; a short indented line is wrapped cell text ("Introduction to\n
            # Patents"). Long headings (some Ph.D sub-headings are centred) are accepted anywhere.
            current = headings[s]
            continue
        if current in stored:
            lines_of.setdefault(current, []).append(line)

    counts, disagree, unchecked = Counter(), [], []
    boxes = [None]                         # word positions, read only when a row needs them

    def compare(sec, row, pairs):
        """pairs: [((col, stored), cell text, [continuation fragments])]"""
        for (col, v), tok, extra in pairs:
            mine = cell_value(tok)
            if v is None and mine is None:
                counts["agree_empty"] += 1
            elif (same(v, mine) if not extra else
                  # the cell wraps onto more lines: only the whole text counts, so a value cut off after
                  # its first line is a disagreement, not a match
                  same(v, cell_value(" ".join([tok] + extra))) or (not isinstance(v, str) and same(v, mine))):
                counts["agree"] += 1
            else:
                counts["disagree"] += 1
                disagree.append((*fid, sec, row, col, v, " ".join([tok] + extra)))

    for sec, rows in stored.items():
        pending = list(rows.items())       # matched in order, each row once
        prefixes = {squash(r.split(" / ", 1)[0]) for r in rows if " / " in r}
        waiting = years = None             # row whose label stood above its values
        here = None                        # sub-heading ("Full Time" exists under several) we are under
        lines = lines_of.get(sec, [])
        n = 0
        while n < len(lines):
            line = lines[n]
            n += 1
            if not line.strip():
                continue
            pos = cells_at(line)
            cells = [t for _, t in pos]
            first = squash(cells[0])
            if len(first) >= 8:
                hit = [p for p in prefixes if p.startswith(first)]
                if hit and len(cells) == 1:
                    here = hit[0]
                    continue
                # label above its numbers (Medical "No. of students Graduating in ... program"):
                # label line, then a line of years, then a line of values
                above = [r for r, _ in pending if squash(r).startswith(first)]
                if above and len(cells) == 1:
                    # a questionnaire (2025 "Sustainable Living Practices": one column of text): the lines below a
                    # numbered question, up to the next one, are its ticked answers, "•" or not
                    j, ticks = n, []
                    if NUMBERED.match(cells[0]) and all(len(cells_at(x)) <= 1 for x in lines):
                        while j < len(lines) and not NUMBERED.match(lines[j].strip()):
                            if lines[j].strip():
                                ticks.append(lines[j].strip().lstrip("•").strip())
                            j += 1
                    k = next(k for k, (r, _) in enumerate(pending) if r == above[0])
                    if ticks and len(pending[k][1]) == 1:
                        compare(sec, above[0], [(pending[k][1][0], "; ".join(ticks), [])])
                        del pending[k]
                        n = j
                        continue
                    waiting, years = above[0], None
                    continue
            if waiting and all(YEARLIKE.match(c) for c in cells):
                years = cells
                continue
            if waiting and years and all(not isinstance(cell_value(c), str) for c in cells):
                i = next(k for k, (r, _) in enumerate(pending) if r == waiting)
                cols = pending[i][1]
                if [c for c, _ in cols] == years and len(cells) == len(cols):
                    compare(sec, waiting, [(cv, tok, []) for cv, tok in zip(cols, cells)])
                    del pending[i]
                waiting = years = None
                continue
            match = None
            for i, (row, cols) in enumerate(pending):
                pre, _, short = row.partition(" / ")
                if RECORD.fullmatch(row):
                    # a row with no label (NAAC: Valid from | Valid upto | CGPA): every cell is a value
                    if len(cells) == len(cols) and (is_date(cells[0]) or YEARLIKE.match(cells[0])):
                        match = (i, row, cols, pos)
                        break
                    continue
                if len(cells) < 2 or not first:
                    continue
                if len(first) < 4:
                    # short label ("NA"): only an exact match, ignoring the parser's "(2)" numbering
                    if squash(re.sub(r" \(\d+\)$", "", row)) != first:
                        continue
                elif not (squash(row).startswith(first) or
                        (short and squash(short).startswith(first) and squash(pre) == here)):
                    continue
                got = pos[1:]
                if len(got) == len(cols):
                    match = (i, row, cols, got)
                elif len(got) == sum(v is not None for _, v in cols):
                    # blank cells vanish from the text line: compare the filled ones in order. When a real column
                    # (not a " (2)" spacer) is blank, which column each value sits under is not known from the
                    # text line, so it is read from the word positions on the page; unknown -> left unchecked.
                    filled = [(c, v) for c, v in cols if v is not None]
                    if any(v is None and not PLACEHOLDER.match(c) for c, v in cols):
                        if boxes[0] is None:
                            boxes[0] = page_lines(pdf)
                        names = [c for c, _ in cols if not PLACEHOLDER.match(c)]
                        under = columns_by_position(boxes[0], short or row, names, [t for _, t in got])
                        if under != tuple(c for c, _ in filled):
                            continue
                    match = (i, row, filled, got)
                else:
                    continue
                break
            if not match:
                continue
            i, row, cols, got = match
            # wrapped text continues on the following lines, under the same cell, until a blank line
            extra = [[] for _ in got]
            starts = [p for p, _ in got]
            labelled = got is not pos            # record rows (no label) compare every cell of the line
            edge = starts[0] - 1 if labelled else starts[0] + 2   # text left of this is in the row-label column
            while n < len(lines) and lines[n].strip():
                frags = cells_at(lines[n])
                f0 = squash(frags[0][1])
                # the next row starts without a blank line: a row label (or a record row's date) in the
                # row-label column. A year inside wrapped text further right is just text.
                if frags[0][0] < edge and (
                        any(squash(r).startswith(f0) and len(f0) >= 4 for r, _ in pending if r != row) or
                        is_date(frags[0][1]) or YEARLIKE.match(frags[0][1])):
                    break
                for p, t in frags:
                    k = max((j for j, st in enumerate(starts) if st <= p + 2), default=None)
                    if k is not None:
                        extra[k].append(t)
                n += 1
            compare(sec, row, [(cv, tok, ex) for cv, (_, tok), ex in zip(cols, got, extra)])
            del pending[i]
        for row, cols in pending:
            for col, v in cols:
                if v is not None:
                    counts["unchecked"] += 1
                    unchecked.append((*fid, sec, row, col, v))
    return fid, counts, disagree, unchecked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, nargs="*")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--rest", action="store_true", help="check the REST tables instead of the high-risk ones")
    ap.add_argument("--others", action="store_true", help="check every table not in the other two groups")
    args = ap.parse_args()
    pre = "c3_" if args.others else "c2_" if args.rest else "c_"
    fn = partial(check_file, target=is_other if args.others else REST if args.rest else TARGET)
    OUT.mkdir(exist_ok=True)
    t0 = time.time()
    files = sorted(str(p) for p in (ROOT / "parsed").rglob("*.json")
                   if not args.years or int(p.parent.parent.name) in args.years)
    totals, dis, unc, per_year = Counter(), [], [], {}
    with Pool(args.jobs) as pool:
        for fid, c, d, u in pool.imap_unordered(fn, files, chunksize=8):
            totals.update(c)
            per_year.setdefault(fid[0], Counter()).update(c)
            dis += d
            unc += u
    def key(r):
        return tuple(map(str, r[:6]))
    for name, rows, head in ((pre + "disagree.csv", sorted(dis, key=key), ["stored", "second_reader_cell"]),
                             (pre + "unchecked.csv", sorted(unc, key=key), ["stored"])):
        with open(OUT / name, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ranking_year", "category", "nirf_id", "section", "row", "column"] + head)
            w.writerows(rows)
    nonempty = totals["agree"] + totals["disagree"] + totals["unchecked"]
    lines = [f"check_second_extraction.py {pre} years={args.years or 'all'}  filings={len(files)}  "
             f"time {time.time() - t0:.0f}s", "",
             f"stored non-empty values in checked tables    {nonempty}",
             f"  agree       {totals['agree']:>8}  ({totals['agree'] / max(nonempty, 1):.2%})",
             f"  disagree    {totals['disagree']:>8}  ({totals['disagree'] / max(nonempty, 1):.2%})"
             f"  -> {pre}disagree.csv",
             f"  unchecked   {totals['unchecked']:>8}  ({totals['unchecked'] / max(nonempty, 1):.2%})"
             f"  -> {pre}unchecked.csv",
             f"  (empty cells agreeing: {totals['agree_empty']})", "",
             "by ranking year (agree / disagree / unchecked):"]
    for y, c in sorted(per_year.items()):
        lines.append(f"  {y}  {c['agree']:>7} / {c['disagree']:>5} / {c['unchecked']:>6}")
    lines.append(f"parsed files {parsed_fingerprint(ROOT)}")      # build_dataset.py trusts this run only for these
    (OUT / (pre + "summary.txt")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
