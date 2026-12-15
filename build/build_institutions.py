"""
build/build_institutions.py - link every institution in the dataset to its AISHE directory record.

An institution is identified by the last two parts of its NIRF ID (IR-E-U-0490 -> U-0490), which it keeps
across categories. Most of those numbers are AISHE codes. Others are matched by name:

  code      the NIRF number is a U/C/S AISHE code, and the AISHE record exists in the same state (a record in
            another state is a different college that the number points to by mistake, e.g. C-16504: NIRF's
            SVCET is in Chittoor, Andhra Pradesh, AISHE's C-16504 is a same-named college in Thiruvallur,
            Tamil Nadu; such a match is left unlinked, with a note, and goes to review)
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

STATE_ALIASES = {}   # normalised NIRF spelling -> normalised AISHE spelling; learned from the data by learn_state_aliases
ALIAS_MIN_PAIRS, ALIAS_MIN_SHARE, ALIAS_MIN_SIMILARITY = 2, 0.9, 0.9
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


def learn_state_aliases(ours, by_code, aishe):
    """Fill STATE_ALIASES from the data, with no hand-kept list. Where a NIRF number is also an AISHE code and the two
    names are near-identical (the state is not looked at), NIRF and AISHE are describing the same institution, so they
    vote for how AISHE spells the state NIRF wrote. A NIRF spelling becomes an alias of an AISHE state when it is not
    itself an AISHE state, and at least ALIAS_MIN_PAIRS such institutions put at least ALIAS_MIN_SHARE of their votes on
    that one state. Returns the aliases learned, with their evidence, for printing."""
    aishe_states = {norm(a["state"]) for a in aishe}
    votes = defaultdict(lambda: defaultdict(list))
    for k, info in ours.items():
        a = by_code.get(key(k)) if k[0] in "UCS" else None
        if a and norm(info["state"]) not in aishe_states and \
                max(similarity(n, a["aishe_name"]) for n in set(info["names"])) >= ALIAS_MIN_SIMILARITY:
            votes[norm(info["state"])][norm(a["state"])].append(k)
    learned = {}
    for nirf, tally in votes.items():
        best, keys = max(tally.items(), key=lambda t: len(t[1]))
        if best in aishe_states and len(keys) >= ALIAS_MIN_PAIRS and len(keys) / sum(map(len, tally.values())) >= ALIAS_MIN_SHARE:
            learned[nirf] = best
    STATE_ALIASES.clear()
    STATE_ALIASES.update(learned)
    return {n: (a, len(votes[n][a])) for n, a in learned.items()}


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
    inst = defaultdict(lambda: {"nirf_ids": set(), "categories": set(), "names": [], "city": "", "state": "",
                                "listed_as": "", "pdf_names": []})
    for f in glob.glob(str(root / "parsed" / "*" / "*" / "*.json")):
        rec = json.loads(Path(f).read_text(encoding="utf-8"))
        nid = Path(f).stem
        k = nid.split("-", 2)[2]
        inst[k]["nirf_ids"].add(nid)
        inst[k]["categories"].add(f"{Path(f).parts[-3]} {Path(f).parts[-2]}")
        if rec.get("institute"):
            inst[k]["names"].append(rec["institute"])
            inst[k]["pdf_names"].append((int(rec["ranking_year"]), rec["institute"]))
    # city and state as NIRF prints them: ranking pages first, then band lists
    for f in sorted(glob.glob(str(root / "rankings" / "*" / "*" / "*Ranking.html")), reverse=True):
        for nid, name, city, state in top_rows(Path(f).read_text(encoding="utf-8", errors="replace")):
            k = nid.split("-", 2)[2]
            if k in inst and not inst[k]["city"]:
                inst[k]["city"], inst[k]["state"] = city, state
                inst[k]["names"].append(name)
                inst[k]["listed_as"] = name
    for f in sorted(glob.glob(str(root / "band_ids_*.csv")), reverse=True):
        for r in csv.DictReader(open(f, encoding="utf-8")):
            if r["nirf_id"]:
                k = r["nirf_id"].split("-", 2)[2]
                if k in inst and not inst[k]["city"]:
                    inst[k]["city"], inst[k]["state"] = r["city"], r["state"]
                    inst[k]["names"].append(r["name"])
    return inst


def display_name(info):
    """The name NIRF printed in the latest top list the institution is in; for one ranked only in bands, the name on
    its latest PDF (the most common one that year, then alphabetical). Never the most common name overall: colleges
    rename (College of Engineering, Pune -> COEP Technological University), and ties made the old rule pick a
    different name on each run."""
    if info["listed_as"]:
        return info["listed_as"]
    if not info["pdf_names"]:
        return ""
    latest = max(y for y, _ in info["pdf_names"])
    names = [n for y, n in info["pdf_names"] if y == latest]
    return sorted(set(names), key=lambda n: (-names.count(n), n))[0]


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
    ours = load_ours()
    for nirf, (a, n) in learn_state_aliases(ours, by_code, aishe).items():
        print(f"state spelling learned: NIRF {nirf!r} = AISHE {a!r} ({n} institutions with a matching code and name)")
    by_state = defaultdict(list)
    for a in aishe:
        by_state[state_key(a["state"])].append(a)
    aishe_spelling = {norm(a["state"]): a["state"] for a in aishe}
    overrides = {}
    ov_path = root / "institutions_overrides.csv"
    if ov_path.exists():
        for r in csv.DictReader(open(ov_path, encoding="utf-8")):
            overrides[r["inst_key"]] = r

    out, review = [], []
    for k in sorted(ours, key=lambda x: (x[0], int(x.split("-")[1]))):
        info = ours[k]
        name = display_name(info)
        row = {"inst_key": k, "nirf_ids": ";".join(sorted(info["nirf_ids"])), "nirf_name": name,
               "nirf_city": info["city"], "nirf_state": info["state"],
               "categories": ";".join(sorted(c.split(" ", 1)[1] for c in info["categories"]))}
        match, method, sim, note = None, "none", "", ""
        if k in overrides:
            o = overrides[k]
            match = by_code.get(key(o["aishe_code"])) if o["aishe_code"] else None
            method, note = "checked by hand", o["reason"]
            sim = round(max(similarity(n, match["aishe_name"]) for n in set(info["names"])), 2) if match else ""
        elif k[0] in "UCS" and key(k) in by_code and state_key(by_code[key(k)]["state"]) != state_key(info["state"]):
            a = by_code[key(k)]
            note = (f"NIRF number is AISHE code {a['aishe_code']}, but that record is {a['aishe_name']} in "
                    f"{a['district']}, {a['state']}; NIRF lists the college in {info['city']}, {info['state']}")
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
        # the state as AISHE spells it: from the match, else NIRF's state read through the learned spellings
        row["state_standard"] = (match or {}).get("state") or aishe_spelling.get(state_key(info["state"]), info["state"])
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
