"""
site/context.py - a filing's figures next to other colleges' figures, next to the same college's earlier ones, and
the figures a college gave differently in different filings.

Wording rule for everything built from this: state the numbers and their positions, never a judgement. No "better",
"worse", "good", "improved" or "fell behind".
"""
from bisect import bisect_left
from collections import defaultdict

import data as d

MIN_PEERS = 20          # other colleges with the same figure; fewer and a "higher than N%" says little
SPAN = 4                # change over time: a batch and the one that joined 4 years before (5 batches)
BATCH_FIGURES = [("admitted", "Students admitted"), ("graduated", "Graduated on time"), ("placed", "Students placed"),
                 ("median", "Median salary"), ("higher", "Went on to higher studies")]


def _num(x):
    return isinstance(x, (int, float))


def _middle(values):
    n = len(values)
    return values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2


class Peers:
    """{(category, year, figure key): sorted values of every filing that has it}. `figures(f)` -> {key: (label, kind,
    value)}."""

    def __init__(self, filings, figures):
        self.values = defaultdict(list)
        self.own = {}
        for f in filings:
            self.own[f["id"]] = figures(f)
            for key, (_, _, v) in self.own[f["id"]].items():
                self.values[(f["category"], f["year"], key)].append(v)
        for v in self.values.values():
            v.sort()

    def rows(self, f):
        """[dict(key, label, kind, value, middle, pct, others)]: pct = share of the OTHER colleges whose figure is
        strictly lower (ties are not counted as lower), middle = middle value of all of them."""
        out = []
        for key, (label, kind, v) in self.own[f["id"]].items():
            all_values = self.values[(f["category"], f["year"], key)]
            others = len(all_values) - 1
            if others >= MIN_PEERS:
                low, high = all_values[0], all_values[-1]
                middle = _middle(all_values)
                span = high - low
                value_pos = 100 * (v - low) / span if span else 50
                middle_pos = 100 * (middle - low) / span if span else 50
                out.append(dict(key=key, label=label, kind=kind, value=v, middle=middle,
                                pct=int(100 * bisect_left(all_values, v) / others), others=others,
                                low=low, high=high, value_pos=value_pos, middle_pos=middle_pos))
        return out


# ---------- the same college, four batches earlier ----------

def latest_batches(fs):
    """{programme: {entry start year: batch}} across one category's filings, the newest filing's figures kept."""
    out = defaultdict(dict)
    for f in sorted(fs, key=lambda f: f["year"]):
        for prog, batches in f["_pl"].items():
            for b in batches:
                if b["entry"][:4].isdigit():
                    out[prog][int(b["entry"][:4])] = b
    return out


def _pairs(fs, key):
    """{(programme, later entry year): (earlier batch, later batch)} where both have a positive `key`."""
    out = {}
    for prog, by_year in latest_batches(fs).items():
        for y, b in by_year.items():
            a = by_year.get(y - SPAN)
            if a and _num(a.get(key)) and _num(b.get(key)) and a[key] > 0 and b[key] > 0:
                out[(prog, y)] = (a, b)
    return out


# (batch key, how the change is measured, its unit)
CHANGES = [("median", lambda a, b: 100.0 * (b / a - 1), "percent"), ("seats_pct", lambda a, b: b - a, "points")]


class Changes:
    """Change over SPAN batches for every college-subject, so one college's change can be read beside the middle change
    of the others for the same two batches. groups = [filings of one college in one category]."""

    def __init__(self, groups):
        self.values = defaultdict(list)
        for fs in groups:
            cat, year = fs[0]["category"], max(f["year"] for f in fs)
            for key, measure, _ in CHANGES:
                for (prog, y), (a, b) in _pairs(fs, key).items():
                    self.values[(cat, year, key, prog, y)].append(measure(a[key], b[key]))
        for v in self.values.values():
            v.sort()

    def rows(self, fs):
        """For each programme, its most recent pair: dict(key, prog, old, new, change, unit, middle, others), middle
        None when fewer than MIN_PEERS other colleges have the same two batches."""
        cat, year = fs[0]["category"], max(f["year"] for f in fs)
        out = []
        for key, measure, unit in CHANGES:
            pairs = _pairs(fs, key)
            for prog in sorted({p for p, _ in pairs}, key=d.program_order):
                y = max(y for p, y in pairs if p == prog)
                a, b = pairs[(prog, y)]
                all_values = self.values[(cat, year, key, prog, y)]
                others = len(all_values) - 1
                out.append(dict(key=key, prog=prog, old=a, new=b, change=measure(a[key], b[key]), unit=unit,
                                middle=_middle(all_values) if others >= MIN_PEERS else None, others=others))
        return out


def rank_change(fs):
    """(earlier filing, latest filing) SPAN ranking years apart, both with a rank or band, or None."""
    ranked = {f["year"]: f for f in fs if f["_rank"]}
    if not ranked:
        return None
    last = max(ranked)
    return (ranked[last - SPAN], ranked[last]) if last - SPAN in ranked else None


# ---------- figures given differently in different filings ----------

def restated(fs):
    """dict(repeated, different, items): batch figures that appear in two or more of a college's filings for one
    category, how many were not the same in all of them, and each of those as dict(prog, entry, label, key,
    said=[(filing, value)])."""
    seen = defaultdict(list)
    for f in sorted(fs, key=lambda f: f["year"]):
        for prog, batches in f["_pl"].items():
            for b in batches:
                for key, _ in BATCH_FIGURES:
                    if _num(b.get(key)):
                        seen[(prog, b["entry"], key)].append((f, b[key]))
    labels = dict(BATCH_FIGURES)
    repeated = {k: v for k, v in seen.items() if len({f["year"] for f, _ in v}) > 1}
    items = [dict(prog=prog, entry=entry, key=key, label=labels[key], said=said)
             for (prog, entry, key), said in repeated.items() if len({v for _, v in said}) > 1]
    order = [k for k, _ in BATCH_FIGURES]
    items.sort(key=lambda i: (d.program_order(i["prog"]), -int(i["entry"][:4] if i["entry"][:4].isdigit() else 0),
                              order.index(i["key"])))
    return dict(repeated=len(repeated), different=len(items), items=items)
