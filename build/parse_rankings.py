#!/usr/bin/env python3
"""
build/parse_rankings.py - read NIRF's saved ranking pages into nirf_data/rankings.csv.

One row per college in a ranked table: rank, total score and the five parameter scores, exactly as printed.
Rank-band pages (101-150 and so on) have no IDs or scores and are not read. Columns are taken from each table's own
header, never by position. Innovation, SDG, Open and Skill University pages print a rank only.

Check: every total score must equal its parts under the list's weights (NIRF's own). A difference over 0.05 stops the
run without writing: a row was misread, or NIRF changed its weights.

    python3 build/parse_rankings.py [nirf_data]
"""
import csv
import sys
from html.parser import HTMLParser
from pathlib import Path

PARAMS = {"TLR (100)": "tlr", "RPC (100)": "rpc", "GO (100)": "go", "OI (100)": "oi",
          "PERCEPTION (100)": "perception", "QNR (100)": "qnr", "QLR (100)": "qlr", "SFC (100)": "sfc"}
WEIGHTS = dict(tlr=.30, rpc=.30, go=.20, oi=.10, perception=.10)        # every category not listed below
OTHER_WEIGHTS = {"College": dict(WEIGHTS, tlr=.40, rpc=.15, go=.25), "Law": dict(WEIGHTS, tlr=.40, rpc=.15, go=.25),
                 "Architecture": dict(WEIGHTS, tlr=.40, rpc=.20),
                 "Research": dict(qnr=.30, qlr=.30, sfc=.20, oi=.10, perception=.10)}
COLUMNS = ["year", "category", "nirf_id", "name", "city", "state", "rank", "score",
           "tlr", "rpc", "go", "qnr", "qlr", "sfc", "oi", "perception"]


class Tables(HTMLParser):
    """Every <table> as dict(head=[...], rows=[dict(cells=[...], inner=[tables nested in the row])])."""

    def __init__(self):
        super().__init__()
        self.done, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.stack.append(dict(head=[], rows=[], cell=None, row=None, hidden=0))
        elif not self.stack:
            return
        elif tag == "tr":
            self.stack[-1]["row"] = dict(cells=[], inner=[])
        elif tag in ("td", "th"):
            self.stack[-1]["cell"] = []
        elif tag in ("div", "a"):
            # "More Details | Close" sits in a div inside the name cell; counted per table, because the parameter
            # table is inside a div too and its text must be kept
            self.stack[-1]["hidden"] += 1

    def handle_endtag(self, tag):
        if not self.stack:
            return
        t = self.stack[-1]
        if tag in ("div", "a"):
            t["hidden"] = max(0, t["hidden"] - 1)
        elif tag in ("td", "th") and t["cell"] is not None:
            text = " ".join("".join(t["cell"]).split()).rstrip("| ").strip()
            if tag == "th":
                t["head"].append(text)
            elif t["row"] is not None:
                t["row"]["cells"].append(text)
            t["cell"] = None
        elif tag == "tr" and t["row"] is not None:
            if t["row"]["cells"]:
                t["rows"].append(t["row"])
            t["row"] = None
        elif tag == "table":
            self.stack.pop()
            if self.stack and self.stack[-1]["row"] is not None:
                self.stack[-1]["row"]["inner"].append(t)
            else:
                self.done.append(t)

    def handle_data(self, data):
        if self.stack and self.stack[-1]["cell"] is not None and not self.stack[-1]["hidden"]:
            self.stack[-1]["cell"].append(data)


def read_page(path):
    """[dict(COLUMNS without year/category)] from the page's ranked table."""
    p = Tables()
    p.feed(path.read_text(encoding="utf-8", errors="replace"))
    out = []
    for table in p.done:
        head = table["head"]
        # the ranked table; a University page also has a second, TLR-only table of 500, which this leaves out
        if head not in (["Institute ID", "Name", "City", "State", "Score", "Rank"],
                        ["Institute ID", "Name", "City", "State", "Rank"]):
            continue
        for row in table["rows"]:
            if len(row["cells"]) != len(head):
                raise SystemExit(f"{path}: row has {len(row['cells'])} cells, header has {len(head)}: {row['cells']}")
            cells = dict(zip(head, row["cells"]))
            rec = dict(nirf_id=cells["Institute ID"], name=cells["Name"], city=cells["City"], state=cells["State"],
                       rank=cells["Rank"], score=cells.get("Score", ""))
            for inner in row["inner"]:
                values = inner["rows"][0]["cells"] if inner["rows"] else []
                for label, value in zip(inner["head"], values):
                    rec[PARAMS[label]] = value      # KeyError = NIRF added a parameter: stop and look
            out.append(rec)
    return out


def check(rows):
    """Rows whose score does not follow from their parts. Rows without a numeric score ("Rank Withdrawn*", rank-only
    lists) have nothing to check."""
    bad = []
    for r in rows:
        if not r["score"].replace(".", "", 1).isdigit():
            continue
        w = OTHER_WEIGHTS.get(r["category"], WEIGHTS)
        if any(k not in r for k in w) or abs(sum(float(r[k]) * w[k] for k in w) - float(r["score"])) > 0.05:
            bad.append(r)
    return bad


def main():
    data = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "nirf_data")
    rows = []
    for path in sorted(data.glob("rankings/*/*/*Ranking.html")):
        year, category = path.parts[-3], path.parts[-2]
        page = read_page(path)
        if not page:
            print(f"no ranked table: {path}")
        rows += [dict(year=year, category=category, **r) for r in page]
    bad = check(rows)
    if bad:
        for r in bad[:10]:
            print(r)
        raise SystemExit(f"{len(bad)} scores do not follow from their parts; rankings.csv not written")
    with (data / "rankings.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows -> {data / 'rankings.csv'}")


if __name__ == "__main__":
    main()
