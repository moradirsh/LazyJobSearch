"""Builds src/filtering/us_cities.csv from two US Census Gazetteer files.

Only needed to refresh the data. Download the "Places" and "County Subdivisions"
zips from census.gov (Gazetteer Files, 2024), then run:
    python tools/build_cities.py places.zip county_subdivisions.zip
"""
import csv
import io
import re
import sys
import zipfile
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))
from filtering.distance import city_key  # noqa: E402

KINDS = r" (city|town|village|borough|municipality|township|CDP|comunidad|urbana)$"
# In these states many well-known towns are only in the county subdivisions file.
TOWN_STATES = {"CT", "MA", "ME", "NH", "NJ", "NY", "PA", "RI", "VT"}


def read(path: str) -> list[dict]:
    """Rows, largest land area first, so the bigger place wins a shared name."""
    with zipfile.ZipFile(path) as z:
        text = z.read(z.namelist()[0]).decode("utf-8-sig")
    rows = [{k.strip(): v.strip() for k, v in row.items()}
            for row in csv.DictReader(io.StringIO(text), delimiter="\t")]
    return sorted(rows, key=lambda r: int(r["ALAND"]), reverse=True)


def clean(name: str) -> str:
    merged = "(balance)" in name or name.endswith(("government", "urban county"))
    name = re.sub(r" \(.*?\)", "", name)
    name = re.sub(KINDS, "", name).removeprefix("Urban ")
    # Merged city-counties: "Athens-Clarke County unified government" -> "Athens"
    return re.split(r"[-/]", name)[0] if merged else name


places, towns = read(sys.argv[1]), read(sys.argv[2])
cities = {}
# Cities and towns first, then unincorporated places, then townships.
ordered = ([r for r in places if not r["NAME"].endswith("CDP")]
           + [r for r in places if r["NAME"].endswith("CDP")]
           + [r for r in towns if r["USPS"] in TOWN_STATES
              and r["NAME"].endswith((" town", " township"))])
for row in ordered:
    point = (round(float(row["INTPTLAT"]), 3), round(float(row["INTPTLONG"]), 3))
    cities.setdefault((row["USPS"].lower(), city_key(clean(row["NAME"]))), point)
for (state, city), point in list(cities.items()):
    if city.endswith(" city"):  # people write "Boise", the Census writes "Boise City"
        cities.setdefault((state, city.removesuffix(" city")), point)

with open(SRC / "filtering" / "us_cities.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow(["state", "city", "lat", "lon"])
    writer.writerows([*key, *point] for key, point in sorted(cities.items()))
print(f"wrote {len(cities)} places")
