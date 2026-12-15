"""
Download NIRF "Data Submitted by Institution" PDFs, keep them exactly as served,
and test the parser on every one.

Usage (from a machine in India):
    pip install requests pdfplumber
    python fetch/fetch_nirf.py --year 2025 --category Engineering --limit 50

Reads PDFs with build/parse_nirf.py. Output goes to ./nirf_data/:

    nirf_data/
      rankings/2025/Engineering/*.html        the ranking pages, as downloaded
      pdfs/2025/Engineering/IR-E-....pdf      every PDF, byte-for-byte as served (never modified)
      parsed/2025/Engineering/IR-E-....json   what the parser extracted
      manifest.csv                            one row per PDF: source URL, size, SHA-256, time
      report.txt                              parser results across all PDFs

Safe to re-run: PDFs already downloaded are kept and not fetched again.
Waits --delay seconds between requests so it doesn't hammer NIRF's server.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import requests

BASE = "https://www.nirfindia.org"
ID_RE = re.compile(r"IR-[A-Z]-[A-Z]-\d+")
HEADERS = {"User-Agent": "Mozilla/5.0 (Indian College Index research; open-data project)"}
MANIFEST_FIELDS = ["nirf_id", "year", "category", "rank_page", "ranking_row", "url", "local_path",
                   "bytes", "sha256", "downloaded_at", "status", "error"]


def get(session, url, tries=4, delay=2.0):
    """GET with retries. NIRF's server answers 404 to HEAD requests, so only GET is used."""
    last = None
    for attempt in range(tries):
        try:
            r = session.get(url, headers=HEADERS, timeout=40)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}"
            if r.status_code == 404:
                break
        except requests.RequestException as e:
            last = f"{type(e).__name__}: {e}"
        time.sleep(delay * (attempt + 1))
    raise RuntimeError(last)


def ranking_pages(year, category):
    # The main page holds the top 100; NIRF publishes further bands on extra pages.
    names = [f"{category}Ranking.html"] + [f"{category}Ranking{b}.html" for b in (150, 200, 300)]
    return [f"{BASE}/Rankings/{year}/{n}" for n in names]


class _RankingTables(HTMLParser):
    """Rows of the outer tables of a ranking page. The name cell holds a nested table of parameter scores
    (TLR, RPC, GO, OI, PERCEPTION) and links ("More Details | Close"); a row NIRF commented out (<!-- -->) is not
    shown on the page and is not read."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth, self.in_head, self.headers, self.rows = 0, False, [], []
        self.row = self.cell = None
        self.links = 0                      # inside <a>/<div> of an outer cell: links, not data
        self.sub_head, self.sub_vals, self.sub_text = [], [], None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.headers = []
        elif self.depth == 1 and tag == "thead":
            self.in_head = True
        elif self.depth == 1 and tag == "th" and self.in_head:
            self.headers.append("")
        elif self.depth == 1 and tag == "tr" and not self.in_head:
            self.row = []
        elif self.depth == 1 and tag == "td" and self.row is not None:
            self.cell = {"text": "", "span": int(dict(attrs).get("colspan") or 1)}
            self.sub_head, self.sub_vals = [], []
        elif self.depth == 1 and tag in ("a", "div") and self.cell is not None:
            self.links += 1
        elif self.depth == 2 and tag in ("th", "td") and self.cell is not None:
            self.sub_text = ""

    def handle_endtag(self, tag):
        if tag == "table":
            self.depth -= 1
        elif self.depth == 1 and tag == "thead":
            self.in_head = False
        elif self.depth == 1 and tag in ("a", "div") and self.links:
            self.links -= 1
        elif self.depth == 1 and tag == "td" and self.cell is not None:
            sub = [f"{h} {v}" for h, v in zip(self.sub_head, self.sub_vals)]
            self.row.append((_squeeze(self.cell["text"]), self.cell["span"], sub))
            self.cell, self.links = None, 0
        elif self.depth == 1 and tag == "tr" and self.row is not None:
            self.rows.append((list(self.headers), self.row))
            self.row = None
        elif self.depth == 2 and tag in ("th", "td") and self.sub_text is not None:
            (self.sub_head if tag == "th" else self.sub_vals).append(_squeeze(self.sub_text))
            self.sub_text = None

    def handle_data(self, data):
        if self.depth == 1 and self.in_head and self.headers:
            self.headers[-1] += data
        elif self.depth == 1 and self.cell is not None and not self.links:
            self.cell["text"] += data
        elif self.depth == 2 and self.sub_text is not None:
            self.sub_text += data


def _squeeze(t):
    return re.sub(r"\s+", " ", t).strip()


def ranking_rows(page_html):
    """Every institution row of a ranking page, in page order: (nirf_id, {column header: cell text}, row text).
    The row text holds every cell, including the parameter scores of the nested table ("TLR (100) 95.70") and a
    rank cell such as "Rank Withdrawn*", so a corrected rank or score changes it. Cells past the headers (NIRF's
    hidden sort column) are named "column N"."""
    p = _RankingTables()
    p.feed(page_html)
    out = []
    for headers, cells in p.rows:
        if not cells or not ID_RE.fullmatch(cells[0][0]):
            continue
        named, pos = {}, 0
        for text, span, _ in cells:
            named[_squeeze(headers[pos]) if pos < len(headers) else f"column {pos + 1}"] = text
            pos += span
        sub = [x for _, _, s in cells for x in s]
        out.append((cells[0][0], named, " | ".join([t for t, _, _ in cells] + sub)))
    return out


def ids_from_ranking(page_html):
    """Institute IDs in page order, each with the text of its first table row (ID, name, city, state, score,
    rank, parameter scores)."""
    found = {}
    for nirf_id, _, text in ranking_rows(page_html):
        found.setdefault(nirf_id, text)
    for i in ID_RE.findall(re.sub(r"<!--.*?-->", "", page_html, flags=re.S)):   # IDs outside table rows
        found.setdefault(i, "")
    return list(found.items())


def load_manifest(path):
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {(r["nirf_id"], r["year"], r["category"]): r for r in csv.DictReader(f)}


def save_manifest(path, rows):
    """Written to a temporary file, then renamed: an interrupted run never leaves a half-written manifest."""
    tmp = path.with_name(path.name + ".part")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        w.writeheader()
        w.writerows(rows.values())
    os.replace(tmp, path)


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2025)
    ap.add_argument("--category", default="Engineering")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--delay", type=float, default=1.5)
    ap.add_argument("--out", default="nirf_data")
    ap.add_argument("--ids-file", help="extra IDs to fetch, e.g. band_ids_<year>.csv from build/build_id_directory.py "
                                       "(columns category, band, nirf_id); not counted against --limit")
    ap.add_argument("--download-only", action="store_true", help="skip parsing and the dataset rebuild")
    ap.add_argument("--base", default=BASE, help=argparse.SUPPRESS)  # for local testing
    args = ap.parse_args()
    BASE = args.base.rstrip("/")
    out = Path(args.out)
    y, cat = str(args.year), args.category
    rank_dir, pdf_dir, parsed_dir = (out / d / y / cat for d in ("rankings", "pdfs", "parsed"))
    for d in (rank_dir, pdf_dir, parsed_dir):
        d.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.csv"
    manifest = load_manifest(manifest_path)
    s = requests.Session()

    # 1. Ranking pages -> list of institute IDs
    targets = []
    pdf_folder = cat  # the CDN folder name; older years differ in case (2019 uses PHARMACY/), so read it off the page
    for url in ranking_pages(args.year, cat):
        if len(targets) >= args.limit:
            break
        try:
            r = get(s, url)
        except RuntimeError as e:
            print(f"ranking page not available: {url} ({e})")
            continue
        (rank_dir / url.rsplit("/", 1)[1]).write_bytes(r.content)
        folders = set(re.findall(rf"nirfpdfcdn/{y}/pdf/([A-Za-z]+)/", r.text))
        if len(folders) == 1 and url.endswith(f"{cat}Ranking.html"):
            pdf_folder = folders.pop()
        for nirf_id, row in ids_from_ranking(r.text):
            if len(targets) < args.limit and nirf_id not in {t[0] for t in targets}:
                targets.append((nirf_id, url.rsplit("/", 1)[1], row))
        time.sleep(args.delay)
    if args.ids_file:
        with open(args.ids_file, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["category"] == cat and r["nirf_id"] and r["nirf_id"] not in {t[0] for t in targets}:
                    targets.append((r["nirf_id"], f"{cat}Ranking{r['band']}.html",
                                    f"band {r['band']} | {r['name']} | {r['city']} | matched on {r['matched_on']}"))
    if not targets:
        sys.exit("No institute IDs found. If every ranking page failed, NIRF may be blocking this connection; "
                 "check the messages above.")
    print(f"{len(targets)} institutes to fetch\n")

    # 2. PDFs, stored byte-for-byte
    for n, (nirf_id, page, row) in enumerate(targets, 1):
        key = (nirf_id, y, cat)
        local = pdf_dir / f"{nirf_id}.pdf"
        url = f"{BASE}/nirfpdfcdn/{y}/pdf/{pdf_folder}/{nirf_id}.pdf"
        if local.exists():
            # never re-downloaded or overwritten: the saved PDF is the record of what NIRF served
            # (check/check_source_changes.py looks for later changes without touching it)
            have = manifest.get(key, {})
            if have.get("status") == "ok":
                if str(local.stat().st_size) != have["bytes"]:
                    print(f"[{n}/{len(targets)}] {nirf_id} WARNING: {local} is {local.stat().st_size} bytes, the "
                          f"manifest says {have['bytes']}: left as it is, check it by hand")
                else:
                    print(f"[{n}/{len(targets)}] {nirf_id} already downloaded")
                continue
            data = local.read_bytes()
            manifest[key] = {"nirf_id": nirf_id, "year": y, "category": cat, "rank_page": page, "ranking_row": row,
                             "url": url, "local_path": str(local), "bytes": len(data),
                             "sha256": hashlib.sha256(data).hexdigest(),
                             "status": "ok" if data.startswith(b"%PDF") else "failed",
                             "error": "manifest row rebuilt from the file on disk (not re-downloaded)",
                             "downloaded_at": datetime.fromtimestamp(local.stat().st_mtime, timezone.utc)
                             .isoformat(timespec="seconds")}
            save_manifest(manifest_path, manifest)
            print(f"[{n}/{len(targets)}] {nirf_id} on disk but not in the manifest: recorded from the file, not fetched")
            continue
        entry = {"nirf_id": nirf_id, "year": y, "category": cat, "rank_page": page, "ranking_row": row,
                 "url": url, "local_path": str(local), "bytes": "", "sha256": "", "status": "", "error": "",
                 "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            r = get(s, url)
            if not r.content.startswith(b"%PDF"):
                raise RuntimeError("response is not a PDF")
            part = local.with_name(local.name + ".part")    # renamed only once complete
            part.write_bytes(r.content)
            os.replace(part, local)
            entry.update(bytes=len(r.content), sha256=hashlib.sha256(r.content).hexdigest(), status="ok")
            print(f"[{n}/{len(targets)}] {nirf_id} ok ({len(r.content) // 1024} KB)")
        except RuntimeError as e:
            entry.update(status="failed", error=str(e)[:200])
            print(f"[{n}/{len(targets)}] {nirf_id} FAILED: {e}")
        manifest[key] = entry
        save_manifest(manifest_path, manifest)
        time.sleep(args.delay)

    if args.download_only:
        failed = sum(1 for r in manifest.values()
                     if r["status"] == "failed" and r["year"] == y and r["category"] == cat)
        print(f"PDFs on disk: {len(list(pdf_dir.glob('*.pdf')))}   download failures: {failed}")
        return

    # 3. Parse every downloaded PDF and report
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build"))  # parse_nirf
        from parse_nirf import parse, checks, PARSER_VERSION
    except ImportError:
        sys.exit("\nDownloads done. build/parse_nirf.py not found, so nothing was parsed.")

    lines, sections, issue_kinds, ok = [], Counter(), Counter(), 0
    pdfs = sorted(pdf_dir.glob("*.pdf"))
    for p in pdfs:
        try:
            rec = parse(p)
            issues = checks(rec)
            (parsed_dir / f"{p.stem}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
            sections.update(s.casefold() for s in rec["sections"])
            for i in issues:
                issue_kinds[i.split(":")[0]] += 1
            ok += not any(i.startswith("PARSE") for i in issues)
            lines.append(f"{p.stem}  {rec['institute'] or '?'}  | "
                         f"{len(rec['fields'])} fields in {len(rec['sections'])} sections"
                         + "".join(f"\n    {i}" for i in issues))
        except Exception as e:  # a crash is a parser bug worth seeing
            issue_kinds["CRASH"] += 1
            lines.append(f"{p.stem}  CRASH  {type(e).__name__}: {e}")

    failed = [r for r in manifest.values() if r["status"] == "failed" and r["year"] == y and r["category"] == cat]
    summary = [
        f"NIRF {y} {cat} - parser v{PARSER_VERSION} - {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"PDFs downloaded: {len(pdfs)}   download failures: {len(failed)}",
        f"Parsed with no PARSE problems: {ok}/{len(pdfs)}   crashes: {issue_kinds['CRASH']}",
        f"PARSE issues: {issue_kinds['PARSE']}   DATA flags: {issue_kinds['DATA']}   NOTES: {issue_kinds['NOTE']}",
        "",
        "Every section heading found, and in how many PDFs:",
        *[f"  {c:4}/{len(pdfs)}  {sec}" for sec, c in sections.most_common()],
        "",
    ]
    if failed:
        summary += ["Download failures:"] + [f"  {r['nirf_id']}: {r['error']}" for r in failed] + [""]
    report = "\n".join(summary + lines)
    (out / "report.txt").write_text(report, encoding="utf-8")  # latest run
    per_cat = out / "reports" / f"{y}_{cat}.txt"  # kept per category, so multi-category runs don't overwrite
    per_cat.parent.mkdir(parents=True, exist_ok=True)
    per_cat.write_text(report, encoding="utf-8")
    print("\n" + "\n".join(summary) + f"Full report: {per_cat}")

    # 4. Merge everything parsed so far into the superset dataset
    import subprocess
    build = Path(__file__).resolve().parents[1] / "build" / "build_dataset.py"
    if build.exists():
        subprocess.run([sys.executable, str(build), str(out)], check=False)
    else:
        print("build/build_dataset.py not found: no merged dataset built.")


if __name__ == "__main__":
    main()
