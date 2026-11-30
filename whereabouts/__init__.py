"""Whereabouts — location awareness for chat assistants.

- `RouteBook`: a plain-text book of places, travel times, aliases and areas (shortest paths).
- `Locator`:   coordinates -> place name (your own places first, OpenStreetMap optional).
- `Tracker`:   "where is the user now" — place · activity · until, with a teleport check.

Standard library only. Python 3.9+.
"""
from __future__ import annotations

from .geo import Fix, KnownPlace, Locator, ReverseGeocoder, haversine_m, nearest_known
from .routes import Route, RouteBook, fmt_minutes
from .status import MemoryStore, Result, SQLiteStore, Status, Tracker, extract_marker, parse_marker

__version__ = "0.1.0"
__all__ = ["Fix", "KnownPlace", "Locator", "ReverseGeocoder", "haversine_m", "nearest_known",
           "Route", "RouteBook", "fmt_minutes",
           "MemoryStore", "Result", "SQLiteStore", "Status", "Tracker", "extract_marker", "parse_marker"]
