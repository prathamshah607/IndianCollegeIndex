"""
build/parse_nirf.py - turn one NIRF "Data Submitted by Institution" PDF into flat fields.

Every table is handled the same way. No list of known sections:
  * A table's section is the bold heading printed above it in the PDF.
    Tables under the same heading (a table split across pages) are one table.
  * Each value becomes a field named   "<section> | <row> | <column>".
  * Rows whose first cell is the only one filled are sub-headings. They prefix the rows below them.
  * Header rows (the first row of a 3+ column table, a row with a blank first cell,
    or a row of years) set the column names.

Values (v0.11, every rule measured on all 6,214 filings; see CHANGELOG):
  * A cell of digits is a number. "1,920" -> 1920. A bare 4-digit cell (1920) is a number too, unless its column
    header starts with "Year" ("Year of passing"): only there is it a year, kept as text. A year range ("2021-22")
    is always text.
  * "250000(Two Lakh Fifty Thousand)" -> 250000, and the words are kept in "words" so build_dataset.py can check
    them against the digits. "Amount ... in Words" rows are kept the same way, for the amounts in the row above.
  * Anything else that merely starts with a number ("2 investors", "5 Days FDP on ...") is text, kept whole.
  * "-", "NA", "Nil" are no value; the text as printed is kept in "printed".

One deliberate exception:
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

PARSER_VERSION = "0.12"
YEAR = re.compile(r"^(19|20)\d{2}(-\d{2,4})?$")
DATE = re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.](19|20)\d{2}$")
YEAR_RANGE = re.compile(r"^(19|20)\d{2}-\d{2,4}$")
YEAR_COLUMN = re.compile(r"^((academic|financial|calendar)\s+)?year\b", re.I)   # "Year of passing"
# a number, optionally followed by the same amount in words in brackets: "8400000(Eight Lakh Forty Thousand )"
AMOUNT = re.compile(r"^(-?[\d,]*\d(?:\.\d+)?)\s*(?:\((.*?)\)?)?$", re.S)
GROUPED = re.compile(r"^-?\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d+)?$|^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
NULLS = {"", "-", "--", "na", "n/a", "nil", "none", "not applicable"}
ROSTER_ROWS = 40          # a FACULTY table with more data rows than this is a list of people
ROSTER_SECTION = re.compile(r"faculty", re.I)   # v0.10: only staff tables. Long Innovation lists (startups,
                                                # grants, courses) are items, not people, and are kept whole.
ROSTER_DROP = re.compile(r"name|date|srno|sr\.? ?no|s\.? ?no|email|phone|pan|aadhaar", re.I)


def clean(cell):
    # "(cid:12)": a glyph the PDF gives no character for (v0.12; 1 filing). pdftotext drops it too.
    return re.sub(r"\s+", " ", re.sub(r"\(cid:\d+\)", "", cell or "")).strip()


def amount(c):
    """(digits, words or None) if the cell is a number, optionally followed by words in brackets; else None.
    Commas must be thousands/lakh grouping ("1,23,456", "123,456"), not a list ("12,15")."""
    m = AMOUNT.match(c)
    if not m:
        return None
    digits = m.group(1)
    if "," in digits and not GROUPED.match(digits):
        return None
    words = clean(m.group(2)) if m.group(2) is not None else None
    return digits.replace(",", ""), (words or None)


def value(cell, col=""):
    """Number for a numeric cell ("1,920" -> 1920, "250000(Two Lakh Fifty Thousand)" -> 250000), else the text
    as printed, else None for an empty or "-" / "NA" cell. A bare 4-digit cell is a year (text) only in a column
    whose header starts with "Year"."""
    c = clean(cell)
    if c.lower() in NULLS:
        return None
    if YEAR_RANGE.match(c):
        return c
    if re.fullmatch(r"(19|20)\d{2}", c) and YEAR_COLUMN.match(clean(col)):
        return c
    a = amount(c)
    if a is None:
        return c
    n = float(a[0])
    return int(n) if n.is_integer() else n


def words_of(cell):
    """The amount-in-words part of "250000(Two Lakh Fifty Thousand)", or None."""
    a = amount(clean(cell))
    return a[1] if a else None


UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
UNITS.update({"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
              "ninety": 90,
              # misspellings seen in the filings
              "ninteen": 19, "fourty": 40, "ninty": 90})
SCALES = {"thousand": 10**3, "thousands": 10**3, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5,
          "crore": 10**7, "crores": 10**7, "million": 10**6, "billion": 10**9}
DIGIT_WORDS = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}
FILLER = {"rs", "rupees", "rupee", "inr", "only", "and", "zero paisa", "paise", "paisa"}


def words_to_number(text):
    """Indian-English number words -> int ("Two Crore Ninety Lakh Five Hundred and Six Only" -> 29000506).
    None when any word is not understood: never a guess."""
    t = re.sub(r"\band zero paisa\b|\bzero paisa\b", " ", text.lower())
    toks = re.findall(r"[a-z]+|\d+", t.replace("-", " "))
    toks = [x for x in toks if x not in FILLER]
    if not toks:
        return None
    # Read out digit by digit ("two five four eight zero one nine four" = 25480194): two or more bare digit words
    # in a row and nothing else. In ordinary number words a digit word is never followed by another ("two five").
    if len(toks) >= 2 and all(x in DIGIT_WORDS for x in toks):
        return int("".join(str(UNITS[x]) for x in toks))
    if {"million", "billion"} & set(toks) and {"lakh", "lakhs", "lac", "lacs", "crore", "crores"} & set(toks):
        return None               # two number systems mixed ("one million twenty three crore"): no reading is safe
    # A scale word multiplies everything before it that is at a smaller scale: "one thousand twenty two crore" is
    # (1000 + 22) crore, not 1000 + 22 crore. A scale that repeats or rises after a bigger part ("thirty four lakh
    # thirty six lakh", "seventeen thousand forty seven thousand") is words out of order: unreadable, not guessed.
    # Measured on all 203,334 amounts in words (14 Dec 2026): 230 more agree with their digits (160 had been called
    # "differ widely" and hidden on the site), 538 garbled ones became unreadable instead of a guessed reading.
    parts, cur, seen = [], 0, False          # parts: [(amount, scale)], scales strictly falling
    for x in toks:
        if x.isdigit():
            cur += int(x)
        elif x in UNITS:
            cur += UNITS[x]
        elif x == "hundred":
            cur = (cur or 1) * 100
        elif x in SCALES:
            scale = SCALES[x]
            below = 0
            while parts and parts[-1][1] < scale:
                below += parts.pop()[0]
            amount = (below + cur or 1) * scale
            if parts and amount >= parts[-1][1]:
                return None       # out of order: "one crore sixty one thousand seventy two lakh" is no number
            parts.append((amount, scale))
            cur = 0
        else:
            return None
        seen = True
    return sum(a for a, _ in parts) + cur if seen else None


def is_year(cell):
    return bool(YEAR.match(clean(cell)))


def is_date(cell):
    return bool(DATE.match(clean(cell)))


# ---------------------------------------------------------------- reading the PDF

def text_lines(page, table_boxes):
    """Text lines outside every table on the page: (top, "heading", text) for bold lines, the PDF's section
    headings; (top, "loose", text) for a questionnaire question or ticked answer printed outside the table
    (v0.12: it happens at a page break; 13 lines in 260 filings)."""
    out = []
    for line in page.extract_text_lines(return_chars=True):
        if any(b[1] - 1 <= line["top"] <= b[3] + 1 for b in table_boxes):
            continue
        bold = sum("Bold" in c["fontname"] for c in line["chars"])
        text = clean(line["text"])
        if bold > len(line["chars"]) / 2:
            # "Faculty Details2": a footnote digit glued to the last word
            out.append((line["top"], "heading", re.sub(r"(?<=[a-z])\d$", "", text)))
        elif BULLET.match(text) or NUMBERED_QUESTION.match(text):
            out.append((line["top"], "loose", text))
    return out


def read(path):
    """Return (header text of page 1, OrderedDict section -> list of rows) in reading order."""
    sections = OrderedDict()
    current = None
    with pdfplumber.open(path) as pdf:
        first_text = pdf.pages[0].extract_text() or ""
        for page in pdf.pages:
            tables = page.find_tables()
            events = text_lines(page, [t.bbox for t in tables])
            events += [(t.bbox[1], "table", t) for t in tables]
            for _, kind, obj in sorted(events, key=lambda e: e[0]):
                if kind == "heading":
                    current = obj
                    continue
                if kind == "loose":
                    sections.setdefault(current or "(no heading)", []).append([obj])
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


QUESTION_LABEL = re.compile(r"^(no\.|number) of\b", re.I)
# v0.12: the 2025 "Sustainable Living Practices" questionnaire: a one-column table of numbered questions, each
# followed by its ticked answers ("• Solar Panels"; the SDG Institutions form prints them without the "•")
NUMBERED_QUESTION = re.compile(r"^\d{1,2}\.\s*\S.*\?")
BULLET = re.compile(r"^•\s*")


def is_inline_question(row, cols):
    """'Number of students pursuing PG (MD/MS/DNB) program | | | 638' inside a table of year columns: a question of
    its own with one answer, not a row of the table above (every Medical filing 2023-2025 has one below the Ph.D
    graduates; v0.11 filed the answer as Ph.D graduates of the last year)."""
    return (bool(cols) and sum(1 for c in cols[1:] if c and is_year(c)) >= 2
            and bool(QUESTION_LABEL.match(clean(row[0]))) and sum(1 for c in row[1:] if c) == 1)


def is_question(row):
    """'1. Does your institute have ...?' with its answer somewhere to the right."""
    return clean(row[0]).endswith("?") and sum(1 for c in row[1:] if c) <= 1


def is_record_header(row, nxt):
    """Column labels over rows that have no row label, only values keyed by a date
    (e.g. NAAC: Valid from | Valid upto | CGPA, then 14-12-2021 | 13-12-2026 | 3.61)."""
    return (nxt is not None and is_date(nxt[0]) and bool(row[0])
            and all(c is None or value(c) is None or isinstance(value(c), str) for c in row)
            and not any(is_date(c) or is_year(c) for c in row if c))


def has_number(row):
    """A cell holding a count or amount (a year range like "2021-22" is a label, not a number)."""
    return any(c and not YEAR_RANGE.match(c) and amount(c) is not None for c in row[1:])


def is_two_column_header(row, nxt):
    """v0.11: "Total Number of Programs | No. of Programs where ..." over "6 | 6" (Skill Universities 2025).
    A 2-column first row is otherwise read as a question and its answer."""
    return (len(row) == 2 and all(row) and not is_question(row) and not any(re.search(r"\d", c) for c in row)
            and nxt is not None and amount(clean(nxt[0])) is not None)


def is_header(row, first):
    rest = [c for c in row[1:] if c]
    if first and len(row) >= 3 and not is_question(row):
        return True
    if not row[0] and rest:
        # v0.11: a row holding numbers is data even without a label (open universities: | 15901 | 15901 | ...)
        return not has_number(row)
    # a row of years is a header only when it has no label of its own ("2020-21 | 2019-20 | ..."). v0.10 also
    # took "Full Time | 1900" and "Number of faculty members entered | 2031" for headers and lost the numbers.
    return bool(rest) and is_year(row[0]) and all(is_year(c) for c in rest)


def unique(labels):
    seen, out = Counter(), []
    for lab in labels:
        seen[lab] += 1
        out.append(lab if seen[lab] == 1 else f"{lab} ({seen[lab]})")
    return out


def flatten(section, rows, fields, issues, words=None, printed=None):
    """words: {field: amount in words as printed}; printed: {field: cell text} for cells read as no value."""
    words = {} if words is None else words
    printed = {} if printed is None else printed
    cols, prefix, data, word_rows = None, "", [], []
    value_headers = set()     # id(cols) of headers over rows whose first cell is a value, not a label
    answers = OrderedDict()   # questionnaire question -> its ticked answers
    one_column = all(len(r) == 1 for r in rows)
    for i, row in enumerate(rows):
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        if i == 0 and is_two_column_header(row, nxt):
            cols = unique(row)
            value_headers.add(id(cols))
        elif one_column and NUMBERED_QUESTION.match(prefix) and not NUMBERED_QUESTION.match(row[0]):
            answers.setdefault(prefix, []).append(BULLET.sub("", row[0]))
        elif is_subheading(row):
            if BULLET.match(row[0]):
                issues.append(f"PARSE: {section!r} has a ticked answer with no question above it: {row[0]!r}")
            prefix = row[0]
        elif is_record_header(row, nxt):
            cols = unique(row)
        elif is_header(row, i == 0):
            labels = {c for c in row[1:] if c}
            if cols and len(labels) == 1 and len(row[1:]) > 1:
                continue        # e.g. "Utilised Amount" over every year column: a units row, keep the years
            cols = unique(row)
        elif "in words" in row[0].lower():
            word_rows.append((len(data), cols, row))   # the amounts of the data row just above, in words
        elif is_inline_question(row, cols):
            data.append(("", None, row))                # its own field: no heading prefix, no year column
        else:
            data.append((prefix, cols, row))

    if len(data) > ROSTER_ROWS and ROSTER_SECTION.search(section):
        roster(section, data, fields)
        return

    records = Counter()
    used = {}                 # row key -> columns already written
    written = {}              # data row index -> {column: field}
    for n, (prefix, cols, row) in enumerate(data, 1):
        record = bool(cols and cols[0] and is_date(row[0]))  # no row label: number the rows instead
        yearcols = bool(cols and cols[0] and is_year(cols[0]) and row[0] and not is_year(row[0]))
        under_value_header = id(cols) in value_headers
        yearcols = yearcols or (under_value_header and amount(clean(row[0])) is not None)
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
        if (is_question(row) or (len(row) == 2 and not (cols and cols[1])) or (under_value_header and not yearcols)
                or (cols is None and sum(1 for c in row[1:] if c) == 1)):
            # question | answer, label | number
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
            key, v = f"{section} | {rowkey} | {col}", value(cell, col)
            written.setdefault(n, {})[col] = key
            if v is None and clean(cell):
                printed[key] = clean(cell)          # "-", "NA", "Nil": no value, but not a blank cell
            w = words_of(cell)
            if w and isinstance(v, (int, float)):
                words[key] = w
            old = fields.get(key)
            if old is not None and v is None:
                continue                  # an empty cell never replaces a value (merged-cell layouts)
            if old is not None and old != v:
                issues.append(f"PARSE: {key!r} given two values in one row ({old!r}, {v!r}); kept the second")
            fields[key] = v
    for question, ticked in answers.items():
        # one field per question; several ticked answers are joined with "; " in the order printed
        key = f"{section} | {question} | value"
        if key in fields:
            issues.append(f"PARSE: {key!r} given two values in one row ({fields[key]!r}, {ticked!r}); kept the second")
        answer = "; ".join(ticked)
        fields[key] = None if answer.lower() in NULLS else answer
        if fields[key] is None:
            printed[key] = answer           # a ticked "None": no value, as for every "None" / "Nil" cell
    for after, cols, row in word_rows:
        above = written.get(after, {})
        for j, cell in enumerate(row[1:], 1):
            col = cols[j] if cols and j < len(cols) else ""
            if clean(cell) and col in above:
                words.setdefault(above[col], clean(cell))


def roster(section, data, fields):
    """A list of people: keep only counts and medians, never per-person values."""
    cols = data[0][1] or []
    fields[f"{section} | roster | people listed"] = len(data)
    for j, col in enumerate(cols):
        if not col or ROSTER_DROP.search(col):
            continue
        vals = [value(r[j], col) for _, _, r in data if j < len(r)]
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
        "words": {},
        "printed": {},
        "parse_issues": [],
    }
    for section, rows in sections.items():
        before = len(rec["fields"])
        flatten(section, rows, rec["fields"], rec["parse_issues"], rec["words"], rec["printed"])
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
