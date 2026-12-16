"""Build an importable D1 release and the Cloudflare Pages/Worker deployment bundle."""

import argparse
import base64
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import quote
from xml.sax.saxutils import escape

from edge.page_payload import page_context
from presentation import SITE
from site_content import HERE, SiteContent


DEFAULT_OUTPUT = HERE / "dist-d1"
CHUNK_BYTES = 32 * 1024  # base64-encoded chunks fit a D1 SQL statement comfortably
SITEMAP_URL_LIMIT = 10000
NON_INDEXABLE_TEMPLATES = {"404.html", "compare.html", "directory_view.html"}
SCHEMA = """CREATE TABLE resources (
    path TEXT PRIMARY KEY, content_type TEXT NOT NULL, encoding TEXT NOT NULL,
    parts INTEGER NOT NULL, etag TEXT NOT NULL
);
CREATE TABLE resource_parts (
    path TEXT NOT NULL REFERENCES resources(path), part INTEGER NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (path, part)
) WITHOUT ROWID;
CREATE TABLE release (id TEXT NOT NULL);"""


def add_resource(db, path, content_type, body, encoding=""):
    chunks = range(0, len(body), CHUNK_BYTES)
    db.execute("INSERT INTO resources VALUES (?, ?, ?, ?, ?)",
               (path, content_type, encoding, len(chunks), sha256(body).hexdigest()))
    db.executemany("INSERT INTO resource_parts VALUES (?, ?, ?)",
                   ((path, part, base64.b64encode(body[start:start + CHUNK_BYTES]).decode("ascii"))
                    for part, start in enumerate(chunks)))


def save_page(db, path, template, data_date, context):
    payload = dict(template=template, context=page_context(template, context), data_date=data_date)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    add_resource(db, path, "text/html; charset=utf-8", gzip.compress(body, compresslevel=6, mtime=0), "template")


def save_files(db, staging):
    types = {".csv": "text/csv; charset=utf-8", ".geojson": "application/geo+json",
             ".gz": "application/gzip", ".json": "application/json", ".txt": "text/plain; charset=utf-8"}
    for directory in ("data", "download"):
        for file in sorted((staging / directory).rglob("*")):
            if not file.is_file():
                continue
            body = file.read_bytes()
            encoding = "" if file.suffix == ".gz" else "gzip"
            if encoding:
                body = gzip.compress(body, mtime=0)
            add_resource(db, "/" + file.relative_to(staging).as_posix(), types[file.suffix], body, encoding)


def save_sitemaps(db, paths):
    """Publish the indexable routes from this exact release as sitemap resources."""
    namespace = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
    urls = [SITE + quote(path, safe="/:%") for path in sorted(paths)]
    maps = []
    for start in range(0, len(urls), SITEMAP_URL_LIMIT):
        path = f"/sitemap-{start // SITEMAP_URL_LIMIT + 1}.xml"
        entries = "".join(f"  <url><loc>{escape(url)}</loc></url>\n" for url in urls[start:start + SITEMAP_URL_LIMIT])
        body = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset {namespace}>\n{entries}</urlset>\n'.encode()
        add_resource(db, path, "application/xml; charset=utf-8", gzip.compress(body, mtime=0), "gzip")
        maps.append(SITE + path)
    entries = "".join(f"  <sitemap><loc>{escape(url)}</loc></sitemap>\n" for url in maps)
    body = f'<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex {namespace}>\n{entries}</sitemapindex>\n'.encode()
    add_resource(db, "/sitemap.xml", "application/xml; charset=utf-8", gzip.compress(body, mtime=0), "gzip")
    robots = f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n".encode()
    add_resource(db, "/robots.txt", "text/plain; charset=utf-8", robots)


def write_sql(db, output):
    # Explicit dependency order makes the same export loadable with foreign keys enabled on D1.
    with output.open("w", encoding="utf-8") as file:
        file.write(SCHEMA + "\n")
        for table in ("release", "resources", "resource_parts"):
            columns = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
            arguments = ",".join(f"quote({name})" for name in columns)
            for row in db.execute(f"SELECT {arguments} FROM {table}"):
                file.write(f"INSERT INTO {table} VALUES ({','.join(map(str, row))});\n")


def bundle(output, release):
    public = output / "assets"
    shutil.copytree(HERE / "static", public / "static", dirs_exist_ok=True)
    for file in (HERE / "root").iterdir():
        shutil.copyfile(file, public / file.name)
    # The SQL editor needs a full SQLite snapshot in the browser. Cache that immutable
    # download with the Pages assets, using the exact bytes stored in this D1 release.
    with closing(sqlite3.connect((output / "site.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        snapshot, = db.execute("SELECT path FROM resources WHERE path GLOB '/data/rank/core.*.sqlite.gz'").fetchone()
        snapshot_asset = public / snapshot.lstrip("/")
        snapshot_asset.parent.mkdir(parents=True, exist_ok=True)
        with snapshot_asset.open("wb") as file:
            for (body,) in db.execute("SELECT body FROM resource_parts WHERE path = ? ORDER BY part", (snapshot,)):
                file.write(base64.b64decode(body))
    renderer = output / "renderer"
    source = renderer / "src"
    source.mkdir(parents=True, exist_ok=True)
    for name in ("charts.py", "data.py", "metrics.py", "presentation.py"):
        shutil.copyfile(HERE / name, source / name)
    for name in ("page_payload.py", "render_page.py", "render_worker.py"):
        shutil.copyfile(HERE / "edge" / name, source / name)
    for name in ("pyproject.toml", "wrangler.toml"):
        shutil.copyfile(HERE / "edge" / name, renderer / name)
    templates = {path.name: path.read_text(encoding="utf-8") for path in sorted((HERE / "templates").glob("*.html"))}
    assets = {path.relative_to(output / "assets" / "static").as_posix(): sha256(path.read_bytes()).hexdigest()[:8]
              for path in sorted((output / "assets" / "static").rglob("*")) if path.is_file()}
    (source / "bundled.py").write_text(f"TEMPLATES = {templates!r}\nASSETS = {assets!r}\nORIGIN = {SITE!r}\n",
                                        encoding="utf-8")
    functions = output / "functions"
    functions.mkdir(exist_ok=True)
    shutil.copyfile(HERE / "edge" / "route.js", functions / "[[path]].js")
    (public / "_routes.json").write_text(json.dumps({"version": 1, "include": ["/*"],
                                                    "exclude": ["/static/*", snapshot]}), encoding="utf-8")
    (public / "_headers").write_text("/static/*\n  Cache-Control: public, max-age=604800\n"
                                     "/data/rank/*\n  Cache-Control: public, max-age=31536000, immutable\n",
                                     encoding="utf-8")
    digest = sha256()
    for file in sorted(source.glob("*.py")):
        digest.update(file.name.encode() + b"\0" + file.read_bytes())
    digest.update((HERE / "edge" / "route.js").read_bytes())
    config = dict(name="nirf-data-preview", compatibility_date="2026-12-01", pages_build_output_dir="assets",
                  vars={"DATASET_RELEASE": release, "RENDER_VERSION": digest.hexdigest()[:16]},
                  d1_databases=[dict(binding="DATA", database_name="nirf-preview",
                                     database_id="00000000-0000-0000-0000-000000000001")],
                  services=[dict(binding="RENDERER", service="nirf-renderer")])
    (output / "wrangler.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def build(output):
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".nirf-d1-", dir=output.parent) as directory:
        work = Path(directory)
        with closing(sqlite3.connect(work / "site.sqlite")) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript(SCHEMA)
            indexable_paths = []
            def save_indexable_page(path, template, data_date, context):
                save_page(db, path, template, data_date, context)
                if template not in NON_INDEXABLE_TEMPLATES:
                    indexable_paths.append(path)
            with TemporaryDirectory(dir=work) as staging:
                staging = Path(staging)
                SiteContent(staging, save_indexable_page).build()
                save_files(db, staging)
            save_sitemaps(db, indexable_paths)
            digest = sha256()
            for path, etag in db.execute("SELECT path, etag FROM resources ORDER BY path"):
                digest.update(f"{path}\0{etag}\n".encode())
            release = digest.hexdigest()[:16]
            db.execute("INSERT INTO release VALUES (?)", (release,))
            db.commit()
            write_sql(db, work / "site.sql")
            pages, count = db.execute("SELECT count(*) FILTER (WHERE encoding = 'template'), count(*) FROM resources").fetchone()
        bundle(work, release)
        output.mkdir(exist_ok=True)
        for item in work.iterdir():
            target = output / item.name
            if target.is_dir():
                shutil.rmtree(target)
            item.replace(target)
    print(f"D1 release {release}: {pages:,} routes, {count:,} total resources → {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    build(parser.parse_args().output)
