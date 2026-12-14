"""
check/check_accuracy.py - checks (a) and (b) of the accuracy plan (MAINTENANCE.md section 4).

(a) Every value the parser extracted must appear in its own section of the PDF's text
    (between that section's heading and the next one); "elsewhere_only" = found in the PDF but not
    in its section, "not_in_pdf" = not found at all. Text comes from pdftotext (a different
    extractor from the parser's pdfplumber). Numbers are compared as numbers ("8,88,250" = 888250,
    "12.50" = 12.5); text is compared with case, spaces and punctuation ignored.
    Roster summaries (counts/medians the parser computed) are not in the PDF and are skipped.
    A pass is weak evidence for single-digit numbers (almost every PDF contains 0-9), so those
    are counted separately.

(b) Consistency, on nirf_data/dataset/long.csv (run build/build_dataset.py first: (b) stops if the dataset was
    built from other parsed files than the ones (a) reads):
    - student strength: male + female = total; within state + outside state + abroad = total
    - placement: placed + higher studies <= graduating; median salary present when someone was placed;
      median salary between Rs 50,000 and Rs 1 crore a year; admitted <= 1.2 x intake
    - the same figure (college, category, field, year) reported in several ranking years must be equal
      (each filing repeats earlier years)
    Each flag says whether every value involved passed (a). If they all did, the PDF really says it:
    the inconsistency is in what the college reported, not in our extraction.

Writes nirf_data/accuracy/:
    a_not_in_pdf.csv   values not found in their PDF's text
    b_flags.csv        consistency flags
    summary.txt        counts

Use:  python check/check_accuracy.py [--years 2019 2020] [--jobs 8]
"""
import argparse
import csv
import json
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from multiprocessing import Pool
from pathlib import Path

ROOT = Path("nirf_data")
OUT = ROOT / "accuracy"

# Field naming (years -> {AY}, RENAMES, MOVED, 2019 academic-year spending) comes from the dataset builder itself,
# so the checks always name fields exactly as the dataset does.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build"))
from build_dataset import basis, parsed_fingerprint, split_key  # noqa: E402


NUM = re.compile(r"\d+(?:\.\d+)?")
# a questionnaire field ("... | 2. What actions ...? | value"): its ticked answers, joined with "; " by the parser,
# are printed on separate lines and a page break can put other text between them, so each is looked for on its own
ANSWERS = re.compile(r"\| \d{1,2}\.[^|]*\?[^|]*\| value$")


def dec(x):
    try:
        return Decimal(str(x)).normalize()
    except InvalidOperation:
        return None


def squash(s):
    return re.sub(r"[^a-z0-9]", "", str(s).casefold())


def section_regions(text, sections):
    """Text of each section: from its heading to the next section's heading, in order.
    Returns {section: (set of numbers, squashed text)}; a section whose heading is not found is left out."""
    keep, sq = [], []          # sq[j] is one character of the squashed text, keep[j] its position in text
    for i, ch in enumerate(text):
        for c in ch.casefold():   # casefold can lengthen a character ("ß" -> "ss")
            if re.match(r"[a-z0-9]", c):
                keep.append(i)
                sq.append(c)
    sq = "".join(sq)
    starts, pos = [], 0
    for s in sections:
        k = sq.find(squash(s), pos) if s != "(no heading)" else pos
        if k >= 0:
            starts.append((s, k))
            pos = k + 1
    out = {}
    for n, (s, k) in enumerate(starts):
        end = starts[n + 1][1] if n + 1 < len(starts) else len(sq)
        chunk = text[keep[k]:keep[end - 1] + 1] if end > k else ""
        flat = re.sub(r"(?<=\d),(?=\d)", "", chunk)
        out[s] = ({dec(t) for t in NUM.findall(flat)}, squash(chunk))
    return out


def check_file(json_path):
    """(a) for one filing. Returns (filing tuple, counts, list of misses)."""
    jp = Path(json_path)
    pdf = ROOT / "pdfs" / jp.parent.parent.name / jp.parent.name / (jp.stem + ".pdf")
    rec = json.loads(jp.read_text(encoding="utf-8"))
    year, cat, nid = rec["ranking_year"], jp.parent.name, rec["nirf_id"] or jp.stem
    counts = Counter()
    try:
        text = subprocess.run(["pdftotext", "-enc", "UTF-8", str(pdf), "-"], capture_output=True,
                              text=True, timeout=120).stdout
    except Exception as e:  # noqa: BLE001
        miss = (year, cat, nid, "", "", "", "", f"pdftotext failed: {e}", "not_in_pdf")
        return (year, cat, nid), Counter(no_text=1), [miss]
    regions = section_regions(text, list(rec["sections"]))
    flat = re.sub(r"(?<=\d),(?=\d)", "", text)
    nums = {dec(t) for t in NUM.findall(flat)}
    sq = squash(text)
    misses = []
    for key, v in rec["fields"].items():
        if v is None or v == "":
            continue
        if " | roster | " in key:
            counts["skipped_roster"] += 1
            continue
        region = regions.get(key.split(" | ")[0])
        if region is None:
            counts["section_heading_not_found"] += 1
        if isinstance(v, (int, float)):
            kind = "number"
            want = dec(abs(v))
            if region is not None and want in region[0]:
                where = "in_section"
            else:
                where = "elsewhere_only" if want in nums else "not_in_pdf"
            if where != "not_in_pdf" and abs(v) < 10 and float(v).is_integer():
                counts["found_weak_single_digit"] += 1
        else:
            kind = "text"
            want = [squash(x) for x in (str(v).split("; ") if ANSWERS.search(key) else [v])]
            if region is not None and all(w in region[1] for w in want):
                where = "in_section"
            else:
                where = "elsewhere_only" if all(w in sq for w in want) else "not_in_pdf"
        counts[f"{kind}_{where}"] += 1
        if where != "in_section":
            field, period = split_key(key)
            field = basis(field, year)
            misses.append((year, cat, nid, key, field, period, v, kind, where))
    return (year, cat, nid), counts, misses


def numv(s):
    try:
        return float(s)
    except ValueError:
        return None


def check_b(a_miss_keys, soft_keys, years):
    """(b) consistency over long.csv. a_miss_keys: {(nid, year, cat, field, period)} that failed (a)."""
    flags = []
    filings = defaultdict(lambda: defaultdict(dict))   # (nid,year,cat) -> group -> {column: (value, field, period)}
    cohort = defaultdict(dict)                         # (inst, cat, field, period) -> {year: (value, nid)}
    with open(ROOT / "dataset" / "long.csv", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            year = int(r["ranking_year"])
            if years and year not in years:
                continue
            fid = (r["nirf_id"], year, r["category"])
            field, period, v = r["field"], r["period"], r["value"]
            sec, row, col = (field.split(" | ", 2) + ["", ""])[:3]
            if "student strength" in sec or "placement & higher studies" in sec:
                filings[fid][(sec, row, period)][col] = (v, field, period)
            if period:
                cohort[(r["inst_key"], r["category"], field, period)][year] = (v, r["nirf_id"])

    def verdict(fid, items):
        bad = [f"{fld} [{per}]" for (_, fld, per) in items if (fid[0], fid[1], fid[2], fld, per) in a_miss_keys]
        if bad:
            return "possible extraction error: " + "; ".join(bad)
        soft = [f"{fld} [{per}]" for (_, fld, per) in items if (fid[0], fid[1], fid[2], fld, per) in soft_keys]
        if soft:
            return "check: value found in PDF but not in its section: " + "; ".join(soft)
        return "all values found in their section (as reported)"

    def flag(fid, check, detail, items):
        flags.append((fid[1], fid[2], fid[0], check, detail, verdict(fid, items)))

    for fid, groups in filings.items():
        for (sec, row, period), cols in groups.items():
            def get(*want, exclude=None, cols=cols):
                for c, t in cols.items():
                    if all(w in c for w in want) and not (exclude and exclude in c):
                        return numv(t[0]), t
                return None, None
            label = f"{sec} | {row}" + (f" | {period}" if period else "")
            if "student strength" in sec:
                tot, tt = get("total students")
                male, tm = get("male students", exclude="female")
                fem, tf = get("female students")
                if tot is not None and male is not None and fem is not None and male + fem != tot:
                    flag(fid, "male+female=total", f"{label}: {male:g} + {fem:g} != {tot:g}", [tt, tm, tf])
                ws, t1 = get("within state")
                os_, t2 = get("outside state")
                oc, t3 = get("outside country")
                if None not in (tot, ws, os_, oc) and ws + os_ + oc != tot:
                    flag(fid, "state split=total", f"{label}: {ws:g}+{os_:g}+{oc:g} != {tot:g}", [tt, t1, t2, t3])
            else:
                g, tg = get("graduating")
                p, tp = get("students placed")
                h, th = get("higher studies")
                m, tm = get("median salary")
                it, ti = get("intake in the year")
                ad, ta = get("admitted in the year", exclude="lateral")
                if g and p is not None and h is not None and p + h > g:
                    flag(fid, "placed+higher<=graduating", f"{label}: {p:g} + {h:g} > {g:g}", [tg, tp, th])
                if p and not m:
                    flag(fid, "median present if placed", f"{label}: {p:g} placed, median {m}",
                         [tp] + ([tm] if tm else []))
                if m and not 50_000 <= m <= 10_000_000:
                    flag(fid, "median salary range", f"{label}: median {m:g}", [tm])
                if it and ad and ad > it * 1.2:
                    flag(fid, "admitted<=1.2x intake", f"{label}: admitted {ad:g} vs intake {it:g}", [ti, ta])

    cross = Counter()
    for (_inst, cat, field, period), byyear in cohort.items():
        if len(byyear) < 2:
            continue
        cross["groups_compared"] += 1
        vals = {}
        for y, (v, _nid) in byyear.items():
            n = numv(v)
            vals[y] = n if n is not None else squash(v)
        if len(set(vals.values())) > 1:
            cross["groups_differ"] += 1
            ys = sorted(byyear)
            detail = f"{field} [{period}]: " + ", ".join(f"{y}={byyear[y][0]}" for y in ys)
            bad = [y for y in ys if (byyear[y][1], y, cat, field, period) in a_miss_keys]
            soft = [y for y in ys if (byyear[y][1], y, cat, field, period) in soft_keys]
            v = (f"possible extraction error in {bad}" if bad else
                 f"check: value outside its section in {soft}" if soft else
                 "all values found in their section (college changed figure)")
            flags.append((ys[-1], cat, byyear[ys[-1]][1], "same figure across filings", detail, v))
    return flags, cross


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, nargs="*")
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    t0 = time.time()

    files = sorted(str(p) for p in (ROOT / "parsed").rglob("*.json")
                   if not args.years or int(p.parent.parent.name) in args.years)
    print(f"(a) {len(files)} filings", flush=True)
    totals, misses = Counter(), []
    with Pool(args.jobs) as pool:
        for i, (_, c, m) in enumerate(pool.imap_unordered(check_file, files, chunksize=8), 1):
            totals.update(c)
            misses.extend(m)
            if i % 500 == 0:
                print(f"  {i}/{len(files)}  {time.time() - t0:.0f}s", flush=True)
    misses.sort(key=lambda r: tuple(map(str, r[:4])))
    with open(OUT / "a_not_in_pdf.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ranking_year", "category", "nirf_id", "raw_key", "field", "period", "value", "kind", "where"])
        w.writerows(misses)
    t_a = time.time() - t0
    print(f"(a) done in {t_a:.0f}s, {len(misses)} not in their section", flush=True)

    # (b) reads the dataset: it must have been built from the parsed files that (a) just read
    built = ROOT / "dataset" / "built_from.txt"
    fp = f"parsed files {parsed_fingerprint(ROOT)}"
    if not built.exists() or built.read_text(encoding="utf-8").strip() != fp:
        sys.exit(f"nirf_data/dataset/ was not built from the current parsed files ({fp}): "
                 "run build/build_dataset.py first, then this check")
    a_keys = {(m[2], m[0], m[1], m[4], m[5]) for m in misses if m[8] == "not_in_pdf"}
    soft = {(m[2], m[0], m[1], m[4], m[5]) for m in misses if m[8] == "elsewhere_only"}
    flags, cross = check_b(a_keys, soft, set(args.years or []))
    flags.sort(key=lambda r: tuple(map(str, r[:4])))
    with open(OUT / "b_flags.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ranking_year", "category", "nirf_id", "check", "detail", "verdict"])
        w.writerows(flags)
    t_all = time.time() - t0

    checked = sum(v for k, v in totals.items() if k.startswith(("number_", "text_")))
    lines = [f"check_accuracy.py  years={args.years or 'all'}  filings={len(files)}  "
             f"time (a) {t_a:.0f}s, total {t_all:.0f}s", "",
             "(a) value appears in the PDF's text",
             f"  values checked        {checked}"]
    for k in ("number_in_section", "number_elsewhere_only", "number_not_in_pdf",
              "text_in_section", "text_elsewhere_only", "text_not_in_pdf",
              "found_weak_single_digit", "section_heading_not_found", "skipped_roster", "no_text"):
        lines.append(f"  {k:<22}{totals.get(k, 0)}")
    hard = [m for m in misses if m[8] == "not_in_pdf"]
    lines.append(f"  not-in-PDF rate       {len(hard) / max(checked, 1):.4%}")
    lines.append(f"  filings with a value not in PDF      {len({m[:3] for m in hard})}")
    lines.append(f"  filings with a value outside section {len({m[:3] for m in misses if m[8] != 'not_in_pdf'})}")
    lines += ["", "(b) consistency flags"]
    by = Counter((f[3], f[5].split(":")[0]) for f in flags)
    for (chk, ver), n in sorted(by.items()):
        lines.append(f"  {n:>7}  {chk:<28} {ver}")
    lines.append(f"  cross-filing groups compared {cross['groups_compared']}, differing {cross['groups_differ']}")
    (OUT / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
