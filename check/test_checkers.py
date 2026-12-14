"""
check/test_checkers.py - does check/check_second_extraction.py actually catch wrong values?

Plants errors in the stored values of random filings (in memory only; no file is changed), runs the second reader
on the real PDF, and counts how many planted errors it reports as disagreements.

Numbers (high-risk tables):   +1, swapped last two digits, x10, a neighbouring column's value, two rows swapped
Text (Innovation list tables): last word dropped, one letter changed, value swapped with another item's

Use:  python check/test_checkers.py [--files 300] [--seed 7] [--verbose]
"""
import argparse
import json
import random
from collections import Counter, OrderedDict
from pathlib import Path

import check_second_extraction as c  # same folder

real_loads = json.loads


def run(path, rec, target):
    c.json.loads = lambda s: rec
    try:
        return c.check_file(str(path), target)
    finally:
        c.json.loads = real_loads


def caught(dis, key):
    sec, row, col = key.split(" | ", 2)
    return any((d[3], d[4], d[5]) == (sec, row, col) for d in dis)


def number_tests(files, rng, tot, hit, misses):
    for f in files:
        base = real_loads(f.read_text(encoding="utf-8"))
        keys = [k for k, v in base["fields"].items()
                if c.TARGET.search(k.split(" | ")[0]) and isinstance(v, int) and v >= 10]
        if not keys:
            continue
        for kind in ("+1", "swap last 2 digits", "x10", "neighbouring column", "rows swapped"):
            rec = real_loads(f.read_text(encoding="utf-8"))
            fl = rec["fields"]
            k = rng.choice(keys)
            v = fl[k]
            targets = [k]
            if kind == "+1":
                fl[k] = v + 1
            elif kind == "x10":
                fl[k] = v * 10
            elif kind == "swap last 2 digits":
                s = str(v)
                if len(s) < 2 or s[-1] == s[-2]:
                    continue
                fl[k] = int(s[:-2] + s[-1] + s[-2])
            elif kind == "neighbouring column":
                sec, row, _ = k.split(" | ", 2)
                sib = [x for x in fl if x.startswith(f"{sec} | {row} | ") and x != k
                       and fl[x] is not None and fl[x] != v]
                if not sib:
                    continue
                fl[k] = fl[sib[0]]
            else:
                rows = OrderedDict()
                for x in fl:
                    s_, r_, _ = (x.split(" | ", 2) + ["", ""])[:3]
                    if c.TARGET.search(s_):
                        rows.setdefault((s_, r_), []).append(x)
                pairs = [(a, b) for a in rows for b in rows if a < b and a[0] == b[0] and len(rows[a]) == len(rows[b])
                         and [fl[x] for x in rows[a]] != [fl[x] for x in rows[b]]]
                if not pairs:
                    continue
                a, b = rng.choice(pairs)
                va, vb = [fl[x] for x in rows[a]], [fl[x] for x in rows[b]]
                for x, y in zip(rows[a], vb):
                    fl[x] = y
                for x, y in zip(rows[b], va):
                    fl[x] = y
                targets = [x for x, old in zip(rows[a], va) if fl[x] != old]
            _, _, dis, _ = run(f, rec, c.TARGET)
            ok = any(caught(dis, t) for t in targets)
            tot["number: " + kind] += 1
            hit["number: " + kind] += ok
            if not ok:
                misses.append((kind, str(f), k, v, fl[k]))


def text_tests(files, rng, tot, hit, misses):
    for f in files:
        base = real_loads(f.read_text(encoding="utf-8"))
        keys = [k for k, v in base["fields"].items() if c.is_other(k.split(" | ")[0]) and isinstance(v, str)
                and len(v) >= 12 and not v[:4].isdigit()]
        if len(keys) < 2:
            continue
        for kind in ("last word dropped", "one letter changed", "swapped with another item"):
            rec = real_loads(f.read_text(encoding="utf-8"))
            fl = rec["fields"]
            k = rng.choice(keys)
            v = fl[k]
            if kind == "last word dropped":
                nv = v.rsplit(" ", 1)[0]
            elif kind == "one letter changed":
                i = rng.randrange(len(v))
                nv = v[:i] + ("x" if v[i].lower() != "x" else "y") + v[i + 1:]
            else:
                sec, col = k.split(" | ")[0], k.split(" | ")[-1]
                others = [x for x in keys if x != k and x.split(" | ")[0] == sec and x.split(" | ")[-1] == col
                          and c.squash(fl[x]) != c.squash(v)]
                if not others:
                    continue
                nv = fl[rng.choice(others)]
            if c.squash(nv) == c.squash(v):
                continue
            fl[k] = nv
            _, _, dis, _ = run(f, rec, c.is_other)
            ok = caught(dis, k)
            tot["text: " + kind] += 1
            hit["text: " + kind] += ok
            if not ok:
                misses.append((kind, str(f), k, v, nv))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=300)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    allf = sorted(Path("nirf_data/parsed").rglob("*.json"))
    innov = [f for f in allf if f.parent.name == "Innovation"]
    tot, hit, misses = Counter(), Counter(), []
    number_tests(rng.sample(allf, min(args.files, len(allf))), rng, tot, hit, misses)
    text_tests(innov, rng, tot, hit, misses)      # every Innovation filing
    for k in tot:
        print(f"{k:<32} caught {hit[k]:>4}/{tot[k]:<4}")
    print(f"{'TOTAL':<32} caught {sum(hit.values()):>4}/{sum(tot.values())}")
    if args.verbose:
        for m in misses:
            print("MISSED", m[0], m[1], "\n   ", m[2][:150],
                  "\n    stored:", repr(m[3])[:150], "\n    planted:", repr(m[4])[:150])


if __name__ == "__main__":
    main()
