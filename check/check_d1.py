"""Validate the D1 release, render its routes, and check the cached SQL snapshot."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.parse import quote
import xml.etree.ElementTree as ET

from d1_release import RELEASE, ROOT, open_database, read_body


def check(release):
    sys.path.insert(0, str(release / "renderer" / "src"))
    from render_page import render
    from bundled import ORIGIN

    errors = []
    digest = sha256()
    count = 0
    indexable = set()
    with open_database(release / "site.sqlite") as db:
        for row in db.execute("PRAGMA foreign_key_check"):
            errors.append(f"Dangling resource part: {row}")
        resources = db.execute("""
            SELECT r.path, r.encoding, r.etag, r.parts, COUNT(p.part), MIN(p.part), MAX(p.part)
            FROM resources r LEFT JOIN resource_parts p USING (path)
            GROUP BY r.path ORDER BY r.path
        """)
        for path, encoding, etag, parts, actual, first, last in resources:
            count += 1
            try:
                if (actual, first, last) != (parts, 0 if parts else None, parts - 1 if parts else None):
                    raise ValueError("missing or misnumbered parts")
                body = read_body(db, path)
                if sha256(body).hexdigest() != etag:
                    raise ValueError("body does not match its digest")
                digest.update(f"{path}\0{etag}\n".encode())
                if encoding == "template":
                    payload = gzip.decompress(body)
                    template = json.loads(payload)["template"]
                    if template not in {"404.html", "compare.html", "directory_view.html"}:
                        indexable.add(ORIGIN + quote(path, safe="/:%"))
                    if not render(path, payload).strip():
                        raise ValueError("empty rendered page")
                elif encoding == "gzip":
                    gzip.decompress(body)
                elif encoding != "":
                    raise ValueError(f"unknown encoding {encoding!r}")
                if path.startswith("/data/rank/core."):
                    if (release / "assets" / path.lstrip("/")).read_bytes() != body:
                        raise ValueError("cached SQL snapshot differs from the database")
            except Exception as error:
                errors.append(f"{path}: {error}")
        release_ids = db.execute("SELECT id FROM release").fetchall()
        if release_ids != [(digest.hexdigest()[:16],)]:
            errors.append("Release ID does not match its resources")
        for path in ("/", "/404.html", "/colleges/", "/rank/", "/map/", "/compare/", "/download/"):
            if not db.execute("SELECT 1 FROM resources WHERE path = ? AND encoding = 'template'", (path,)).fetchone():
                errors.append(f"Missing page: {path}")
        try:
            namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
            assets = release / "assets"
            routes = json.loads((assets / "_routes.json").read_text())
            if not {"/sitemap*", "/robots.txt"}.issubset(routes["exclude"]):
                raise ValueError("sitemaps or robots.txt are not excluded from the Pages function")
            index = ET.fromstring((assets / "sitemap.xml").read_bytes())
            if index.tag != namespace + "sitemapindex":
                raise ValueError("invalid sitemap index")
            locations = [node.text for node in index.findall(f"{namespace}sitemap/{namespace}loc")]
            if not locations or len(locations) != len(set(locations)):
                raise ValueError("missing or duplicate sitemap references")
            found = []
            for location in locations:
                if not location.startswith(ORIGIN + "/sitemap-") or not location.endswith(".xml"):
                    raise ValueError(f"invalid sitemap location: {location}")
                xml = (assets / location[len(ORIGIN):].lstrip("/")).read_bytes()
                root = ET.fromstring(xml)
                urls = [node.text for node in root.findall(f"{namespace}url/{namespace}loc")]
                if root.tag != namespace + "urlset" or len(urls) > 50000 or len(xml) > 50 * 1024 * 1024:
                    raise ValueError(f"invalid or oversized sitemap: {location}")
                found.extend(urls)
            if len(found) != len(set(found)) or set(found) != indexable:
                raise ValueError(f"URL coverage mismatch: {len(indexable - set(found))} missing, "
                                 f"{len(set(found) - indexable)} unexpected")
            if f"Sitemap: {ORIGIN}/sitemap.xml" not in (assets / "robots.txt").read_text():
                raise ValueError("robots.txt does not reference the sitemap index")
        except Exception as error:
            errors.append(f"Sitemap validation: {error}")
    assets = release / "assets"
    for page in assets.rglob("*.html"):
        if not (ROOT / "site" / "root" / page.relative_to(assets)).is_file():
            errors.append(f"Generated HTML in deployment assets: {page.relative_to(assets)}")
    for error in errors[:25]:
        print(error)
    print(f"Checked {count:,} D1 resources. {len(errors):,} errors.")
    return bool(errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, default=RELEASE)
    args = parser.parse_args()
    raise SystemExit(check(args.release.resolve()))
