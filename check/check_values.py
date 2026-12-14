"""
check/check_values.py - checks on what the parsed values MEAN, not only on their text.

Added in v0.11 after parser v0.10 stored 3,350 counts as text ("1920" women students) and the other checks,
which compare text with text, passed. Reads nirf_data/parsed/, writes nirf_data/accuracy/values_check.txt
and values_check.csv (one row per finding).

Parser checks (should be 0; any hit is a parser bug):
  number stored as text     a value that is only digits (or a bare 4-digit number) kept as text, outside a
                            column whose header starts with "Year"
  number used as a name     a row or column name that is only a number: a data row was read as a header.
                            Allowed: a calendar year within the 12 years before the ranking year (Patents
                            tables are headed 2020 | 2021 | 2022), and item names in list tables (what the
                            college typed, e.g. a startup named "0").
  text cut to a number      not possible to see from the output alone; covered by the "words" check below

Data checks (the college's own figures; reported, never "fixed"):
  male + female != total    per programme row of "Total Actual Student Strength"
  state split != total      within state + outside state + outside country != total
  digits vs words           the amount in digits against the same amount in words (parse_nirf.words_to_number)

Use:  python check/check_values.py [nirf_data]
"""
import csv
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build"))
from parse_nirf import YEAR_COLUMN, words_to_number  # noqa: E402
from build_dataset import LIST_SECTIONS  # noqa: E402

DIGITS = re.compile(r"^-?[\d,]+(\.\d+)?$")
NUMBER_NAME = re.compile(r"^\(?\d[\d,.]*\)?$")      # "2000", "1923": a value that became a row/column name


def main(root):
    found = []          # (check, file, field, detail)
    counts = Counter()
    words = Counter()
    files = sorted((root / "parsed").rglob("*.json"))
    for f in files:
        rec = json.loads(f.read_text(encoding="utf-8"))
        rel = str(f.relative_to(root / "parsed"))
        fields = rec["fields"]
        ry = rec["ranking_year"]
        for k, v in fields.items():
            parts = k.split(" | ")
            col = parts[-1]
            is_list = re.sub(r"\s+", " ", parts[0]).strip().casefold() in LIST_SECTIONS
            if isinstance(v, str) and DIGITS.match(v) and not YEAR_COLUMN.match(col.strip()):
                found.append(("number stored as text", rel, k, v))
            for i, name in enumerate(parts[1:], 1):
                name = name.strip()
                if not NUMBER_NAME.match(name) or re.match(r"^\(\d+\)$", name):
                    continue
                if re.fullmatch(r"\d{4}", name) and ry - 12 <= int(name) <= ry:
                    continue                    # a calendar-year column
                if is_list and i == 1:
                    continue                    # an item name in a list, as typed
                found.append(("number used as a name", rel, k, name))
        for k, w in rec.get("words", {}).items():
            v = fields.get(k)
            n = words_to_number(w)
            if n is None:
                words["unreadable"] += 1
                continue
            if abs(n - v) < 1:
                words["agree"] += 1
                continue
            wide = v == 0 or n == 0 or abs(math.log10(abs(v) / abs(n))) >= math.log10(5)
            words["differ widely" if wide else "differ"] += 1
            if wide:
                found.append(("digits vs words differ widely", rel, k, f"digits {v} / words {w!r} = {n}"))
        rows = {}
        for k, v in fields.items():
            parts = k.split(" | ")
            if len(parts) == 3 and "student strength" in parts[0].lower():
                rows.setdefault(parts[1], {})[parts[2].lower()] = v
        for row, c in rows.items():
            def get(*needles, exclude=None, c=c):
                for col, v in c.items():
                    if all(x in col for x in needles) and not (exclude and exclude in col):
                        return v if isinstance(v, (int, float)) else None
                return None
            tot = get("total students")
            male, fem = get("male students", exclude="female"), get("female students")
            if tot is None:
                continue
            counts["programme rows"] += 1
            if male is not None and fem is not None:
                counts["rows with male and female"] += 1
                if male + fem != tot:
                    found.append(("male + female != total", rel, row, f"{male} + {fem} != {tot}"))
            elif (male is None) != (fem is None):
                found.append(("only one of male/female", rel, row, f"male {male}, female {fem}, total {tot}"))
            parts = [get("within state"), get("outside state"), get("outside country")]
            if None not in parts:
                counts["rows with the state split"] += 1
                if sum(parts) != tot:
                    found.append(("state split != total", rel, row, f"{parts} sum {sum(parts)} != {tot}"))

    out = root / "accuracy"
    by = Counter(x[0] for x in found)
    lines = [f"check_values.py: {len(files)} parsed filings",
             "",
             "PARSER (must be 0):",
             f"  number stored as text      {by['number stored as text']:,}",
             f"  number used as a name      {by['number used as a name']:,}",
             "",
             "DATA as reported by the colleges (not corrected):",
             f"  student-strength programme rows   {counts['programme rows']:,}",
             f"  male + female != total            {by['male + female != total']:,} "
             f"of {counts['rows with male and female']:,}",
             f"  only one of male/female given     {by['only one of male/female']:,}",
             f"  state split != total              {by['state split != total']:,} "
             f"of {counts['rows with the state split']:,}",
             "  amounts in words: " + ", ".join(f"{k} {n:,}" for k, n in words.most_common()),
             f"  digits vs words differ widely (5x or more): {by['digits vs words differ widely']:,}"]
    (out / "values_check.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (out / "values_check.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["check", "file", "field", "detail"])
        w.writerows(sorted(found))
    print("\n".join(lines))
    return by["number stored as text"] + by["number used as a name"]


if __name__ == "__main__":
    sys.exit(1 if main(Path(sys.argv[1] if len(sys.argv) > 1 else "nirf_data")) else 0)
