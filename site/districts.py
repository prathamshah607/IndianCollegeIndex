"""Refresh the map's district lookup from one bharatlas request."""

import csv
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import Request, urlopen

DATA = Path(__file__).resolve().parents[1] / "nirf_data"
CENTRES = DATA / "district_centres.csv"
URL = "https://bharatlas.com/api/v1/layers/lgd_districts/query?select=dist_lgd,dtname,stname&limit=1000"
FIELDS = ("district", "state", "lat", "lon")
STATE_NAMES = {
    "Andaman & Nicobar": "Andaman and Nicobar Islands",
    "Dadra,Nagar Haveli,Daman & Diu": "The Dadra and Nagar Haveli and Daman and Diu",
}


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as fh:
        yield from csv.DictReader(fh)


def district_key(state, district):
    def normalize(name):
        return re.sub(r"[^a-z0-9]", "", name.casefold().replace("&", "and"))

    state = normalize(STATE_NAMES.get(state, state)).removeprefix("the")
    return state, normalize(re.sub(r"\bdistrict\b", "", district, flags=re.I))


def load_lookup():
    return {district_key(r["state"], r["district"]): [float(r["lon"]), float(r["lat"])]
            for r in read_rows(CENTRES)}


def refresh():
    saved = {district_key(r["state"], r["district"]): r for r in read_rows(CENTRES)} if CENTRES.exists() else {}
    try:
        request = Request(URL, headers={"User-Agent": "IndianCollegeIndex/1.0"})
        with urlopen(request, timeout=10) as response:
            data = json.load(response)["data"]
        if data["truncated"] or len(data["rows"]) != data["total"] or not data["rows"]:
            raise ValueError("incomplete district response")
        fresh = {}
        for r in data["rows"]:
            lat, lon = r.get("_lat"), r.get("_lng")
            if lat is None or lon is None:
                continue
            if not (6 <= lat <= 38 and 67 <= lon <= 98):
                raise ValueError(f"invalid coordinates for district {r['dist_lgd']}")
            state, district = r["stname"], r["dtname"]
            fresh[district_key(state, district)] = dict(district=district, state=state, lat=f"{lat:.5f}",
                                                       lon=f"{lon:.5f}")
        if not fresh:
            raise ValueError("no district coordinates returned")
    except (URLError, TimeoutError, KeyError, TypeError, ValueError) as err:
        if not saved:
            raise
        print(f"District API unavailable ({err}). Using the saved map lookup.")
        return

    saved.update(fresh)
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=CENTRES.parent, delete=False) as fh:
        tmp = Path(fh.name)
        try:
            writer = csv.DictWriter(fh, FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(saved[k] for k in sorted(saved))
            fh.close()
            tmp.chmod(0o644)
            tmp.replace(CENTRES)
        finally:
            tmp.unlink(missing_ok=True)
    print(f"District lookup refreshed from bharatlas ({len(fresh):,} published points).")


if __name__ == "__main__":
    refresh()
