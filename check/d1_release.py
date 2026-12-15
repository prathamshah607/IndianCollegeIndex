"""Read a local copy of a D1 release."""

import base64
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "site" / "dist-d1"


@contextmanager
def open_database(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        yield db


def read_body(db, path):
    return b"".join(base64.b64decode(body, validate=True) for (body,) in db.execute(
        "SELECT body FROM resource_parts WHERE path = ? ORDER BY part", (path,)))
