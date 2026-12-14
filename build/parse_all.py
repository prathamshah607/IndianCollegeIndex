"""
Parse every downloaded PDF (no network), write parsed JSON and one report per year+category,
then rebuild the dataset once.

    python build/parse_all.py                 # all years
    python build/parse_all.py --years 2019 2020
    python build/parse_all.py --years 2022 2023 --categories Medical --no-build
"""
import argparse
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

from parse_nirf import parse, checks, PARSER_VERSION

OUT = Path("nirf_data")


def work(p):
    p = Path(p)
    y, cat = p.parts[-3], p.parts[-2]
    try:
        rec = parse(p)
        issues = checks(rec)
        dest = OUT / "parsed" / y / cat / f"{p.stem}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        return y, cat, p.stem, rec["institute"], len(rec["fields"]), rec["sections"], issues, None
    except Exception as e:  # a crash is a parser bug worth seeing
        return y, cat, p.stem, None, 0, [], [], f"{type(e).__name__}: {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*")
    ap.add_argument("--categories", nargs="*")
    ap.add_argument("--no-build", action="store_true")
    args = ap.parse_args()
    pdfs = sorted(str(p) for p in (OUT / "pdfs").glob("*/*/*.pdf")
                  if (not args.years or p.parts[-3] in args.years)
                  and (not args.categories or p.parts[-2] in args.categories))
    print(f"parsing {len(pdfs)} PDFs with parser v{PARSER_VERSION}")
    groups = {}
    with ProcessPoolExecutor(max_workers=8) as ex:   # more than ~8 pdfplumber workers can exhaust RAM
        for n, r in enumerate(ex.map(work, pdfs, chunksize=8), 1):
            groups.setdefault((r[0], r[1]), []).append(r)
            if n % 500 == 0:
                print(f"  {n}/{len(pdfs)}")

    total = Counter()
    for (y, cat), rows in sorted(groups.items()):
        sections, kinds, ok, lines = Counter(), Counter(), 0, []
        for _, _, stem, inst, nf, secs, issues, crash in rows:
            if crash:
                kinds["CRASH"] += 1
                lines.append(f"{stem}  CRASH  {crash}")
                continue
            sections.update(s.casefold() for s in secs)
            for i in issues:
                kinds[i.split(":")[0]] += 1
            ok += not any(i.startswith("PARSE") for i in issues)
            lines.append(f"{stem}  {inst or '?'}  | {nf} fields in {len(secs)} sections"
                         + "".join(f"\n    {i}" for i in issues))
        summary = [f"NIRF {y} {cat} - parser v{PARSER_VERSION} - {datetime.now():%Y-%m-%d %H:%M}",
                   f"PDFs: {len(rows)}   parsed with no PARSE problems: {ok}   crashes: {kinds['CRASH']}",
                   f"PARSE issues: {kinds['PARSE']}   DATA flags: {kinds['DATA']}   NOTES: {kinds['NOTE']}", "",
                   "Every section heading found, and in how many PDFs:",
                   *[f"  {c:4}/{len(rows)}  {s}" for s, c in sections.most_common()], ""]
        (OUT / "reports").mkdir(exist_ok=True)
        (OUT / "reports" / f"{y}_{cat}.txt").write_text("\n".join(summary + lines), encoding="utf-8")
        print(f"{y} {cat:22} {len(rows):5} PDFs  clean {ok:5}  PARSE {kinds['PARSE']:4}  crashes {kinds['CRASH']}")
        total.update(pdfs=len(rows), clean=ok, crash=kinds["CRASH"], parse=kinds["PARSE"])
    print(f"\nTOTAL {total['pdfs']} PDFs, clean {total['clean']}, "
          f"PARSE issues {total['parse']}, crashes {total['crash']}")
    if "--no-build" not in sys.argv:
        subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "build_dataset.py"), str(OUT)],
                       check=False)


if __name__ == "__main__":
    main()
