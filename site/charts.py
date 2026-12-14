"""
site/charts.py - small charts drawn on the server as plain SVG or HTML: no JavaScript, fast on phones, readable by
search engines. Every chart comes with a table of the same numbers on the page (the templates add it).

Colours follow the dataviz method: one hue for a single series; for parts, categorical slots in fixed order
(blue, orange, aqua, yellow), validated for colour-blind readers. Three of them are under 3:1 contrast on white, so
values are always printed as text and repeated in a table. Hover a mark to see its exact figure (SVG <title>).
"""
from html import escape

import data as d

BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
GREY = "#cfd4da"            # "other / not reported": neutral, never a series hue
SLOTS = [BLUE, ORANGE, AQUA, YELLOW]
INK, INK2, GRID = "#1b1b1b", "#555555", "#e3e3e3"
ON_DARK = {BLUE}             # fills that take white text; the others take near-black

W, H = 360, 200              # every SVG chart shares this box; CSS caps its width so text stays ~13-15px


UNITS = {"crore": 1e7, "lakh": 1e5, "thousand": 1e3}


def money_unit(values):
    """The unit a money chart is labelled in, chosen from its largest value; it goes in the chart title so the
    labels on the marks stay short ('16.2' instead of '₹16.2 crore')."""
    top = max((v for v in values if v), default=0)
    return "crore" if top >= 1e7 else "lakh" if top >= 1e5 else "thousand"


SMALLEST = {"money": "<0.01", "pct": "<1%", "ratio": "<0.1"}


def short(v, kind, unit=None):
    """Compact figure for a label on a mark. A value that is not zero never shows as "0": 0.3% is "<1%", and
    ₹12,500 in a chart labelled in crore is "<0.01" (measured: 177 labels said 0 for a non-zero value)."""
    s = _short(v, kind, unit)
    if v and s.rstrip("%KL") in ("0", "0.0"):
        return SMALLEST.get(kind, s)
    return s


def _short(v, kind, unit=None):
    if v is None:
        return ""
    if kind == "money":
        x = v / UNITS[unit or money_unit([v])]
        if x >= 100:
            return f"{x:.0f}"
        return (f"{x:.1f}" if x >= 10 else f"{x:.2f}").rstrip("0").rstrip(".")   # 8.99, 16.2, 33
    if kind == "pct":
        return f"{v:.0f}%"
    if kind == "ratio":
        return f"{v:.1f}"
    if v >= 1e5:
        return f"{v / 1e5:.1f}L".replace(".0L", "L")
    if v >= 1e4:
        return f"{v / 1e3:.0f}K"
    if v >= 1e3:
        return f"{v / 1e3:.1f}K".replace(".0K", "K")
    return d.indian(v)


def full(v, kind):
    """Exact figure for hover text and tables."""
    if v is None:
        return "not reported"
    if kind == "money":
        return d.rupees_words(v)
    if kind == "pct":
        return f"{v:.1f}%"
    if kind == "ratio":
        return f"{v:.1f}"
    return d.indian(v)


def xlab(label, slot):
    """'2023-24' -> '23-24' when the column is narrow."""
    if slot < 46 and len(label) == 7 and label[4] == "-":
        return label[2:]
    return label


def _col_path(x, y, w, h, r=4):
    """A column with a rounded top (data end) and a square base."""
    r = min(r, w / 2, h)
    return (f"M{x:.1f},{y + h:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}"
            f"H{x + w - r:.1f}Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f}V{y + h:.1f}Z")


MAX_COLS = 9                 # more than this and labels collide on a phone; the table keeps every year


def columns(points, kind, label, color=BLUE, unit=None):
    """One series over time. points = [(x label, value or None, hover note)]. Every column carries its value at
    the top (at most MAX_COLS of them, the most recent), so no y-axis is needed."""
    points = points[-MAX_COLS:]
    while points and points[0][1] is None:      # years before the question was asked: nothing to show
        points = points[1:]
    pts = [p for p in points if p[1] is not None]
    if len(pts) < 2:
        return ""
    top, bottom, left, right = 24, 26, 6, 6
    ph = H - top - bottom
    slot = (W - left - right) / len(points)
    bw = min(24, slot * 0.62)
    vmax = max(p[1] for p in pts) or 1
    out = [f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(label)}">']
    base = top + ph
    for i, (x, v, note) in enumerate(points):
        cx = left + slot * i + slot / 2
        out.append(f'<text x="{cx:.1f}" y="{H - 8}" text-anchor="middle" class="xl">{escape(xlab(x, slot))}</text>')
        if v is None:
            out.append(f'<text x="{cx:.1f}" y="{base - 4}" text-anchor="middle" class="na">–</text>')
            continue
        h = max(1.5, ph * v / vmax) if v > 0 else 0
        tip = f"{x}: {full(v, kind)}" + (f" ({note})" if note else "")
        out.append(f'<g><title>{escape(tip)}</title>')
        if h:
            out.append(f'<path d="{_col_path(cx - bw / 2, base - h, bw, h)}" fill="{color}"/>')
        out.append(f'<rect x="{cx - slot / 2:.1f}" y="{top - 20}" width="{slot:.1f}" height="{ph + 20}" '
                   f'fill="transparent"/>')
        out.append(f'<text x="{cx:.1f}" y="{base - h - 5:.1f}" text-anchor="middle" class="vl">'
                   f'{escape(short(v, kind, unit))}</text></g>')
    out.append(f'<line x1="{left}" x2="{W - right}" y1="{base}" y2="{base}" stroke="{GRID}" stroke-width="1"/>')
    out.append("</svg>")
    return "".join(out)


def stacked_columns(xs, names, rows, kind, label, unit=None):
    """Parts over time. xs = x labels; names = part names (<= 4, fixed colour order); rows[i][j] = value of part j
    in column i (None = not reported). Total printed on top; legend above (HTML)."""
    xs, rows = xs[-MAX_COLS:], rows[-MAX_COLS:]
    totals = [sum(v for v in r if v) if any(v for v in r) else None for r in rows]
    if sum(1 for t in totals if t) < 2:
        return ""
    top, bottom, left, right = 24, 26, 6, 6
    ph = H - top - bottom
    slot = (W - left - right) / len(xs)
    bw = min(26, slot * 0.62)
    vmax = max(t for t in totals if t) or 1
    base = top + ph
    out = [legend(names), f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(label)}">']
    for i, (x, r) in enumerate(zip(xs, rows)):
        cx = left + slot * i + slot / 2
        out.append(f'<text x="{cx:.1f}" y="{H - 8}" text-anchor="middle" class="xl">{escape(xlab(x, slot))}</text>')
        if not totals[i]:
            out.append(f'<text x="{cx:.1f}" y="{base - 4}" text-anchor="middle" class="na">–</text>')
            continue
        y = base
        parts = [(j, v) for j, v in enumerate(r) if v]
        for k, (j, v) in enumerate(parts):
            h = ph * v / vmax
            gap = 2 if k < len(parts) - 1 else 0          # 2px surface gap between stacked parts
            y -= h
            tip = f"{x}, {names[j]}: {full(v, kind)}"
            shape = (_col_path(cx - bw / 2, y, bw, h) if k == len(parts) - 1 else None)
            if shape:
                out.append(f'<path d="{shape}" fill="{SLOTS[j]}"><title>{escape(tip)}</title></path>')
            else:
                out.append(f'<rect x="{cx - bw / 2:.1f}" y="{y + gap:.1f}" width="{bw:.1f}" '
                           f'height="{max(0.5, h - gap):.1f}" fill="{SLOTS[j]}"><title>{escape(tip)}</title></rect>')
        out.append(f'<text x="{cx:.1f}" y="{y - 5:.1f}" text-anchor="middle" class="vl">'
                   f'<title>{escape(x)}: total {escape(full(totals[i], kind))}</title>'
                   f'{escape(short(totals[i], kind, unit))}</text>')
    out.append(f'<line x1="{left}" x2="{W - right}" y1="{base}" y2="{base}" stroke="{GRID}" stroke-width="1"/>')
    out.append("</svg>")
    return "".join(out)


def legend(names, colors=None):
    colors = colors or SLOTS
    return ('<ul class="legend">' + "".join(
        f'<li><i style="background:{c}"></i>{escape(n)}</li>' for n, c in zip(names, colors)) + "</ul>")


def split(parts, label):
    """A segmented bar with its legend (for a whole split into named parts)."""
    bar = segbar(parts, label)
    return legend([n for n, v, _ in parts if v and v > 0], [c for _, v, c in parts if v and v > 0]) + bar if bar else ""


def segbar(parts, label):
    """One whole split into parts: a tall segmented bar (HTML). parts = [(name, value, colour)]. The share is
    printed inside a block when it fits (>= 12%); hover gives name, figure and share."""
    total = sum(v for _, v, _ in parts if v and v > 0)
    if not total:
        return ""
    out = [f'<div class="segbar" role="img" aria-label="{escape(label)}: ' +
           escape(", ".join(f"{n} {d.indian(v)} ({100 * v / total:.0f}%)" for n, v, _ in parts if v and v > 0)) + '">']
    for n, v, c in parts:
        if not v or v <= 0:
            continue
        share = 100 * v / total
        ink = "#fff" if c in ON_DARK else INK
        text = f"{share:.0f}%" if share >= 12 else ""
        out.append(f'<span style="flex:{v} 1 0;background:{c};color:{ink}" title="{escape(n)}: {d.indian(v)} '
                   f'({share:.1f}%)">{text}</span>')
    out.append("</div>")
    return "".join(out)


OUTCOMES = [("Placed", BLUE), ("Higher studies", ORANGE), ("Neither, or not reported", GREY)]
LATE = ("Did not graduate on time", YELLOW)


def joined_bar(b):
    """The same batch out of everyone who joined it (lateral entry included): outcome_bar's parts plus those who did
    not graduate on time. Empty when the filing gives no number who joined (b["joined"], see data.batch_shares), or
    when placed + higher studies pass the graduates: the parts would then add up to more than the batch."""
    g, p, hs, joined = b.get("graduated"), b.get("placed"), b.get("higher"), b.get("joined")
    if not all(isinstance(x, (int, float)) for x in (g, p, hs, joined)) or p + hs > g:
        return ""
    parts = [(n, v, c) for (n, c), v in zip(OUTCOMES + [LATE], (p, hs, g - p - hs, joined - g))]
    return segbar(parts, f"Batch graduating {b.get('grad_year', '')}, out of everyone who joined")


def outcome_bar(b):
    """Placed / higher studies / other, out of the students who graduated on time, for one batch."""
    g, p, hs = b.get("graduated"), b.get("placed"), b.get("higher")
    if not all(isinstance(x, (int, float)) for x in (g, p, hs)) or not g:
        return "", False
    other = g - p - hs
    over = other < 0                         # placed + higher studies > graduates: some counted twice
    parts = [("Placed", p, BLUE), ("Higher studies", hs, ORANGE)]
    if not over:
        parts.append(("Neither, or not reported", other, GREY))
    return segbar(parts, f"Batch graduating {b.get('grad_year', '')}"), over
