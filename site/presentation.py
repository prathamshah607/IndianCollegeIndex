"""Presentation helpers shared by static builds and the Cloudflare renderer."""

from datetime import datetime
import os
import re

from jinja2 import Environment, select_autoescape
from markupsafe import Markup, escape

import charts as ch
import data as d
from metrics import rank_text

SITE = (os.environ.get("SITE_URL") or "https://indiancollegeindex.pages.dev").rstrip("/")
SITE_NAME = "Indian College Index"
TAGLINE = "What colleges reported to the Government of India, in plain words"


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


def figure_str(kind, v):
    """One figure as text, by its kind (the same kinds compare.js knows)."""
    return {"money": money_str, "pct": pct_str, "ratio": ratio_str, "num": num_str,
            "dec": lambda x: f"{x:.2f}"}[kind](v)


def change_text(r):
    """'+37%' or '+6 points'. A change that rounds to nothing is "no change"."""
    n = round(r["change"])
    if not n:
        return "no change"
    return f"{n:+,}%" if r["unit"] == "percent" else f"{n:+,} point{'s' if abs(n) != 1 else ''}"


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


def page_environment(loader, *, origin, asset_url):
    env = Environment(loader=loader, autoescape=select_autoescape(),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters.update(num=num_str, money=money_str, pct=pct_str, ratio=ratio_str, indian=d.indian,
                       slug=d.slugify, catname=lambda c: d.CATEGORIES[c][1], filing_links=filing_links)
    env.globals.update(SITE=origin, SITE_NAME=SITE_NAME, TAGLINE=TAGLINE, CATS=d.CATEGORIES,
                       program_name=d.program_name, latest=d.latest,
                       figure=figure_str, change_text=change_text, rank_text=rank_text,
                       chart_split=ch.split, asset=asset_url, score_line=score_line, PARAM_MEANING=d.PARAMETER_MEANING,
                       pct_of=pct_of, year_now=datetime.now().year)
    return env
