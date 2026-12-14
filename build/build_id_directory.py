"""
Find NIRF IDs for rank-band institutions (101-300), whose band pages list only name, city and state.

1. Saves every ranking page NIRF has for the given years (top lists and band pages), under
   nirf_data/rankings/<year>/<category>/, like fetch/fetch_nirf.py does.
2. Builds a directory of (name, city, state) -> ID number from every top-list row, all years and categories.
   The number part of an ID is the same across categories (IR-O-U-0490, IR-E-U-0490).
3. Matches each band row of the target year by normalised name AND city (names alone collide,
   e.g. two "Jawaharlal Nehru Technological University").
4. Writes nirf_data/band_ids_<year>.csv: one row per band institution, with the ID found or blank.
   An ID is only used when every top-list row with that name and city agrees on the number.
   A name found only in another city gives no ID: the note names that candidate for a person to check
   (measured 2023-2025: of 15 such name-only matches, 5 were a different college of the same name, e.g.
   Presidency College Bengaluru vs Chennai, Holy Cross College Nagercoil vs Tiruchirappalli). A person who
   confirms one (PDF page-1 name, or the town lying in that district) fills nirf_id and writes
   "checked: <evidence>" in matched_on. Re-running this script rewrites the target year's file.

    python build/build_id_directory.py --target 2025 --years 2019-2025
    python fetch/fetch_nirf.py --year 2025 --category Engineering --ids-file nirf_data/band_ids_2025.csv
"""
import argparse
import csv
import html
import re
import time
from collections import defaultdict
from pathlib import Path

import requests

BASE = "https://www.nirfindia.org"
HEADERS = {"User-Agent": "Mozilla/5.0 (Indian College Data research; open-data project)"}
ID_RE = re.compile(r"IR-([A-Z])-([A-Z])-(\d+)")
BANDS = ("150", "200", "300")


def text(cell):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def get(session, url, out):
    """Cached GET: a page already saved is read from disk."""
    if out.exists():
        return out.read_text(encoding="utf-8", errors="replace")
    r = session.get(url, headers=HEADERS, timeout=40)
    time.sleep(1.5)
    if r.status_code != 200:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    return r.text


def categories(page):
    """Category names linked from a year's index page, e.g. EngineeringRanking.html -> Engineering."""
    return sorted({m for m in re.findall(r'href="([A-Za-z]+)Ranking\.html"', page)})


def top_rows(page):
    """(id, name, city, state) for each ranked row. The name cell holds a nested score table, so the
    city and state are the first two plain cells after that nested table closes."""
    rows = []
    for m in re.finditer(r"<td>\s*(IR-[A-Z]-[A-Z]-\d+)\s*</td>\s*<td>(.*?)(?:<div|</td>)", page, re.S):
        rest = page[m.end():m.end() + 20000]
        cm = re.search(r"</table>\s*</div>\s*</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>", rest, re.S)
        if not cm:
            cm = re.search(r"<td>(.*?)</td>\s*<td>(.*?)</td>", rest, re.S)
        rows.append((m.group(1), text(m.group(2)), text(cm.group(1)) if cm else "", text(cm.group(2)) if cm else ""))
    return rows


def band_rows(page):
    rows = []
    for r in re.findall(r"<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*</tr>", page, re.S):
        rows.append(tuple(text(c) for c in r))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=2025)
    ap.add_argument("--years", default="2019-2025")
    ap.add_argument("--out", default="nirf_data")
    args = ap.parse_args()
    a, b = (int(x) for x in args.years.split("-"))
    out = Path(args.out)
    s = requests.Session()

    directory = defaultdict(set)   # (name, city) -> {(type letter, number)}
    by_name = defaultdict(set)     # name -> {(type letter, number)}: named in the note when a band row has no city match
    seen_at = {}                   # (type letter, number) -> (city, state) it is listed at
    bands = []                     # target-year band rows
    for year in range(a, b + 1):
        index = get(s, f"{BASE}/Rankings/{year}/Ranking.html", out / "rankings" / str(year) / "Ranking.html") \
            or get(s, f"{BASE}/Rankings/{year}/Ranking{year}.html",
                   out / "rankings" / str(year) / f"Ranking{year}.html")
        if not index:
            print(f"{year}: no index page")
            continue
        cats = categories(index)
        n_top = 0
        for cat in cats:
            page = get(s, f"{BASE}/Rankings/{year}/{cat}Ranking.html",
                       out / "rankings" / str(year) / cat / f"{cat}Ranking.html")
            for nid, name, city, _state in top_rows(page or ""):
                _, typ, num = ID_RE.match(nid).groups()
                directory[(norm(name), norm(city))].add((typ, num))
                by_name[norm(name)].add((typ, num))
                seen_at.setdefault((typ, num), (city, _state))
                n_top += 1
            if year == args.target:
                for band in BANDS:
                    bp = get(s, f"{BASE}/Rankings/{year}/{cat}Ranking{band}.html",
                             out / "rankings" / str(year) / cat / f"{cat}Ranking{band}.html")
                    for name, city, state in band_rows(bp or ""):
                        bands.append((cat, band, name, city, state))
        print(f"{year}: {len(cats)} categories, {n_top} ranked rows")

    # category letter per category, taken from the target year's own top-list IDs
    letters = {}
    for cat in {c for c, *_ in bands}:
        page = (out / "rankings" / str(args.target) / cat / f"{cat}Ranking.html").read_text(
            encoding="utf-8", errors="replace")
        found = ID_RE.findall(page)
        letters[cat] = max({x[0] for x in found}, key=lambda letter: sum(1 for x in found if x[0] == letter))

    found = 0
    path = out / f"band_ids_{args.target}.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["category", "band", "name", "city", "state", "nirf_id", "matched_on", "note"])
        for cat, band, name, city, state in bands:
            cands, how = directory.get((norm(name), norm(city)), set()), "name+city"
            nid, note = "", ""
            if not cands and by_name.get(norm(name)):
                note = "same name, other city: " + "; ".join(
                    f"{t}-{n} ({', '.join(x for x in seen_at.get((t, n), ()) if x)})"
                    for t, n in sorted(by_name[norm(name)])) + " - not confirmed"
            if len(cands) == 1:
                typ, num = next(iter(cands))
                nid = f"IR-{letters[cat]}-{typ}-{num}"
                found += 1
            elif len(cands) > 1:
                note = "ambiguous: " + " ".join(f"{t}-{n}" for t, n in sorted(cands))
                how = ""
            else:
                how = ""
            w.writerow([cat, band, name, city, state, nid, how, note])
    print(f"\n{args.target} band rows: {len(bands)}, ID found: {found}, missing: {len(bands) - found} -> {path}")


if __name__ == "__main__":
    main()
