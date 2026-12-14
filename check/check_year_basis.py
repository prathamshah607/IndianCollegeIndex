"""
check/check_year_basis.py - which kind of year (Academic / Financial / Calendar) each table uses, in one ranking year.

The same label "2017-18" means different periods under an Academic Year and a Financial Year header. In 2019 the
spending tables were by Academic Year, from 2020 by Financial Year: a definition change (MAINTENANCE.md §3.6).
Run this for a new year and compare with the previous year's output; any table whose label changed is a definition
change to handle in build/build_dataset.py (basis()) and check/check_accuracy.py.

Use:  python check/check_year_basis.py 2026 [--every 10]      (reads every PDF of that year; --every 10 for a quick look)
"""
import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path

LABEL = re.compile(r"\s*(Academic|Financial|Calendar) [Yy]ear")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("year")
    ap.add_argument("--every", type=int, default=1, help="read every Nth PDF (default 1: all. Every 10th missed tables that only 10-30 filings have, e.g. Innovation)")
    args = ap.parse_args()
    c = Counter()
    pdfs = sorted(Path(f"nirf_data/pdfs/{args.year}").rglob("*.pdf"))[::args.every]
    for f in pdfs:
        text = subprocess.run(["pdftotext", "-layout", str(f), "-"], capture_output=True, text=True).stdout
        lines = text.splitlines()
        for i, line in enumerate(lines):
            head = line.split("  ")[0].strip()
            # a table heading: starts at the left margin, is words (not a data row), is not the page-1 name line
            if (not line or line[0].isspace() or len(head) <= 6 or head[0].isdigit()
                    or head.startswith(("Institute Name", "Amount"))):
                continue
            for nxt in lines[i + 1:i + 4]:
                if not nxt.strip():
                    continue
                m = LABEL.match(nxt)        # the first text line under the heading must be the year label;
                if m:                       # anything else (e.g. the next table's heading) means no label here
                    c[(re.sub(r"^(UG|PG)[^:]*:", "<programme>:", head)[:70], m.group(1))] += 1
                break
    print(f"{args.year}: {len(pdfs)} PDFs read")
    for (h, lab), n in sorted(c.items()):
        if n >= 2:
            print(f"{n:5}  {lab:<10} {h}")


if __name__ == "__main__":
    main()
