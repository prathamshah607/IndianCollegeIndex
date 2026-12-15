"""Build the static data used by the browser ranking page."""

import csv
import gzip
import hashlib
import json
import re
import shutil
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import data as d
import metrics as m


GROUPS = Path(__file__).with_name("groups.csv")
PAGES_FILE_LIMIT = 25 * 1024 * 1024
SCOPE_FIRST = ("Overall", "University", "STATEPUBLICUNIVERSITY", "OPENUNIVERSITY", "SKILLUNIVERSITY", "College")
SCOPE_LAST = ("Research", "Innovation", "SDGInstitutions")
SCOPE = (*SCOPE_FIRST, *(c for c in d.CATEGORY_ORDER if c not in SCOPE_FIRST + SCOPE_LAST), *SCOPE_LAST)

GENERAL_SOURCES = {
    "phd-graduates": ("Research", "_phd_grad"),
    "research-funding": ("Research", "_research"),
    "consultancy": ("Research", "_consult"),
    "hospital-beds": ("Hospital", "_hosp"),
    "opd-attendance": ("Hospital", "_hosp"),
    "beds-occupied": ("Hospital", "_hosp"),
    "md-ms-dnb-graduates": ("Hospital", "_medgrad"),
    "dm-mch-graduates": ("Hospital", "_medgrad"),
    "patents-published": ("Innovation", "_innov"),
    "patents-granted": ("Innovation", "_innov"),
    "patents-commercialised": ("Innovation", "_innov"),
    "incubation-units": ("Innovation", "_innov"),
    "dpiit-startups": ("Innovation", None),
    "vc-funded-startups": ("Innovation", None),
    "trees-on-campus": ("Sustainability", "_sdg"),
    "waste-recycled": ("Sustainability", "_sdg"),
    "energy-made-on-campus": ("Sustainability", "_sdg"),
    "faculty": ("Teachers", None),
    "students-per-faculty": ("Teachers", None),
}

COMPARE_FIGURES = {
    "econ-students": ("Students", "Economically backward students as a share of students in programmes reporting both counts."),
    "social-students": ("Students", "SC, ST and OBC students as a share of students in programmes reporting both counts."),
    "full-fee-reimbursement": ("Students", "Share of economically backward and SC, ST and OBC students whose full tuition fee was reimbursed."),
    "spending-per-student": ("Spending", "Running costs and spending on facilities in the latest financial year divided by all students, including full-time Ph.D students."),
    "research-per-teacher": ("Research", "Money received for sponsored research in the latest year divided by the number of teachers."),
    "phd-per-teacher": ("Teachers", "Full-time Ph.D students divided by the number of teachers.")
}

BATCH_FIGURES = (
    ("admitted", "admitted", "Students admitted", "First-year students admitted to the programme in this batch."),
    ("graduated", "graduated", "Graduated on time", "Students who finished the programme in the normal number of years."),
    ("placed_count", "placed", "Number of students placed", "Graduates from this batch who were placed, as reported by the college."),
    ("higher_studies_count", "higher", "Number who went on to higher studies", "Graduates from this batch selected for higher studies."),
    ("ontime", "ontime_pct", "Finished on time", "Share of all students who joined the batch, including lateral-entry students, who graduated on time."),
    ("seats", "seats_pct", "Seats filled", "First-year admissions as a percentage of the approved seats for this batch."),
)

SPENDING_PARTS = (
    ("salary_spend", "Salaries"),
    ("upkeep_spend", "Upkeep of buildings and labs"),
    ("seminar_spend", "Seminars and workshops"),
    ("library_spend", "Library"),
    ("lab_equipment_spend", "Lab equipment"),
    ("other_facilities_spend", "Everything else"),
)

YEARLY_PARTS = (
    ("incubation_spend", "Spending on incubation", "money", "Innovation", "_innov", "inc_spend",
     "Money spent on incubation activities each year."),
    ("incubation_income", "Income from incubation", "money", "Innovation", "_innov", "inc_income",
     "Money the institution earned through incubation activities each year."),
    ("energy_generated", "Energy generated on campus (kW)", "num", "Sustainability", "_sdg", "energy_made",
     "Energy generated on campus, including solar, as reported in kW."),
    ("energy_used", "Energy used (kW)", "num", "Sustainability", "_sdg", "energy_used",
     "Energy used, based on the electricity bill, as reported in kW."),
    ("waste_generated", "Waste generated (kg)", "num", "Sustainability", "_sdg", "waste",
     "Total waste generated on campus, as reported in kilograms."),
    ("waste_recycled_kg", "Waste recycled or reused (kg)", "num", "Sustainability", "_sdg", "recycled",
     "Total waste recycled and reused, as reported in kilograms."),
    ("rain_harvesting_capacity", "Rain-water harvesting capacity", "num", "Sustainability", "_sdg", "rain_capacity",
     "Rain-water harvesting capacity in litres as reported by the college."),
)

PHD_CAUTION = "Medical filings before 2023 may include MD, MS or DNB students in Ph.D figures."
UPKEEP_CAUTION = "From the NIRF 2021 filing, upkeep excludes rent and depreciation."
RANK_CAUTION = "Compare NIRF ranks and scores within one category and edition."
BATCH_CAUTION = "The period shows when students joined the programme."


@dataclass(frozen=True)
class Figure:
    key: str
    label: str
    unit: str
    formula: str
    group: str
    programme: str | None = None
    order: str = "high"
    caution: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "key", self.key.replace("-", "_"))


class FilingFigures:
    """Collect one filing's chart points and the headline for each figure."""

    def __init__(self, filing, catalogue):
        self.filing_id = filing["id"]
        self.year = str(filing["year"])
        self.catalogue = catalogue
        self.rows = {}

    def add(self, figure, period, value, detail=None, *, latest=False):
        if value is None or value == "":
            return
        if not isinstance(value, (str, float, int)):
            raise TypeError(f"Unsupported value for {figure.key}: {value!r}")
        known = self.catalogue.setdefault(figure.key, figure)
        if known != figure:
            raise ValueError(f"Inconsistent definition for {figure.key}")
        self.rows[(figure.key, period or self.year)] = (value, detail or None, int(latest))

    def series(self, figure, values):
        """Map period to a numeric value. The last reported period is the headline."""
        periods = sorted(period for period, value in values.items() if value is not None)
        for period in periods:
            self.add(figure, period, values[period], latest=period == periods[-1])

    def __iter__(self):
        return ((self.filing_id, key, period, *row) for (key, period), row in sorted(self.rows.items()))


def program_figures(f, figures):
    for prog, batches in f["_pl"].items():
        name = d.program_name(prog)
        for key, label, unit, formula, get in m.program_metrics(prog, with_period=True):
            figure = Figure(key, label, unit, formula.rstrip(".") + ".", "Placements", prog, caution=BATCH_CAUTION)
            for batch in batches:
                if result := get({prog: [batch]}):
                    value, detail, period = result
                    figures.add(figure, period, value, detail)
                elif key == f"median-salary-{prog}" and isinstance(batch.get("median"), (float, int)) and batch["median"] > 0:
                    figures.add(figure, batch["entry"], batch["median"], f"batch graduating {batch['grad_year']}")
            if result := get(f["_pl"]):
                value, detail, period = result
                figures.add(figure, period, value, detail, latest=True)

        for key, field, label, formula in BATCH_FIGURES:
            unit = "pct" if field.endswith("_pct") else "num"
            figure = Figure(f"{key}_{prog}", f"{label}, {name}", unit, formula, "Placements", prog,
                            caution=BATCH_CAUTION)
            # The count shown on the college page comes from its latest batch with a graduation count.
            headline = m.latest_batch(batches, [field if unit == "pct" else "graduated"])
            for batch in batches:
                value = batch.get(field)
                if isinstance(value, (int, float)):
                    figures.add(figure, batch["entry"], value, f"batch graduating {batch['grad_year']}",
                                latest=batch is headline)

    for prog in f["_pl"]:
        figures.series(Figure(f"approved_intake_{prog}", f"Seats approved, {d.program_name(prog)}", "num",
                              "First-year seats approved for the programme in each academic year.", "Placements", prog),
                       d.intake(f, prog))


def general_figures(f, figures):
    for key, label, unit, formula, get in m.general_metrics():
        group, source = GENERAL_SOURCES.get(key, ("Students", None))
        figure = Figure(key, label, unit, formula.rstrip(".") + ".", group,
                        order="low" if key == "students-per-faculty" else "high",
                        caution=PHD_CAUTION if key == "phd-graduates" else None)
        period = None
        if source:
            for year, part in f[source].items():
                if result := get({source: {year: part}}):
                    figures.add(figure, year, result[0], result[1] if result[1] != year else None)
                    period = year
        if result := get(f):
            value, detail = result
            figures.add(figure, period, value, detail if detail != period else None, latest=True)

    for key, label, unit, group, source, field, formula in YEARLY_PARTS:
        figures.series(Figure(key, label, unit, formula, group),
                       {year: part.get(field) for year, part in f[source].items()})

    for key, label, value, formula, group in (
        ("students_from_other_countries", "Students from other countries", f["_tot"].get("outside_country"),
         "Students from abroad across programmes that reported where their students came from.", "Students"),
        ("full_time_phd_students", "Full-time Ph.D students", f["_phd"]["full_time"],
         "Students listed as pursuing a full-time Ph.D in the filing.", "Teachers"),
        ("part_time_phd_students", "Part-time Ph.D students", f["_phd"]["part_time"],
         "Students listed as pursuing a part-time Ph.D in the filing.", "Teachers"),
    ):
        figures.add(Figure(key, label, "num", formula, group), None, value, latest=True)

    for index, (_, label) in enumerate(d.STARTUP_LISTS[2:], 2):
        figures.add(Figure(f"innovation_list_{index}", label.capitalize(), "num",
                           "Number of entries in the corresponding list in the filing.", "Innovation"),
                    None, dict(f["_startups"]).get(label), latest=True)


def spending_figures(f, figures):
    for kind, key, label, formula in (
        ("operational", "running_costs", "Yearly running costs", "Salaries, upkeep, and seminars paid for in the financial year."),
        ("capital", "facilities_spend", "Spending on facilities", "Spending on the library, lab equipment, and other facilities in the financial year."),
    ):
        periods = {year: parts for year, parts in d.spending(f, kind).items() if "_wide" not in parts}
        figures.series(Figure(key, label, "money", formula, "Spending"),
                       {year: sum(parts.values()) for year, parts in periods.items()})
        for part_key, part in SPENDING_PARTS:
            part_label = "Library spending" if part_key == "library_spend" else f"Spending on {part.lower()}"
            if part_key == "other_facilities_spend":
                part_label = "Spending on other facilities"
            figures.series(Figure(part_key, part_label, "money", f"{part_label} in the latest financial year reported.",
                                  "Spending", caution=UPKEEP_CAUTION if part_key == "upkeep_spend" else None),
                           {year: parts.get(part) for year, parts in periods.items()})


def as_number(value):
    if value is not None:
        try:
            return float(value)
        except (ValueError, TypeError):
            return None
    return None


def additional_figures(f, figures):
    for key, label, unit, value, detail in m.compare_metrics(f) + f.get("_context_metrics", []):
        period = None
        if key.startswith(("ontime-", "seats-")):
            # The batch values and their periods were collected above. Keep the compare detail on the headline.
            safe_key = key.replace("-", "_")
            for (existing_key, period), (_, _, latest) in figures.rows.items():
                if existing_key == safe_key and latest:
                    figures.add(figures.catalogue[safe_key], period, value, detail, latest=True)
                    break
            continue
        if key.startswith("nirf-"):
            group = "NIRF rank"
            caution = RANK_CAUTION
            if key == "nirf-rank":
                formula = "The position published by NIRF for this category and edition."
                value = int(value) if value.isdigit() else value
                unit = "num"
            else:
                formula = f"The published {label.removeprefix('NIRF ').lower()} assigned by NIRF."
                numeric = as_number(value)
                value = numeric if numeric is not None else value
                unit = "dec"
            figure = Figure(key, label, unit, formula, group, order="low" if key == "nirf-rank" else "high",
                            caution=caution)
        elif key in COMPARE_FIGURES:
            group, formula = COMPARE_FIGURES[key]
            caution = "The spending may cover more than teaching, such as research or a hospital." \
                if key == "spending-per-student" else None
            if key == "spending-per-student":
                period = f["_spend_ps"]["year"]
            elif key == "research-per-teacher":
                period, _ = d.latest(f["_research"])
            figure = Figure(key, label, unit, formula, group, caution=caution)
        elif key.startswith("access-"):
            figure = Figure(key, label, "text", "The college’s answer in the filing about access for students with disabilities.",
                            "Students")
        elif key == "change-rank":
            figure = Figure(key, label, "text", "The NIRF positions or bands reported for two editions four years apart.",
                            "NIRF rank")
        elif key == "restated":
            figure = Figure(key, label, "text", "How many repeated batch figures differed across the college’s filings.",
                            "Placements")
        elif key.startswith(("change-median-", "change-seats_pct-")):
            prog = key.rsplit("-", 1)[1]
            formula = ("The percentage change in median salary across two batches that joined four years apart."
                       if key.startswith("change-median-") else
                       "The change in the share of seats filled across two batches that joined four years apart, in percentage points.")
            figure = Figure(key, label, "text", formula, "Placements", prog)
        else:
            raise ValueError(f"Figure {key} needs a definition for the ranking catalogue")
        figures.add(figure, period, value, detail, latest=True)


SCHEMA = """
CREATE TABLE colleges (
    college_id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, name TEXT NOT NULL, city TEXT, state TEXT,
    district TEXT, management TEXT, type TEXT, aishe_code TEXT, page_url TEXT NOT NULL, other_names TEXT NOT NULL
);
CREATE TABLE college_groups (
    college_id TEXT NOT NULL REFERENCES colleges, grp TEXT NOT NULL, PRIMARY KEY (college_id, grp)
) WITHOUT ROWID;
CREATE INDEX college_groups_grp ON college_groups(grp, college_id);
CREATE TABLE filings (
    filing_id INTEGER PRIMARY KEY, college_id TEXT NOT NULL REFERENCES colleges, nirf_id TEXT NOT NULL,
    ranking_year INTEGER NOT NULL, category TEXT NOT NULL, category_name TEXT NOT NULL, filing_url TEXT NOT NULL,
    pdf_url TEXT NOT NULL, nirf_rank TEXT, nirf_rank_num INTEGER, nirf_band TEXT, nirf_score REAL, scope_order INTEGER NOT NULL
);
CREATE INDEX filings_year_category ON filings(ranking_year, category);
CREATE INDEX filings_college_year ON filings(college_id, ranking_year);
CREATE TABLE filing_programmes (
    filing_id INTEGER NOT NULL REFERENCES filings, programme TEXT NOT NULL, PRIMARY KEY (filing_id, programme)
) WITHOUT ROWID;
CREATE TABLE figures (
    figure TEXT PRIMARY KEY, label TEXT NOT NULL, unit TEXT NOT NULL, formula TEXT NOT NULL, group_name TEXT NOT NULL,
    programme TEXT, default_order TEXT NOT NULL, caution TEXT
);
CREATE TABLE figure_values (
    filing_id INTEGER NOT NULL REFERENCES filings, figure TEXT NOT NULL REFERENCES figures, period TEXT NOT NULL,
    value NOT NULL, detail TEXT, is_latest INTEGER NOT NULL CHECK (is_latest IN (0, 1)),
    PRIMARY KEY (figure, filing_id, period)
) WITHOUT ROWID;
CREATE UNIQUE INDEX figure_values_latest ON figure_values(figure, filing_id) WHERE is_latest = 1;
"""


def college_rows(site):
    for key, c in site.colleges.items():
        inst = c["inst"]
        names = sorted({f["name"] for f in c["filings"] if f["name"] and f["name"] != c["name"]},
                       key=lambda name: (name.casefold(), name))
        yield (key, c["slug"], c["name"], c["city"], c["state"], inst.get("district"), inst.get("management"),
               inst.get("type"), inst.get("aishe_code"), c["url"], " | ".join(names))


def group_rows(site):
    college_ids = {f["inst_key"]: f["college"]["key"] for f in site.filings.values()}
    college_ids.update({key: key for key in site.colleges})
    with GROUPS.open(newline="", encoding="utf-8") as file:
        return sorted({(college_ids[row["inst_key"]], row["grp"]) for row in csv.DictReader(file)})


def filing_rows(site):
    for f in site.filings.values():
        rank = f["_rank"] or {}
        printed = rank.get("rank") or None
        number = int(printed) if printed and printed.isdigit() else None
        yield (f["id"], f["college"]["key"], f["nirf_id"], f["year"], f["category"], d.CATEGORIES[f["category"]][1],
               f["url"], f["pdf"], printed, number, rank.get("band") or None, as_number(rank.get("score")),
               SCOPE.index(f["category"]))


def quote(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError(f"Invalid SQLite column name {name!r}")
    return f'"{name}"'


def wide_tables(db, keys):
    columns = ",\n    ".join(quote(key) for key in keys)
    expressions = ",\n       ".join(f"max(value) FILTER (WHERE figure = '{key}') AS {quote(key)}" for key in keys)
    db.executescript(f"""
        CREATE TABLE latest (
            filing_id INTEGER PRIMARY KEY REFERENCES filings, college_id TEXT NOT NULL REFERENCES colleges,
            college TEXT NOT NULL, state TEXT, category TEXT NOT NULL, ranking_year INTEGER NOT NULL,
            groups TEXT NOT NULL,
            {columns}
        );
        CREATE INDEX latest_year_category ON latest(ranking_year, category);
        CREATE INDEX latest_college_year ON latest(college_id, ranking_year);

        -- The chosen filing depends on the figure. This view exposes that filing alongside the value.
        CREATE VIEW one_per_college_figures AS
        WITH eligible AS (
            SELECT v.figure, v.period, v.value, v.detail, f.filing_id, f.college_id, f.ranking_year,
                   f.category, f.category_name, f.filing_url, f.pdf_url,
                   row_number() OVER (
                       PARTITION BY v.figure, f.ranking_year, f.college_id ORDER BY f.scope_order, f.filing_id
                   ) AS scope_position
            FROM figure_values v JOIN filings f USING (filing_id)
            WHERE v.is_latest = 1 AND (v.figure <> 'nirf_rank' OR f.nirf_rank_num IS NOT NULL)
        )
        SELECT figure, period, value, detail, filing_id, college_id, ranking_year, category, category_name,
               filing_url, pdf_url
        FROM eligible WHERE scope_position = 1;

        CREATE VIEW one_per_college AS
        WITH college_years AS (
            SELECT DISTINCT college_id, college, state, ranking_year, groups FROM latest
        )
        SELECT college_years.college_id, college, state, college_years.ranking_year, groups,
               {expressions}
        FROM college_years LEFT JOIN one_per_college_figures USING (college_id, ranking_year)
        GROUP BY college_years.college_id, college_years.ranking_year;
    """)
    groups = defaultdict(list)
    for college_id, group in db.execute("SELECT college_id, grp FROM college_groups ORDER BY grp"):
        groups[college_id].append(group)
    values = defaultdict(dict)
    for filing_id, key, value in db.execute("SELECT filing_id, figure, value FROM figure_values WHERE is_latest = 1"):
        values[filing_id][key] = value

    def rows():
        for fid, college_id, name, state, category, year, rank_num in db.execute("""
                SELECT filing_id, college_id, name, state, category, ranking_year, nirf_rank_num
                FROM filings JOIN colleges USING (college_id) ORDER BY filing_id"""):
            heads = values[fid]
            heads["nirf_rank"] = rank_num
            yield (fid, college_id, name, state, category, year, " | ".join(groups[college_id]),
                   *(heads.get(key) for key in keys))

    db.executemany(f"INSERT INTO latest VALUES ({','.join('?' for _ in range(7 + len(keys)))})", rows())


def core_database(path, site):
    catalogue = {}
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO colleges VALUES (?,?,?,?,?,?,?,?,?,?,?)", college_rows(site))
        db.executemany("INSERT INTO college_groups VALUES (?,?)", group_rows(site))
        db.executemany("INSERT INTO filings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", filing_rows(site))
        db.executemany("INSERT INTO filing_programmes VALUES (?,?)",
                       ((f["id"], prog) for f in site.filings.values() for prog in f["_pl"]))

        def value_rows():
            for f in site.filings.values():
                figures = FilingFigures(f, catalogue)
                program_figures(f, figures)
                general_figures(f, figures)
                spending_figures(f, figures)
                additional_figures(f, figures)
                yield from figures

        db.executemany("INSERT INTO figure_values VALUES (?,?,?,?,?,?)", value_rows())
        keys = sorted(catalogue)
        db.executemany("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?)",
                       ((key, f.label, f.unit, f.formula, f.group, f.programme, f.order, f.caution)
                        for key in keys if (f := catalogue[key])))
        wide_tables(db, keys)
        db.commit()
        db.execute("ANALYZE")
        db.execute("VACUUM")
        violations = db.execute("PRAGMA foreign_key_check").fetchmany(1)
        if violations:
            raise ValueError(f"Invalid ranking database reference: {violations[0]}")
        for name in ("colleges", "college_groups", "filings", "filing_programmes", "figures", "figure_values", "latest"):
            count, = db.execute(f"SELECT count(*) FROM {name}").fetchone()
            print(f"  {name}: {count:,}")
        site.n_figures = db.execute("SELECT count(*) FROM figures").fetchone()[0]


def publish(path, destination):
    compressed = path.with_name(path.name + ".gz")
    with path.open("rb") as src, compressed.open("wb") as dst:
        with gzip.GzipFile(fileobj=dst, filename="", mode="wb", compresslevel=9, mtime=0) as stream:
            shutil.copyfileobj(src, stream)
    size = compressed.stat().st_size
    if size > PAGES_FILE_LIMIT:
        raise ValueError(f"{path.name} exceeds the {PAGES_FILE_LIMIT:,}-byte Pages limit ({size:,} bytes)")
    digest = hashlib.sha256()
    with compressed.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    name = f"{path.stem}.{digest.hexdigest()[:12]}{path.suffix}.gz"
    compressed.replace(destination / name)
    return name, size


def form_database(path, core, destination):
    """Copy the catalogue and filing data once, with numeric headline values in separate files."""
    count = size = 0
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        db.execute("ATTACH DATABASE ? AS core", (str(core),))
        for name in ("colleges", "college_groups", "filings", "filing_programmes", "figures"):
            db.execute(f"INSERT INTO {name} SELECT * FROM core.{name}")
        db.execute("CREATE TABLE figure_files (figure TEXT PRIMARY KEY REFERENCES figures, filename TEXT NOT NULL)")
        for figure, in db.execute("SELECT figure FROM figures ORDER BY figure"):
            rows = db.execute("""
                SELECT filing_id, period, value
                FROM core.figure_values
                WHERE figure = ? AND is_latest = 1 AND typeof(value) IN ('integer', 'real')
                ORDER BY filing_id
            """, (figure,)).fetchall()
            if not rows:
                continue
            values = path.with_name(f"{figure}.json")
            values.write_text(json.dumps(rows, separators=(",", ":"), allow_nan=False), encoding="utf-8")
            filename, bytes_written = publish(values, destination)
            db.execute("INSERT INTO figure_files VALUES (?, ?)", (figure, filename))
            count += 1
            size += bytes_written
        db.commit()
        db.execute("VACUUM")
    print(f"  Ranking figures: {count:,} files, {size:,} bytes compressed in total")


def export(site, destination):
    print("Building ranking database")
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="rank-", dir=destination) as directory:
        working = Path(directory)
        core = working / "core.sqlite"
        core_database(core, site)
        core_name, core_size = publish(core, destination)
        form = working / "form.sqlite"
        form_database(form, core, destination)
        form_name, form_size = publish(form, destination)
        print(f"  Ranking catalogue: {form_size:,} bytes compressed")
        print(f"  Full SQL database: {core_size:,} bytes compressed, {core.stat().st_size:,} bytes unpacked")
        return {"url": f"/data/rank/{form_name}", "query_url": f"/data/rank/{core_name}"}
