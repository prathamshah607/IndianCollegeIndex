"""
check/check_overwrites.py - prove the parser never loses a value by writing two values to the same field name.

Re-runs parse_nirf's own table reading and flattening on every PDF, with a field store that records every
time a field name is written twice in one filing. Kinds:
    empty->value      an empty cell then the real value (merged-cell layouts): nothing lost
    same              the same value written twice: nothing lost
    value->different  a value replaced by another one: DATA LOST (must be 0)
    value->empty      parse_nirf keeps the value since v0.9

Use:  python check/check_overwrites.py [--sample N]      writes nirf_data/accuracy/overwrites.csv (~12 min, 8 jobs)
"""
import argparse
import csv
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build"))  # parse_nirf
import parse_nirf as pn  # noqa: E402


class Store(dict):
    def __init__(self):
        super().__init__()
        self.hits = []

    def __setitem__(self, k, v):
        if k in self:
            self.hits.append((k, self[k], v))
        super().__setitem__(k, v)


def kind(a, b):
    if a is None:
        return "empty->value"
    if b is None:
        return "value->empty"
    return "same" if a == b else "value->different"


def one(pdf):
    try:
        _, sections = pn.read(str(pdf))
    except Exception as e:  # noqa: BLE001
        return [(str(pdf), "", "", "", f"ERROR {e!r}")]
    out = []
    for sec, rows in sections.items():
        d = Store()
        pn.flatten(sec, rows, d, [])
        out += [(str(pdf), k, a, b, kind(a, b)) for k, a, b in d.hits]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int)
    ap.add_argument("--jobs", type=int, default=20)
    args = ap.parse_args()
    pdfs = sorted(Path("nirf_data/pdfs").rglob("*.pdf"))
    if args.sample:
        pdfs = pdfs[::max(1, len(pdfs) // args.sample)][:args.sample]
    t, rows = time.time(), []
    with Pool(args.jobs) as p:
        for i, o in enumerate(p.imap_unordered(one, pdfs, chunksize=4), 1):
            rows += o
            if i % 500 == 0:
                print(i, f"{time.time() - t:.0f}s", flush=True)
    with open("nirf_data/accuracy/overwrites.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pdf", "field", "first_value", "second_value", "kind"])
        w.writerows(rows)
    c = Counter(r[4] for r in rows)
    print(f"parser v{pn.PARSER_VERSION}: {len(pdfs)} PDFs, {time.time() - t:.0f}s")
    for k in ("value->different", "value->empty", "empty->value", "same"):
        print(f"  {k:<18}{c.get(k, 0):>7}  in {len({r[0] for r in rows if r[4] == k})} filings")
    errs = [r for r in rows if r[4].startswith("ERROR")]
    print(f"  errors            {len(errs)}")


if __name__ == "__main__":
    main()
