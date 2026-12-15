"""
site/data.py - load the dataset and shape it for the website.

Everything a page shows comes from here, computed from nirf_data/dataset/nirf.sqlite, institutions.csv and
manifest.csv. No figure is typed by hand. Every derived figure (a percentage, a ratio) has its formula written next
to it on the page.
"""
import csv
import gzip
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "nirf_data"

# NIRF's category names as they appear in the data -> (URL slug, plain name, what it covers)
CATEGORIES = {
    "Overall": ("overall", "Overall", "whole institutions, all subjects together"),
    "University": ("university", "Universities", "universities, all subjects together"),
    "College": ("college", "Colleges", "colleges (mostly arts, science and commerce)"),
    "Research": ("research", "Research Institutions", "institutions judged on research"),
    "Engineering": ("engineering", "Engineering", "engineering programmes"),
    "Management": ("management", "Management", "management programmes (MBA, PGDM)"),
    "Pharmacy": ("pharmacy", "Pharmacy", "pharmacy programmes"),
    "Medical": ("medical", "Medical", "medical programmes (MBBS, MD, MS)"),
    "Dental": ("dental", "Dental", "dental programmes (BDS, MDS)"),
    "Law": ("law", "Law", "law programmes"),
    "Architecture": ("architecture", "Architecture and Planning", "architecture and planning programmes"),
    "Agriculture": ("agriculture", "Agriculture and Allied Sectors", "agriculture programmes"),
    "Innovation": ("innovation", "Innovation", "start-ups, patents and innovation"),
    "OPENUNIVERSITY": ("open-university", "Open Universities", "distance and open learning"),
    "SKILLUNIVERSITY": ("skill-university", "Skill Universities", "skill and vocational universities"),
    "STATEPUBLICUNIVERSITY": ("state-public-university", "State Public Universities", "state government universities"),
    "SDGInstitutions": ("sdg-institutions", "SDG Institutions", "sustainability (UN Sustainable Development Goals)"),
}
# Subject categories first: that is what a student looks for
CATEGORY_ORDER = ["Engineering", "Medical", "Management", "Law", "Pharmacy", "Dental", "Architecture",
                  "Agriculture", "College", "University", "Overall", "Research", "Innovation",
                  "STATEPUBLICUNIVERSITY", "OPENUNIVERSITY", "SKILLUNIVERSITY", "SDGInstitutions"]

PROGRAM = re.compile(r"^(ug|pg-integrated|pg)\s*(?:\[\s*(\d+)\s*years?)?", re.I)


def program_key(label):
    """'ug [4 years program(s)]' / 'pg [2 year program(s)]' / 'pg-integrated' -> 'ug4', 'pg2', 'pgi5'."""
    m = PROGRAM.match(label.strip())
    if not m:
        return None
    kind, years = m.group(1).lower(), m.group(2)
    if kind == "pg-integrated":
        return "pgi" + (years or "5")
    return kind + (years or "")


def program_name(key):
    kind, years = re.match(r"([a-z]+)(\d*)", key).groups()
    base = {"ug": "undergraduate", "pg": "postgraduate", "pgi": "integrated postgraduate"}[kind]
    return f"{years}-year {base}" if years else base


def program_order(key):
    kind, years = re.match(r"([a-z]+)(\d*)", key).groups()
    return ({"ug": 0, "pgi": 1, "pg": 2}[kind], int(years or 0))


def slugify(text):
    text = re.sub(r"&", " and ", text.lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


# ---------- number formatting, Indian style ----------

def indian(n):
    """12345678 -> '1,23,45,678' (lakh/crore grouping, as Indian readers expect)."""
    neg, n = n < 0, abs(int(round(n)))
    s = str(n)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join(re.findall(r"\d{1,2}(?=(?:\d{2})*$)", head))
        s = f"{head},{tail}"
    return ("-" if neg else "") + s


def rupees_words(n):
    """900000 -> '₹9 lakh', 123400000 -> '₹12.34 crore' (short form for sentences)."""
    if n >= 1e7:
        return f"₹{n / 1e7:,.2f}".rstrip("0").rstrip(".") + " crore"
    if n >= 1e5:
        return f"₹{n / 1e5:.2f}".rstrip("0").rstrip(".") + " lakh"
    return "₹" + indian(n)


MONEY = re.compile(r"amount|salary|expenditure|rupees|earnings|income|bill|\bin rs\b", re.I)


def fmt(num, text, label=""):
    if num is None:
        return text or ""
    if MONEY.search(label):
        return "₹" + indian(num)
    return indian(num) if float(num).is_integer() else f"{num:,.2f}"


def pct(a, b):
    return None if not b else 100.0 * a / b


# ---------- loading ----------

def sqlite_path():
    """Refresh the local copy when the bundled database changes."""
    db = DATA / "dataset" / "nirf.sqlite"
    compressed = db.with_suffix(".sqlite.gz")
    if compressed.exists() and (not db.exists() or compressed.stat().st_mtime_ns > db.stat().st_mtime_ns):
        dst = NamedTemporaryFile(dir=db.parent, prefix=".nirf-", suffix=".sqlite", delete=False)
        temporary = Path(dst.name)
        try:
            with dst, gzip.open(compressed) as src:
                shutil.copyfileobj(src, dst)
            temporary.replace(db)
        finally:
            temporary.unlink(missing_ok=True)
    return db


def split_printed(as_printed):
    parts = as_printed.split(" | ")
    if len(parts) < 3:
        return parts[0], "", parts[-1]
    return parts[0], " | ".join(parts[1:-1]), parts[-1]


def load():
    import sqlite3

    con = sqlite3.connect(f"file:{sqlite_path()}?mode=ro", uri=True)
    fields = {}
    for fid, field, section, row, col, printed, note in con.execute(
            "SELECT id, field, section, row, col, as_printed, note FROM fields"):
        p_sec, p_row, p_col = split_printed(printed)
        fields[fid] = dict(id=fid, field=field, section=section, row=row, col=col,
                           p_section=p_sec, p_row=p_row, p_col=p_col, note=note or "")
    filings = {}
    for sid, nirf_id, inst, name, year, cat in con.execute(
            "SELECT id, nirf_id, inst_key, institute, ranking_year, category FROM submissions"):
        filings[sid] = dict(id=sid, nirf_id=nirf_id, inst_key=inst, name=name, year=year, category=cat,
                            vals=[], lists=defaultdict(list), wide={})
    for sid, fid, period, num, text, words, wv, check in con.execute(
            "SELECT submission_id, field_id, period, num, text, words, words_value, words_check FROM vals "
            "ORDER BY submission_id, field_id, period"):
        if check == "differ widely":
            # digits and words 5x apart or more (e.g. 84 lakh in digits, 8.4 lakh in words): one is a typo and
            # we cannot tell which, so the figure is never charted or ranked; pages show both as printed.
            filings[sid]["wide"][(fid, period or "")] = (num, words, wv)
            num = None
        filings[sid]["vals"].append((fields[fid], period or "", num, text))
    for sid, lst, no, item, col, num, text in con.execute(
            "SELECT submission_id, list, item_no, item, col, num, text FROM lists "
            "ORDER BY submission_id, list, item_no"):
        filings[sid]["lists"][lst].append((no, item, col, num, text))
    verified = dict(con.execute("SELECT verified, SUM(n) FROM (SELECT verified, COUNT(*) n FROM vals GROUP BY 1 "
                                "UNION ALL SELECT verified, COUNT(*) FROM lists GROUP BY 1) GROUP BY 1"))
    con.close()

    pdf_url = {}
    with (DATA / "manifest.csv").open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if r["status"] == "ok":
                pdf_url[(int(r["year"]), r["category"], r["nirf_id"])] = r["url"]
    for f in filings.values():
        f["pdf"] = pdf_url.get((f["year"], f["category"], f["nirf_id"]), "")

    with (DATA / "institutions.csv").open(encoding="utf-8-sig") as fh:
        insts = {r["inst_key"]: r for r in csv.DictReader(fh)}
    return fields, filings, insts, verified


def pins():
    """inst_key -> its row of geocode.csv (made by fetch/geocode.py): where the map draws it, and how exactly."""
    with (DATA / "geocode.csv").open(encoding="utf-8") as fh:
        return {r["inst_key"]: r for r in csv.DictReader(fh)}


# ---------- shaping one filing ----------

PLACEMENT_COLS = [("intake in the year", "intake"), ("admitted in the year", "admitted"),
                  ("lateral entry", "lateral"), ("graduating in minimum", "graduated"),
                  ("students placed", "placed"), ("median salary", "median"), ("higher studies", "higher"),
                  ("academic year (2)", "year2"), ("academic year (3)", "year3")]


def placements(f):
    """{program: [batch, ...]} with batch = dict(entry, grad_year, intake, admitted, graduated, placed, median,
    higher), oldest entry year first."""
    progs = defaultdict(lambda: defaultdict(dict))
    for fd, period, num, text in f["vals"]:
        if "placement & higher studies" not in fd["section"] or not period:
            continue
        prog = program_key(fd["section"])
        if not prog:
            continue
        for needle, key in PLACEMENT_COLS:
            if needle in fd["col"]:
                progs[prog][period][key] = num if num is not None else text
                if (fd["id"], period) in f["wide"]:
                    progs[prog][period][key + "_wide"] = f["wide"][(fd["id"], period)]
                break
    out = {}
    for prog, batches in progs.items():
        rows = []
        for entry, b in sorted(batches.items()):
            b["entry"] = entry
            b["grad_year"] = b.get("year3") or b.get("year2") or ""
            b.update(batch_shares(b))
            rows.append(b)
        out[prog] = rows
    return dict(sorted(out.items(), key=lambda kv: program_order(kv[0])))


def _n(x):
    return isinstance(x, (int, float))


def batch_shares(b):
    """seats_pct = admitted / approved seats (can pass 100%: extra seats). ontime_pct = graduated on time / everyone
    who joined the batch, lateral-entry students included: leaving them out puts 139 of 580 four-year programmes
    over 100% (2025 filings). A result still over 100% is not shown."""
    out = {}
    if _n(b.get("admitted")) and _n(b.get("intake")) and b["intake"] > 0:
        out["seats_pct"] = pct(b["admitted"], b["intake"])
    if _n(b.get("admitted")) and _n(b.get("graduated")):
        joined = b["admitted"] + (b["lateral"] if _n(b.get("lateral")) else 0)
        if joined > 0 and b["graduated"] <= joined:
            out["joined"], out["ontime_pct"] = joined, pct(b["graduated"], joined)
    return out


# "female students" before "male students": the second is a substring of the first
STRENGTH_COLS = [("female students", "female"), ("male students", "male"), ("total students", "total"),
                 ("within state", "within_state"), ("outside state", "outside_state"),
                 ("outside country", "outside_country"), ("economically backward", "econ_backward"),
                 ("socially challenged", "social")]


def students(f):
    """{program: {male, female, total, within_state, ...}} from the student strength table."""
    out = defaultdict(dict)
    for fd, _, num, _ in f["vals"]:
        if not fd["section"].startswith("total actual student strength") or num is None:
            continue
        prog = program_key(fd["row"])
        if not prog:
            continue
        for needle, key in STRENGTH_COLS:
            if needle in fd["col"]:
                out[prog][key] = num
                break
    return dict(sorted(out.items(), key=lambda kv: program_order(kv[0])))


def student_totals(f):
    """Totals over programmes. A share (women, other states) is worked out only from the programmes that report
    every part of it, over the sum of those parts: a programme with no women count must not lower the share
    (v0.10 summed what was there and showed 3.7% women where the true figure was 18.6%)."""
    s = students(f)
    tot = {}
    xs = [p["total"] for p in s.values() if "total" in p]
    if xs:
        tot["total"] = sum(xs)
    g = [p for p in s.values() if "male" in p and "female" in p]
    if g and sum(p["male"] + p["female"] for p in g):
        tot["female"] = sum(p["female"] for p in g)
        tot["male"] = sum(p["male"] for p in g)
        tot["women_pct"] = pct(tot["female"], tot["female"] + tot["male"])
        tot["gender_of"] = tot["female"] + tot["male"]
    parts = ("within_state", "outside_state", "outside_country")
    st = [p for p in s.values() if all(k in p for k in parts)]
    if st and sum(sum(p[k] for k in parts) for p in st):
        for k in parts:
            tot[k] = sum(p[k] for p in st)
        tot["state_of"] = sum(tot[k] for k in parts)
        tot["other_state_pct"] = pct(tot["outside_state"], tot["state_of"])
    return tot


def by_year(f, section_start, row_has, col="{AY}", wide=False):
    """{period: value} for one row of a year-by-year table. wide=True: instead, {period: (digits, words,
    words_value)} for the values left out because their digits and words disagree widely."""
    out = {}
    for fd, period, num, _ in f["vals"]:
        if fd["section"].startswith(section_start) and row_has in fd["row"] and fd["col"] == col:
            if wide and (fd["id"], period) in f["wide"]:
                out[period] = f["wide"][(fd["id"], period)]
            elif not wide and num is not None:
                out[period] = num
    return dict(sorted(out.items()))


def phd(f):
    """dict(full_time, part_time, graduated={year: n}) - students pursuing a Ph.D and Ph.D graduates per year."""
    out = dict(full_time=None, part_time=None, graduated=defaultdict(float))
    for fd, period, num, _ in f["vals"]:
        if not fd["section"].startswith("ph.d") or num is None:
            continue
        r = fd["row"]
        if "pursuing doctoral" in r and fd["col"] == "total students":
            if r.endswith("full time"):
                out["full_time"] = num
            elif r.endswith("part time"):
                out["part_time"] = num
        elif "ph.d students graduated" in r and fd["col"] == "{AY}" and r.endswith(("/ full time", "/ part time")):
            out["graduated"][period] += num     # only these two rows: v0.11 filed an MD/MS/DNB count here
    out["graduated"] = dict(sorted(out["graduated"].items()))
    return out


def faculty(f):
    """The one faculty count NIRF asks for (2021 on). Named exactly: the section may gain other fields."""
    for fd, _, num, _ in f["vals"]:
        if fd["section"] == "faculty details" and fd["row"] == "number of faculty members entered" and num is not None:
            return num
    return None


def latest(d):
    """Last (period, value) of a {period: value} dict, or (None, None)."""
    return next(reversed(d.items())) if d else (None, None)


def tables(f):
    """Every table of a filing, as printed: [(section, note, columns, [(row, [cell...])...])...] in PDF order."""
    secs = {}
    for fd, period, num, text in f["vals"]:
        sec = secs.setdefault(fd["p_section"], dict(cols=[], rows={}, note=fd["note"]))
        row = fd["p_row"].replace("{AY}", period) if "{AY}" in fd["p_row"] else fd["p_row"]
        col = fd["p_col"].replace("{AY}", period) if "{AY}" in fd["p_col"] else fd["p_col"]
        if "{AY}" not in fd["p_row"] and "{AY}" not in fd["p_col"] and period:
            col = f"{col} ({period})"
        if col not in sec["cols"]:
            sec["cols"].append(col)
        label = fd["p_row"] + " " + fd["p_col"]
        if (fd["id"], period) in f["wide"]:
            digits, words, _ = f["wide"][(fd["id"], period)]
            cell = f"{fmt(digits, None, label)} (in words: \"{words}\"; the digits and words do not match)"
        else:
            cell = fmt(num, text, label)
        sec["rows"].setdefault(row, {})[col] = cell
    out = []
    for name, sec in secs.items():
        cols = sec["cols"]
        if cols and all(re.match(r"\d{4}-\d{2}", c) for c in cols):
            cols = sorted(cols, reverse=True)   # year columns: newest first, as NIRF prints them
        rows = [(r, [cells.get(c, "") for c in cols]) for r, cells in sec["rows"].items()]
        out.append((name, sec["note"], cols, rows))
    return out


def list_tables(f):
    """Innovation-style lists: [(list name, columns, [(item, [cell...])...])...]."""
    out = []
    for name, entries in f["lists"].items():
        cols, items = [], {}
        for no, item, col, num, text in entries:
            if col not in cols:
                cols.append(col)
            items.setdefault((no, item), {})[col] = fmt(num, text, col)
        out.append((name, cols, [(item, [c.get(x, "") for x in cols]) for (_, item), c in items.items()]))
    return out


# ---------- rank and score (nirf_data/rankings.csv, made by build/parse_rankings.py) ----------

# (column, NIRF's short name, plain name). Research institutions are scored on their own first three.
PARAMETERS = [("tlr", "TLR", "Teaching, learning and resources"), ("rpc", "RPC", "Research and professional practice"),
              ("qnr", "QNR", "Quantity of research"), ("qlr", "QLR", "Quality of research"),
              ("sfc", "SFC", "Contribution of students and faculty"), ("go", "GO", "Graduation outcomes"),
              ("oi", "OI", "Outreach and inclusivity"), ("perception", "PR", "Perception among employers and academics")]


# What NIRF measures in each part, in plain words (NIRF's own parameter descriptions, shortened).
PARAMETER_MEANING = {
    "TLR": "Teaching, learning and resources: student numbers, teacher numbers and experience, and money spent on running the college.",
    "RPC": "Research and professional practice: research papers, patents and money earned from research and consultancy.",
    "QNR": "Quantity of research: how many research papers and other outputs were published.",
    "QLR": "Quality of research: how often that research is cited, and how it is used.",
    "SFC": "Contribution of students and faculty: what students and teachers give back to the institution's field.",
    "GO": "Graduation outcomes: how many students pass on time, go on to jobs or higher studies, and their pay.",
    "OI": "Outreach and inclusivity: students from other states, women, and students from poorer or disadvantaged groups.",
    "PR": "Perception: what employers and academics say about the college when NIRF asks them.",
}


def rankings():
    """{(year, category, nirf_id): dict(rank, score, band, params)}. rank and score are text as NIRF prints them
    ("Rank Withdrawn*" included). Colleges listed only in a band have band ("101-150") and nothing else."""
    out = {}
    for path in sorted(DATA.glob("band_ids_????.csv")):
        year = int(path.stem[-4:])
        with path.open(encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if r["nirf_id"] and r["band"].isdigit():
                    end = int(r["band"])
                    start = 101 if end == 150 else end - 49
                    out[(year, r["category"], r["nirf_id"])] = dict(rank="", score="", band=f"{start}-{end}", params=[])
    with (DATA / "rankings.csv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out[(int(r["year"]), r["category"], r["nirf_id"])] = dict(
                rank=r["rank"], score=r["score"], band="",
                params=[(k, short, name, r[k]) for k, short, name in PARAMETERS if r[k]])
    return out


# ---------- figures worked out from one filing ----------

FEE_COLS = [("state and central government", "government"), ("from institution funds", "institution"),
            ("from the private bodies", "private"), ("not receiving", "not_full")]


def student_shares(f):
    """Economically backward and SC/ST/OBC students as shares of all students, and full fee reimbursement.

    NIRF's four fee columns count only the economically backward and SC/ST/OBC students, not all students: in 17,145
    of 17,147 programme rows they add up to those two columns (2019-2025, checked 15 Dec 2026). So the share is of those students, and
    a programme whose columns do not add up that way is left out."""
    progs = defaultdict(dict)
    for fd, _, num, _ in f["vals"]:
        if not fd["section"].startswith("total actual student strength") or num is None:
            continue
        for needle, key in FEE_COLS + [("economically backward", "econ"), ("socially challenged", "social"),
                                       ("total students", "total")]:
            if needle in fd["col"]:
                progs[fd["row"]][key] = num
                break
    out = {}
    for key in ("econ", "social"):
        ps = [p for p in progs.values() if key in p and "total" in p and p[key] <= p["total"]]
        total = sum(p["total"] for p in ps)
        if total:
            out[key], out[key + "_of"] = sum(p[key] for p in ps), total
            out[key + "_pct"] = pct(out[key], total)
    # The two groups do not overlap: in 17,145 of 17,147 programme rows they add up to no more than all students
    # (checked 15 Dec 2026), so what is left is the students in neither group (NIRF's own words: not stated).
    ds = [p for p in progs.values() if all(k in p for k in ("econ", "social", "total"))
          and p["econ"] + p["social"] <= p["total"]]
    dtot = sum(p["total"] for p in ds)
    if dtot:
        out["demo"] = dict(social=sum(p["social"] for p in ds), econ=sum(p["econ"] for p in ds))
        out["demo"]["other"] = dtot - out["demo"]["social"] - out["demo"]["econ"]
        out["demo_of"] = dtot
    need = [k for _, k in FEE_COLS] + ["econ", "social"]
    ps = [p for p in progs.values() if all(k in p for k in need)
          and abs(sum(p[k] for _, k in FEE_COLS) - p["econ"] - p["social"]) <= 0.01 * (p["econ"] + p["social"])]
    parts = {k: sum(p[k] for p in ps) for _, k in FEE_COLS}
    if sum(parts.values()):
        out["fees"] = parts
        out["fee_of"] = sum(parts.values())
        out["fee_full"] = out["fee_of"] - parts["not_full"]
        out["fee_pct"] = pct(out["fee_full"], out["fee_of"])
    return out


ACCESS = [("1.", "Lifts or ramps in buildings"), ("2.", "Wheelchairs and transport between buildings"),
          ("3.", "Accessible toilets")]


def access(f):
    """[(question, answer as filed)] from the facilities-for-physically-challenged-students table."""
    ans = {fd["row"][:2]: (text if text is not None else fmt(num, text)) for fd, _, num, text in f["vals"]
           if fd["section"].startswith("pcs facilities")}
    return [(name, ans[k]) for k, name in ACCESS if ans.get(k)]


def spend_per_student(f, students_total, phd_full_time):
    """dict(value, year, spend, students, phd): running costs + facilities spending of the latest financial year,
    over all students plus full-time Ph.D students. None for research institutions (most of their people are not
    students in the strength table) and when either kind of spending, or the student count, is missing."""
    if f["category"] == "Research" or not students_total:
        return None
    op, cap = spending(f, "operational"), spending(f, "capital")
    if not op:
        return None
    year = max(op)
    if year not in cap or "_wide" in op[year] or "_wide" in cap[year]:
        return None
    spend = sum(op[year].values()) + sum(cap[year].values())
    phd_n = phd_full_time or 0
    return dict(value=spend / (students_total + phd_n), year=year, spend=spend, students=students_total, phd=phd_n)


# ---------- year-by-year series across several filings ----------

class Merged(dict):
    """merge_periods' result; .said = {period: [(filing year, value)]}: what earlier filings gave for that period
    when it differs from the figure kept."""
    said = None


def merge_periods(fs, getter):
    """{period: (value, filing)} across filings, oldest period first. Each filing covers ~3 years; where two
    filings give the same year, the most recent filing's figure is charted (colleges sometimes revise figures) and
    the earlier, different ones are kept in .said for the table: they differ often (measured 14 Dec 2026: 434 of
    6,012 research overlaps, 909 of 8,025 Ph.D, 390 of them 5x or more), so neither is hidden."""
    out, said = {}, defaultdict(list)
    for f in sorted(fs, key=lambda f: f["year"]):
        for period, v in getter(f).items():
            if v is None:
                continue
            if period in out:
                old, of = out[period]
                same = abs(old - v) < 1 if isinstance(old, (int, float)) and isinstance(v, (int, float)) else old == v
                if not same:
                    said[period].append((of["year"], old))
            out[period] = (v, f)
    m = Merged(sorted(out.items()))
    m.said = {k: [(y, v) for y, v in said[k] if y != out[k][1]["year"]] for k in said}
    return m


def intake(f, prog):
    """{year: approved intake} for one programme. Never added up across programmes: each filing lists a different
    span of years for each programme, so a total would mix different sets of programmes."""
    out = {}
    for fd, period, num, _ in f["vals"]:
        if (fd["section"] == "sanctioned (approved) intake" and fd["col"] == "{AY}" and num is not None and period
                and program_key(fd["row"]) == prog):
            out[period] = num
    return out


# Each spending item is matched by how its label STARTS (the part after " / "), never by a word inside it:
# v0.10 matched "library" anywhere and counted "other expenditure ... (for setting up classrooms, ... library, lab
# ...)" as Library (1,478 filings), and missed "expenditure on setting up/upgradation of laboratory" (476).
# Every item label in the data is listed here; one that matches nothing is counted in UNMATCHED and reported.
SPEND = {
    "operational": [(r"salaries", "Salaries"), (r"maintenance of academic infrastructure", "Upkeep of buildings and labs"),
                    (r"seminars", "Seminars and workshops")],
    # at most 4 parts per chart (colour-blind-safe slots): workshops, studios and other assets go together
    "capital": [(r"library", "Library"),
                (r"new equipment (and software )?for laboratories|expenditure on setting up/upgradation of laboratory",
                 "Lab equipment"),
                (r"engineering workshops|studios|other expenditure on creation of capital assets", "Everything else")],
}
UNMATCHED = Counter()


def spending(f, kind):
    """{year: {item: rupees}} for 'operational' or 'capital' spending. Financial-year tables only: the 2019 forms
    used academic years, a different definition, so those are left out of year-by-year charts."""
    out = defaultdict(dict)
    head = f"financial resources: utilised amount for the {kind} expenditure for previous 3 years"
    for fd, period, num, _ in f["vals"]:
        if fd["section"] != head or fd["col"] != "{AY}" or not period:
            continue
        if (fd["id"], period) in f["wide"]:
            out[period]["_wide"] = f["wide"][(fd["id"], period)]   # one part unreliable: the year's total is too
            continue
        if num is None:
            continue
        item = fd["row"].split(" / ", 1)[-1].strip()
        for pattern, name in SPEND[kind]:
            if re.match(pattern, item):
                out[period][name] = out[period].get(name, 0) + num
                break
        else:
            UNMATCHED[(kind, item)] += 1
    return dict(out)


# ---------- data only some categories report (field labels checked against the dataset, 14 Dec 2026) ----------

def _rows(f, section, rules, col):
    """{period: {key: value}} for the rows of one section (exact name) whose label starts with a rule's text."""
    out = defaultdict(dict)
    for fd, period, num, _ in f["vals"]:
        if fd["section"] != section or fd["col"] != col or num is None or not period:
            continue
        for start, key in rules:
            if fd["row"].startswith(start):
                out[period][key] = num
                break
    return dict(sorted(out.items()))


def hospital(f):
    """Medical (and Dental: OPD only): {calendar year: dict(opd, beds, occupied)}. The year sits in the row label
    ("average opd attendance in the calendar year 2023."), so it is the field's period; the value column is
    "value"."""
    out = defaultdict(dict)
    for section in ("opd attendance & bed occupancy", "opd attendance"):
        for year, d in _rows(f, section, [
                ("1. average opd attendance", "opd"),
                ("2. average bed occupancy in the calendar year {AY}. / a. number of beds", "beds"),
                ("2. average bed occupancy in the calendar year {AY}. / b. average occupancy per day", "occupied")],
                "value").items():
            out[year].update(d)
    return dict(sorted(out.items()))


def medical_graduates(f):
    """Medical: {year: dict(pg=MD/MS/DNB graduates, ss=DM/MCh super-speciality graduates)}."""
    out = defaultdict(dict)
    for fd, period, num, _ in f["vals"]:
        if not fd["section"].startswith("ph.d student details") or fd["col"] != "{AY}" or num is None or not period:
            continue
        if fd["row"].startswith("no. of students graduating in pg (md/ms/dnb)"):
            out[period]["pg"] = num
        elif fd["row"].startswith("no. of students graduating in super speciality"):
            out[period]["ss"] = num
    return dict(sorted(out.items()))


def innovation(f):
    """Innovation: {calendar/financial year: dict(...)} from the patents and incubation tables."""
    out = defaultdict(dict)
    for section, rules in [
            ("patents", [("no. of patents published", "published"), ("no. of patents granted", "granted")]),
            # NIRF's form labels this row "No. of Patents Published", under the commercialised heading
            ("patents commercialized & technology transferred", [("no. of patents published", "commercialised")]),
            ("incubation:expenditure/income", [("number of incubation units", "inc_units"),
                                               ("expenditure on incubation", "inc_spend"),
                                               ("income generated by institution through incubation", "inc_income")]),
            ("pre-incubation:expenditure/income", [("number of pre-incubation units", "pre_units"),
                                                   ("expenditure on pre-incubation", "pre_spend")])]:
        for year, d in _rows(f, section, rules, "{AY}").items():
            out[year].update(d)
    return dict(sorted(out.items()))


STARTUP_LISTS = [  # (list name as printed, what one item is)
    ("Start up recognized by DPIIT/startup India", "startups recognised by DPIIT / Startup India"),
    ("Startups which have got VC investment in previous 3 years", "startups that got venture-capital investment"),
    ("Ventures/startups grown to turnover of 50 lacs", "startups with a turnover of ₹50 lakh or more"),
    ("Innovation grant received from govt. organization in previous 3 years",
     "innovation grants from government bodies"),
    ("Alumni that are Founders of Forbes/Fortune 500 companies", "alumni who founded Forbes/Fortune 500 companies"),
]
NONE_ITEMS = {"", "0", "na", "n/a", "nil", "none", "-", "not applicable"}


def startups(f):
    """Innovation: [(what, count)] items listed in each startup/grant list; a row named 'NA' or '0' (a college
    saying it has none) is not counted."""
    out = []
    lists = {k.casefold(): v for k, v in f["lists"].items()}
    for name, what in STARTUP_LISTS:
        rows = lists.get(name.casefold(), [])
        items = {(no, item) for no, item, *_ in rows if item.strip().casefold() not in NONE_ITEMS}
        if rows:
            out.append((what, len(items)))
    return out


def sustainability(f):
    """SDG Institutions: {year: dict(...)}."""
    out = defaultdict(dict)
    for section, rules in [
            ("details of energy and water consumption", [
                ("total energy generated on campus", "energy_made"), ("total energy consumed", "energy_used"),
                ("capacity of rain water harvesting", "rain_capacity"), ("total water consumption", "water_used")]),
            ("details of waste generated, recycled and reused", [
                ("total waste generated", "waste"), ("total e-waste generated", "ewaste"),
                ("total recycled and reused waste", "recycled"), ("total food waste generated", "food_waste")]),
            ("details related to environment", [
                ("total number of trees", "trees"), ("maximum air quality index", "aqi_max"), ("minimum aqi", "aqi_min")])]:
        for year, d in _rows(f, section, rules, "{AY}").items():
            out[year].update(d)
    return dict(sorted(out.items()))


def naac(f):
    """University-type filings: the accreditation the college listed with the latest 'valid upto' date, as
    dict(valid_from, valid_upto, cgpa), or None. Dates are kept as printed."""
    if not any(fd["section"] == "naac accreditation" and (t or "").strip().lower() == "yes"
               for fd, _, num, t in f["vals"]):
        return None
    recs = defaultdict(dict)
    for fd, _, num, text in f["vals"]:
        if fd["section"] == "naac accreditation" and fd["row"].startswith("row "):
            recs[fd["row"]][fd["col"]] = num if num is not None else text

    def upto(r):
        m = re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", str(r.get("valid upto", "")))
        return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else (0, 0, 0)
    best = max(recs.values(), key=upto, default=None)
    if not best or upto(best) == (0, 0, 0):
        return None
    return dict(valid_from=best.get("valid from", ""), valid_upto=best.get("valid upto", ""), cgpa=best.get("cgpa"))
