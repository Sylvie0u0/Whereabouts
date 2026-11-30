"""A tiny, human-editable route book: places, travel times, aliases and areas.

The whole book is plain text, one entry per line, so a person (or an LLM summarizing a chat)
can read and append to it. English and Chinese keywords both work:

    Home -> Library = 15 min walk          # a route (both directions)
    Home → Airport = 1.5 h  taxi           # minutes or hours: 20min / 3.5 小时 / 1.5h
    alias: dorm, my room, 宿舍 = Home       # other names for a known place
    area: Riverside = Home, Library, Riverside   # places (or plain keywords) in one area
    片区：Old Town = Museum, Old Town
    place: Home = 40.7411, -73.9897, 150m  # coordinates + radius, for geo.Locator (地点：…)

Lines that don't parse are ignored, so the book can also hold comments or notes.
"""
from __future__ import annotations

import heapq
import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .geo import KnownPlace

__all__ = ["Route", "RouteBook", "fmt_minutes"]

_HOURS = {"小时", "h", "hr", "hrs", "hour", "hours"}
_ROUTE = re.compile(
    r"^\s*(?P<a>[^=#]+?)\s*(?:→|->|—>|=>|—|－|-)\s*(?P<b>[^=#]+?)\s*[=:：]\s*"
    r"(?P<n>\d+(?:\.\d+)?)\s*(?:(?P<u>分钟|分|minutes?|mins?|m|小时|hours?|hrs?|h)(?![a-z]))?\s*(?P<note>.*)$",
    re.IGNORECASE,
)
_ALIAS = re.compile(r"^\s*(?:alias|别名)\s*[:：]\s*(?P<a>.+?)\s*[=＝]\s*(?P<b>.+?)\s*$", re.IGNORECASE)
_AREA = re.compile(r"^\s*(?:area|片区)\s*[:：]\s*(?P<a>.+?)\s*[=＝]\s*(?P<b>.+?)\s*$", re.IGNORECASE)
_PLACE = re.compile(r"^\s*(?:place|地点)\s*[:：]\s*(?P<a>.+?)\s*[=＝]\s*(?P<lat>-?\d+(?:\.\d+)?)\s*[,，]\s*"
                    r"(?P<lon>-?\d+(?:\.\d+)?)\s*(?:[,，]\s*(?P<r>\d+(?:\.\d+)?)\s*m?)?\s*$", re.IGNORECASE)
_SPLIT = re.compile(r"\s*[、,，/]\s*")


def _key(s: Optional[str]) -> str:
    """Normalize a place name for comparison: no whitespace, lower case."""
    return re.sub(r"\s+", "", s or "").lower()


def fmt_minutes(m: int, lang: str = "en") -> str:
    """90 -> '1 h 30 min' / '1 小时 30 分钟'."""
    zh = lang == "zh"
    if m < 60:
        return f"{m} 分钟" if zh else f"{m} min"
    h, r = divmod(m, 60)
    if zh:
        return f"{h} 小时" + (f" {r} 分钟" if r else "")
    return f"{h} h" + (f" {r} min" if r else "")


@dataclass(frozen=True)
class Route:
    a: str
    b: str
    minutes: int
    note: str = ""


class RouteBook:
    """Parsed view of a route-book text. Cheap to rebuild; call `RouteBook(text)` after edits."""

    def __init__(self, text: str = "") -> None:
        self.text = text or ""
        self.routes: List[Route] = []
        self.aliases: Dict[str, str] = {}
        self.areas: Dict[str, List[str]] = {}
        self.known_places: List[KnownPlace] = []
        for line in self.text.splitlines():
            if line.lstrip().startswith("#"):
                continue
            line = re.sub(r"\s+#.*$", "", line)          # trailing "  # comment"
            m = _PLACE.match(line)
            if m:
                lat, lon = float(m["lat"]), float(m["lon"])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    self.known_places.append(KnownPlace(m["a"].strip(), lat, lon, float(m["r"] or 150)))
                continue
            m = _ALIAS.match(line)
            if m:
                for name in _SPLIT.split(m["a"]):
                    if name:
                        self.aliases[_key(name)] = m["b"].strip()
                continue
            m = _AREA.match(line)
            if m:
                self.areas[m["a"].strip()] = [x for x in _SPLIT.split(m["b"]) if x]
                continue
            m = _ROUTE.match(line)
            if m:
                n = float(m["n"])
                unit = (m["u"] or "min").lower()
                minutes = round(n * 60) if unit in _HOURS else round(n)
                self.routes.append(Route(m["a"].strip(), m["b"].strip(), minutes, m["note"].strip()))
        self._graph: Dict[str, List[Tuple[str, int]]] = {}
        for r in self.routes:
            self._graph.setdefault(r.a, []).append((r.b, r.minutes))
            self._graph.setdefault(r.b, []).append((r.a, r.minutes))

    # ---------- names ----------
    @property
    def places(self) -> List[str]:
        """Every place in a route or a `place:` line, in first-seen order."""
        seen: List[str] = []
        for x in [n for r in self.routes for n in (r.a, r.b)] + [p.name for p in self.known_places]:
            if x not in seen:
                seen.append(x)
        return seen

    def match(self, name: Optional[str]) -> Optional[str]:
        """Map free text to a known place: exact, alias, or an unambiguous substring.

        >>> RouteBook("Home -> Library = 15 min").match("home")
        'Home'
        """
        k = _key(name)
        if not k:
            return None
        known = self.places
        alias = self.aliases.get(k)
        if alias and alias in known:
            return alias
        for n in known:
            if _key(n) == k:
                return n
        hits = [n for n in known if k in _key(n) or _key(n) in k]
        return hits[0] if len(hits) == 1 else None

    def area_of(self, name: Optional[str]) -> Optional[str]:
        """Which area a place is in. Known places are matched first; otherwise an area keyword
        inside the name counts ("the noodle shop in Old Town" -> "Old Town")."""
        if not name:
            return None
        known = self.match(name)
        if known:
            for area, members in self.areas.items():
                if _key(known) in {_key(x) for x in members}:
                    return area
        k = _key(name)
        for area, members in self.areas.items():
            if any(len(mk) >= 2 and mk in k for mk in (_key(x) for x in members + [area])):
                return area
        return None

    # ---------- travel time ----------
    def travel_minutes(self, a: Optional[str], b: Optional[str]) -> Optional[int]:
        """Fastest travel time between two places (Dijkstra over all routes). None if unknown."""
        a, b = self.match(a), self.match(b)
        if not a or not b:
            return None
        if a == b:
            return 0
        dist = {a: 0}
        queue = [(0, a)]
        while queue:
            d, u = heapq.heappop(queue)
            if u == b:
                return d
            if d > dist.get(u, 1 << 30):
                continue
            for v, w in self._graph.get(u, []):
                if d + w < dist.get(v, 1 << 30):
                    dist[v] = d + w
                    heapq.heappush(queue, (d + w, v))
        return None

    def area_minutes(self, a: str, b: str) -> Optional[int]:
        """Fastest time between any known place of area `a` and any known place of area `b`."""
        best: Optional[int] = None
        for x in self.areas.get(a, []):
            for y in self.areas.get(b, []):
                m = self.travel_minutes(x, y) if self.match(x) and self.match(y) else None
                if m is not None and (best is None or m < best):
                    best = m
        return best

    def min_minutes(self, a: Optional[str], b: Optional[str]) -> Optional[int]:
        """Travel time if the route book knows it; otherwise fall back to the two areas."""
        m = self.travel_minutes(a, b)
        if m is not None:
            return m
        a1, a2 = self.area_of(a), self.area_of(b)
        if a1 and a2 and a1 != a2:
            return self.area_minutes(a1, a2)
        return None

    # ---------- editing ----------
    def with_routes(self, lines: Iterable[str]) -> Tuple["RouteBook", int]:
        """Append new route lines (e.g. learned from chat). Skips bad lines and pairs already known.
        Returns (new book, number added)."""
        have = {tuple(sorted((_key(r.a), _key(r.b)))) for r in self.routes}
        added: List[str] = []
        for line in lines or []:
            line = str(line).strip()
            got = RouteBook(line).routes
            if not got:
                continue
            pair = tuple(sorted((_key(got[0].a), _key(got[0].b))))
            if pair in have or pair[0] == pair[1]:
                continue
            have.add(pair)
            added.append(line)
        if not added:
            return self, 0
        return RouteBook(self.text.rstrip("\n") + "\n" + "\n".join(added)), len(added)
