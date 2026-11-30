"""Walk through the three parts. Run from the repo root:  python examples/demo.py"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from whereabouts import Locator, RouteBook, Tracker  # noqa: E402

book = RouteBook((Path(__file__).parent / "routes.txt").read_text(encoding="utf-8"))
print("places:", ", ".join(book.places))
print("dorm -> Pier 9:", book.travel_minutes("dorm", "Pier 9"), "min")

loc = Locator(book)                         # offline: known places only
print("47.6554, -122.3037 ->", loc.locate(47.6554, -122.3037))

tz = timezone(timedelta(hours=-8))
t0 = datetime(2026, 3, 2, 12, 0, tzinfo=tz)
tracker = Tracker(book, tz=tz)
print(tracker.apply_marker("Library | studying | 2h", now=t0).message)
print(tracker.apply_marker("Pier 9 | dinner | 19:00", now=t0 + timedelta(minutes=10)).message)   # teleport
print(tracker.pop_warning())
print(tracker.context_block(now=t0 + timedelta(minutes=10)))

zh = Tracker(book, tz=tz, lang="zh")
zh.apply_marker("宿舍 -> Union Station | 坐车 |", now=t0)
print(zh.context_block(now=t0 + timedelta(minutes=5)))
print(zh.context_block(now=t0 + timedelta(minutes=40)))
