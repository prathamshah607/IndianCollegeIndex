"""
build/build_institutions.py - link every institution in the dataset to its AISHE directory record.

An institution is identified by the last two parts of its NIRF ID (IR-E-U-0490 -> U-0490), which it keeps
across categories. Most of those numbers are AISHE codes. Others are matched by name:

  code      the NIRF number is a U/C/S AISHE code, and the AISHE record exists
  upgraded  the NIRF number is an old AISHE code that no longer exists (e.g. IIMs and colleges that became
            universities and got a new U- code); matched by name within the same state
  name      I- and N- type IDs, whose numbers are not AISHE codes; matched by name within the same state
  none      no confident match: AISHE fields left blank, best candidate kept in review_note

A name match is accepted only if it is clearly better than the next candidate in that state
(score >= 0.90 and 0.05 ahead), or if the NIRF city also appears in the candidate's name or district.

Inputs:  nirf_data/aishe/*.xlsx (AISHE directory files from AIKosh), nirf_data/parsed/**.json,
         nirf_data/rankings/<year>/<category>/*Ranking*.html, nirf_data/band_ids_<year>.csv
Writes:  nirf_data/institutions.csv           one row per institution
         nirf_data/institutions_review.csv    every row that was not a direct code match, for a person to check

    python build/build_institutions.py [nirf_data]
"""
import csv
import difflib
import glob
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

from build_id_directory import top_rows

root = Path(sys.argv[1] if len(sys.argv) > 1 else "nirf_data")
AISHE = root / "aishe"

STATE_ALIASES = {"orissa": "odisha", "pondicherry": "puducherry", "uttaranchal": "uttarakhand",
                 "nctofdelhi": "delhi", "jammukashmir": "jammuandkashmir"}
FILLER = {"of", "and", "the", "for", "in", "at", "a", "an"}
ABBREVIATIONS = {   # short forms NIRF uses that AISHE spells out (or the reverse)
    "imi": "international management institute", "imt": "institute of management technology",
    "nmims": "narsee monjee institute of management studies", "svkm": "shri vile parle kelavani mandal",
    "nalsar": "national academy of legal studies and research", "au": "andhra university",
    "upes": "university of petroleum and energy studies", "sms": "sawai man singh",
    "ggdsd": "goswami ganesh dutta sanatan dharma", "ucms": "university college of medical sciences",
}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower().replace("&", "and"))


def state_key(s):
    k = norm(s)
    return STATE_ALIASES.get(k, k)


def words(s):
    s = str(s or "").lower().replace("&", " and ").replace("`", "'")
    out = []
    for w in re.findall(r"[a-z0-9]+", s):
        out += ABBREVIATIONS.get(w, w).split()
    return [w for w in out if w not in FILLER]


def key(code):
    """U-16, U-0016 -> U-16"""
    p, n = code.strip().split("-")
    return f"{p}-{int(n)}"


def similarity(nirf_name, aishe_name):
    """Best of: whole-name ratio, ratio against the part before the first comma (AISHE often appends an
    address), and the share of the NIRF name's words found in the AISHE name."""
    a, b = norm(nirf_name), norm(aishe_name)
    head = str(aishe_name).split(",")[0]
    best = max(difflib.SequenceMatcher(None, a, b).ratio(), difflib.SequenceMatcher(None, a, norm(head)).ratio())
    # word overlap in both directions (F1), so extra words on either side count against the match;
    # compared with the whole AISHE name and with the part before its first comma (often an address follows)
    wa = set(words(nirf_name))
    for other in (aishe_name, head):
        wb = set(words(other))
        if len(wa) >= 2 and wb:
            common = len(wa & wb)
            if common:
                best = max(best, 2 * common / (len(wa) + len(wb)))
    return best


# ---------------------------------------------------------------- AISHE directory

def load_aishe():
    rows = []
    for fname, kind in (("All Universities AISHE Dashboard.xlsx", "university"),
                        ("All Colleges AISHE Dashboard.xlsx", "college"),
                        ("All Standalone.xlsx", "standalone")):
        d = pd.read_excel(AISHE / fname, dtype=str).fillna("")
        for r in d.to_dict("records"):
            year = r.get("Year Of Establishment", "")
            rows.append({
                "aishe_code": r["Aishe Code"].strip(), "aishe_kind": kind, "aishe_name": r["Name"].strip(),
                "state": r["State"].strip(), "district": r["District"].strip(), "website": r.get("Website", "").strip(),
                "year_established": year if year.strip().isdigit() else "", "location": r.get("Location", "").strip(),
                "type": (r.get("College Type") or r.get("Standalone Type") or "").strip(),
                "management": r.get("Manegement", "").strip(),     # sic: AISHE's column name
                "parent_aishe_code": r.get("University Aishe Code", "").strip(),
                "parent_name": r.get("University Name", "").strip(),
            })
    return rows


# ---------------------------------------------------------------- our institutions

def load_ours():
    """inst key -> names (from PDFs), NIRF IDs, categories, city, state (from ranking pages)."""
    inst = defaultdict(lambda: {"nirf_ids": set(), "categories": set(), "names": [], "city": "", "state": ""})
    for f in glob.glob(str(root / "parsed" / "*" / "*" / "*.json")):
        rec = json.loads(Path(f).read_text(encoding="utf-8"))
        nid = Path(f).stem
        k = nid.split("-", 2)[2]
        inst[k]["nirf_ids"].add(nid)
        inst[k]["categories"].add(f"{Path(f).parts[-3]} {Path(f).parts[-2]}")
        if rec.get("institute"):
            inst[k]["names"].append(rec["institute"])
    # city and state as NIRF prints them: ranking pages first, then band lists
    for f in sorted(glob.glob(str(root / "rankings" / "*" / "*" / "*Ranking.html")), reverse=True):
        for nid, name, city, state in top_rows(Path(f).read_text(encoding="utf-8", errors="replace")):
            k = nid.split("-", 2)[2]
            if k in inst and not inst[k]["city"]:
                inst[k]["city"], inst[k]["state"] = city, state
                inst[k]["names"].append(name)
    for f in glob.glob(str(root / "band_ids_*.csv")):
        for r in csv.DictReader(open(f, encoding="utf-8")):
            if r["nirf_id"]:
                k = r["nirf_id"].split("-", 2)[2]
                if k in inst and not inst[k]["city"]:
                    inst[k]["city"], inst[k]["state"] = r["city"], r["state"]
                    inst[k]["names"].append(r["name"])
    return inst


def best_by_name(info, pool_by_state):
    """Best AISHE candidate in the same state, scored on every name the institution goes by."""
    pool = pool_by_state.get(state_key(info["state"]), [])
    city = norm(info["city"].split(",")[0])
    scored = []
    for a in pool:
        s = max(similarity(n, a["aishe_name"]) for n in set(info["names"]))
        city_hit = bool(city) and (city in norm(a["aishe_name"]) or city in norm(a["district"]))
        scored.append((s, city_hit, a))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return scored[:3]


def main():
    aishe = load_aishe()
    by_code = {key(a["aishe_code"]): a for a in aishe}
    by_state = defaultdict(list)
    for a in aishe:
        by_state[state_key(a["state"])].append(a)
    ours = load_ours()
    overrides = {}
    ov_path = root / "institutions_overrides.csv"
    if ov_path.exists():
        for r in csv.DictReader(open(ov_path, encoding="utf-8")):
            overrides[r["inst_key"]] = r

    out, review = [], []
    for k in sorted(ours, key=lambda x: (x[0], int(x.split("-")[1]))):
        info = ours[k]
        name = max(set(info["names"]), key=info["names"].count) if info["names"] else ""
        row = {"inst_key": k, "nirf_ids": ";".join(sorted(info["nirf_ids"])), "nirf_name": name,
               "nirf_city": info["city"], "nirf_state": info["state"],
               "categories": ";".join(sorted(c.split(" ", 1)[1] for c in info["categories"]))}
        match, method, sim, note = None, "none", "", ""
        if k in overrides:
            o = overrides[k]
            match = by_code.get(key(o["aishe_code"])) if o["aishe_code"] else None
            method, note = "checked by hand", o["reason"]
            sim = round(max(similarity(n, match["aishe_name"]) for n in set(info["names"])), 2) if match else ""
        elif k[0] in "UCS" and key(k) in by_code:
            match, method = by_code[key(k)], "code"
            sim = round(max(similarity(n, match["aishe_name"]) for n in set(info["names"])), 2)
        else:
            top = best_by_name(info, by_state)
            if top:
                s, city_hit, a = top[0]
                gap = s - top[1][0] if len(top) > 1 else 1
                close_runner_up = len(top) > 1 and top[1][1] and top[1][0] >= s - 0.02
                if (s >= 0.90 and gap >= 0.05) or (s >= 0.80 and city_hit and not close_runner_up):
                    match, method, sim = a, ("upgraded" if k[0] in "UCS" else "name"), round(s, 2)
                    if gap < 0.05:
                        ru = top[1][2]
                        note = f"chosen on city; runner-up {ru['aishe_code']} {ru['aishe_name']} ({top[1][0]:.2f})"
                else:
                    note = "best candidates: " + " | ".join(
                        f"{a['aishe_code']} {a['aishe_name']} ({s:.2f})" for s, _, a in top)
            else:
                note = f"no AISHE institutions in state {info['state']!r}"
        row.update({f: (match or {}).get(f, "") for f in
                    ("aishe_code", "aishe_kind", "aishe_name", "state", "district", "website", "year_established",
                     "location", "type", "management", "parent_aishe_code", "parent_name")})
        row.update({"match_method": method, "name_similarity": sim, "review_note": note})
        out.append(row)
        if method not in ("code", "checked by hand") or (sim != "" and sim < 0.6 and method == "code"):
            review.append(row)

    cols = list(out[0].keys())
    for path, rows in ((root / "institutions.csv", out), (root / "institutions_review.csv", review)):
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    counts = defaultdict(int)
    for r in out:
        counts[r["match_method"]] += 1
    print(f"{len(out)} institutions: " + ", ".join(f"{m} {n}" for m, n in sorted(counts.items()))
          + f"\n-> {root / 'institutions.csv'}; {len(review)} rows to check -> {root / 'institutions_review.csv'}")


if __name__ == "__main__":
    main()
