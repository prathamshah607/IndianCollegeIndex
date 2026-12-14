"""
maintain/diff_fields.py - which questions are new, and which stopped, in a ranking year (MAINTENANCE.md §3.5).

A field that appears for the first time in year Y, or one asked in Y-1 but not in Y, is usually NIRF rewording
a question (merge it: RENAMES), changing its meaning (keep separate: NOTES), or a genuinely new question.
This lists both kinds side by side, grouped by table, with a PDF to open for each, so the decision is quick.

Use:  python maintain/diff_fields.py 2026            writes nirf_data/field_changes_2026.csv and prints a summary
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path("nirf_data")


def main():
    year = sys.argv[1] if len(sys.argv) > 1 else None
    with (ROOT / "dataset" / "fields.csv").open(encoding="utf-8-sig", newline="") as fh:
        fields = list(csv.DictReader(fh))
    years = sorted({y for f in fields for y in f["ranking_years"].split()})
    year = year or years[-1]
    prev = str(int(year) - 1)
    if prev not in years:
        sys.exit(f"no {prev} data to compare {year} with")

    new = [f for f in fields if year in f["ranking_years"].split() and prev not in f["ranking_years"].split()]
    stopped = [f for f in fields if prev in f["ranking_years"].split() and year not in f["ranking_years"].split()]
    wanted = {f["field"] for f in new} | {f["field"] for f in stopped}

    # one example filing per field, from the year where it exists
    example = {}
    with (ROOT / "dataset" / "long.csv").open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["field"] in wanted and r["ranking_year"] in (year, prev) and r["field"] not in example:
                example[r["field"]] = (f"nirf_data/pdfs/{r['ranking_year']}/{r['category']}/{r['nirf_id']}.pdf",
                                       r["value"])

    rows = []
    by_section = defaultdict(lambda: {"new": [], "stopped": []})
    for kind, group in (("new", new), ("stopped", stopped)):
        for f in group:
            pdf, val = example.get(f["field"], ("", ""))
            rows.append({"change": f"{kind} in {year}" if kind == "new" else f"not asked in {year}",
                         "section": f["section"], "row": f["row"], "column": f["column"],
                         "years_asked": f["ranking_years"], "filings": f["filings_reporting"],
                         "example_pdf": pdf, "example_value": val, "decision": "", "field": f["field"]})
            by_section[f["section"]][kind].append(f)

    out = ROOT / f"field_changes_{year}.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["change"])
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["section"], r["change"], r["row"], r["column"])))

    print(f"{year} vs {prev}: {len(new)} new fields, {len(stopped)} no longer asked -> {out}")
    print("Tables with both new and stopped fields are the likely rewordings; check them first:")
    for sec, d in sorted(by_section.items(), key=lambda kv: -(min(len(kv[1]['new']), len(kv[1]['stopped'])))):
        flag = "  <- reworded?" if d["new"] and d["stopped"] else ""
        print(f"  {len(d['new']):>3} new  {len(d['stopped']):>3} stopped  {sec[:80]}{flag}")
    print("Fill the `decision` column (rename / definition change / new / list), then edit build/build_dataset.py "
          "(RENAMES, NOTES, MOVED, LIST_SECTIONS, basis()); the checks use the same rules.")


if __name__ == "__main__":
    main()
