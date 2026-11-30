from __future__ import annotations

from datetime import timedelta

import pytest

from conftest import TZ
from whereabouts import MemoryStore, SQLiteStore, Tracker, extract_marker, parse_marker

M = timedelta(minutes=1)


def test_parse_marker():
    assert parse_marker("Library | studying | 2h") == {"activity": "studying", "place": "Library", "minutes": 120, "confirmed": False}
    a = parse_marker("Home -> Station | bus | 13:30 | confirm")
    assert (a["place"], a["destination"], a["until"], a["confirmed"]) == ("Home", "Station", "13:30", True)
    assert parse_marker("宿舍 | 睡觉 | 30 | 确认")["confirmed"] is True


def test_extract_marker():
    text, body = extract_marker("ok see you there\n[status: Library | studying | 2h]")
    assert text == "ok see you there" and body == "Library | studying | 2h"
    assert extract_marker("no marker") == ("no marker", None)


def test_minutes_and_clock_times(book, t0):
    tr = Tracker(book, tz=TZ)
    st = tr.update("lib", "studying", minutes=30, now=t0).status
    assert st.place == "Library" and st.until == t0 + 30 * M
    late = t0.replace(hour=1)
    st = tr.update("dorm", "sleeping", until="06:30", now=late, confirmed=True).status
    assert st.until == late.replace(hour=6, minute=30)
    st = tr.update("dorm", "nap", until="11:45", now=t0).status          # slightly in the past: same day
    assert st.until == t0.replace(hour=11, minute=45)
    st = tr.update("dorm", "sleep", until="09:00", now=t0).status        # long past: tomorrow
    assert st.until == (t0 + timedelta(days=1)).replace(hour=9, minute=0)


def test_keeps_place_when_only_activity_changes(book, t0):
    tr = Tracker(book, tz=TZ)
    tr.update("Maple Hall", "cooking", now=t0)
    assert tr.update(activity="eating", now=t0 + 20 * M).status.place == "Maple Hall"


def test_trip_eta_from_route_book_and_arrival(book, t0):
    tr = Tracker(book, tz=TZ)
    tr.update("Maple Hall", now=t0)
    st = tr.update(destination="Union Station", activity="bus", now=t0 + M).status
    assert (st.place, st.destination, st.until) == ("Maple Hall", "Union Station", t0 + 26 * M)
    # still on the way: same trip keeps its ETA
    st = tr.update(activity="reading on the bus", now=t0 + 10 * M).status
    assert (st.destination, st.until) == ("Union Station", t0 + 26 * M)
    # after the ETA, a new activity happens at the destination
    assert tr.update(activity="coffee", now=t0 + 40 * M).status.place == "Union Station"


def test_teleport_is_rejected_then_confirmed(book, t0):
    tr = Tracker(book, tz=TZ)
    tr.apply_marker("Library | studying | 2h", now=t0)
    res = tr.apply_marker("Pier 9 | dinner |", now=t0 + 10 * M)
    assert not res.ok and "Pier 9" in res.message
    assert tr.current().place == "Library"
    warn = tr.pop_warning()
    assert warn.startswith("Your last status wasn't saved") and tr.pop_warning() is None
    assert tr.apply_marker("Pier 9 | dinner | | confirm", now=t0 + 11 * M).ok


def test_teleport_uses_areas_for_unknown_places(book, t0):
    tr = Tracker(book, tz=TZ)
    tr.update("a cafe on campus", now=t0)
    assert not tr.update("a bar downtown", now=t0 + 30 * M).ok
    assert tr.update("a bar downtown", now=t0 + 3 * 60 * M).ok         # enough time has passed


def test_teleport_allows_realistic_moves_and_user_is_always_right(book, t0):
    tr = Tracker(book, tz=TZ)
    tr.update("Library", now=t0)
    assert tr.update("Science Center", now=t0 + 6 * M).ok                # 8 min walk, 0.6 factor
    assert tr.update("Pier 9", source="user", now=t0 + 7 * M).ok


def test_wrong_button_clears_and_is_reported(book, t0):
    tr = Tracker(book, tz=TZ)
    tr.update("Library", "studying", minutes=60, now=t0)
    tr.update(source="user", wrong=True, now=t0 + M)
    assert tr.current() is None
    block = tr.context_block(now=t0 + 2 * M)
    assert "was wrong" in block and "Library · studying" in block and "left" not in block


def test_context_block_states(book, t0):
    tr = Tracker(book, tz=TZ, ttl_hours=3)
    assert "Nothing recorded yet" in tr.context_block(now=t0)
    tr.update("Library", "studying", minutes=60, now=t0)
    assert "until 13:00 (30 min left)" in tr.context_block(now=t0 + 30 * M)
    ended = tr.context_block(now=t0 + 90 * M)
    assert "At Library" in ended and "has ended" in ended
    assert "may be out of date" in tr.context_block(now=t0 + 5 * 60 * M)


def test_chinese_wording(book, t0):
    tr = Tracker(book, tz=TZ, lang="zh")
    tr.update("宿舍", "做饭", minutes=30, now=t0)
    assert tr.context_block(now=t0 + 10 * M).startswith("【她的现在】Maple Hall · 做饭 · 到 12:30（还有 20 分钟）")


@pytest.mark.parametrize("store", [MemoryStore, lambda: SQLiteStore(":memory:")])
def test_stores_round_trip(book, t0, store):
    tr = Tracker(book, store=store(), tz=TZ)
    tr.update("Library", "studying", minutes=45, now=t0)
    st = tr.current()
    assert (st.place, st.activity) == ("Library", "studying")
    assert st.until.astimezone(TZ) == t0 + 45 * M


def test_dont_rush_while_busy(book, t0):
    tr = Tracker(book, tz=TZ)
    tr.update("Maple Hall", "cooking", minutes=40, now=t0)
    assert "don't ask whether it's done" in tr.context_block(now=t0 + 5 * M)
    assert "don't ask whether it's done" not in tr.context_block(now=t0 + 50 * M)   # time's up: fine to ask
    tr.update(destination="Union Station", now=t0 + 60 * M)                         # travelling: no such line
    assert "don't ask whether it's done" not in tr.context_block(now=t0 + 65 * M)
    zh = Tracker(book, tz=TZ, lang="zh")
    zh.update("宿舍", "做饭", minutes=40, now=t0)
    assert "不要几分钟后就问她做完没有" in zh.context_block(now=t0 + 5 * M)
