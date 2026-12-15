"""Check a full site build's ranking export against the college pages and source database.

Run `python3 check/check_rank_db.py [site/dist]` after a full build.
"""

import argparse
from collections import Counter
from contextlib import closing, contextmanager
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
RAW_DB = ROOT / "nirf_data" / "dataset" / "nirf.sqlite"
PAGES_FILE_LIMIT = 25 * 1024 * 1024


@contextmanager
def open_database(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        yield db


def unpack(dist, temporary):
    paths = list((dist / "data" / "rank").glob("core.*.sqlite.gz"))
    if len(paths) != 1:
        raise ValueError(f"Expected one full ranking database, found {len(paths)}")
    path = paths[0]
    size = path.stat().st_size
    if size > PAGES_FILE_LIMIT:
        raise ValueError(f"{path.name} exceeds the Pages file limit ({size:,} bytes)")
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    if path.name != f"core.{digest.hexdigest()[:12]}.sqlite.gz":
        raise ValueError(f"Wrong fingerprint on {path.name}")
    output = temporary / "core.sqlite"
    with gzip.open(path, "rb") as src, output.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    print(f"Ranking database: {size:,} bytes compressed, {output.stat().st_size:,} bytes unpacked")
    return output


def parity(core, dist):
    files = {path.stem: path for path in (dist / "data" / "college").glob("*.json")}
    slugs = {slug for slug, in core.execute("SELECT slug FROM colleges")}
    errors = []
    for slug in sorted(slugs - files.keys()):
        errors.append(f"Missing college JSON for {slug}")
    for slug in sorted(files.keys() - slugs):
        errors.append(f"Missing college in ranking database for {slug}")

    filings = dict(core.execute("SELECT filing_url, filing_id FROM filings"))
    headline = {(fid, figure): value for fid, figure, value in core.execute(
        "SELECT filing_id, figure, value FROM figure_values WHERE is_latest = 1")}
    compared = absent = 0
    for slug, path in sorted(files.items()):
        info = json.loads(path.read_text(encoding="utf-8"))
        for category, cat in info["cats"].items():
            filing_id = filings.get(cat["url"])
            if filing_id is None:
                errors.append(f"{slug} / {category} {cat['year']}: filing {cat['url']} missing")
                continue
            for key, (_, _, expected, _) in cat["metrics"].items():
                figure = key.replace("-", "_")
                actual = headline.get((filing_id, figure))
                if key.startswith("nirf-") and isinstance(expected, str) and isinstance(actual, (int, float)):
                    try:
                        expected = float(expected)
                    except ValueError:
                        pass
                if actual != expected:
                    errors.append(f"{slug} / {category} {cat['year']} / {figure}: college {expected!r}, core {actual!r}")
                if expected is None:
                    absent += 1
                else:
                    compared += 1
    print(f"College parity: {len(files):,} college files, {compared:,} reported headline values, "
          f"{absent:,} missing values, {len(errors):,} differences")
    return headline, errors


def check_tables(core, dist, headline):
    errors = []
    for check in ("integrity_check", "foreign_key_check"):
        errors.extend(f"{check}: {row}" for row in core.execute(f"PRAGMA {check}") if row != ("ok",))

    cursor = core.execute("SELECT * FROM latest ORDER BY filing_id")
    columns = [column[0] for column in cursor.description]
    catalogue = set(core.execute("SELECT figure FROM figures").fetchall())
    start = columns.index("groups") + 1
    if {(key,) for key in columns[start:]} != catalogue:
        errors.append("Figure columns in latest differ from the catalogue")
    for row in cursor:
        for key, value in zip(columns[start:], row[start:]):
            expected = headline.get((row[0], key))
            if key == "nirf_rank" and isinstance(expected, str):
                expected = None
            if value != expected:
                errors.append(f"Filing {row[0]}, wide column {key}: {value!r}, expected {expected!r}")

    for fid, url, pdf in core.execute("SELECT filing_id, filing_url, pdf_url FROM filings"):
        if not (dist / url.lstrip("/") / "index.html").is_file():
            errors.append(f"Filing {fid} missing site page {url}")
        if not pdf:
            errors.append(f"Filing {fid} missing source PDF URL")

    return errors


# The raw queries follow Appendix A. Include filing IDs so differences can be traced to source rows.
LIBRARY_RAW = """
WITH x AS (
    SELECT s.id, s.inst_key, s.category, v.period, v.num,
           row_number() OVER (PARTITION BY v.submission_id ORDER BY v.period DESC) rn
    FROM vals v JOIN fields f ON f.id = v.field_id JOIN submissions s ON s.id = v.submission_id
    WHERE s.ranking_year = 2025 AND f.section LIKE '%capital expenditure%' AND f.row LIKE '%/ library%'
      AND v.num IS NOT NULL
)
SELECT x.id, x.inst_key, i.nirf_name, x.category, x.period, x.num
FROM x JOIN institutions i USING (inst_key)
WHERE rn = 1 AND i.state = 'Maharashtra' ORDER BY x.num DESC, x.id
"""

IIT_RAW = """
WITH x AS (
    SELECT s.id, s.inst_key, s.institute, s.category, v.period, v.num,
           row_number() OVER (PARTITION BY v.submission_id ORDER BY v.period DESC) rn
    FROM vals v JOIN fields f ON f.id = v.field_id JOIN submissions s ON s.id = v.submission_id
    WHERE s.ranking_year = 2025 AND s.category = 'Engineering' AND s.institute LIKE 'Indian Institute of Technology%'
      AND f.field LIKE 'ug [4 years program(s)]: placement%median salary%' AND v.num IS NOT NULL
)
SELECT id, inst_key, institute, category, period, num FROM x WHERE rn = 1 ORDER BY num DESC, id
"""

IIM_RAW = """
WITH fac AS (
    SELECT v.submission_id sid, v.num fac FROM vals v JOIN fields f ON f.id = v.field_id
    WHERE f.section = 'faculty details' AND f.row = 'number of faculty members entered'
), stu AS (
    SELECT v.submission_id sid, sum(v.num) stu FROM vals v JOIN fields f ON f.id = v.field_id
    WHERE f.section LIKE 'total actual student strength%' AND f.col LIKE '%total students%' GROUP BY 1
)
SELECT s.id, s.inst_key, s.institute, s.category, CAST(s.ranking_year AS TEXT), round(1.0 * stu / fac, 1) AS per_fac
FROM submissions s JOIN fac ON fac.sid = s.id JOIN stu ON stu.sid = s.id
WHERE s.ranking_year = 2025 AND s.category = 'Management' AND s.institute LIKE 'Indian Institute of Management%'
ORDER BY per_fac, s.id
"""

LIBRARY_CURATED = """
SELECT v.filing_id, v.college_id, c.name, v.category, v.period, v.value
FROM one_per_college_figures v JOIN colleges c USING (college_id)
WHERE v.figure = 'library_spend' AND v.ranking_year = 2025 AND c.state = 'Maharashtra'
ORDER BY v.value DESC, v.filing_id
"""

GROUP_CURATED = """
SELECT l.filing_id, l.college_id, l.college, l.category, v.period, l.{figure}
FROM latest l JOIN college_groups g USING (college_id) JOIN figure_values v USING (filing_id)
WHERE v.figure = '{figure}' AND v.is_latest = 1 AND l.ranking_year = 2025 AND l.category = ? AND g.grp = ?
ORDER BY l.{figure} {direction}, l.filing_id
"""


def golden(core, raw):
    examples = (
        ("Maharashtra library spending", LIBRARY_RAW, LIBRARY_CURATED, ()),
        ("IIT median salary (4-year UG, Engineering)", IIT_RAW,
         GROUP_CURATED.format(figure="median_salary_ug4", direction="DESC"), ("Engineering", "IIT")),
        ("IIM students per faculty member (Management)", IIM_RAW,
         GROUP_CURATED.format(figure="students_per_faculty", direction="ASC"), ("Management", "IIM")),
    )
    errors = []
    for name, raw_sql, core_sql, args in examples:
        curated_rows = core.execute(core_sql, args).fetchall()
        raw_rows = raw.execute(raw_sql).fetchall()
        curated_by_id = {r[0]: r for r in curated_rows}
        raw_by_id = {r[0]: r for r in raw_rows}
        shared = curated_by_id.keys() & raw_by_id.keys()
        different = []
        for fid in sorted(shared):
            _, _, college, category, period, value = curated_by_id[fid]
            raw_period, raw_value = raw_by_id[fid][-2:]
            if name.startswith("IIM"):
                value, = core.execute("SELECT round(?, 1)", (value,)).fetchone()
            if (period, value) != (raw_period, raw_value):
                different.append(f"  {college} ({category}): curated {period}, {value:,}; raw {raw_period}, {raw_value:,}")

        print(f"\n{name}: {len(curated_rows)} curated, {len(raw_rows)} raw; "
              f"{len(shared)} matching filing IDs, {len(different)} changed period/value")
        print(f"  {'Curated':<72} Raw")
        for left, right in zip(curated_rows[:3], raw_rows[:3]):
            print(f"  {left[2]} ({left[4]}, {left[5]:,.2f})".ljust(74) + f"{right[2]} ({right[4]}, {right[5]:,.2f})")
        if different:
            print("\n".join(different))
        for label, rows in (("Curated only", curated_by_id.keys() - raw_by_id.keys()),
                            ("Raw only", raw_by_id.keys() - curated_by_id.keys())):
            if rows:
                record = curated_by_id if label == "Curated only" else raw_by_id
                print(f"  {label} ({len(rows)}): " + "; ".join(f"{record[fid][2]} ({record[fid][3]})" for fid in sorted(rows)))
        if not curated_rows:
            errors.append(f"No curated rows for {name}")
        if len({r[1] for r in curated_rows}) != len(curated_rows):
            errors.append(f"Duplicate college in curated results for {name}")
        if name.startswith("Maharashtra"):
            raw_duplicates = sum(count - 1 for count in Counter(r[1] for r in raw_rows).values())
            print(f"  Raw rows beyond one filing per institution: {raw_duplicates}")
            wide_count, = core.execute("""
                SELECT count(*) FROM one_per_college
                WHERE state = 'Maharashtra' AND ranking_year = 2025 AND library_spend IS NOT NULL
            """).fetchone()
            if wide_count != len(curated_rows):
                errors.append("Maharashtra library spending differs between the two one-per-college views")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path, nargs="?", default=ROOT / "site" / "dist")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="check-rank-") as directory:
        temp = Path(directory)
        core_path = unpack(args.dist, temp)
        raw_path = RAW_DB
        if not raw_path.is_file():
            raw_path = temp / RAW_DB.name
            with gzip.open(RAW_DB.with_suffix(".sqlite.gz"), "rb") as source, raw_path.open("wb") as output:
                shutil.copyfileobj(source, output)
        with open_database(core_path) as core, open_database(raw_path) as raw:
            headline, errors = parity(core, args.dist)
            errors.extend(check_tables(core, args.dist, headline))
            errors.extend(golden(core, raw))
    for error in errors:
        print(error, file=sys.stderr)
    print(f"\n{len(errors):,} verification errors")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
