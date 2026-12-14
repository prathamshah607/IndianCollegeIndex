"""Propose a college-group CSV for review using names in the local dataset.

Run `python3 site/generate_groups.py` to print a draft. The site build should
read the reviewed groups.csv directly and never run these name rules.
"""

import csv
import re
import sqlite3
import sys
from contextlib import closing

from data import sqlite_path


PATTERNS = {
    "AIIMS": r"^all india institute of medical sciences\b",
    "IIIT": r"\b(?:indian|international|indraprastha) institute of information technology\b",
    "IIM": r"^indian institute of management\b",
    "IISER": r"^indian institute of science education (?:&|and) research\b",
    "IIT": r"^indian institute of technology\b",
    "NIT": r"\bnational institute of technology\b",
    "NLU": (
        r"\bnational law (?:university|institute university|school of india university)\b"
        r"|\bnational university of (?:law|juridical sciences|advanced legal studies|study (?:&|and) research in law)\b"
        r"|^nalsar university of law\b"
    ),
}


def main():
    uri = sqlite_path().resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        colleges = db.execute(
            "SELECT inst_key, nirf_name FROM institutions ORDER BY lower(nirf_name), inst_key"
        ).fetchall()

    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["inst_key", "name", "grp"])
    for group, pattern in PATTERNS.items():
        for key, name in colleges:
            if re.search(pattern, name, re.IGNORECASE):
                writer.writerow([key, name, group])


if __name__ == "__main__":
    main()
