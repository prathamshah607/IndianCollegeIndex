"""
fetch/geocode.py - map coordinates for every institution, fetched once and kept in nirf_data/geocode.csv.

Two free services, used in tandem:
  1. Open-Meteo geocoding (GeoNames data, CC BY 4.0): the institution's city, else its district. Knows places, not
     colleges. Fast. Every institution gets at least this ("city" precision).
  2. Nominatim (OpenStreetMap data, ODbL): the campus itself, by NIRF name + city, then by AISHE name. At most one
     request a second, as its usage policy requires. A campus is accepted only if it lies in the institution's state
     and within MAX_KM of the city from step 1; otherwise the city position stays ("campus" precision if accepted).

Every campus match was then read by hand. The wrong ones are listed, with the reason, in
nirf_data/geocode_rejected.csv. Those, and every college with no campus match, are placed at the centre of their
AISHE district ("district" precision); the town position stays in city_lat/city_lon. District centres are asked
once from Nominatim and kept in nirf_data/geocode_districts.csv. Colleges with no AISHE district stay at the town.

Already-geocoded institutions are never asked again: re-running only fills gaps.

Use:  python3 fetch/geocode.py            (about 1 minute for cities, then ~15-30 minutes for campuses)
      python3 fetch/geocode.py --cities-only
      python3 fetch/geocode.py --districts-only   (apply the hand-check and district centres to geocode.csv)
Credit on the site: "Map data © OpenStreetMap contributors; places from GeoNames via Open-Meteo".
"""
import argparse
import csv
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "nirf_data"
OUT = DATA / "geocode.csv"
REJECTED = DATA / "geocode_rejected.csv"
DISTRICTS = DATA / "geocode_districts.csv"
DISTRICT_COLS = ["district", "state", "lat", "lon", "matched", "fetched_at"]
# AISHE's spelling of a district -> OpenStreetMap's
DISTRICT_ALIASES = {"kancheepuram": "kanchipuram", "kamrup metro": "kamrup metropolitan",
                    "s.a.s nagar": "sahibzada ajit singh nagar", "ananthapuramu": "anantapuramu",
                    "mumbai": "mumbai city", "davangere": "davanagere", "pondicherry": "puducherry",
                    "south andamans": "south andaman", "east singhbum": "east singhbhum",
                    "udam singh nagar": "udham singh nagar", "ahmednagar": "ahilyanagar", "gurugram": "gurgaon"}
UA = {"User-Agent": "IndianCollegeIndex-geocoder/1.0 (one-time batch for an open-data college site)"}
MAX_KM = 60
COLS = ["inst_key", "lat", "lon", "precision", "source", "matched", "city_lat", "city_lon", "city_matched",
        "km_from_city", "query", "fetched_at"]

STATE_ALIASES = {"orissa": "odisha", "pondicherry": "puducherry", "nct of delhi": "delhi", "uttaranchal": "uttarakhand",
                 "national capital territory of delhi": "delhi", "union territory of puducherry": "puducherry",
                 "dadra and nagar haveli and daman and diu": "dadra and nagar haveli and daman and diu",
                 "jammu & kashmir": "jammu and kashmir", "andaman & nicobar islands": "andaman and nicobar islands"}


def norm_state(s):
    s = re.sub(r"\s+", " ", (s or "").lower().replace("&", "and")).strip()
    return STATE_ALIASES.get(s, s)


def km(a, b, c, d):
    r = math.radians
    x = math.sin(r(c - a) / 2) ** 2 + math.cos(r(a)) * math.cos(r(c)) * math.sin(r(d - b) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(x))


def load():
    with (DATA / "institutions.csv").open(encoding="utf-8-sig") as fh:
        insts = list(csv.DictReader(fh))
    done = {}
    if OUT.exists():
        with OUT.open(encoding="utf-8") as fh:
            done = {r["inst_key"]: r for r in csv.DictReader(fh)}
    return insts, done


def save(rows):
    tmp = OUT.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, COLS)
        w.writeheader()
        for k in sorted(rows):
            w.writerow({c: rows[k].get(c, "") for c in COLS})
    tmp.replace(OUT)


def open_meteo(place, state, session):
    """(lat, lon, name) of a place in the given state, or None."""
    if not place:
        return None
    r = session.get("https://geocoding-api.open-meteo.com/v1/search",
                    params=dict(name=place, count=10, language="en", countryCode="IN"), timeout=30)
    r.raise_for_status()
    for x in r.json().get("results", []):
        if norm_state(x.get("admin1")) == norm_state(state):
            return x["latitude"], x["longitude"], f"{x['name']}, {x.get('admin1', '')}"
    return None


class Nominatim:
    def __init__(self, session):
        self.s, self.last = session, 0.0

    def search(self, q):
        wait = 1.05 - (time.time() - self.last)            # never more than one request a second
        if wait > 0:
            time.sleep(wait)
        for attempt in range(4):                             # a busy server (5xx, timeout): wait, try again
            self.last = time.time()
            try:
                r = self.s.get("https://nominatim.openstreetmap.org/search", headers=UA, timeout=60,
                               params=dict(q=q, countrycodes="in", format="jsonv2", limit=5, addressdetails=1))
            except requests.RequestException as e:
                err = e
            else:
                if r.status_code in (403, 429):
                    raise SystemExit(f"Nominatim refused ({r.status_code}): stopping. Progress is saved; re-run later.")
                if r.status_code < 500:
                    r.raise_for_status()
                    return r.json()
                err = r.status_code
            if attempt < 3:
                print(f"  Nominatim busy ({err}); waiting {30 * (attempt + 1)}s", flush=True)
                time.sleep(30 * (attempt + 1))
        raise SystemExit("Nominatim kept failing: stopping. Progress is saved; re-run later.")


def norm_district(s):
    s = re.sub(r"\bdistrict\b|[-–]", " ", (s or "").lower().replace("&", "and"))
    return re.sub(r"\s+", " ", s).strip()


def district_centre(nom, district, state):
    """(lat, lon, name) of a district, only if OpenStreetMap has a district of exactly that name in that state."""
    name = DISTRICT_ALIASES.get(norm_district(district), norm_district(district))
    if norm_state(state) == "delhi" and name != "new delhi":
        name = f"{name} delhi"                               # AISHE says "South West", OSM "South West Delhi"
    kinds = {"state_district", "county", "district"} | ({"state", "city"} if name == norm_state(state) else set())
    for q in (f"{name} district, {state}", f"{name}, {state}"):
        for x in nom.search(q):
            if (x.get("category") == "boundary" and x.get("addresstype") in kinds
                    and norm_district(x.get("name")) == name
                    and norm_state(x.get("address", {}).get("state") or x.get("name")) == norm_state(state)):
                return float(x["lat"]), float(x["lon"]), x["display_name"]
    return None


def apply_districts(insts, rows, nom, now):
    """Rejected campus matches and town-only colleges go to their district centre."""
    with REJECTED.open(encoding="utf-8") as fh:
        rejected = {r["inst_key"]: r["rejected_match"] for r in csv.DictReader(fh)}
    centres = {}
    if DISTRICTS.exists():
        with DISTRICTS.open(encoding="utf-8") as fh:
            centres = {(r["district"], r["state"]): r for r in csv.DictReader(fh)}
    missed, unknown = [], set()
    for r in insts:
        row = rows[r["inst_key"]]
        bad = row.get("precision") == "campus" and row.get("matched") == rejected.get(r["inst_key"])
        if not bad and row.get("precision") != "city":
            continue
        district, state = r.get("district"), r.get("state") or r.get("nirf_state")
        key = (district, state)
        if district and key not in centres and key not in unknown:
            hit = district_centre(nom, district, state)
            if not hit:
                unknown.add(key)
            if hit:
                centres[key] = dict(district=district, state=state, lat=f"{hit[0]:.5f}", lon=f"{hit[1]:.5f}",
                                    matched=hit[2], fetched_at=now())
                with DISTRICTS.open("w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, DISTRICT_COLS)
                    w.writeheader()
                    w.writerows(centres[k] for k in sorted(centres))
        c = centres.get(key)
        if c:
            row.update(lat=c["lat"], lon=c["lon"], precision="district", source="nominatim", matched=c["matched"],
                       km_from_city="", fetched_at=c["fetched_at"])
            continue
        if district:
            missed.append(f"{district}, {state} ({r['inst_key']})")
        if bad:                                              # no district to use: back to the town
            row.update(lat=row["city_lat"], lon=row["city_lon"], precision="city", source="open-meteo",
                       matched=row["city_matched"], km_from_city="", fetched_at=now())
    save(rows)
    p = [x.get("precision") for x in rows.values()]
    print(f"districts: {len(centres)} looked up; campus {p.count('campus')}, district {p.count('district')}, "
          f"town {p.count('city')}")
    if missed:
        print("district not found:", *missed, sep="\n  ")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cities-only", action="store_true")
    ap.add_argument("--districts-only", action="store_true")
    args = ap.parse_args()
    insts, rows = load()
    s = requests.Session()
    s.headers.update(UA)
    now = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # noqa: E731

    if args.districts_only:
        apply_districts(insts, rows, Nominatim(s), now)
        return

    # 1. cities (Open-Meteo): every institution, once
    cache, t = {}, time.time()
    for r in insts:
        k = r["inst_key"]
        if k in rows and rows[k].get("city_lat"):
            continue
        state = r.get("state") or r.get("nirf_state")
        hit = None
        for place in (r.get("nirf_city"), r.get("district")):
            key = (place, state)
            if place and key not in cache:
                cache[key] = open_meteo(place, state, s)
                time.sleep(0.15)
            hit = cache.get(key)
            if hit:
                break
        row = rows.setdefault(k, {"inst_key": k})
        if hit:
            row.update(city_lat=f"{hit[0]:.5f}", city_lon=f"{hit[1]:.5f}", city_matched=hit[2])
            if not row.get("lat"):
                row.update(lat=row["city_lat"], lon=row["city_lon"], precision="city", source="open-meteo",
                           matched=hit[2], fetched_at=now())
    save(rows)
    n_city = sum(1 for r in rows.values() if r.get("city_lat"))
    print(f"cities: {n_city}/{len(insts)} institutions placed in {time.time() - t:.0f}s", flush=True)
    if args.cities_only:
        return

    # 2. campuses (Nominatim): one request a second
    nom, t, tried = Nominatim(s), time.time(), 0
    todo = [r for r in insts
            if rows[r["inst_key"]].get("precision") != "campus" and not rows[r["inst_key"]].get("query")]
    for i, r in enumerate(todo, 1):
        k, row = r["inst_key"], rows[r["inst_key"]]
        state = norm_state(r.get("state") or r.get("nirf_state"))
        queries = [f"{r['nirf_name']}, {r['nirf_city']}" if r.get("nirf_city") else r["nirf_name"]]
        if r.get("aishe_name") and r["aishe_name"].lower() != r["nirf_name"].lower():
            queries.append(r["aishe_name"])
        found = None
        for q in queries:
            tried += 1
            for x in nom.search(q):
                if norm_state(x.get("address", {}).get("state")) != state:
                    continue
                lat, lon = float(x["lat"]), float(x["lon"])
                dist = km(lat, lon, float(row["city_lat"]), float(row["city_lon"])) if row.get("city_lat") else None
                if dist is not None and dist > MAX_KM:
                    continue
                found = (lat, lon, x["display_name"], dist, q)
                break
            if found:
                break
        row["query"] = " | ".join(queries)
        if found:
            row.update(lat=f"{found[0]:.6f}", lon=f"{found[1]:.6f}", precision="campus", source="nominatim",
                       matched=found[2][:200], km_from_city="" if found[3] is None else f"{found[3]:.1f}",
                       query=found[4], fetched_at=now())
        if i % 25 == 0 or i == len(todo):
            save(rows)
            n = sum(1 for x in rows.values() if x.get("precision") == "campus")
            print(f"campuses: {i}/{len(todo)} looked up, {n} found, {tried} requests, {time.time() - t:.0f}s",
                  flush=True)
    save(rows)

    # 3. places Open-Meteo did not know (district names mostly): ask Nominatim for the district, then the city
    for r in insts:
        row = rows[r["inst_key"]]
        if row.get("city_lat"):
            continue
        state = r.get("state") or r.get("nirf_state")
        for place in (r.get("district"), r.get("nirf_city")):
            if not place:
                continue
            hit = next((x for x in nom.search(f"{place}, {state}")
                        if norm_state(x.get("address", {}).get("state")) == norm_state(state)), None)
            if hit:
                row.update(city_lat=f"{float(hit['lat']):.5f}", city_lon=f"{float(hit['lon']):.5f}",
                           city_matched=hit["display_name"][:120])
                if not row.get("lat"):
                    row.update(lat=row["city_lat"], lon=row["city_lon"], precision="city", source="nominatim",
                               matched=row["city_matched"], fetched_at=now())
                break
    # 4. campuses accepted before their city was known: same distance check now, else back to the city
    for row in rows.values():
        if row.get("precision") == "campus" and not row.get("km_from_city") and row.get("city_lat"):
            dist = km(float(row["lat"]), float(row["lon"]), float(row["city_lat"]), float(row["city_lon"]))
            if dist > MAX_KM:
                row.update(lat=row["city_lat"], lon=row["city_lon"], precision="city", source="open-meteo",
                           matched=row["city_matched"], km_from_city="", fetched_at=now())
            else:
                row["km_from_city"] = f"{dist:.1f}"
    save(rows)

    # 5. hand-checked rejections and town-only colleges: the district centre
    apply_districts(insts, rows, nom, now)


if __name__ == "__main__":
    main()
