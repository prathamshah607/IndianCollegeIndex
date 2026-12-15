"""
site/build_site.py - build the website from the dataset: plain HTML pages, a sitemap, and files for search and AI
crawlers. Output goes to site/dist/, ready to upload to Cloudflare Pages.

Use:  python3 site/build_site.py            (about a minute)
      python3 site/build_site.py --only VIT (quick preview in site/dist-preview/)

Every sentence with a number is generated here from the data, never written by hand, and says the figure was
reported by the college to NIRF.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

import charts as ch
import context as cx
import data as d
import districts
import explore
from metrics import compare_metrics, general_metrics, latest_batch, program_metrics, rank_text

SITE = (os.environ.get("SITE_URL") or "https://nirf-data.pages.dev").rstrip("/")
SITE_NAME = "Indian College Index"
TAGLINE = "What colleges reported to the Government of India, in plain words"
HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
DIRECTORY_FIELDS = ["aishe_name", "district", "aishe_code", "aishe_kind", "website", "year_established",
                    "location", "type", "management", "parent_aishe_code"]   # a row of data/directory/<state>.json
MIN_COLLEGES_FOR_LIST = 3                      # a metric page needs at least this many colleges

# NIRF reports programme lengths rather than degree names.
FLAGSHIP_PROGRAMME = {"Engineering": "ug4", "Management": "pg2", "Medical": "ug5",
                      "Dental": "ug5", "Law": "ug5", "Pharmacy": "ug4",
                      "Architecture": "ug5", "Agriculture": "ug4"}


def default_programme(category, programmes):
    """Choose an available flagship, or the programme with the most recent graduates."""
    available = [p for p in programmes if p["now"] or p["batches"]]
    flagship = FLAGSHIP_PROGRAMME.get(category)
    return next((p["key"] for p in available if p["key"] == flagship),
                max(available, key=lambda p: (p["now"] or {}).get("graduated") or 0)["key"]
                if available else None)
PIN_ORDER = {"campus": 0, "district": 1, "city": 2}     # map position, most exact first
# NIRF IDs whose AISHE record is a different college: the site shows only what the filing itself says.
# (The dataset keeps the link as made; this only stops the site showing another college's details.)
TABS = {"placements": "Placements", "students": "Students", "teachers": "Teachers", "spending": "Spending",
        "ranking": "NIRF rank", "context": "In context",
        # only for the categories whose form asks for them
        "hospital": "Hospital", "innovation": "Innovation", "sustainability": "Sustainability"}


OPD_FACTOR = 30


def hold_back_opd(filings):
    """NIRF asks for the average OPD attendance per day. A figure OPD_FACTOR or more times the same college's figures
    for its other years (same category) is a different measure, e.g. the year's total (Kasturba Medical College,
    Manipal: 8,26,429 for 2019, against 1,641-3,251 a day in 2020-2023). It is kept as filed, moved to "opd_held"
    and left out of charts and lists; the table shows it with a note. Measured on all 449 OPD figures: 2 held."""
    series = defaultdict(list)
    for f in filings:
        for y, v in f["_hosp"].items():
            if v.get("opd") is not None:
                series[(f["inst_key"], f["category"])].append((f, y, v["opd"]))
    for pts in series.values():
        for i, (f, y, v) in enumerate(pts):
            others = sorted(x for j, (_, _, x) in enumerate(pts) if j != i)
            if not others:
                continue
            med = others[len(others) // 2] if len(others) % 2 else (others[len(others) // 2 - 1] + others[len(others) // 2]) / 2
            if med > 0 and v >= OPD_FACTOR * med:
                f["_hosp"][y]["opd_held"] = (v, round(v / med))
                del f["_hosp"][y]["opd"]


def as_said(old, kept, kind):
    """An earlier filing's figure as text. Amounts are shown rounded; when it rounds to the same text as the figure
    charted it is given to the rupee, so the note never looks like a repeat (224 cases, 14 Dec 2026)."""
    text = ch.full(old, kind)
    if kind == "money" and text == ch.full(kept, kind):
        return f"₹{d.indian(old)}"
    return text


def footnote(rows):
    """Keep the last column ('Reported in') short enough for a phone: anything after the filing's name moves under
    the table, and its row is marked *. -> (rows, notes)"""
    out, notes = [], []
    for r in rows:
        head, sep, rest = r[-1].partition("; ")
        out.append((*r[:-1], head + (" *" if sep else "")))
        if sep:
            notes.append(f"{r[0]}: {rest}")
    return out, notes


def filing_links(text, urls):
    """Link filing references in chart tables while escaping all other text."""
    result, end = [], 0
    for match in re.finditer(r"\bNIRF (\d{4})\b", str(text)):
        result.append(escape(str(text)[end:match.start()]))
        label = escape(match.group())
        url = urls.get(int(match.group(1)))
        result.append(Markup('<a href="{}">{}</a>').format(url, label) if url else label)
        end = match.end()
    result.append(escape(str(text)[end:]))
    return Markup('').join(result)


def wide_text(note, kind):
    """Table text for a chart point left empty: 'not reported', a held-back figure's own note ('held:...'), or both
    readings when digits and words disagree."""
    if "|held:" in note:
        return note.split("|held:", 1)[1]
    parts = note.split("|")
    if len(parts) < 4:
        return "not reported"
    digits, wv, words = parts[1], parts[2], parts[3]
    said = f"{ch.full(float(digits), kind)} in digits"
    said += f", {ch.full(float(wv), kind)} in words" if wv else f", \"{words}\" in words"
    return f"{said}: they do not match, so not charted"


def site_groups(insts):
    """inst_key -> the inst_key whose page it appears on. One institution filed under two NIRF IDs (e.g. a college
    later upgraded to a university) shares one AISHE code: both go on one page, under the ID linked by code."""
    by_code = defaultdict(list)
    for k, r in insts.items():
        if r.get("aishe_code"):
            by_code[r["aishe_code"]].append(k)
    out = {}
    for keys in by_code.values():
        if len(keys) > 1:
            main = next((k for k in keys if insts[k].get("match_method") == "code"), sorted(keys)[0])
            for k in keys:
                out[k] = main
    return out


# ---------- small helpers used by templates ----------

# Shown under a chart that draws on filings from both sides of a change in what a question meant
PHD_CAUTION = ("Compare these years with care. Medical colleges' Ph.D figures in filings before 2023 are often very "
               "different from later ones. Some colleges may have counted MD/MS/DNB students as Ph.D students then. "
               "Each figure is shown as the college reported it.")
PHD_LIST_CAUTION = ("Compare these figures with care. Medical colleges' Ph.D figures in filings before 2023 are often "
                    "very different from later ones. Some colleges may have counted MD/MS/DNB students as Ph.D "
                    "students then, so this list may not compare like with like.")
UPKEEP_CAUTION = ("Compare upkeep with care. From the NIRF 2021 filing, \"upkeep of buildings and labs\" leaves out "
                  "rent and depreciation. Figures from earlier filings were asked for without that rule.")


def filing_years(m):
    """The ranking years a merged series draws on: the filings charted and those quoted beside them."""
    return {f["year"] for _, f in m.values()} | {y for said in m.said.values() for y, _ in said}


def official_site(text):
    """AISHE's website field -> a link, or None if it is not one web address (an email, "-", two addresses).
    Nothing is corrected."""
    m = re.fullmatch(r"(?i)(https?://)?([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})(/\S*)?", text.strip())
    if not m:
        return None
    scheme, host, rest = m.groups()
    return (scheme or "http://") + host + (rest or "")


def pct_str(x):
    return "" if x is None else f"{x:.0f}%" if x >= 10 or x == 0 else f"{x:.1f}%"


def pct_of(a, b):
    """'68%' for a out of b, or '' when either is missing or text."""
    ok = isinstance(a, (int, float)) and isinstance(b, (int, float)) and b
    return pct_str(d.pct(a, b)) if ok else ""


def num_str(x):
    return "" if x is None or isinstance(x, str) else d.indian(x)


def money_str(x):
    return "" if x is None or isinstance(x, str) else d.rupees_words(x)


def ratio_str(x):
    return "" if x is None else f"{x:.1f}"


def asset(name):
    """'/static/site.css?v=1a2b3c4d'. Browsers keep /static/ files for a week (_headers below), so a changed file needs
    a new address, or a returning visitor gets this build's pages with the old styles and scripts."""
    return f"/static/{name}?v={hashlib.sha256((HERE / 'static' / name).read_bytes()).hexdigest()[:8]}"


# ---------- metrics: one number per filing, for lists and comparisons ----------

def figure_str(kind, v):
    """One figure as text, by its kind (the same kinds compare.js knows)."""
    return {"money": money_str, "pct": pct_str, "ratio": ratio_str, "num": num_str,
            "dec": lambda x: f"{x:.2f}"}[kind](v)


def peer_figures(f):
    """{key: (label, kind, value)} of one filing: the figures shown beside other colleges'."""
    out = {}
    for prog in f["_pl"]:
        for key, label, kind, _, get in program_metrics(prog):
            if (v := get(f["_pl"])):
                out[key] = (label, kind, v[0])
    for key, label, kind, value, _ in compare_metrics(f):
        if key.startswith(("ontime-", "seats-")) or key in ("spending-per-student", "research-per-teacher",
                                                             "phd-per-teacher"):
            out[key] = (label, kind, value)
    if f["_faculty"] and f["_tot"].get("total"):
        out["students-per-faculty"] = ("Students per faculty member", "ratio", f["_tot"]["total"] / f["_faculty"])
    return out


def change_text(r):
    """'+37%' or '+6 points'. A change that rounds to nothing is "no change"."""
    n = round(r["change"])
    if not n:
        return "no change"
    return f"{n:+,}%" if r["unit"] == "percent" else f"{n:+,} point{'s' if abs(n) != 1 else ''}"


def context_metrics(ctx):
    """The same three things for the compare page: (key, label, kind, value, detail)."""
    out = []
    for r in ctx["changes"]:
        name = d.program_name(r["prog"])
        label = "median salary" if r["key"] == "median" else "seats filled"
        show = money_str if r["key"] == "median" else pct_str
        out.append((f"change-{r['key']}-{r['prog']}", f"Change in {label}, {name}", "text", change_text(r),
                    f"{show(r['old'][r['key']])} (joined {r['old']['entry']}) to "
                    f"{show(r['new'][r['key']])} (joined {r['new']['entry']})"))
    if ctx["rank_change"]:
        a, b = ctx["rank_change"]
        out.append(("change-rank", "NIRF rank, four years apart", "text",
                    f"{rank_text(a['_rank'])} → {rank_text(b['_rank'])}", f"{a['year']} → {b['year']}"))
    s = ctx["restated"]
    if s["repeated"]:
        out.append(("restated", "Batch figures given differently in different filings", "text",
                    f"{s['different']} of {s['repeated']}", "figures that appear in more than one filing"))
    return out


# ---------- the build ----------

def score_line(ranked):
    """Line chart of NIRF's total score by year for one subject (ranked is newest first)."""
    pts = []
    for x in reversed(ranked):
        sc = x["_rank"]["score"]
        try:
            pts.append((x["year"], float(sc)))
        except ValueError:
            pass
    return ch.line(pts, "NIRF total score out of 100, by year")


class Site:
    def __init__(self, only=None):
        t = time.time()
        self.fields, self.filings, insts, self.verified = d.load()
        self.insts = insts
        print(f"loaded {len(self.filings)} filings in {time.time() - t:.0f}s")
        self.data_date = date.fromtimestamp((d.DATA / "dataset" / "submissions.csv").stat().st_mtime).isoformat()
        self.env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(),
                               trim_blocks=True, lstrip_blocks=True)
        self.env.filters.update(num=num_str, money=money_str, pct=pct_str, ratio=ratio_str, indian=d.indian,
                                slug=d.slugify, catname=lambda c: d.CATEGORIES[c][1], filing_links=filing_links)
        self.env.globals.update(SITE=SITE, SITE_NAME=SITE_NAME, TAGLINE=TAGLINE, CATS=d.CATEGORIES,
                                program_name=d.program_name, data_date=self.data_date, latest=d.latest,
                                figure=figure_str, change_text=change_text, rank_text=rank_text,
                                chart_split=ch.split, asset=asset, score_line=score_line, PARAM_MEANING=d.PARAMETER_MEANING,
                                pct_of=pct_of,
                                year_now=datetime.now().year)
        self.urls = defaultdict(list)       # sitemap group -> [path]
        ranks = d.rankings()

        for f in self.filings.values():     # computed once per filing
            f["_pl"] = d.placements(f)
            f["_tot"] = d.student_totals(f)
            f["_hosp"] = d.hospital(f)
            f["_medgrad"] = d.medical_graduates(f)
            f["_innov"] = d.innovation(f)
            f["_startups"] = d.startups(f)
            f["_sdg"] = d.sustainability(f)
            f["_naac"] = d.naac(f)
            f["_faculty"] = d.faculty(f)
            ph = d.phd(f)
            f["_phd"], f["_phd_grad"] = ph, ph["graduated"]
            f["_research"] = d.by_year(f, "sponsored research", "total amount received")
            f["_consult"] = d.by_year(f, "consultancy project", "total amount received")
            f["_research_wide"] = d.by_year(f, "sponsored research", "total amount received", wide=True)
            f["_consult_wide"] = d.by_year(f, "consultancy project", "total amount received", wide=True)
            f["_catslug"] = d.CATEGORIES[f["category"]][0]
            f["_rank"] = ranks.get((f["year"], f["category"], f["nirf_id"]))
            f["_shares"] = d.student_shares(f)
            f["_access"] = d.access(f)
            f["_spend_ps"] = d.spend_per_student(f, f["_tot"].get("total"), ph["full_time"])
            fac = f["_faculty"]
            y, v = d.latest(f["_research"])
            f["_research_pt"] = (v / fac, f"{d.rupees_words(v)} in {y}, {d.indian(fac)} teachers") \
                if fac and v is not None else None
            f["_phd_pt"] = (ph["full_time"] / fac, f"{d.indian(ph['full_time'])} Ph.D students, {d.indian(fac)} teachers") \
                if fac and ph["full_time"] is not None else None
        hold_back_opd(self.filings.values())

        # colleges: one per inst_key
        groups = self.groups = site_groups(insts)
        by_inst = defaultdict(list)
        for f in self.filings.values():
            by_inst[groups.get(f["inst_key"], f["inst_key"])].append(f)
        self.colleges, used = {}, set()
        pins = d.pins()
        for key, fs in sorted(by_inst.items()):
            fs.sort(key=lambda f: (-f["year"], d.CATEGORY_ORDER.index(f["category"])))
            inst = insts.get(key, {})
            name = inst.get("nirf_name") or fs[0]["name"]
            city = inst.get("nirf_city", "")
            state = inst.get("state_standard") or inst.get("state") or inst.get("nirf_state", "")
            base = d.slugify(name if not city or d.slugify(city) in d.slugify(name) else f"{name} {city}")
            slug = base if base not in used else f"{base}-{key.lower()}"
            used.add(slug)
            full = name if not city or d.slugify(city) in d.slugify(name) else f"{name}, {city}"
            if slug != base:                   # same name and city as another college: tell them apart
                full = f"{full} (NIRF ID {key})"
            c = dict(key=key, nirf_ids=sorted({f["nirf_id"] for f in fs}), name=name, full=full, city=city,
                     state=state, slug=slug, url=f"/college/{slug}/",
                     filings=fs, inst=inst, cats=sorted({f["category"] for f in fs}, key=d.CATEGORY_ORDER.index))
            placed = sorted((pins[k] for k in {key} | {f["inst_key"] for f in fs} if k in pins and pins[k]["lat"]),
                            key=lambda p: (PIN_ORDER[p["precision"]], p["inst_key"] != key))
            c["pin"] = placed and dict(lat=float(placed[0]["lat"]), lon=float(placed[0]["lon"]),
                                       precision=placed[0]["precision"],
                                       district=insts.get(placed[0]["inst_key"], {}).get("district", ""))
            c["web"] = official_site(inst.get("website", ""))
            for f in fs:
                f["college"] = c
                f["url"] = f"{c['url']}{f['_catslug']}-{f['year']}/"
                f["cat_url"] = c["url"] if len(c["cats"]) == 1 else f"{c['url']}{f['_catslug']}/"
            self.colleges[key] = c
        self.peers = cx.Peers(self.filings.values(), peer_figures)
        self.changes = cx.Changes([fs for c in self.colleges.values() for cat in c["cats"]
                                   if (fs := [f for f in c["filings"] if f["category"] == cat])])
        self.only = only
        self.states = defaultdict(list)
        for c in self.colleges.values():
            if c["state"]:
                self.states[c["state"]].append(c)
        self.years = sorted({f["year"] for f in self.filings.values()})

    # -- output --
    def write(self, path, template, group="pages", **ctx):
        out = DIST / path.lstrip("/")
        if path.endswith("/"):
            out = out / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        ctx.setdefault("canonical", SITE + path)
        out.write_text(self.env.get_template(template).render(path=path, **ctx), encoding="utf-8")
        if group:
            self.urls[group].append(path)

    @staticmethod
    def crumbs_ld(crumbs):
        return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": SITE + u} for i, (n, u) in enumerate(crumbs)]}

    # -- pages --
    def build(self):
        DIST.mkdir(exist_ok=True)
        for old in DIST.iterdir():           # empty it, but keep the folder (a preview server may be serving it)
            shutil.rmtree(old) if old.is_dir() else old.unlink()
        shutil.copytree(HERE / "static", DIST / "static")
        for f in (HERE / "root").glob("*"):  # files that must sit at the site root (search-engine verification)
            shutil.copy(f, DIST / f.name)
        slug_of = self.directory_slugs()
        self.affiliated = defaultdict(list)
        for row in districts.read_rows(d.DATA / "aishe_directory.csv"):
            if row["parent_aishe_code"]:
                slug = slug_of.get(row["aishe_code"])
                row["url"] = (f"/college/{slug}/" if slug else
                              f"/directory/view/?s={d.slugify(row['state'])}&c={row['aishe_code']}")
                self.affiliated[row["parent_aishe_code"]].append(row)
        for rows in self.affiliated.values():
            rows.sort(key=lambda r: (r["aishe_name"].lower(), r["aishe_code"]))
        colleges = [c for c in self.colleges.values() if not self.only or self.only.lower() in c["name"].lower()]
        for c in colleges:
            self.college_page(c)
            for f in c["filings"]:
                self.filing_page(f)
        if not self.only:
            self.rank_data = explore.export(self, DIST / "data" / "rank")
        self.lists()
        self.directory_files()
        self.static_pages()
        self.search_files()
        self.sitemaps()
        n = sum(1 for _ in DIST.rglob("*") if _.is_file())
        print(f"{n} files -> {DIST}")

    def merged_batches(self, fs, prog):
        """One row per batch (entry year) across every filing of one category: the most recent filing's figures,
        and whether an earlier filing gave different ones."""
        rows = {}
        for f in sorted(fs, key=lambda f: f["year"]):
            for b in f["_pl"].get(prog, []):
                key = b["entry"]
                core = {k: b.get(k) for k in ("admitted", "graduated", "placed", "median", "higher")}
                if key in rows and rows[key]["core"] != core:
                    rows[key]["revised_from"].append(rows[key]["filing"])
                prev = rows.get(key, {}).get("revised_from", [])
                rows[key] = dict(b, core=core, filing=f, revised_from=prev)
        return [rows[k] for k in sorted(rows)]

    def college_page(self, c):
        sections = []
        faq = []
        for cat in c["cats"]:
            fs = [f for f in c["filings"] if f["category"] == cat]
            f = fs[0]                                   # most recent filing in this category
            progs, faq_cat = [], []
            for prog in f["_pl"]:
                batches = self.merged_batches(fs, prog)
                now = latest_batch(f["_pl"][prog], ["graduated"])
                progs.append(dict(key=prog, name=d.program_name(prog), batches=batches, now=now))
                if now and isinstance(now.get("placed"), (int, float)) and now["graduated"]:
                    q = (f"How many {d.program_name(prog)} students of {c['name']} were placed, according to its "
                         f"NIRF {f['year']} {d.CATEGORIES[cat][1]} data?")
                    a = (f"{c['name']} reported to NIRF that {d.indian(now['placed'])} of the "
                         f"{d.indian(now['graduated'])} students who graduated on time in {now['grad_year']} were "
                         f"placed ({pct_str(d.pct(now['placed'], now['graduated']))})")
                    if isinstance(now.get("median"), (int, float)) and now["median"] > 0:
                        a += f", with a median salary of {d.rupees_words(now['median'])} a year"
                    faq.append((q, a + "."))
                    faq_cat.append((q, a + "."))
            url = c["url"] if len(c["cats"]) == 1 else f"{c['url']}{d.CATEGORIES[cat][0]}/"
            charts = self.college_charts(fs, progs)
            spend = {}
            for kind in ("operational", "capital"):
                m = d.merge_periods(fs, lambda f, k=kind: d.spending(f, k))
                ok = [k for k in m if "_wide" not in m[k][0]]     # a year with a digits/words mismatch: no total
                if ok:
                    period = ok[-1]
                    spend[kind] = (period, sum(v for v in m[period][0].values() if v), m[period][1])
            groups = {g for g, _ in charts["blocks"]}
            tot = f["_tot"]
            ranked = [x for x in fs if x["_rank"]]
            ctx = dict(peers=self.peers.rows(f), changes=self.changes.rows(fs), rank_change=cx.rank_change(fs),
                       restated=cx.restated(fs))
            f["_context"] = ctx                          # for the compare page's file
            f["_context_metrics"] = context_metrics(ctx)   # shared by compare and the ranking export
            has = dict(ranking=bool(ranked),
                       context=bool(ctx["peers"] or ctx["changes"] or ctx["rank_change"]
                                    or ctx["restated"]["repeated"]),
                       placements=any(p["now"] or p["batches"] for p in progs),
                       students=bool(tot.get("total") or f["_shares"] or f["_access"]) or "Students" in groups,
                       teachers=bool(f["_faculty"] or f["_phd"].get("full_time") or f["_phd"].get("graduated")
                                     or f["_research"]) or bool(groups & {"Teachers", "Research"}),
                       spending="Spending" in groups or bool(spend),
                       hospital="Hospital" in groups,
                       innovation="Innovation" in groups or any(n for _, n in f["_startups"]),
                       sustainability="Sustainability" in groups)
            sections.append(dict(cat=cat, f=f, fs=fs, progs=progs, default_prog=default_programme(cat, progs),
                                 url=url, faq=faq_cat, charts=charts,
                                 spend=spend, has=has, ranked=ranked, ctx=ctx, tabs=self.tabs(has, faq_cat)))
        ld = [self.crumbs_ld(self.college_crumbs(c)), {
            "@context": "https://schema.org", "@type": "CollegeOrUniversity", "name": c["name"],
            "url": SITE + c["url"],
            "address": {"@type": "PostalAddress", "addressLocality": c["city"], "addressRegion": c["state"],
                        "addressCountry": "IN"},
            **({"foundingDate": c["inst"]["year_established"]} if c["inst"].get("year_established") else {}),
            **({"identifier": {"@type": "PropertyValue", "propertyID": "AISHE", "value": c["inst"]["aishe_code"]}}
               if c["inst"].get("aishe_code") else {})}]
        if faq:
            ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]})
        same_state = sorted((x for x in self.states.get(c["state"], []) if x is not c),
                            key=lambda x: (-len(x["filings"]), x["name"]))[:12]
        latest = c["filings"][0]
        desc = (f"{c['name']}, {c['city']}: placements, median salary, students, Ph.D and research figures "
                f"reported to NIRF, {min(f['year'] for f in c['filings'])}–{latest['year']}. "
                f"Every figure links to the college's own NIRF filing.")
        has = {k: any(x["has"][k] for x in sections) for k in TABS}
        affiliated = (self.affiliated.get(c["inst"].get("aishe_code"), [])
                      if c["inst"].get("aishe_kind") == "university" else [])
        if affiliated:
            for section in sections:
                section["tabs"].append(("affiliated-colleges", "Affiliated colleges"))
        page_tabs = sections[0]["tabs"] if len(sections) == 1 else self.tabs(has, faq)
        if affiliated and len(sections) > 1:
            page_tabs.append(("affiliated-colleges", "Affiliated colleges"))
        self.write(c["url"], "college.html", group="colleges", c=c, sections=sections, faq=faq, ld=ld,
                   affiliated=affiliated,
                   tabs=page_tabs,
                   crumbs=self.college_crumbs(c), same_state=same_state, description=desc,
                   title=f"{c['full']}: placements, salary and NIRF data")
        self.write_json(c)
        if len(sections) > 1:                     # one page per category: charts and full history
            for s in sections:
                name = d.CATEGORIES[s["cat"]][1]
                crumbs = self.college_crumbs(c) + [(name, s["url"])]
                ld = [self.crumbs_ld(crumbs)]
                if s["faq"]:
                    ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                        for q, a in s["faq"]]})
                self.write(s["url"], "college_cat.html", group="colleges", c=c, s=s, sections=sections,
                           affiliated=affiliated,
                           faq=s["faq"], crumbs=crumbs, ld=ld, tabs=s["tabs"],
                           title=f"{c['full']}: {name} placements, salary and data, {s['fs'][-1]['year']}–"
                                 f"{s['f']['year']}",
                           description=f"{name} at {c['full']}: placements batch by batch, median salaries, "
                                       f"students, teachers, research and spending, as reported to NIRF.")

    @staticmethod
    def tabs(has, faq=None):
        """[(id, label)] for the tab bar on a college page: only the tabs that have something in them."""
        out = [(k, v) for k, v in TABS.items() if has.get(k)]
        if faq:
            out.append(("questions", "Questions"))
        return out

    @staticmethod
    def series(points, kind, label, explain, color=ch.BLUE):
        """A chart block: the chart, one sentence saying what it shows, and the same numbers as a table."""
        unit = ch.money_unit([v for _, v, _ in points]) if kind == "money" else None
        svg = ch.columns(points, kind, label, color, unit)
        if not svg:
            return None
        if unit:
            label = f"{label} (₹ {unit})"
        rows = [(x, ch.full(v, kind) if v is not None else wide_text(note, kind), note.split("|")[0])
                for x, v, note in points]
        rows, notes = footnote(rows)
        return dict(title=label, explain=explain, svg=svg, cols=["Year", "Figure", "Reported in"], rows=rows,
                    notes=notes)

    @staticmethod
    def said(m, k, f, kind):
        """'Reported in' text for one period of a merged series: the filing charted, then what earlier filings
        gave for the same period where it differs ("NIRF 2022; NIRF 2021 said 72"). For spending (a dict of parts)
        each differing part is named; a year whose parts are all the same gets no clause."""
        out = f"NIRF {f['year']}"
        for y, old in (getattr(m, "said", None) or {}).get(k, []):
            if not isinstance(old, dict):
                out += f"; NIRF {y} said {as_said(old, m[k][0], kind)}"
                continue
            kept = m[k][0]
            if "_wide" in kept:
                continue                # the year is not charted, and its row says why
            if "_wide" in old:          # a sum there may be missing an item: its parts cannot be compared
                out += f"; NIRF {y}'s digits and words for this year did not match"
                continue
            parts = [f"{name} {as_said(old[name], kept.get(name), 'money')}" if name in old else f"nothing for {name}"
                     for name in dict.fromkeys([*kept, *old])
                     if name not in old or name not in kept or abs(old[name] - kept[name]) >= 1]
            if parts:
                out += f"; NIRF {y} said " + ", ".join(parts)
        return out

    def points(self, m, kind):
        return [(k, v, self.said(m, k, f, kind)) for k, (v, f) in m.items()]

    def with_wide(self, m, wide, kind):
        """Points for a chart: merged values, plus the periods whose only figure was held back because its digits
        and words disagree (shown in the table, never drawn)."""
        pts = {k: (v, self.said(m, k, f, kind)) for k, (v, f) in m.items()}
        for k, ((digits, words, wv), f) in wide.items():
            if k not in pts:
                pts[k] = (None, f"NIRF {f['year']}|{digits}|{wv if wv is not None else ''}|{words}")
            elif f["year"] > m[k][1]["year"]:     # an older filing's figure is charted: say what the newer one gave
                v, note = pts[k]
                said = f'{ch.full(float(wv), kind)} in words' if wv is not None else f'"{words}" in words'
                pts[k] = (v, f"{note}; NIRF {f['year']} gave {ch.full(float(digits), kind)} in digits but {said}, "
                             "so its figure is not charted")
        return [(k, v, note) for k, (v, note) in sorted(pts.items())]

    def college_charts(self, fs, progs):
        """Year-by-year charts for one college in one category, drawing on every filing it made."""
        out = dict(progs={}, blocks=[])
        by_year = sorted(fs, key=lambda f: f["year"])
        src = lambda f: f"NIRF {f['year']}"                                     # noqa: E731
        for p in progs:
            bs = p["batches"]
            rows = []
            for b in reversed(bs):
                bar, over = ch.outcome_bar(b)
                if bar:
                    rows.append(dict(b=b, bar=bar, over=over, joined=ch.joined_bar(b)))
            med = [(b.get("grad_year") or b["entry"], b["median"] if isinstance(b.get("median"), (int, float))
                    and b["median"] > 0 else None,
                    src(b["filing"]) + ("|{}|{}|{}".format(b["median_wide"][0], b["median_wide"][2] or "",
                                                         b["median_wide"][1]) if b.get("median_wide") else
                                        ("|held:₹0 as filed: " + ("no one from this batch was placed" if b.get("placed") == 0
                                                                  else "not charted")
                                         if b.get("median") == 0 else "")))
                   for b in bs]
            names, colors = map(list, zip(*ch.OUTCOMES))
            out["progs"][p["key"]] = dict(
                outcomes=rows, legend=ch.legend(names, colors),
                legend_joined=ch.legend(names + [ch.LATE[0]], colors + [ch.LATE[1]]),
                median=self.series(med, "money", f"Median salary, {p['name']} graduates",
                                   "The middle yearly salary of placed graduates, by the year the batch graduated. "
                                   "NIRF does not ask colleges for the average (mean) salary."),
                intake=self.series(self.points(d.merge_periods(fs, lambda f, pk=p["key"]: d.intake(f, pk)), "num"),
                                   "num",
                                   f"Seats approved, {p['name']}",
                                   "First-year seats approved each year for these programmes."))
        blocks = out["blocks"]

        def add(group, block):
            if block:
                blocks.append((group, block))

        tot = [(str(f["year"]), f["_tot"].get("total"), src(f)) for f in by_year]
        add("Students", self.series(tot, "num", "Students on campus",
                                    "All students in all programmes, as given in each year's filing."))
        women = [(str(f["year"]), f["_tot"].get("women_pct"), src(f)) for f in by_year]
        add("Students", self.series(women, "pct", "Share of women students",
                                    "Women ÷ (women + men) × 100, counting the programmes that give both, in each year's filing.", ch.NAVY))
        other = [(str(f["year"]), f["_tot"].get("other_state_pct"), src(f)) for f in by_year]
        add("Students", self.series(other, "pct", "Students from other states",
                                    "Students from other states ÷ students whose home state was given × 100.", ch.NAVY))
        fac = [(str(f["year"]), f["_faculty"], src(f)) for f in by_year]
        add("Teachers", self.series(fac, "num", "Faculty members",
                                    "Number of teachers the college listed in each year's filing."))
        spf = [(str(f["year"]), f["_tot"]["total"] / f["_faculty"] if f["_faculty"] and f["_tot"].get("total")
                else None, src(f)) for f in by_year]
        add("Teachers", self.series(spf, "ratio", "Students per teacher",
                                    "All students ÷ faculty members. Lower means more teachers for each student."))
        m = d.merge_periods(fs, lambda f: f["_phd_grad"])
        block = self.series(self.points(m, "num"), "num", "Ph.D degrees awarded",
                            "Full-time and part-time Ph.D graduates each year.")
        if block and fs[0]["category"] == "Medical" and min(filing_years(m)) < 2023:
            block["caution"] = PHD_CAUTION
        add("Research", block)
        m = d.merge_periods(fs, lambda f: f["_research"])
        add("Research", self.series(self.with_wide(m, d.merge_periods(fs, lambda f: f["_research_wide"]), "money"), "money",
                                    "Research funding received",
                                    "Money received for sponsored research projects each financial year."))
        m = d.merge_periods(fs, lambda f: f["_consult"])
        add("Research", self.series(self.with_wide(m, d.merge_periods(fs, lambda f: f["_consult_wide"]), "money"), "money",
                                    "Consultancy earnings",
                                    "Money received for consultancy work each financial year."))
        for kind, title, explain in [
                ("operational", "Yearly running costs",
                 "Money spent each financial year on salaries, upkeep, and seminars."),
                ("capital", "Spending on facilities",
                 "Money spent each financial year on the library, lab equipment and other facilities "
                 "(not land or buildings).")]:
            m = d.merge_periods(fs, lambda f, k=kind: d.spending(f, k))
            if len(m) >= 2:
                names = list(dict.fromkeys(n for _, n in d.SPEND[kind]))
                names = [n for n in names if any(n in v for v, _ in m.values())]
                xs = list(m)
                rows = [[None if "_wide" in m[x][0] else m[x][0].get(n) for n in names] for x in xs]
                unit = ch.money_unit([sum(v for v in r if v) for r in rows])
                svg = ch.stacked_columns(xs, names, rows, "money", title, unit)
                title = f"{title} (₹ {unit})"
                if svg:
                    trows = [(x, *[ch.full(v, "money") if v is not None else "–" for v in r],
                              self.said(m, x, m[x][1], "money") + ("; one part's digits and words do not match, so this year is not "
                                              "charted (see the filing)" if "_wide" in m[x][0] else ""))
                             for x, r in zip(xs, rows)]
                    trows, notes = footnote(trows)
                    years = filing_years(m)
                    mixed = "Upkeep of buildings and labs" in names and min(years) < 2021 <= max(years)
                    blocks.append(("Spending", dict(title=title, explain=explain, svg=svg,
                                                    cols=["Year", *names, "Reported in"], rows=trows, notes=notes,
                                                    caution=UPKEEP_CAUTION if mixed else None)))

        def yearly_part(group, key, sub, kind, title, explain, color=ch.BLUE):
            m = d.merge_periods(fs, lambda f: {y: v.get(sub) for y, v in f[key].items()})
            add(group, self.series(self.points(m, kind), kind, title, explain, color))

        yearly_part("Hospital", "_hosp", "beds", "num", "Hospital beds", "Number of beds in the hospital, by calendar year.")
        m = d.merge_periods(fs, lambda f: {y: v.get("opd") for y, v in f["_hosp"].items()})
        held = d.merge_periods(fs, lambda f: {y: v.get("opd_held") for y, v in f["_hosp"].items()})
        pts = {k: (v, self.said(m, k, f, "num")) for k, (v, f) in m.items()}
        for k, ((v, times), f) in held.items():
            pts.setdefault(k, (None, f"{src(f)}|held:{d.indian(v)} as filed: about {times} times this college's "
                                     f"figures for other years, while NIRF asks for the average per day; not charted"))
        add("Hospital", self.series([(k, v, note) for k, (v, note) in sorted(pts.items())], "num",
                                    "Average OPD attendance",
                                    "Average out-patient (OPD) attendance per day, as reported for each calendar year."))
        m = d.merge_periods(fs, lambda f: {y: d.pct(v["occupied"], v["beds"]) for y, v in f["_hosp"].items()
                                           if v.get("beds") and v.get("occupied") is not None})
        add("Hospital", self.series(self.points(m, "pct"), "pct", "Hospital beds occupied",
                                    "Average beds occupied per day ÷ number of beds × 100.", ch.NAVY))
        yearly_part("Hospital", "_medgrad", "pg", "num", "MD/MS/DNB graduates",
                    "Students graduating from MD, MS and DNB programmes each year.")
        yearly_part("Hospital", "_medgrad", "ss", "num", "DM/MCh graduates",
                    "Students graduating from super-speciality (DM/MCh) programmes each year.")
        yearly_part("Innovation", "_innov", "published", "num", "Patents published", "Patents published each calendar year.")
        yearly_part("Innovation", "_innov", "granted", "num", "Patents granted", "Patents granted each calendar year.")
        yearly_part("Innovation", "_innov", "commercialised", "num", "Patents commercialised or transferred",
                    "From the 'Patents Commercialized & Technology Transferred' table. NIRF's form labels this row "
                    "'No. of Patents Published'.")
        yearly_part("Innovation", "_innov", "inc_units", "num", "Incubation units", "Number of incubation units each year.")
        yearly_part("Innovation", "_innov", "inc_spend", "money", "Spending on incubation",
                    "Money spent on incubation activities each year.")
        yearly_part("Innovation", "_innov", "inc_income", "money", "Income from incubation",
                    "Money the institution earned through incubation activities each year.")
        yearly_part("Sustainability", "_sdg", "trees", "num", "Trees on campus", "Total number of trees on campus.")
        yearly_part("Sustainability", "_sdg", "energy_made", "num", "Energy generated on campus (kW)",
                    "Energy generated on campus, including solar, as reported (kW).")
        yearly_part("Sustainability", "_sdg", "energy_used", "num", "Energy used (kW)",
                    "Energy used, based on the electricity bill, as reported (kW).")
        yearly_part("Sustainability", "_sdg", "waste", "num", "Waste generated (kg)", "Total waste generated on campus.")
        yearly_part("Sustainability", "_sdg", "recycled", "num", "Waste recycled or reused (kg)",
                    "Total waste recycled and reused.")
        urls = {f["year"]: f["url"] for f in fs}
        for block in [b for _, b in blocks] + [p[k] for p in out["progs"].values() for k in ("median", "intake") if p[k]]:
            block["filing_urls"] = urls
        return out

    def college_crumbs(self, c):
        crumbs = [("Home", "/")]
        if c["state"]:
            crumbs.append((c["state"], f"/colleges/?state={d.slugify(c['state'])}"))
        return crumbs + [(c["name"], c["url"])]

    def filing_page(self, f):
        c = f["college"]
        cat = d.CATEGORIES[f["category"]][1]
        crumbs = self.college_crumbs(c) + [(f"{cat} {f['year']}", f["url"])]
        others = [x for x in c["filings"] if x is not f]
        self.write(f["url"], "filing.html", group="filings", f=f, c=c, cat=cat, tables=d.tables(f),
                   lists=d.list_tables(f), crumbs=crumbs, others=others, ld=[self.crumbs_ld(crumbs)],
                   title=f"{c['full']}: NIRF {f['year']} {cat} data, every table",
                   description=f"Everything {c['name']} reported to NIRF in its {f['year']} {cat} filing: "
                               f"intake, students, placements, salaries, Ph.D, spending and research, "
                               f"with a link to the original PDF.")

    def write_json(self, c):
        """Small file per college for the compare page."""
        out = dict(name=c["name"], city=c["city"], state=c["state"], url=c["url"], cats={})
        for cat in c["cats"]:
            f = next(x for x in c["filings"] if x["category"] == cat)
            m = {}
            new = compare_metrics(f) + f["_context_metrics"]
            for key, label, kind, value, detail in new:          # rank first
                if key.startswith("nirf-"):
                    m[key] = [label, kind, value, detail]
            for key, label, kind, _, get in self.all_metrics(f):
                v = get(f["_pl"])
                m[key] = [label, kind, v[0] if v else None, v[1] if v else ""]
            for key, label, kind, value, detail in new:
                m.setdefault(key, [label, kind, value, detail])
            for r in f["_context"]["peers"]:        # where each figure sits, said under the figure itself
                if r["key"] in m:
                    share = "all" if r["pct"] == 100 else f"{r['pct']}% of"
                    pos = f"higher than {share} {r['others']} others"
                    m[r["key"]][3] = f"{m[r['key']][3]}; {pos}" if m[r["key"]][3] else pos
            out["cats"][cat] = dict(name=d.CATEGORIES[cat][1], year=f["year"], url=f["url"], metrics=m)
        p = DIST / "data" / "college" / f"{c['slug']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    def all_metrics(self, f):
        """(key, label, kind, formula, getter(f)) for every metric that applies to filing f."""
        out = []
        for prog in f["_pl"]:
            for key, label, kind, formula, get in program_metrics(prog):
                out.append((key, label, kind, formula, lambda _pl, get=get: get(_pl)))
        for key, label, kind, formula, get in general_metrics():
            out.append((key, label, kind, formula, lambda _pl, get=get, f=f: get(f)))
        return out

    def lists(self):
        """Category pages, category-year lists and metric lists."""
        by_cy = defaultdict(list)
        for f in self.filings.values():
            by_cy[(f["category"], f["year"])].append(f)
        cat_years = defaultdict(list)
        for (cat, year), fs in sorted(by_cy.items()):
            cat_years[cat].append(year)
            slug, name, about = d.CATEGORIES[cat]
            # metrics with enough colleges
            metrics = {}
            for f in fs:
                for key, label, kind, formula, get in self.all_metrics(f):
                    v = get(f["_pl"])
                    if v and v[0] is not None:
                        metrics.setdefault(key, dict(key=key, label=label, kind=kind, formula=formula, rows=[]))
                        metrics[key]["rows"].append((v[0], v[1], f))
            metrics = {k: m for k, m in metrics.items() if len(m["rows"]) >= MIN_COLLEGES_FOR_LIST}
            # the programme most colleges report: its median salary and placement go in the main list
            main = Counter(p for f in fs for p in f["_pl"]).most_common(1)
            main = main[0][0] if main else None
            rows = []
            for f in sorted(fs, key=lambda f: f["college"]["name"]):
                b = latest_batch(f["_pl"].get(main, []), ["graduated"]) if main else None
                rows.append(dict(f=f, b=b))
            base = f"/{slug}/{year}/"
            crumbs = [("Home", "/"), (name, f"/{slug}/"), (str(year), base)]
            mlist = sorted(metrics.values(), key=lambda m: (0 if m["key"].rsplit("-", 1)[-1] == main else 1,
                                                            m["label"]))
            if not self.only:
                self.write(base, "category_year.html", group="lists", cat=cat, name=name, about=about, year=year,
                           rows=rows, main=main, metrics=mlist, crumbs=crumbs, ld=[self.crumbs_ld(crumbs)],
                           years=[y for (c2, y) in by_cy if c2 == cat],
                           title=f"NIRF {year} {name}: all {len(fs)} colleges' placements and data",
                           description=f"The {len(fs)} institutions in the NIRF {year} {name} list, with the "
                                       f"placements, salaries and other figures each one reported.")
                for m in mlist:
                    rev = m["kind"] != "ratio"   # students per faculty: lowest first
                    m["rows"].sort(key=lambda r: r[0], reverse=rev)
                    mc = crumbs + [(m["label"], f"{base}{m['key']}/")]
                    caution = PHD_LIST_CAUTION if (cat, m["key"]) == ("Medical", "phd-graduates") and year < 2023 else None
                    self.write(f"{base}{m['key']}/", "metric.html", caution=caution, group="lists", cat=cat, name=name, year=year,
                               m=m, crumbs=mc, ld=[self.crumbs_ld(mc)], others=mlist,
                               title=f"{m['label']}: NIRF {year} {name}, as reported by each college",
                               description=f"{m['label']} for all {len(m['rows'])} {name} institutions in NIRF "
                                           f"{year}, from highest to lowest, as each college reported it. "
                                           f"{m['formula']}.")
        if self.only:
            return
        for cat, years in cat_years.items():
            slug, name, about = d.CATEGORIES[cat]
            crumbs = [("Home", "/"), (name, f"/{slug}/")]
            latest = max(years)
            self.write(f"/{slug}/", "category.html", group="lists", cat=cat, name=name, about=about,
                       years=sorted(years, reverse=True), crumbs=crumbs, ld=[self.crumbs_ld(crumbs)],
                       count={y: len(by_cy[(cat, y)]) for y in years},
                       title=f"NIRF {name} data for every year, {min(years)}–{latest}",
                       description=f"Every institution in NIRF's {name} lists from {min(years)} to {latest}, "
                                   f"with the figures each reported: {about}.")
        self.cat_years = cat_years

    def static_pages(self):
        if self.only:
            return
        cats = [(c, d.CATEGORIES[c], max(self.cat_years[c])) for c in d.CATEGORY_ORDER if c in self.cat_years]
        n_values = sum(self.verified.values()) - self.verified.get("no value", 0)
        year_range = f"{self.years[0]}–{self.years[-1]}"
        ld = [{"@context": "https://schema.org", "@type": "WebSite", "name": SITE_NAME, "url": SITE + "/"},
              {"@context": "https://schema.org", "@type": "Dataset", "name": f"NIRF institutional data, {year_range}",
               "description": "Every figure Indian institutions reported to NIRF in their 'Data Submitted by "
                              f"Institution' filings, {year_range}, checked against the original PDFs.",
               "url": SITE + "/download/", "license": "https://opendatacommons.org/licenses/odbl/1-0/",
               "creator": {"@type": "Organization", "name": SITE_NAME},
               "temporalCoverage": f"{self.years[0]}/{self.years[-1]}", "spatialCoverage": "India",
               "dateModified": self.data_date}]
        common = dict(verified=self.verified, cats=cats, n_colleges=len(self.colleges), n_filings=len(self.filings),
                      n_values=n_values, n_figures=getattr(self, "n_figures", 0), years=self.years, states=self.dir_index,
                      n_all=sum(i[2] for i in self.dir_index))
        self.write("/", "home.html", ld=ld, title=f"{SITE_NAME}: placements and data of Indian colleges, from NIRF",
                   description="Browse Indian colleges by NIRF category or state. Explore placements, median salaries, "
                               f"students and research reported by {len(self.colleges)} institutions, "
                               f"{self.years[0]}–{self.years[-1]}.", **common)
        az = sorted(self.colleges.values(), key=lambda c: c["name"].lower())
        crumbs = [("Home", "/"), ("Search", "/colleges/")]
        self.write("/colleges/", "colleges.html", group="lists", cs=az, states=self.dir_index, types=self.type_names,
                   nirf_type=self.nirf_type, n_all=self.n_everyone,
                   subjects=[(d.CATEGORIES[c][0], d.CATEGORIES[c][1]) for c in d.CATEGORY_ORDER if c in self.cat_years],
                   college_subjects={c["slug"]: [d.CATEGORIES[k][0] for k in c["cats"]] for c in az}, crumbs=crumbs, ld=[self.crumbs_ld(crumbs)],
                   title="Search and filter institutions", description=f"Search all {self.n_everyone} institutions in India, or the {len(az)} with NIRF data, by name, city, state or type.")
        for path, tpl, title, desc in [
            ("/how-to-read/", "how_to_read.html", "Help: a guide to this site",
             "How to find, compare and understand institutions and their NIRF and AISHE data."),
            ("/methodology/", "methodology.html", "How this data was collected and checked",
             "Where the data comes from and how every figure was checked twice against the original NIRF PDFs."),
            ("/about/", "about.html", "About this site", "Who made this site and why."),
            ("/compare/", "compare.html", "Compare colleges", "Compare up to four colleges side by side."),
        ]:
            crumbs = [("Home", "/"), (title, path)]
            self.write(path, tpl, group="pages", crumbs=crumbs, ld=[self.crumbs_ld(crumbs)], title=title,
                       description=desc, **common)
        self.download_page(common)
        self.map_page(common)
        self.rank_page()
        self.write("/404.html", "404.html", group=None, title="Page not found", description="", **common)

    def download_page(self, common):
        files = [
            ("nirf.sqlite.gz", "Full SQLite database"),
            ("long.csv.gz", "Reported figures (CSV)"),
            ("lists.csv.gz", "Reported lists (CSV)"),
            ("fields.csv", "Field definitions (CSV)"),
            ("submissions.csv", "Filing index (CSV)"),
        ]
        spreadsheets = [(f"wide_{year}.csv", str(year)) for year in self.years]
        output = DIST / "download"
        output.mkdir(exist_ok=True)
        for filename, _ in files + spreadsheets:
            shutil.copyfile(d.DATA / "dataset" / filename, output / filename)
        for filename in ("institutions.csv", "manifest.csv"):
            shutil.copyfile(d.DATA / filename, output / filename)
        shutil.copyfile(d.ROOT / "LICENSE-DATA-ODbL.txt", output / "LICENSE-DATA-ODbL.txt")
        title = "Download the data"
        crumbs = [("Home", "/"), (title, "/download/")]
        self.write("/download/", "download.html", title=title, crumbs=crumbs, ld=[self.crumbs_ld(crumbs)],
                   description="Download the full NIRF dataset as CSV or SQLite.", files=files,
                   spreadsheets=spreadsheets, **common)

    def rank_page(self):
        fallback_metrics = [
            ("Engineering", "median-salary-ug4", "Four-year engineering graduate salaries"),
            ("Management", "students-per-faculty", "Management students per teacher"),
            ("Medical", "hospital-beds", "Medical college hospital beds"),
            ("Innovation", "patents-granted", "Patents granted in Innovation"),
            ("Engineering", "women", "Share of women students in Engineering"),
            ("University", "research-funding", "University research funding"),
            ("Engineering", "phd-graduates", "Engineering Ph.D graduates"),
        ]
        fallbacks = []
        for cat, figure, label in fallback_metrics:
            for year in sorted(self.cat_years.get(cat, []), reverse=True):
                url = f"/{d.CATEGORIES[cat][0]}/{year}/{figure}/"
                if (DIST / url.lstrip("/") / "index.html").is_file():
                    fallbacks.append((label, url))
                    break
        crumbs = [("Home", "/"), ("Rank", "/rank/")]
        self.write("/rank/", "rank.html", title="Rank colleges by any figure", crumbs=crumbs,
                   ld=[self.crumbs_ld(crumbs)], rank_data=self.rank_data, fallbacks=fallbacks,
                   description="Sort colleges by the figures they reported to NIRF and open the source for each number.")

    def directory_slugs(self):
        slugs = {}
        for key, r in self.insts.items():
            page = self.colleges.get(self.groups.get(key, key))
            if r.get("aishe_code") and page:
                slugs[r["aishe_code"]] = page["slug"]
        return slugs

    def map_features(self):
        features, n = [], Counter()

        def point(props, coordinates):
            n[props["p"]] += props.get("w", 1)
            features.append({"type": "Feature", "properties": props,
                             "geometry": {"type": "Point", "coordinates": coordinates}})

        def college_point(c, state, district, precision, coordinates):
            point(dict(n=c["name"], c=c["city"], s=state, d=district, u=c["url"], p=precision,
                       k=",".join(d.CATEGORIES[cat][0] for cat in c["cats"])), coordinates)

        placed = set()
        for c in sorted(self.colleges.values(), key=lambda c: c["name"].lower()):
            if pin := c["pin"]:
                placed.add(c["slug"])
                college_point(c, c["state"], pin["district"] or c["inst"].get("district", ""),
                              pin["precision"], [pin["lon"], pin["lat"]])
        if not self.only:
            lookup = districts.load_lookup()
            slug_of = self.directory_slugs()
            by_slug = {c["slug"]: c for c in self.colleges.values()}
            groups, missing = Counter(), 0
            for r in districts.read_rows(d.DATA / "aishe_directory.csv"):
                slug = slug_of.get(r["aishe_code"])
                if slug in placed:
                    continue
                state, district = r["state"], r["district"]
                if not (centre := lookup.get(districts.district_key(state, district))):
                    missing += 1
                elif slug:
                    college_point(by_slug[slug], state, district, "district", centre)
                    placed.add(slug)
                else:
                    groups[state, district] += 1
            if missing:
                print(f"Map: {missing:,} institutions have no district location in the API or cache.")
            for (state, district), count in sorted(groups.items()):
                point(dict(s=state, d=district, p="district", w=count, k=""),
                      lookup[districts.district_key(state, district)])
        return features, n

    def map_page(self, common):
        features, n = self.map_features()
        (DIST / "data").mkdir(exist_ok=True)
        payload = json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False, separators=(",", ":"))
        (DIST / "data" / "map.geojson").write_text(payload, encoding="utf-8")
        crumbs = [("Home", "/"), ("Map", "/map/")]
        self.write("/map/", "map.html", group="pages", crumbs=crumbs, ld=[self.crumbs_ld(crumbs)],
                   title="Map of colleges", n_points=n.total(), n=n,
                   map_data=f"/data/map.geojson?v={hashlib.sha256(payload.encode()).hexdigest()[:8]}",
                   search_data=getattr(self, "directory_search_data", ""),
                   description=f"Explore {d.indian(n.total())} Indian colleges, universities and standalone institutions on a map.",
                   **common)

    def search_files(self):
        idx = [[c["name"], c["city"], c["state"], c["url"], c["slug"]]
               for c in sorted(self.colleges.values(), key=lambda c: c["name"].lower())]
        (DIST / "data").mkdir(exist_ok=True)
        (DIST / "data" / "colleges.json").write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")),
                                                     encoding="utf-8")
        if self.only:
            return
        (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nDisallow: /compare/?\n\n"
                                         f"Sitemap: {SITE}/sitemap.xml\n", encoding="utf-8")
        lines = [f"# {SITE_NAME}", "",
                 f"> {TAGLINE}. Figures that {len(self.colleges)} Indian colleges and universities reported to NIRF "
                 f"(National Institutional Ranking Framework, Ministry of Education) in {self.years[0]}–"
                 f"{self.years[-1]}: placements, median salaries, students, Ph.D, spending and research. Every "
                 "figure was read from the college's own NIRF PDF and checked a second, independent way.", "",
                 "Figures are as reported by each college; they are not audited. Placement figures are per batch: "
                 "a batch is the students who joined in one year.", "",
                 "## Key pages", "",
                 f"- [All colleges A–Z]({SITE}/colleges/)",
                 f"- [Map of colleges]({SITE}/map/)",
                 f"- [How to read the figures]({SITE}/how-to-read/)",
                 f"- [How the data was checked]({SITE}/methodology/)",
                 f"- [Download the full dataset]({SITE}/download/)", "", "## Categories", ""]
        for c in d.CATEGORY_ORDER:
            if c in self.cat_years:
                slug, name, about = d.CATEGORIES[c]
                lines.append(f"- [{name}]({SITE}/{slug}/): {about}")
        (DIST / "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (DIST / "_headers").write_text("/static/*\n  Cache-Control: public, max-age=604800\n"
                                       "/data/college/*\n  Cache-Control: public, max-age=86400\n"
                                       "/data/colleges.json\n  Cache-Control: public, max-age=86400\n"
                                       "/data/search.json\n  Cache-Control: public, max-age=86400\n"
                                       "/data/directory/*\n  Cache-Control: public, max-age=86400\n"
                                       "/data/map.geojson\n  Cache-Control: public, max-age=86400\n"
                                       "/data/rank/*\n  Cache-Control: public, max-age=31536000, immutable\n",
                                       encoding="utf-8")

    def directory_files(self):
        """data/directory/<state>.json: every institution in the AISHE directory, one file per state. Rows AISHE and
        NIRF both list carry the slug of their NIRF college page (the last column), so the Directory can link to it."""
        if self.only:
            return
        slug_of = self.directory_slugs()
        by_state, parents, state_of = defaultdict(list), {}, {}
        university_codes = {c["inst"].get("aishe_code") for c in self.colleges.values()
                            if c["inst"].get("aishe_kind") == "university"}
        with (d.DATA / "aishe_directory.csv").open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r["parent_aishe_code"]:
                    parents[r["parent_aishe_code"]] = r["parent_name"]
                by_state[r["state"]].append(r)
                state_of[r["aishe_code"]] = r["state"]
        # NIRF colleges with no AISHE code have no AISHE row. They go in their state's list too, so the list of every
        # institution always includes every NIRF college (district left blank: it is AISHE's field, and they have none).
        listed = set(slug_of.values())
        for c in self.colleges.values():
            if c["slug"] not in listed and c["state"] in by_state:
                by_state[c["state"]].append({f: "" for f in DIRECTORY_FIELDS} | {
                    "aishe_name": c["name"], "state": c["state"], "_slug": c["slug"]})
        for rows in by_state.values():
            rows.sort(key=lambda r: (r["district"].lower(), r["aishe_name"].lower(), r["aishe_code"]))
        # A few colleges are affiliated to a university in another state. They are listed in the university's own
        # state file, under "elsewhere", so its page can show every affiliated college.
        elsewhere = defaultdict(lambda: defaultdict(list))
        for state, rows in by_state.items():
            for r in rows:
                home = state_of.get(r["parent_aishe_code"])
                if home and home != state:
                    elsewhere[home][r["parent_aishe_code"]].append(r)
        out = DIST / "data" / "directory"
        out.mkdir(parents=True, exist_ok=True)
        fields = DIRECTORY_FIELDS
        index, linked = [], 0
        name_of = {c["slug"]: c["name"] for c in self.colleges.values()}
        everyone = dict(states=[], slugs=[], types=[], rows=[])          # data/search.json: every institution, for the one search
        type_no, self.nirf_type = {}, {}
        for state, rows in sorted(by_state.items()):
            slug = d.slugify(state)
            everyone["states"].append(state)
            everyone["slugs"].append(slug)
            body = [[r[f] for f in fields] + [r.get("_slug") or slug_of.get(r["aishe_code"], "")] for r in rows]
            n_linked = sum(1 for b in body if b[-1])
            linked += n_linked
            for r, b in zip(rows, body):    # [name, district, state no., code, NIRF page, NIRF's own name if different, type no.]
                nirf_name = name_of.get(b[-1], "")
                t = r["type"].strip()
                if t not in type_no:
                    type_no[t] = len(everyone["types"])
                    everyone["types"].append(t)
                if b[-1]:
                    self.nirf_type[b[-1]] = type_no[t]
                everyone["rows"].append([r["aishe_name"], r["district"], len(everyone["states"]) - 1, r["aishe_code"], b[-1],
                                         nirf_name if nirf_name != r["aishe_name"] else "", type_no[t]])
            used = {r["parent_aishe_code"] for r in rows if r["parent_aishe_code"]}
            doc = dict(state=state, fields=fields + ["nirf_slug"], rows=body,
                       parents={k: parents[k] for k in sorted(used)},
                       parent_urls={k: (f"/college/{slug_of[k]}/#affiliated-colleges" if k in slug_of and k in university_codes else
                                        f"/directory/view/?s={d.slugify(state_of[k])}&c={k}")
                                    for k in sorted(used) if k in state_of},
                       elsewhere={u: [[r[f] for f in fields] + [slug_of.get(r["aishe_code"], ""), d.slugify(r["state"])]
                                      for r in kids] for u, kids in sorted(elsewhere[state].items())})
            (out / f"{slug}.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                                              encoding="utf-8")
            index.append([state, slug, len(rows), n_linked])
        order = sorted(range(len(everyone["types"])), key=lambda i: everyone["types"][i].lower())   # types A-Z; blank stays "Not listed"
        new = {old: i for i, old in enumerate(order)}
        everyone["types"] = [everyone["types"][i] for i in order]
        for row in everyone["rows"]:
            row[6] = new[row[6]]
        self.nirf_type = {k: new[v] for k, v in self.nirf_type.items()}
        self.type_names = everyone["types"]
        payload = json.dumps(everyone, ensure_ascii=False, separators=(",", ":"))
        (out.parent / "search.json").write_text(payload, encoding="utf-8")
        self.directory_search_data = f"/data/search.json?v={hashlib.sha256(payload.encode()).hexdigest()[:8]}"
        (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"directory: {sum(i[2] for i in index)} institutions in {len(index)} states, {linked} with a NIRF page")
        self.dir_index = index
        self.n_everyone = sum(i[2] for i in index)
        self.directory_pages(index)

    def directory_pages(self, index):
        """/directory/view/: one entry, filled in by script from its state's file. Not in the sitemap, marked noindex.
        The lists of institutions are on the search page."""
        crumbs = [("Home", "/"), ("Search", "/colleges/")]
        self.write("/directory/view/", "directory_view.html", group=None, crumbs=crumbs,
                   title="Directory entry", description="One institution from the AISHE directory.")

    def sitemaps(self):
        if self.only:
            return
        parts = []
        for group, paths in self.urls.items():
            for i in range(0, len(paths), 40000):
                name = f"sitemap-{group}-{i // 40000 + 1}.xml"
                body = "".join(f"<url><loc>{SITE}{p}</loc><lastmod>{self.data_date}</lastmod></url>\n"
                               for p in paths[i:i + 40000])
                (DIST / name).write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                                         '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                         f"{body}</urlset>\n", encoding="utf-8")
                parts.append(name)
        body = "".join(f"<sitemap><loc>{SITE}/{n}</loc><lastmod>{self.data_date}</lastmod></sitemap>\n" for n in parts)
        (DIST / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                                          '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                          f"{body}</sitemapindex>\n", encoding="utf-8")


def main():
    global DIST
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="build only colleges whose name contains this text (quick preview)")
    args = ap.parse_args()
    if args.only:
        DIST = HERE / "dist-preview"
    t = time.time()
    Site(args.only).build()
    if d.UNMATCHED:
        print(f"WARNING: {sum(d.UNMATCHED.values())} spending values with an item label no rule in data.SPEND "
              f"matches (left out of charts):")
        for (kind, item), n in d.UNMATCHED.most_common():
            print(f"  {n:6}  {kind}: {item[:110]}")
    print(f"done in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
