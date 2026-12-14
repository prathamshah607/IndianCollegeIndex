"""
build/build_missing.py - every filing we would expect but do not have, and why (MAINTENANCE.md §7).

Sources (no network):
  manifest.csv           every PDF we tried; status "failed" = NIRF answered 404 (or another error)
  band_ids_<year>.csv    colleges ranked only in bands (101-300), from build/build_id_directory.py
  parsed/                the filings we do have, to say when the same college's same-year filing exists in
                         another category ("covered_by"; e.g. the University PDF is the Overall PDF + NAAC)

Reasons written:
  not served by NIRF       the ranking page links the report, NIRF's server returns 404 (a top-list college)
  band: not hosted         a band college; NIRF hosts band reports only for Engineering 101-200
  band: no ID found        a band college whose NIRF ID could not be found (band pages show no IDs)
  download failed          any other download error (network): re-run fetch/fetch_nirf.py

Use:  python build/build_missing.py      writes nirf_data/missing.csv
Note: band_ids files exist only for the years build/build_id_directory.py was run for (--target).
"""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("nirf_data")
HOSTED = {("Engineering", "150"), ("Engineering", "200")}     # the only band reports NIRF serves (2023-2025)


def main():
    have = defaultdict(list)          # (inst_key, year) -> categories with a filing
    names = {}
    for f in ROOT.joinpath("parsed").rglob("*.json"):
        rec = json.loads(f.read_text(encoding="utf-8"))
        nid = rec["nirf_id"] or f.stem
        key = nid.split("-", 2)[2]
        have[(key, str(rec["ranking_year"]))].append(f.parent.name)
        names[key] = rec["institute"]

    with (ROOT / "manifest.csv").open(encoding="utf-8", newline="") as fh:
        manifest = list(csv.DictReader(fh))
    tried = {(r["nirf_id"], r["year"], r["category"]): r for r in manifest}
    ok = {k for k, r in tried.items() if r["status"] == "ok"}

    band = {}                         # (nirf_id, year, category) -> band row, for rows with an ID
    no_id = []                        # (year, category, band row) for rows without one: names repeat
                                      # ("Government Arts College" in Salem, Chennai, Cuddalore), so never keyed by name
    for p in sorted(ROOT.glob("band_ids_*.csv")):
        if p.stem.endswith("_hosted"):
            continue
        year = p.stem.split("_")[-1]
        with p.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                if not r["nirf_id"]:
                    no_id.append((year, r["category"], r))
                elif (r["nirf_id"], year, r["category"]) in band:
                    raise SystemExit(f"{p}: {r['nirf_id']} {r['category']} is on two band rows: one ID for two colleges")
                else:
                    band[(r["nirf_id"], year, r["category"])] = r

    rows = []

    def add(nid, year, category, rank, name, city, state, reason, detail=""):
        key = nid.split("-", 2)[2] if nid else ""
        covered = [c for c in have.get((key, year), []) if c != category] if key else []
        rows.append({"ranking_year": year, "category": category, "nirf_id": nid, "inst_key": key, "rank_or_band": rank,
                     "name": name or names.get(key, ""), "city": city, "state": state, "reason": reason,
                     "detail": detail, "same_year_filing_in": ";".join(sorted(covered))})

    for (nid, year, cat), r in tried.items():
        if r["status"] == "ok" or (nid, year, cat) in ok:
            continue
        b = band.get((nid, year, cat))
        if not b and r["ranking_row"].startswith("band "):
            continue                  # tried under a band ID since cleared as wrong: the band row is listed below
        if b:
            reason = "band: not hosted" if (cat, b["band"]) not in HOSTED else "not served by NIRF"
            add(nid, year, cat, b["band"], b["name"], b["city"], b["state"], reason, r["error"])
        elif r["error"] == "HTTP 404":
            add(nid, year, cat, "", "", "", "", "not served by NIRF", r["error"])
        else:
            add(nid, year, cat, "", "", "", "", "download failed", r["error"])

    for (nid, year, cat), b in band.items():
        if (nid, year, cat) in tried:
            continue                  # already handled above
        reason = "band: not hosted" if (cat, b["band"]) not in HOSTED else "not downloaded yet"
        add(nid, year, cat, b["band"], b["name"], b["city"], b["state"], reason, "not requested")
    for year, cat, b in no_id:
        add("", year, cat, b["band"], b["name"], b["city"], b["state"], "band: no ID found", b.get("note", ""))

    rows.sort(key=lambda r: (r["ranking_year"], r["category"], r["reason"], r["nirf_id"], r["name"]))
    out = ROOT / "missing.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} missing filings -> {out}")
    for (y, reason), n in sorted(Counter((r["ranking_year"], r["reason"]) for r in rows).items()):
        print(f"  {y}  {reason:<22} {n:>4}")
    also = sum(1 for r in rows if r["same_year_filing_in"])
    print(f"  of which the same college has another filing that year: {also}")


if __name__ == "__main__":
    main()
