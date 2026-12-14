"""Headline figures shared by the college pages, comparisons and ranking export."""

import data as d


def latest_batch(batches, need):
    """The most recent batch (by entry year) that has every key in `need` as a number."""
    for b in reversed(batches):
        if all(isinstance(b.get(k), (int, float)) for k in need):
            return b
    return None


def program_metrics(prog, *, with_period=False):
    name = d.program_name(prog)

    def result(batch, value, detail):
        return (value, detail, batch["entry"]) if with_period else (value, detail)

    return [
        (f"median-salary-{prog}", f"Median salary, {name}", "money",
         "Median yearly salary of placed graduates, most recent batch",
         lambda pl: (b := latest_batch(pl.get(prog, []), ["median", "placed"])) and b["placed"] > 0
         and result(b, b["median"], f"batch graduating {b['grad_year']}")),
        (f"placed-{prog}", f"Students placed, {name}", "pct",
         "Students placed ÷ students who graduated on time × 100, most recent batch",
         lambda pl: (b := latest_batch(pl.get(prog, []), ["placed", "graduated"])) and b["graduated"] > 0
         and result(b, d.pct(b["placed"], b["graduated"]),
                    f"{d.indian(b['placed'])} of {d.indian(b['graduated'])}, batch graduating {b['grad_year']}")),
        (f"higher-studies-{prog}", f"Went on to higher studies, {name}", "pct",
         "Students selected for higher studies ÷ students who graduated on time × 100, most recent batch",
         lambda pl: (b := latest_batch(pl.get(prog, []), ["higher", "graduated"])) and b["graduated"] > 0
         and result(b, d.pct(b["higher"], b["graduated"]),
                    f"{d.indian(b['higher'])} of {d.indian(b['graduated'])}, batch graduating {b['grad_year']}")),
    ]


def general_metrics():
    def students(f, k=None):
        t = f["_tot"]
        if not t.get("total"):
            return None
        if k is None:
            return t["total"], "all programmes"
        share, part, base = {"female": ("women_pct", "female", "gender_of"),
                             "outside_state": ("other_state_pct", "outside_state", "state_of")}[k]
        return (t[share], f"{d.indian(t[part])} of {d.indian(t[base])}") if share in t else None

    def faculty_ratio(f):
        fac, tot = f["_faculty"], f["_tot"].get("total")
        return (tot / fac, f"{d.indian(tot)} students, {d.indian(fac)} faculty") if fac and tot else None

    def last(key, sub):
        """(value, year) from the most recent year of f[key] that has `sub`."""
        def get(f):
            ys = [(y, v[sub]) for y, v in f[key].items() if v.get(sub) is not None]
            return (ys[-1][1], ys[-1][0]) if ys else None
        return get

    def occupancy(f):
        ys = [(y, v) for y, v in f["_hosp"].items() if v.get("beds") and v.get("occupied") is not None]
        if not ys:
            return None
        y, v = ys[-1]
        return d.pct(v["occupied"], v["beds"]), f"{d.indian(v['occupied'])} of {d.indian(v['beds'])} beds, {y}"

    def listed(i):
        def get(f):
            xs = f["_startups"]
            what = d.STARTUP_LISTS[i][1]
            n = next((n for w, n in xs if w == what), None)
            return (n, "as listed") if n is not None else None
        return get

    def recycled(f):
        """Share of waste recycled, latest year. More recycled than generated (3 of 30 SDG figures, e.g. 29,20,00,000
        kg recycled of 10,17,900 kg) cannot both be right: not ranked; the college page shows both as filed."""
        ys = [(y, v) for y, v in f["_sdg"].items() if v.get("waste") and v.get("recycled") is not None]
        if not ys or ys[-1][1]["recycled"] > ys[-1][1]["waste"]:
            return None
        return d.pct(ys[-1][1]["recycled"], ys[-1][1]["waste"]), ys[-1][0]

    def energy_share(f):
        ys = [(y, v) for y, v in f["_sdg"].items() if v.get("energy_used") and v.get("energy_made") is not None]
        return (d.pct(ys[-1][1]["energy_made"], ys[-1][1]["energy_used"]), ys[-1][0]) if ys else None

    def naac_cgpa(f):
        n = f["_naac"]
        return (n["cgpa"], f"valid {n['valid_from']} to {n['valid_upto']}") \
            if n and isinstance(n.get("cgpa"), (int, float)) and 0 < n["cgpa"] <= 4 else None

    def yearly(key):
        def get(f):
            y, v = d.latest(f[key])
            return (v, y) if v is not None else None
        return get

    return [
        ("students", "Students", "num", "Total students in all programmes", lambda f: students(f)),
        ("women", "Share of women students", "pct", "Women ÷ (women + men) × 100, over the programmes that report both",
         lambda f: students(f, "female")),
        ("from-other-states", "Students from other states", "pct",
         "Students from other states ÷ students whose home state was reported × 100", lambda f: students(f, "outside_state")),
        ("faculty", "Faculty members", "num", "Number of faculty members reported",
         lambda f: (f["_faculty"], "") if f["_faculty"] else None),
        ("students-per-faculty", "Students per faculty member", "ratio",
         "Total students ÷ faculty members (lower means more teachers per student)", faculty_ratio),
        ("phd-graduates", "Ph.D graduates in a year", "num", "Ph.D degrees awarded, most recent year reported",
         yearly("_phd_grad")),
        ("research-funding", "Research funding received", "money",
         "Money received for sponsored research projects, most recent year reported", yearly("_research")),
        ("consultancy", "Consultancy earnings", "money",
         "Money received for consultancy projects, most recent year reported", yearly("_consult")),
        # category-specific (only filings that report them get a value, so only those categories get the list)
        ("hospital-beds", "Hospital beds", "num", "Number of beds in the hospital, most recent calendar year reported",
         last("_hosp", "beds")),
        ("opd-attendance", "Average OPD attendance", "num",
         "Average out-patient (OPD) attendance, as reported for the most recent calendar year", last("_hosp", "opd")),
        ("beds-occupied", "Hospital beds occupied", "pct",
         "Average beds occupied per day ÷ number of beds × 100, most recent calendar year", occupancy),
        ("md-ms-dnb-graduates", "MD/MS/DNB graduates in a year", "num",
         "Students graduating from MD, MS and DNB programmes, most recent year reported", last("_medgrad", "pg")),
        ("dm-mch-graduates", "DM/MCh graduates in a year", "num",
         "Students graduating from super-speciality (DM/MCh) programmes, most recent year reported",
         last("_medgrad", "ss")),
        ("patents-published", "Patents published in a year", "num",
         "Patents published, most recent calendar year reported", last("_innov", "published")),
        ("patents-granted", "Patents granted in a year", "num",
         "Patents granted, most recent calendar year reported", last("_innov", "granted")),
        ("patents-commercialised", "Patents commercialised or transferred in a year", "num",
         "From the 'Patents Commercialized & Technology Transferred' table (its row is labelled 'No. of Patents "
         "Published' on NIRF's form), most recent calendar year reported", last("_innov", "commercialised")),
        ("incubation-units", "Incubation units", "num", "Number of incubation units, most recent year reported",
         last("_innov", "inc_units")),
        ("dpiit-startups", "Startups recognised by DPIIT / Startup India", "num",
         "Startups listed in the filing's DPIIT / Startup India table", listed(0)),
        ("vc-funded-startups", "Startups with venture-capital investment", "num",
         "Startups listed as having received venture-capital investment in the previous 3 years", listed(1)),
        ("trees-on-campus", "Trees on campus", "num", "Total number of trees on campus, most recent year reported",
         last("_sdg", "trees")),
        ("waste-recycled", "Waste recycled or reused", "pct",
         "Waste recycled and reused ÷ total waste generated × 100, most recent year reported. A college reporting "
         "more recycled than generated is left out (the two figures cannot both be right)", recycled),
        ("energy-made-on-campus", "Energy generated on campus", "pct",
         "Energy generated on campus (solar and others) ÷ energy used, per the electricity bill × 100, "
         "most recent year reported", energy_share),
        ("naac-cgpa", "NAAC grade (CGPA)", "grade",
         "The CGPA (out of 4) of the NAAC accreditation with the latest 'valid up to' date the college listed; "
         "older accreditations graded in percent are left out", naac_cgpa),
    ]


def rank_text(r):
    """'12', 'Rank Withdrawn*' as printed, or 'band 101-150'."""
    return r["rank"] if r["rank"] else f"band {r['band']}"


def compare_metrics(f):
    """Additional headline figures for a filing: (key, label, kind, value, detail)."""
    out = []
    r = f["_rank"]
    if r:
        out.append(("nirf-rank", "NIRF rank", "text", rank_text(r), ""))
        if r["score"] and r["rank"].isdigit():
            out.append(("nirf-score", "NIRF score (out of 100)", "text", r["score"], ""))
        out += [(f"nirf-{k}", f"NIRF {short}: {name} (out of 100)", "text", v, "")
                for k, short, name, v in r["params"]]
    for prog, batches in f["_pl"].items():
        name = d.program_name(prog)
        if (b := latest_batch(batches, ["ontime_pct"])):
            out.append((f"ontime-{prog}", f"Finished on time, {name}", "pct", b["ontime_pct"],
                        f"{d.indian(b['graduated'])} of {d.indian(b['joined'])} who joined in {b['entry']}"))
        if (b := latest_batch(batches, ["seats_pct"])):
            out.append((f"seats-{prog}", f"Seats filled, {name}", "pct", b["seats_pct"],
                        f"{d.indian(b['admitted'])} admitted, {d.indian(b['intake'])} approved seats, {b['entry']}"))
    s = f["_shares"]
    for key, label in (("econ", "Economically backward students"), ("social", "SC, ST and OBC students")):
        if key + "_pct" in s:
            out.append((f"{key}-students", label, "pct", s[key + "_pct"],
                        f"{d.indian(s[key])} of {d.indian(s[key + '_of'])}"))
    if "fee_pct" in s:
        out.append(("full-fee-reimbursement", "Full tuition fee reimbursed (economically backward and SC/ST/OBC "
                    "students)", "pct", s["fee_pct"], f"{d.indian(s['fee_full'])} of {d.indian(s['fee_of'])}"))
    sp = f["_spend_ps"]
    if sp:
        out.append(("spending-per-student", "Spending per student in a year", "money", sp["value"],
                    f"{sp['year']}; may include more than teaching"))
    if (v := f["_research_pt"]):
        out.append(("research-per-teacher", "Research money per teacher", "money", v[0], v[1]))
    if (v := f["_phd_pt"]):
        out.append(("phd-per-teacher", "Full-time Ph.D students per teacher", "dec", v[0], v[1]))
    answers = dict(f["_access"])
    out += [(f"access-{i}", name, "text", answers[name], "")
            for i, (_, name) in enumerate(d.ACCESS) if name in answers]
    return out
