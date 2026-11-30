"""Coordinates -> a place name.

Two steps, local first:

1. **Known places** (offline). You keep a short list of your own places with a radius:
   `place: Home = 40.7411, -73.9897, 150m` in the route book. A fix inside a radius is that place.
   Nothing leaves the machine.
2. **Reverse geocoding** (optional, online) with OpenStreetMap Nominatim for anywhere else.
   Coordinates are rounded first (default 3 decimals ≈ 100 m) so the exact position isn't sent,
   results are cached, and requests are throttled to 1 per second as Nominatim's usage policy asks.

Only the standard library is used. The HTTP call is injectable, so tests never hit the network.
"""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

__all__ = ["KnownPlace", "Fix", "haversine_m", "nearest_known", "ReverseGeocoder", "Locator"]

EARTH_R = 6_371_008.8  # mean Earth radius, metres


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class KnownPlace:
    name: str
    lat: float
    lon: float
    radius_m: float = 150.0


@dataclass
class Fix:
    """The answer to "where is this coordinate?"."""
    name: Optional[str]                 # "Home", "Blue Bottle Coffee", "Riverside" … or None
    source: str                         # "known" | "osm" | "none"
    distance_m: Optional[float] = None  # to the known place's centre (known places only)
    area: Optional[str] = None          # area from the route book, when it can tell
    city: Optional[str] = None          # from OSM address details
    address: Dict[str, str] = field(default_factory=dict)


def nearest_known(lat: float, lon: float, places: List[KnownPlace]) -> Optional[Tuple[KnownPlace, float]]:
    """The closest known place whose radius contains the point, with its distance."""
    best: Optional[Tuple[KnownPlace, float]] = None
    for p in places:
        d = haversine_m(lat, lon, p.lat, p.lon)
        if d <= p.radius_m and (best is None or d < best[1]):
            best = (p, d)
    return best


def _http_json(url: str, headers: Dict[str, str], timeout: float) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 (https only, fixed host)
        return json.loads(r.read().decode("utf-8"))


class ReverseGeocoder:
    """OpenStreetMap Nominatim reverse geocoding with rounding, caching and a 1 req/s throttle.

    `user_agent` is required by Nominatim's usage policy: name your app and give a contact.
    """

    URL = "https://nominatim.openstreetmap.org/reverse"
    # Most specific first: what a person would call "where I am".
    NAME_KEYS = ("amenity", "shop", "tourism", "leisure", "building", "university", "school",
                 "neighbourhood", "quarter", "suburb", "hamlet", "village", "town", "city")
    CITY_KEYS = ("city", "town", "village", "hamlet", "municipality", "county")

    def __init__(self, user_agent: str, language: str = "en", precision: int = 3, timeout: float = 8.0,
                 fetch: Optional[Callable[[str, Dict[str, str], float], dict]] = None,
                 min_interval: float = 1.0) -> None:
        if not user_agent or "python" in user_agent.lower():
            raise ValueError("Nominatim needs a real User-Agent, e.g. 'my-app/1.0 (me@example.com)'")
        self.user_agent, self.language, self.precision, self.timeout = user_agent, language, precision, timeout
        self._fetch = fetch or _http_json
        self._cache: Dict[Tuple[float, float], Optional[dict]] = {}
        self._lock = threading.Lock()
        self._last = 0.0
        self.min_interval = min_interval

    def lookup(self, lat: float, lon: float) -> Optional[dict]:
        """Raw Nominatim result for the rounded point (cached), or None on any failure."""
        key = (round(lat, self.precision), round(lon, self.precision))
        with self._lock:
            if key in self._cache:
                return self._cache[key]
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            q = urllib.parse.urlencode({"lat": key[0], "lon": key[1], "format": "jsonv2",
                                        "addressdetails": 1, "zoom": 18, "accept-language": self.language})
            try:
                data = self._fetch(f"{self.URL}?{q}", {"User-Agent": self.user_agent}, self.timeout)
                data = data if isinstance(data, dict) and not data.get("error") else None
            except Exception:  # noqa: BLE001  offline / rate-limited / bad JSON: just "don't know"
                data = None
            self._cache[key] = data
            return data

    def name(self, lat: float, lon: float) -> Tuple[Optional[str], Optional[str], Dict[str, str]]:
        """(short place name, city, address dict)."""
        data = self.lookup(lat, lon)
        if not data:
            return None, None, {}
        addr = {k: str(v) for k, v in (data.get("address") or {}).items()}
        name = data.get("name") or next((addr[k] for k in self.NAME_KEYS if addr.get(k)), None)
        city = next((addr[k] for k in self.CITY_KEYS if addr.get(k)), None)
        return name or None, city, addr


class Locator:
    """Known places first, then (optionally) OpenStreetMap; adds the route-book area when it can."""

    def __init__(self, book=None, geocoder: Optional[ReverseGeocoder] = None,
                 places: Optional[List[KnownPlace]] = None) -> None:
        self.book = book
        self.geocoder = geocoder
        self.places = list(places if places is not None else (book.known_places if book is not None else []))

    def locate(self, lat: float, lon: float) -> Fix:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError(f"not a coordinate: {lat}, {lon}")
        hit = nearest_known(lat, lon, self.places)
        if hit:
            p, d = hit
            return Fix(p.name, "known", round(d, 1), area=self._area(p.name))
        if self.geocoder is None:
            return Fix(None, "none")
        name, city, addr = self.geocoder.name(lat, lon)
        if not name and not city:
            return Fix(None, "none")
        area = self._area(name) or self._area(city) or self._area(" ".join(addr.values()))
        return Fix(name or city, "osm", area=area, city=city, address=addr)

    def _area(self, text: Optional[str]) -> Optional[str]:
        return self.book.area_of(text) if self.book is not None and text else None
