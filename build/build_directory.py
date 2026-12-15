"""Write nirf_data/aishe_directory.csv: every institution in the AISHE directory, exactly as AISHE lists it.

The site's Directory tab is built from this file, so the site build needs neither pandas nor the AISHE spreadsheets.
Nothing is corrected here: names, districts and websites are AISHE's own values (surrounding spaces trimmed only).

Inputs:  nirf_data/aishe/*.xlsx (read by build_institutions.load_aishe)
Writes:  nirf_data/aishe_directory.csv

    python build/build_directory.py
"""
import csv
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.argv = sys.argv[:1]                      # build_institutions reads argv[1] as the data folder
import build_institutions as bi              # noqa: E402

FIELDS = ["aishe_code", "aishe_kind", "aishe_name", "state", "district", "website", "year_established", "location",
          "type", "management", "parent_aishe_code", "parent_name"]


def main():
    rows = bi.load_aishe()
    seen = set()
    for r in rows:
        if r["aishe_code"] in seen:
            sys.exit(f"duplicate AISHE code {r['aishe_code']}")
        seen.add(r["aishe_code"])
    rows.sort(key=lambda r: (r["state"].lower(), r["district"].lower(), r["aishe_name"].lower(), r["aishe_code"]))
    out = bi.root / "aishe_directory.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} institutions -> {out}")
    subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "site" / "districts.py")], check=True)


if __name__ == "__main__":
    main()
