"""
check/check_completeness.py - did everything in the PDF reach the data?

The other checks start from what the parser stored and look for it in the PDF, so a value the parser never stored
is invisible to them (parser v0.10 lost 112 rows that way; 1.1 lost the 2025 "Sustainable Living Practices"
answers of 260 filings). This check starts from the PDF instead. It reads each PDF a second, independent way
(poppler's `pdftotext -layout`, not the parser's pdfplumber) and reports:

  number_not_stored   a number printed in a section that no stored value, amount in words or printed "-"/"NA"
                      of that section accounts for (each stored number accounts for one printed one).
                      Allowed, because the parser keeps them in a name: a year in a row or column name ("Calendar
                      year 2022"), and any number in the name of a list item (a startup called "0").
  empty_section       a section heading the parser found with no field under it
  answer_not_stored   a ticked answer whose text is in no stored value: a "•" line, or any line of a one-column
                      questionnaire that is not a numbered question
  undecoded_glyph     "(cid:N)" in a stored name or value: a character the PDF gives no text for

Rows of years ("2021-22   2020-21   2019-20") are column headers, not values, and are skipped.

Use:  python check/check_completeness.py [--years 2025] [--jobs 8]
Writes nirf_data/accuracy/completeness.csv (one row per finding) and completeness_summary.txt.
Exits 1 if there is any finding.
"""
import argparse
import csv
import json
import re
import subprocess
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build"))
from build_dataset import LIST_SECTIONS  # noqa: E402
from check_second_extraction import NUMBERED, YEARLIKE, cell_value, cells_at, squash  # noqa: E402  (its rules)

ROOT = Path("nirf_data")
OUT = ROOT / "accuracy"
NUM = re.compile(r"\d+(?:\.\d+)?")
KINDS = ("number_not_stored", "empty_section", "answer_not_stored", "undecoded_glyph")


def norm(x):
    f = float(x)
    return str(int(f)) if f.is_integer() else repr(f)


def numbers(text):
    return [norm(n) for n in NUM.findall(str(text).replace(",", ""))]


def check_file(json_path):
    jp = Path(json_path)
    rec = json.loads(jp.read_text(encoding="utf-8"))
    fid = (rec["ranking_year"], jp.parent.name, rec["nirf_id"] or jp.stem)
    pdf = ROOT / "pdfs" / jp.parent.parent.name / jp.parent.name / (jp.stem + ".pdf")
    found = []
    stored, in_names, texts = {}, {}, []
    words, printed = rec.get("words", {}), rec.get("printed", {})
    for k, v in rec["fields"].items():
        parts = k.split(" | ")
        sec = parts[0]
        have = stored.setdefault(sec, Counter())
        have.update(numbers(v) if v is not None else numbers(printed.get(k, "")))
        have.update(numbers(words.get(k, "")))
        # a number that is part of a name: a year in any row or column name ("Calendar year 2022"), or any number
        # in the name of a list item, which is what the college typed (a startup called "0", a PIN code)
        for i, p in enumerate(parts[1:], 1):
            listed = i == 1 and re.sub(r"\s+", " ", sec).strip().casefold() in LIST_SECTIONS
            in_names.setdefault(sec, set()).update(n for n in numbers(p) if listed or YEARLIKE.match(n))
        texts.append(squash(v) if v is not None else "")
        if "(cid:" in k or "(cid:" in str(v):
            found.append((*fid, sec, "undecoded_glyph", k[:300]))
    texts += [squash(p) for p in printed.values()]      # "None", "Nil": no value, but stored as printed
    for sec, n in rec["sections"].items():
        if n == 0:
            found.append((*fid, sec, "empty_section", ""))

    text = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"],
                          capture_output=True, text=True, timeout=120).stdout
    headings = {squash(s): s for s in rec["sections"]}
    current, seen, n_numbers = "(page header)", {}, 0
    joined = "\x00".join(texts)
    by_section = {}
    for line in text.splitlines():
        s = squash(line)
        if s in headings and (len(line) - len(line.lstrip()) <= 2 or len(s) >= 20):
            current = headings[s]
            continue
        cells = [t.strip() for _, t in cells_at(line)]
        if not cells:
            continue
        by_section.setdefault(current, []).append(cells)
        if all(YEARLIKE.match(c) for c in cells):
            continue                                   # a row of column headers
        for c in cells:
            v = cell_value(c)
            if isinstance(v, (int, float)):
                n_numbers += 1
                seen.setdefault(current, []).append((norm(v), line.strip()[:300]))
    for sec, lines in by_section.items():
        questionnaire = all(len(c) == 1 for c in lines) and any(NUMBERED.match(c[0]) for c in lines)
        for c in lines:
            if (c[0].startswith("•") or (questionnaire and not NUMBERED.match(c[0]))) and squash(c[0]) \
                    and squash(c[0]) not in joined:
                found.append((*fid, sec, "answer_not_stored", c[0][:300]))
    for sec, items in seen.items():
        left = Counter(stored.get(sec, {}))
        for n, line in items:
            if left[n] > 0:
                left[n] -= 1
            elif n not in in_names.get(sec, ()) and sec != "(page header)":
                found.append((*fid, sec, "number_not_stored", f"{n} in: {line}"))
    return n_numbers, found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, nargs="*")
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    files = sorted(str(p) for p in (ROOT / "parsed").rglob("*.json")
                   if not args.years or int(p.parent.parent.name) in args.years)
    total, found = 0, []
    with Pool(args.jobs) as pool:
        for n, f in pool.imap_unordered(check_file, files, chunksize=8):
            total += n
            found += f
    found.sort(key=lambda r: tuple(map(str, r)))
    OUT.mkdir(exist_ok=True)
    with (OUT / "completeness.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ranking_year", "category", "nirf_id", "section", "kind", "detail"])
        w.writerows(found)
    by = Counter(r[4] for r in found)
    lines = [f"check_completeness.py  years={args.years or 'all'}  filings={len(files)}",
             f"numbers printed in the PDFs (outside year-header rows)  {total}"]
    lines += [f"  {k:<20}{by[k]}" for k in KINDS]
    (OUT / "completeness_summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
