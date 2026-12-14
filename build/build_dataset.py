"""
build/build_dataset.py - merge every parsed filing (all years, all categories) into one dataset.

Usage:   python build/build_dataset.py [nirf_data]      (reads nirf_data/parsed/, writes nirf_data/dataset/)

Field names carry the academic year they refer to ("Sanctioned Intake | UG | 2018-19"), so the same question
has a different name every ranking year. Here each field name is split into
  field   the question, with every year replaced by {AY}   ("sanctioned (approved) intake | ug [...] | {AY}")
  period  the year(s) taken out of the row or column part  ("2018-19")
Years inside the section heading ("Ph.D (... till 2018-19)") are replaced too; they are fixed by the ranking
year, so they are not kept as a period. Case and spacing are ignored. Reworded fields are merged with
RENAMES below (old wording -> current wording), applied after the year is taken out.

Only cells the college filled in are stored: a field a filing did not report has no row. A cell filled with
"-", "NA" or "Nil" has a row with an empty value and that text in `printed`.

Amounts are often printed twice, as digits and in words ("8400000(Eight Lakh Forty Thousand)"). The value is the
digits; the words are kept in `words`, the number they spell in `words_value`, and `words_check` compares them:
  agree          the same amount
  differ         different, but within 5x of each other (usually a word left out)
  differ widely  5x apart or more (e.g. 84 lakh in digits, 8.4 lakh in words): one of the two is a typo
  unreadable     the words could not be read as a number (nothing is guessed)
Neither side is corrected: the dataset shows both, as the college printed them.

Every value carries `verified` (from nirf_data/accuracy/, see check/check_second_extraction.py):
  read twice         a second, independent reader (pdftotext -layout) found the same value in the same row/column
  hand-checked       read by eye in the PDF (nirf_data/accuracy/hand_checked.csv)
  single-read        found in its PDF section (check/check_accuracy.py) but the second reader could not place it
  computed summary   count/median the parser computed from a list of people (never printed as such)
  not checked        the check results are missing, cover only some years, or were made from other parsed
                     files (each run records a fingerprint of the files it read): re-run the checks
  hand check out of date  hand_checked.csv was made for a different value than the one stored now: check again
  no value           the cell held "-", "NA" or "Nil" (see `printed`)

Writes:
  dataset/long.csv        one row per value: nirf_id, inst_key, ranking_year, category, field, period, value
  dataset/lists.csv       list tables (Innovation: startups, grants, alumni founders...), one row per item and column
  dataset/fields.csv      field catalogue: section, row, column, ranking years it appears in, filings reporting it
  dataset/submissions.csv one row per filing (college x ranking year x category)
  dataset/wide_<year>.csv one row per filing of that ranking year, one column per field as printed that year
  dataset/nirf.sqlite     tables submissions, fields, vals (submission_id, field_id, period, num, text);
                          plus `institutions` (from institutions.csv, made by build/build_institutions.py) when present.
                          submissions.inst_key links to institutions.inst_key: the last two parts of the NIRF ID
                          (IR-E-U-0490 -> U-0490), shared by one institution's filings in every category and year.
  dataset/long.csv.gz, lists.csv.gz, nirf.sqlite.gz   compressed copies of the three large files, the ones kept in
                          git (long.csv is over GitHub's 100 MB limit). Same bytes on every rebuild of the same data.
"""
import csv
import hashlib
import json
import math
import gzip
import re
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parse_nirf import words_to_number  # noqa: E402

YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?:\s*-\s*(\d{2,4}))?(?!\d)")

# Pure renames, checked by hand against the PDFs: old wording -> current wording (applied as substring
# replacements on the canonical field, after the year is taken out).
RENAMES = [
    # 2019-2022 -> 2023+: same figure, "per annum" added to the label
    ("median salary of placed graduates(amount in rs.)", "median salary of placed graduates per annum(amount in rs.)"),
    # 2019: instruction sentence inside the Ph.D heading, dropped from 2020
    ("; students admitted in the academic year {AY} should not be entered here.)", ")"),
    # Medical 2019 -> 2020+: the Ph.D heading gained "(including integrated ph.d/md/ms/dnb)". The DM/MCh question
    # under it is unchanged, so only this field is merged (the Ph.D counts themselves changed definition).
    ("ph.d student details | no. of students graduating in super speciality program (dm/mch)",
     "ph.d student details(including integrated ph.d/md/ms/dnb) | no. of students graduating in super speciality "
     "program (dm/mch)"),
]
# 2024 "sustainability details" questions 1-5 moved under a new heading in 2025, same wording
MOVED = re.compile(r"^sustainability details \| ([1-5]\. )")
MOVED_TO = r"multiple entry/exit and indian knowledge system | \1"
# Definition change: the 2019 capital/operational expenditure tables are by ACADEMIC year, from 2020 by
# FINANCIAL year (checked on every filing: 2019 header "Academic Year" in all 710, 2020-2025 "Financial Year").
# 2019's fields get "(academic year)" after the section name, so the two are never merged.
AY_BASIS = re.compile(r"^(financial resources: utilised amount for the (?:capital|operational) expenditure "
                      r"for previous 3 years)( \|)")


def basis(field, year):
    return AY_BASIS.sub(r"\1 (academic year)\2", field) if year == 2019 else field


# Definition changes: kept as separate fields, noted in fields.csv
NOTES = {
    "expenditure for previous 3 years (academic year) |":
        "2019 filings: amounts by academic year. From 2020 by financial year (separate field). Do not combine.",
    "expenditure for previous 3 years |":
        "From 2020: amounts by financial year. 2019 filings were by academic year (separate field). Do not combine.",
    "maintenance of academic infrastructure or consumables, other running expenditures":
        "2019-2020 wording. From 2021 the item explicitly excludes rent and depreciation; kept separate.",
    "maintenance of academic infrastructure or consumables and other running expenditures":
        "From 2021: explicitly excludes rent and depreciation. 2019-2020 wording is a separate field.",
}
# Medical Ph.D counts: same wording 2020-2025, but the figures filed before 2023 are on a different footing
# (median full-time students per college x5 in 2021, x0.09 in 2023; measured 15 Dec 2026).
for _row in ("ph.d (student pursuing", "no. of ph.d students graduated"):
    NOTES[f"(including integrated ph.d/md/ms/dnb) | {_row}"] = (
        "Medical filings: figures in 2021-2022 are often many times those from 2023, under the same wording; some "
        "colleges may have counted MD/MS/DNB students. 2019 filings are a separate field. Compare years with care.")
# Capital items reworded from 2021 on the Engineering and Management forms
for _item in ("library", "new equipment", "other expenditure on creation of capital assets",
              "expenditure on setting up/upgradation of laboratory"):
    NOTES[f"/ {_item}"] = ("Some capital items were reworded from 2021 on the Engineering and Management forms; old and "
                           "new wordings are separate fields. Read both wordings before joining them.")


# Tables that list items (one startup, grant or alumnus per row) rather than answer fixed questions.
# Their rows go to the `lists` table, one row per item and column, instead of becoming fields.
LIST_SECTIONS = {
    "seed funding",
    "startups which have got vc investment in previous 3 years",
    "fdi investment in previous 3 years",
    "alumni that are founders of forbes/fortune 500 companies",
    "ventures/startups grown to turnover of 50 lacs",
    "innovation grant received from govt. organization in previous 3 years",
    "innovations at various stages of technology readiness level",
    "start up recognized by dpiit/startup india",
    # one course/programme per row, keyed by year (several per year): lists too (parser v0.9 keeps them all)
    "fdp",
    "academic courses in innovation, entrepreneurship and ipr",
    "programs revised",
    "new programs developed",
    "vocational certificate courses",
}


def words_check(v, words):
    """(words_value, words_check) for a value printed with its amount in words; ("", "") when there are none."""
    if not words or not isinstance(v, (int, float)):
        return "", ""
    w = words_to_number(words)
    if w is None:
        return "", "unreadable"
    if abs(w - v) < 1:
        return w, "agree"
    if v == 0 or w == 0:
        return w, "differ widely"
    return w, "differ widely" if abs(math.log10(abs(v) / abs(w))) >= math.log10(5) else "differ"


# Personal contact details in list tables are not published (decided 14 Dec 2026): the FDP lists' "Contact Details
# of (PC)" column (addresses, phone numbers, e-mails of programme coordinators). Names stay.
DROP_LIST_COLUMNS = re.compile(r"^contact details", re.I)
PHONE = re.compile(r"\s*(?:\+?91[\s-]?)?(?<!\d)[6-9]\d{9}(?!\d)")    # an Indian mobile number glued to a name


def note(field):
    return " ".join(v for k, v in NOTES.items() if k in field)


def ident(field):
    """Fields that differ only in spacing or punctuation are the same field ('includingwheelchairs')."""
    return re.sub(r"[^a-z0-9{}|]", "", field.casefold())


def norm_year(m):
    a, b = m.group(1), m.group(2)
    return f"{a}-{b[-2:]}" if b else a


def split_key(key):
    """'Sanctioned Intake | UG | 2018-19' -> ('sanctioned intake | ug | {AY}', '2018-19')"""
    parts = [re.sub(r"\s+", " ", p).strip().casefold() for p in key.split(" | ")]
    periods = []
    for i, p in enumerate(parts):
        if i > 0:
            periods += [norm_year(m) for m in YEAR.finditer(p)]
        parts[i] = YEAR.sub("{AY}", p)
    field = " | ".join(parts)
    for old, new in RENAMES:
        field = field.replace(old, new)
    field = MOVED.sub(MOVED_TO, field)
    return field, ";".join(periods)


def load_verification(root):
    """How each stored value was verified, from nirf_data/accuracy/ (check/check_second_extraction.py,
    hand_checked.csv).
    Every stored value lands in exactly one of the three second-reading runs (c_, c2_, c3_) as agree, disagree or
    unchecked, so a value not listed as disagree/unchecked was read twice and agreed.
    Returns (lookup {(nirf_id, year, category, raw key): status}, default status,
             hand checks {key: the value checked by eye})."""
    acc = root / "accuracy"
    runs = [acc / f"{pre}summary.txt" for pre in ("c_", "c2_", "c3_")]
    # a run counts only if it read every year and exactly the parsed files there are now. (File dates were used
    # before: a run of one year then made every other year "read twice", and a fresh git clone has arbitrary dates.)
    fp = parsed_fingerprint(root)
    def current(run):
        lines = run.read_text(encoding="utf-8").splitlines() if run.exists() else [""]
        return " years=all " in lines[0] and f"parsed files {fp}" in lines
    stale = [r.name for r in runs if not current(r)]
    if stale:
        print(f"WARNING: second-reading results {stale} are missing, cover only some years, or were made from other "
              "parsed files; every value marked 'not checked'. Run check/check_second_extraction.py (all three "
              "groups, every year) and rebuild.")
        return {}, "not checked", {}
    status = {}

    def load(path, label):
        if path.exists():
            with path.open(encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    key = (r["nirf_id"], int(r["ranking_year"]), r["category"],
                           f"{r['section']} | {r['row']} | {r['column']}")
                    status[key] = label
    for pre in ("c_", "c2_", "c3_"):
        load(acc / f"{pre}unchecked.csv", "single-read")
        load(acc / f"{pre}disagree.csv", "DISAGREEMENT (unresolved)")
    hand = {}       # key -> the value that was checked by eye; the label holds only while that is still the value
    with (acc / "hand_checked.csv").open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            hand[(r["nirf_id"], int(r["ranking_year"]), r["category"],
                  f"{r['section']} | {r['row']} | {r['column']}")] = r["stored"]
    return status, "read twice", hand


def parsed_fingerprint(root):
    """Which parsed files a check or build read: SHA-256 over every file's path and bytes (16 hex digits)."""
    h = hashlib.sha256()
    for f in sorted((root / "parsed").rglob("*.json")):
        h.update(str(f.relative_to(root / "parsed")).encode())
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()[:16]


def main(root):
    out = root / "dataset"
    out.mkdir(exist_ok=True)
    VERIFIED, VERIFIED_DEFAULT, HAND = load_verification(root)

    def verified(nid, year, category, key, v=0):
        if v is None:
            return "no value"              # "-", "NA" or "Nil": nothing to verify but the printed text
        if " | roster | " in key:
            return "computed summary"      # count/median the parser computed from a list of people; not printed
        k = (nid, year, category, key)
        if k in HAND:
            return "hand-checked" if HAND[k] == str(v) else "hand check out of date"
        return VERIFIED.get(k, VERIFIED_DEFAULT)


    subs, fields, display, spelled = [], {}, defaultdict(Counter), {}
    fyears, freport = defaultdict(set), Counter()
    wide_cols = defaultdict(dict)  # ranking year -> {printed key: None}, in first-seen order
    dropped = 0                    # contact details left out of lists (DROP_LIST_COLUMNS, PHONE)
    for f in sorted((root / "parsed").rglob("*.json")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        year, category = rec["ranking_year"], f.parent.name
        vals, seen_here, items, item_no = [], set(), [], {}
        nid = rec["nirf_id"] or f.stem
        words, printed = rec.get("words", {}), rec.get("printed", {})
        for k, v in rec["fields"].items():
            if (v is None or v == "") and k not in printed:
                continue
            extra = (printed.get(k, ""), words.get(k, ""), *words_check(v, words.get(k)))
            parts = k.split(" | ")
            if len(parts) > 3:  # a row label containing " | " ("AUTO K | VAREESH PRATAP"); columns never do
                parts = [parts[0], " | ".join(parts[1:-1]), parts[-1]]
            sec = re.sub(r"\s+", " ", parts[0]).strip().casefold()
            if sec in LIST_SECTIONS and len(parts) == 3 and parts[1] != "roster":   # roster summaries stay fields
                if DROP_LIST_COLUMNS.match(parts[2].strip()):
                    dropped += 1
                    continue
                if isinstance(v, str) and re.search(r"coordinator|name", parts[2], re.I) and PHONE.search(v):
                    v = PHONE.sub("", v).strip()
                    dropped += 1
                no = item_no.setdefault((sec, parts[1]), sum(1 for x in item_no if x[0] == sec) + 1)
                items.append((parts[0], no, parts[1], parts[2], v, verified(nid, year, category, k, v), *extra))
                continue
            field, period = split_key(k)
            field = basis(field, year)
            field = spelled.setdefault(ident(field), field)
            fields.setdefault(field, len(fields))
            display[field][YEAR.sub("{AY}", k)] += 1
            fyears[field].add(year)
            seen_here.add(field)
            vals.append((field, period, v, verified(nid, year, category, k, v), *extra))
            wide_cols[year].setdefault(k, None)
        freport.update(seen_here)
        subs.append({"nirf_id": nid, "inst_key": nid.split("-", 2)[2], "institute": rec["institute"],
                     "ranking_year": year, "category": category, "parser_version": rec["parser_version"],
                     "vals": vals, "items": items, "raw": rec["fields"]})

    meta = ["nirf_id", "inst_key", "institute", "ranking_year", "category", "parser_version"]
    with (out / "submissions.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(meta + ["values_reported"])
        for s in subs:
            w.writerow([s[m] for m in meta] + [len(s["vals"])])

    with (out / "long.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["nirf_id", "inst_key", "ranking_year", "category", "field", "period", "value", "verified",
                    "printed", "words", "words_value", "words_check"])
        for s in subs:
            for field, period, v, ver, *x in s["vals"]:
                w.writerow([s["nirf_id"], s["inst_key"], s["ranking_year"], s["category"], field, period,
                            "" if v is None else v, ver, *x])

    with (out / "lists.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["nirf_id", "inst_key", "ranking_year", "category", "list", "item_no", "item", "column", "value",
                    "verified", "printed", "words", "words_value", "words_check"])
        for s in subs:
            for sec, no, item, col, v, ver, *x in s["items"]:
                w.writerow([s["nirf_id"], s["inst_key"], s["ranking_year"], s["category"], sec, no, item, col,
                            "" if v is None else v, ver, *x])

    order = sorted(fields, key=fields.get)
    with (out / "fields.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["field", "section", "row", "column", "ranking_years", "filings_reporting", "as_printed", "note"])
        for c in order:
            sec, row, col = (c.split(" | ", 2) + ["", ""])[:3]
            w.writerow([c, sec, row, col, " ".join(str(y) for y in sorted(fyears[c])), freport[c],
                        display[c].most_common(1)[0][0], note(c)])

    for year, cols in sorted(wide_cols.items()):
        cols = list(cols)
        with (out / f"wide_{year}.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(meta + cols)
            for s in subs:
                if s["ranking_year"] == year:
                    w.writerow([s[m] for m in meta] + ["" if s["raw"].get(k) is None else s["raw"][k] for k in cols])

    db = out / "nirf.sqlite"
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE submissions (id INTEGER PRIMARY KEY, nirf_id TEXT, inst_key TEXT, institute TEXT, ranking_year INT,
                              category TEXT, parser_version TEXT, UNIQUE (nirf_id, ranking_year, category));
    CREATE TABLE fields (id INTEGER PRIMARY KEY, field TEXT UNIQUE, section TEXT, row TEXT, col TEXT,
                         ranking_years TEXT, filings_reporting INT, as_printed TEXT, note TEXT);
    CREATE TABLE vals (submission_id INT REFERENCES submissions(id), field_id INT REFERENCES fields(id),
                       period TEXT, num REAL, text TEXT, verified TEXT,
                       printed TEXT, words TEXT, words_value REAL, words_check TEXT);
    CREATE TABLE lists (submission_id INT REFERENCES submissions(id), list TEXT, item_no INT, item TEXT,
                        col TEXT, num REAL, text TEXT, verified TEXT,
                        printed TEXT, words TEXT, words_value REAL, words_check TEXT);
    """)
    con.executemany("INSERT INTO fields VALUES (?,?,?,?,?,?,?,?,?)",
                    [(fields[c] + 1, c, *(c.split(" | ", 2) + ["", ""])[:3],
                      " ".join(str(y) for y in sorted(fyears[c])), freport[c], display[c].most_common(1)[0][0], note(c))
                     for c in order])
    for sid, s in enumerate(subs, 1):
        con.execute("INSERT INTO submissions VALUES (?,?,?,?,?,?,?)", [sid] + [s[m] for m in meta])
        con.executemany("INSERT INTO vals VALUES (?,?,?,?,?,?,?,?,?,?)",
                        [(sid, fields[f] + 1, p, v if isinstance(v, (int, float)) else None,
                          v if isinstance(v, str) else None, ver, *[x or None for x in xs])
                         for f, p, v, ver, *xs in s["vals"]])
        con.executemany("INSERT INTO lists VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        [(sid, sec, no, item, col, v if isinstance(v, (int, float)) else None,
                          v if isinstance(v, str) else None, ver, *[x or None for x in xs])
                         for sec, no, item, col, v, ver, *xs in s["items"]])
    con.executescript("""
    CREATE INDEX vals_sub ON vals(submission_id);
    CREATE INDEX vals_field ON vals(field_id, period, num);
    CREATE INDEX submissions_inst ON submissions(inst_key);
    """)
    inst_csv = root / "institutions.csv"
    if inst_csv.exists():
        with inst_csv.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        cols = list(rows[0].keys())
        coldefs = ", ".join(c + (" TEXT PRIMARY KEY" if c == "inst_key" else " TEXT") for c in cols)
        con.execute(f"CREATE TABLE institutions ({coldefs})")
        con.executemany(f"INSERT INTO institutions VALUES ({','.join('?' * len(cols))})",
                        [[r[c] for c in cols] for r in rows])
        print(f"institutions table: {len(rows)} rows from {inst_csv}")
    con.commit()
    con.close()

    n_vals = sum(len(s["vals"]) for s in subs)
    n_items = sum(len(s["items"]) for s in subs)
    years = Counter(s["ranking_year"] for s in subs)
    print(f"{len(subs)} filings ({', '.join(f'{y}: {n}' for y, n in sorted(years.items()))}), "
          f"{n_vals:,} values, {len(fields)} fields, {n_items:,} list values -> {out}")
    ver = Counter(x[3] for s in subs for x in s["vals"]) + Counter(x[5] for s in subs for x in s["items"])
    wc = Counter(x[-1] for s in subs for x in s["vals"] + s["items"] if x[-1])
    print("amounts in words: " + ", ".join(f"{k} {n:,}" for k, n in wc.most_common()))
    print("verification: " + ", ".join(f"{k} {n:,}" for k, n in ver.most_common()))
    for name in ("long.csv", "lists.csv", "nirf.sqlite"):
        compress(out / name)
    (out / "built_from.txt").write_text(f"parsed files {parsed_fingerprint(root)}\n", encoding="utf-8")
    print(f"contact details left out of lists: {dropped:,} cells")
    print("compressed: long.csv.gz, lists.csv.gz, nirf.sqlite.gz")


def compress(path):
    """path -> path.gz, reproducibly: no timestamp or file name in the gzip header, so unchanged data gives
    unchanged bytes and git sees no change."""
    with path.open("rb") as src, open(f"{path}.gz", "wb") as raw, \
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
        shutil.copyfileobj(src, gz, 1 << 20)


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "nirf_data"))
