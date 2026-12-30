"""Straight-line miles between US cities, using coordinates from the Census Bureau."""
import csv
import unicodedata
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

from filtering.locations import Place

EARTH_RADIUS_MILES = 3959


def city_key(name: str) -> str:
    """One spelling per city: no accents or periods, and "St" for "Saint"."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = plain.lower().replace(".", "").split()
    return " ".join({"saint": "st", "ft": "fort", "mt": "mount"}.get(w, w) for w in words)


@lru_cache(maxsize=1)
def _cities() -> dict[tuple[str, str], tuple[float, float]]:
    with open(Path(__file__).with_name("us_cities.csv"), encoding="utf-8") as f:
        return {(row["state"], row["city"]): (float(row["lat"]), float(row["lon"]))
                for row in csv.DictReader(f)}


def coordinates(place: Place) -> tuple[float, float] | None:
    """None when the city is missing or not in the Census file."""
    if place.city is None or place.state is None:
        return None
    return _cities().get((place.state, city_key(place.city)))


def miles_between(a: Place, b: Place) -> int | None:
    start, end = coordinates(a), coordinates(b)
    if start is None or end is None:
        return None
    lat1, lon1, lat2, lon2 = map(radians, (*start, *end))
    # The haversine formula: distance along the surface of a sphere.
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return round(2 * EARTH_RADIUS_MILES * asin(sqrt(h)))
