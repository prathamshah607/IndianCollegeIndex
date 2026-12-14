"""
build/parse_nirf.py - turn one NIRF "Data Submitted by Institution" PDF into flat fields.

Every table is handled the same way. No list of known sections:
  * A table's section is the bold heading printed above it in the PDF.
    Tables under the same heading (a table split across pages) are one table.
  * Each value becomes a field named   "<section> | <row> | <column>".
  * Rows whose first cell is the only one filled are sub-headings. They prefix the rows below them.
  * Header rows (the first row of a 3+ column table, a row with a blank first cell,
    or a row of years) set the column names.

Two deliberate exceptions:
  * "Amount ... in Words" rows are dropped, because the same amount is kept as a number.
  * A table of people (a "Faculty" table with more than 40 data rows, e.g. the 2026 roster) is reduced
    to counts and medians. Names, dates and other per-person values are never stored.

Use:  python build/parse_nirf.py some.pdf        (prints the JSON)
"""
import json
import re
import statistics
import sys
from collections import Counter, OrderedDict

import pdfplumber

PARSER_VERSION = "0.10"
YEAR = re.compile(r"^(19|20)\d{2}(-\d{2,4})?$")
DATE = re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.](19|20)\d{2}$")
NUMBER = re.compile(r"^-?\d+(\.\d+)?(?=$|\s*\(|\s)")
NULLS = {"", "-", "--", "na", "n/a", "nil", "none", "not applicable"}
ROSTER_ROWS = 40          # a FACULTY table with more data rows than this is a list of people
ROSTER_SECTION = re.compile(r"faculty", re.I)   # v0.10: only staff tables. Long Innovation lists (startups,
                                                # grants, courses) are items, not people, and are kept whole.
ROSTER_DROP = re.compile(r"name|date|srno|sr\.? ?no|s\.? ?no|email|phone|pan|aadhaar", re.I)


def clean(cell):
    return re.sub(r"\s+", " ", cell or "").strip()


def value(cell):
    """Number if the cell starts with one (\"888250(Eight Lakhs)\" -> 888250), else text, else None."""
    c = clean(cell)
    if c.lower() in NULLS:
        return None
    if YEAR.match(c):
        return c
    m = NUMBER.match(c.replace(",", ""))
    if m:
        n = float(m.group(0))
        return int(n) if n.is_integer() else n
    return c


def is_year(cell):
    return bool(YEAR.match(clean(cell)))


def is_date(cell):
    return bool(DATE.match(clean(cell)))


# ---------------------------------------------------------------- reading the PDF

def heading_lines(page, table_boxes):
    """Bold text lines outside every table on the page: the PDF's section headings."""
    out = []
    for line in page.extract_text_lines(return_chars=True):
        if any(b[1] - 1 <= line["top"] <= b[3] + 1 for b in table_boxes):
            continue
        bold = sum("Bold" in c["fontname"] for c in line["chars"])
        if bold > len(line["chars"]) / 2:
            # "Faculty Details2": a footnote digit glued to the last word
            out.append((line["top"], re.sub(r"(?<=[a-z])\d$", "", clean(line["text"]))))
    return out


def read(path):
    """Return (header text of page 1, OrderedDict section -> list of rows) in reading order."""
    sections = OrderedDict()
    current = None
    with pdfplumber.open(path) as pdf:
        first_text = pdf.pages[0].extract_text() or ""
        for page in pdf.pages:
            tables = page.find_tables()
            events = [(top, "heading", text) for top, text in heading_lines(page, [t.bbox for t in tables])]
            events += [(t.bbox[1], "table", t) for t in tables]
            for _, kind, obj in sorted(events, key=lambda e: e[0]):
                if kind == "heading":
                    current = obj
                    continue
                rows = [[clean(c) for c in r] for r in obj.extract()]
                rows = [r for r in rows if any(r)]
                if not rows:
                    continue
                name = current or "(no heading)"
                existing = sections.setdefault(name, [])
                # a header row repeated on a continuation page is dropped
                if existing and rows[0] == existing[0]:
                    rows = rows[1:]
                existing.extend(rows)
    return first_text, sections


# ---------------------------------------------------------------- one rule for every table

def is_subheading(row):
    return bool(row[0]) and not any(row[1:])


def is_question(row):
    """'1. Does your institute have ...?' with its answer somewhere to the right."""
    return clean(row[0]).endswith("?") and sum(1 for c in row[1:] if c) <= 1


def is_record_header(row, nxt):
    """Column labels over rows that have no row label, only values keyed by a date
    (e.g. NAAC: Valid from | Valid upto | CGPA, then 14-12-2021 | 13-12-2026 | 3.61)."""
    return (nxt is not None and is_date(nxt[0]) and bool(row[0])
            and all(c is None or value(c) is None or isinstance(value(c), str) for c in row)
            and not any(is_date(c) or is_year(c) for c in row if c))


def is_header(row, first):
    rest = [c for c in row[1:] if c]
    if first and len(row) >= 3 and not is_question(row):
        return True
    if not row[0] and rest:
        return True
    return bool(rest) and all(is_year(c) for c in rest)


def unique(labels):
    seen, out = Counter(), []
    for lab in labels:
        seen[lab] += 1
        out.append(lab if seen[lab] == 1 else f"{lab} ({seen[lab]})")
    return out


def flatten(section, rows, fields, issues):
    cols, prefix, data = None, "", []
    for i, row in enumerate(rows):
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        if is_subheading(row):
            prefix = row[0]
        elif is_record_header(row, nxt):
            cols = unique(row)
        elif is_header(row, i == 0):
            labels = {c for c in row[1:] if c}
            if cols and len(labels) == 1 and len(row[1:]) > 1:
                continue        # e.g. "Utilised Amount" over every year column: a units row, keep the years
            cols = unique(row)
        elif "in words" in row[0].lower():
            continue
        else:
            data.append((prefix, cols, row))

    if len(data) > ROSTER_ROWS and ROSTER_SECTION.search(section):
        roster(section, data, fields)
        return

    records = Counter()
    used = {}                 # row key -> columns already written
    for n, (prefix, cols, row) in enumerate(data, 1):
        record = bool(cols and cols[0] and is_date(row[0]))  # no row label: number the rows instead
        yearcols = bool(cols and cols[0] and is_year(cols[0]) and row[0] and not is_year(row[0]))
        if yearcols:
            # header starts with a year, so the rows carry no label: every cell is a value
            # (Medical "No. of students Graduating in Super Speciality program (DM/MCH)": 2018-19 | 2017-18 | ...)
            records[id(cols)] += 1
            record = True
            label = "" if records[id(cols)] == 1 else f"row {records[id(cols)]}"
        elif record:
            records[id(cols)] += 1
            label = f"row {records[id(cols)]}"
            named = [c for c in cols if c]
            if len(row) != len(cols) and len(row) == len(named):
                cols = named  # continuation page dropped the empty column: values follow the labels in order
        else:
            label = row[0] or f"row {n}"
        rowkey = (f"{prefix} / {label}" if label else prefix) if prefix else (label or "value")
        if is_question(row) or (len(row) == 2 and not (cols and cols[1])):   # question | answer, label | number
            cells = [("value", next((c for c in row[1:] if c), None))]
        else:
            cells = []
            labels = [c for c in (cols or [])[1:] if c]
            one_value = sum(1 for c in row[1:] if c) == 1
            for j in range(0 if record else 1, len(row)):
                col = cols[j] if cols and j < len(cols) else ""
                if not col and row[j] and len(labels) == 1 and one_value:
                    col = labels[0]       # merged cell: one label over a value that landed in another column
                if not col:
                    if row[j]:
                        col = f"column {j + 1}"
                        issues.append(f"PARSE: {section!r} row {rowkey!r} has a value with no column name "
                                      f"(kept as {col!r})")
                    else:
                        continue                             # empty cell under an empty label: layout spacing
                cells.append((col, row[j]))
        # Two rows with the same label in one table (a college listing "UG [4 Years]" twice, three FDP courses
        # in "2022-23") are different rows: number the later ones instead of overwriting the first (v0.9).
        cols_here = {c for c, _ in cells}
        base, k = rowkey, 2
        while any(c in used.get(rowkey, ()) for c in cols_here):
            rowkey, k = f"{base} ({k})", k + 1
        used.setdefault(rowkey, set()).update(cols_here)
        for col, cell in cells:
            key, v = f"{section} | {rowkey} | {col}", value(cell)
            old = fields.get(key)
            if old is not None and v is None:
                continue                  # an empty cell never replaces a value (merged-cell layouts)
            if old is not None and old != v:
                issues.append(f"PARSE: {key!r} given two values in one row ({old!r}, {v!r}); kept the second")
            fields[key] = v


def roster(section, data, fields):
    """A list of people: keep only counts and medians, never per-person values."""
    cols = data[0][1] or []
    fields[f"{section} | roster | people listed"] = len(data)
    for j, col in enumerate(cols):
        if not col or ROSTER_DROP.search(col):
            continue
        vals = [value(r[j]) for _, _, r in data if j < len(r)]
        vals = [v for v in vals if v is not None]
        nums = [v for v in vals if isinstance(v, (int, float))]
        if nums and len(nums) >= len(vals) * 0.9:
            fields[f"{section} | roster | median {col}"] = statistics.median(nums)
        elif len(set(vals)) <= 30:
            for v, c in Counter(vals).items():
                fields[f"{section} | roster | {col} = {v}"] = c


# ---------------------------------------------------------------- whole document

def parse(path):
    text, sections = read(str(path))
    m = re.search(r"Institute Name:\s*(.+?)\s*\[(IR-[A-Z0-9-]+)\]", text)
    y = re.search(r"NIRF\s*'(\d{4})'|India Rankings\s*'(\d{4})'", text)
    rec = {
        "parser_version": PARSER_VERSION,
        "institute": m.group(1) if m else None,
        "nirf_id": m.group(2) if m else None,
        "ranking_year": int(y.group(1) or y.group(2)) if y else None,
        "sections": {},
        "fields": {},
        "parse_issues": [],
    }
    for section, rows in sections.items():
        before = len(rec["fields"])
        flatten(section, rows, rec["fields"], rec["parse_issues"])
        rec["sections"][section] = len(rec["fields"]) - before
    return rec


# ---------------------------------------------------------------- sanity checks

def pick(fields, section_has, row, col_has, exclude=None):
    for k, v in fields.items():
        s, r, c = k.split(" | ", 2)
        if section_has in s.lower() and r == row and col_has in c.lower() and not (exclude and exclude in c.lower()):
            return v
    return None


def n(v):
    return v if isinstance(v, (int, float)) else None


# Category templates that have no such section at all (checked on 2025 PDFs), keyed by the
# category letter in the NIRF ID: IR-I-... Innovation, IR-B-... SDG Institutions.
NOT_IN_TEMPLATE = {
    "I": ("placement", "capital expenditure", "operational expenditure"),
    "B": ("placement", "capital expenditure", "operational expenditure"),
}


def checks(rec):
    f, issues = rec["fields"], list(rec["parse_issues"])
    if not rec["nirf_id"]:
        issues.append("PARSE: institute name / NIRF ID not found on page 1")
    letter = rec["nirf_id"].split("-")[1] if rec["nirf_id"] else ""
    for want in ("sanctioned", "student strength", "placement", "capital expenditure", "operational expenditure"):
        if want in NOT_IN_TEMPLATE.get(letter, ()):
            continue
        if not any(want in s.lower() for s in rec["sections"]):
            issues.append(f"PARSE: no section heading containing {want!r}")

    rows = {}
    for k in f:
        s, r, _ = k.split(" | ", 2)
        rows.setdefault(s, []).append(r) if r not in rows.get(s, []) else None

    for s, rs in rows.items():
        sl = s.lower()
        if "placement" in sl:
            for r in rs:
                g = n(pick(f, sl, r, "graduating"))
                p = n(pick(f, sl, r, "students placed"))
                h = n(pick(f, sl, r, "higher stud"))
                med = n(pick(f, sl, r, "median salary"))
                intake = n(pick(f, sl, r, "intake in the year"))
                adm = n(pick(f, sl, r, "admitted in the year", exclude="lateral"))
                tag = f"{s.split(':')[0]} batch {r}"
                if g and p is not None and h is not None and p + h > g * 1.05:
                    issues.append(f"DATA: {tag}: placed {p} + higher studies {h} > graduated {g}")
                if p and not med:
                    issues.append(f"DATA: {tag}: {p} placed but median salary is {med}")
                if med and not 50_000 <= med <= 10_000_000:
                    issues.append(f"DATA: {tag}: implausible median salary {med}")
                if g and p == 0:
                    issues.append(f"NOTE: {tag}: no placements reported ({g} graduated)")
                if intake and adm and adm > intake * 1.2:
                    issues.append(f"NOTE: {tag}: admitted {adm} vs sanctioned intake {intake}")
        if "student strength" in sl:
            for r in rs:
                def get(c, ex=None, sl=sl, r=r):
                    return n(pick(f, sl, r, c, ex))
                tot = get("total students")
                male, fem = get("male students", "female"), get("female students")
                if tot is None:
                    continue
                if male is not None and fem is not None and male + fem != tot:
                    issues.append(f"DATA: {r}: male {male} + female {fem} != total {tot}")
                parts = [get("within state"), get("outside state"), get("outside country")]
                if None not in parts and sum(parts) != tot:
                    issues.append(f"DATA: {r}: state/outside/abroad split {sum(parts)} != total {tot}")
    return issues


if __name__ == "__main__":
    rec = parse(sys.argv[1])
    rec["checks"] = checks(rec)
    print(json.dumps(rec, indent=1, ensure_ascii=False))
