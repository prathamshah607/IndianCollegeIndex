"""
maintain/diff_institutions.py - what changed in the AISHE links after a refresh (MAINTENANCE.md §6).

Compares nirf_data/institutions.csv (just rebuilt by build/build_institutions.py) with an earlier copy (the snapshot
taken before the update) and writes every institution that needs a look:

  lost AISHE record   had an AISHE match before, has none now: closed, merged, or upgraded to a new code?
  gained AISHE record had none before, matched now: check the match is right
  AISHE code changed  matched to a different record now: upgrade (new U- code) or a wrong match?
  name/state changed  same code, AISHE renamed it or moved it
  new institution     first time in the dataset (a newly ranked college)
  gone from dataset   no longer in the dataset at all: should never happen (data is never dropped); investigate

An institution AISHE drops KEEPS all its past data. For upgrades, add a row to institutions_overrides.csv.

Use:  python maintain/diff_institutions.py nirf_data/releases/<date>/institutions.csv
      writes nirf_data/institutions_changes.csv
"""
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path("nirf_data")
COLS = ["aishe_code", "aishe_name", "state", "district", "match_method"]


def load(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return {r["inst_key"]: r for r in csv.DictReader(fh)}


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    old, new = load(sys.argv[1]), load(ROOT / "institutions.csv")
    rows = []
    for key in sorted(set(old) | set(new)):
        o, n = old.get(key), new.get(key)
        if o is None:
            change = "new institution"
        elif n is None:
            change = "gone from dataset"
        elif o["aishe_code"] and not n["aishe_code"]:
            change = "lost AISHE record"
        elif not o["aishe_code"] and n["aishe_code"]:
            change = "gained AISHE record"
        elif o["aishe_code"] and n["aishe_code"] and o["aishe_code"] != n["aishe_code"]:
            change = "AISHE code changed"
        elif o["aishe_code"] and (o["aishe_name"] != n["aishe_name"] or o["state"] != n["state"]):
            change = "name/state changed"
        else:
            continue
        r = {"change": change, "inst_key": key, "nirf_name": (n or o)["nirf_name"]}
        for c in COLS:
            r[f"{c}_before"] = (o or {}).get(c, "")
            r[f"{c}_after"] = (n or {}).get(c, "")
        r["review_note"] = (n or {}).get("review_note", "")
        r["action"] = ""
        rows.append(r)

    out = ROOT / "institutions_changes.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["change"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(old)} before, {len(new)} now; {len(rows)} to review -> {out}")
    for k, v in Counter(r["change"] for r in rows).most_common():
        print(f"  {v:>4}  {k}")
    if any(r["change"] == "gone from dataset" for r in rows):
        print("WARNING: institutions disappeared from the dataset. Data is never dropped: find out why before release.")


if __name__ == "__main__":
    main()
