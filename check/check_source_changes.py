"""
check/check_source_changes.py - has NIRF changed or removed anything we already downloaded? (MAINTENANCE.md §5)

fetch/fetch_nirf.py never re-downloads a PDF it already has, so a report NIRF later replaces or deletes would go
unnoticed. This downloads each one again and compares:

  PDFs           SHA-256 of the fresh download vs manifest.csv
                 same / CHANGED (new bytes saved, original untouched) / GONE (404 now) / error (network: re-run)
  ranking pages  the institutes listed (ID + row text: name, city, state, score, rank, parameter scores, read by
                 fetch_nirf.ranking_rows) vs our saved page, so a corrected rank or score or an added/removed
                 college shows up even if the page's markup changed. (Until 1.1 the row text held only the ID
                 for 99% of rows: a changed rank or score was never seen.)

Nothing in pdfs/ or rankings/ is modified. Fresh copies of changed files go to nirf_data/source_changes/<date>/.
Results go to nirf_data/source_changes_<date>.csv, written as it goes; --resume skips what that file already has.

Network: one request every --delay seconds (default 0.75), ~70 PDFs/min: ~1.5 h for all 6,214 PDFs.

Use:  python check/check_source_changes.py --years 2023 2024 2025 [--sample 20] [--pages-only | --pdfs-only] [--resume]
"""
import argparse
import csv
import hashlib
import random
import time
from datetime import date
from pathlib import Path
import sys

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch"))
import fetch_nirf as fn  # noqa: E402

ROOT = Path("nirf_data")
FIELDS = ["kind", "year", "category", "id_or_page", "result", "detail", "url", "saved_copy"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", help="ranking years to check (default: all in the manifest)")
    ap.add_argument("--sample", type=int, help="check only N random PDFs (a quick test)")
    ap.add_argument("--delay", type=float, default=0.75)
    ap.add_argument("--pages-only", action="store_true")
    ap.add_argument("--pdfs-only", action="store_true")
    ap.add_argument("--resume", action="store_true", help="continue today's results file")
    args = ap.parse_args()

    today = date.today().isoformat()
    out = ROOT / f"source_changes_{today}.csv"
    keep = ROOT / "source_changes" / today
    done = set()
    if args.resume and out.exists():
        with out.open(encoding="utf-8", newline="") as fh:
            done = {(r["kind"], r["year"], r["category"], r["id_or_page"]) for r in csv.DictReader(fh)
                    if r["result"] != "error"}
    fh = out.open("a" if args.resume and out.exists() else "w", encoding="utf-8", newline="")
    w = csv.DictWriter(fh, fieldnames=FIELDS)
    if not (args.resume and done):
        w.writeheader()
    s = requests.Session()
    counts = {}

    def record(**r):
        w.writerow(r)
        fh.flush()
        counts[(r["kind"], r["result"])] = counts.get((r["kind"], r["result"]), 0) + 1

    def fetch(url):
        """(bytes or None, error text). 404 is returned as 'GONE'."""
        try:
            return fn.get(s, url).content, ""
        except RuntimeError as e:
            return None, str(e)

    # ranking pages: compare the institutes listed, not the bytes
    if not args.pdfs_only:
        pages = sorted(p for p in ROOT.glob("rankings/*/*/*Ranking*.html")
                       if not args.years or p.parts[-3] in args.years)
        for p in pages:
            year, cat, name = p.parts[-3], p.parts[-2], p.name
            if ("page", year, cat, name) in done:
                continue
            url = f"{fn.BASE}/Rankings/{year}/{name}"
            new, err = fetch(url)
            time.sleep(args.delay)
            if new is None:
                record(kind="page", year=year, category=cat, id_or_page=name, url=url, saved_copy="",
                       result="GONE" if err == "HTTP 404" else "error", detail=err)
                continue
            old_rows = dict(fn.ids_from_ranking(p.read_text(encoding="utf-8", errors="replace")))
            new_rows = dict(fn.ids_from_ranking(new.decode("utf-8", errors="replace")))
            added, removed = set(new_rows) - set(old_rows), set(old_rows) - set(new_rows)
            edited = [i for i in set(old_rows) & set(new_rows) if old_rows[i] != new_rows[i]]
            if added or removed or edited:
                copy = keep / "rankings" / year / cat / name
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(new)
                detail = (f"added {sorted(added)[:10]} removed {sorted(removed)[:10]} "
                          f"edited {[(i, old_rows[i][:80], new_rows[i][:80]) for i in sorted(edited)[:5]]}")
                record(kind="page", year=year, category=cat, id_or_page=name, url=url, saved_copy=str(copy),
                       result="CHANGED", detail=detail[:2000])
            else:
                record(kind="page", year=year, category=cat, id_or_page=name, url=url, saved_copy="",
                       result="same", detail=f"{len(new_rows)} institutes")

    # PDFs: compare bytes with the manifest's SHA-256
    if not args.pages_only:
        with (ROOT / "manifest.csv").open(encoding="utf-8", newline="") as mf:
            rows = [r for r in csv.DictReader(mf)
                    if r["status"] == "ok" and (not args.years or r["year"] in args.years)]
        if args.sample:
            rows = random.Random(1).sample(rows, min(args.sample, len(rows)))
        for i, r in enumerate(rows, 1):
            if ("pdf", r["year"], r["category"], r["nirf_id"]) in done:
                continue
            new, err = fetch(r["url"])
            time.sleep(args.delay)
            base = dict(kind="pdf", year=r["year"], category=r["category"], id_or_page=r["nirf_id"], url=r["url"])
            if new is None:
                record(**base, result="GONE" if err == "HTTP 404" else "error", detail=err, saved_copy="")
            elif not new.startswith(b"%PDF"):
                record(**base, result="error", detail="response is not a PDF (an error page?)", saved_copy="")
            elif hashlib.sha256(new).hexdigest() == r["sha256"]:
                record(**base, result="same", detail="", saved_copy="")
            else:
                copy = keep / "pdfs" / r["year"] / r["category"] / f"{r['nirf_id']}.pdf"
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(new)
                record(**base, result="CHANGED", saved_copy=str(copy),
                       detail=f"sha256 was {r['sha256'][:12]}, now {hashlib.sha256(new).hexdigest()[:12]}; "
                              f"{r['bytes']} -> {len(new)} bytes")
            if i % 250 == 0:
                print(f"  {i}/{len(rows)} PDFs", flush=True)
    fh.close()
    print(f"results -> {out}")
    for (kind, result), n in sorted(counts.items()):
        print(f"  {kind:<5} {result:<8} {n}")
    if any(r == "error" for _, r in counts):
        print("Some requests failed (network). Re-run with --resume to retry only those.")
    if any(r in ("CHANGED", "GONE") for _, r in counts):
        print("CHANGED/GONE items: see MAINTENANCE.md §5. Originals in pdfs/ and rankings/ are untouched.")


if __name__ == "__main__":
    main()
