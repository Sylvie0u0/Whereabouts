"""Where is the user now? A small state machine for "place · activity · until when".

Built for chat assistants: the model writes one marker at the end of a reply,

    [status: Library | studying | 2h]            place | activity | minutes, "2h" or "HH:MM"
    [status: Home -> Station | taxi | ]          on the way (arrival time comes from the route book)
    [status: Old Town | lunch | 13:30 | confirm] the user confirmed a jump that looked impossible

and the code does the rest, so the model never has to do time arithmetic:

- "30 min" / "until 13:30" become absolute times; 01:00 "until 06:30" means tomorrow.
- Leaving out the place keeps the last one (dinner is over, but they are still at home);
  an arrival time that has passed means they arrived.
- **Teleport check**: a new place that is too far from the last one for the time elapsed is
  rejected with a message telling the model to ask first (route book, else areas).
- An activity ends at its time, but the place stays valid for `ttl_hours`.
- `context_block()` renders all of it as a short paragraph for the system prompt.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Dict, List, Optional, Tuple, Union

from .routes import RouteBook, fmt_minutes

__all__ = ["Status", "Result", "MemoryStore", "SQLiteStore", "Tracker", "parse_marker"]


@dataclass(frozen=True)
class Status:
    created_at: datetime                   # timezone-aware
    place: Optional[str] = None
    activity: Optional[str] = None
    until: Optional[datetime] = None       # end of activity, or ETA when on the way
    destination: Optional[str] = None
    note: Optional[str] = None
    source: str = "model"                  # "model" | "user" | "wrong" (user said it was wrong)

    @property
    def empty(self) -> bool:
        return self.source == "wrong" or not any((self.place, self.activity, self.until, self.destination, self.note))


@dataclass(frozen=True)
class Result:
    ok: bool
    message: str
    status: Optional[Status] = None


# ---------------------------------------------------------------- storage
class MemoryStore:
    """Keeps history in a list. Good for tests and short-lived processes."""

    def __init__(self) -> None:
        self.history: List[Status] = []

    def current(self) -> Optional[Status]:
        return self.history[-1] if self.history else None

    def add(self, st: Status) -> Status:
        self.history.append(st)
        return st


class SQLiteStore:
    """Append-only history in one SQLite table (`whereabouts_status`)."""

    def __init__(self, path: Union[str, "sqlite3.Connection"] = ":memory:") -> None:
        self.conn = path if isinstance(path, sqlite3.Connection) else sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self.conn.execute("""CREATE TABLE IF NOT EXISTS whereabouts_status (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, place TEXT, activity TEXT,
                until TEXT, destination TEXT, note TEXT, source TEXT NOT NULL)""")
            self.conn.commit()

    def current(self) -> Optional[Status]:
        with self._lock:
            r = self.conn.execute("SELECT created_at, place, activity, until, destination, note, source "
                                  "FROM whereabouts_status ORDER BY id DESC LIMIT 1").fetchone()
        if not r:
            return None
        iso = lambda s: datetime.fromisoformat(s) if s else None  # noqa: E731
        return Status(iso(r[0]), r[1], r[2], iso(r[3]), r[4], r[5], r[6])

    def add(self, st: Status) -> Status:
        iso = lambda d: d.astimezone(timezone.utc).isoformat(timespec="seconds") if d else None  # noqa: E731
        with self._lock:
            self.conn.execute("INSERT INTO whereabouts_status (created_at, place, activity, until, destination, note, source) "
                              "VALUES (?,?,?,?,?,?,?)", (iso(st.created_at), st.place, st.activity, iso(st.until),
                                                         st.destination, st.note, st.source))
            self.conn.commit()
        return st


# ---------------------------------------------------------------- wording
TEXT: Dict[str, Dict[str, str]] = {
    "en": {
        "unknown_place": "place unknown", "on_way": "on the way: {a} → {b}", "until": "until", "eta": "ETA",
        "left": "{span} left", "past": "{span} ago", "by_user": "Set by the user at {time}", "by_model": "Noted by you at {time}",
        "today": "", "tomorrow": "tomorrow ", "yesterday": "yesterday ",
        "head": "[Where the user is] ", "none": "Nothing recorded yet. ",
        "hint": "If the user's recent messages make it clear where they are or what they're doing, end your reply with one "
                "[status: place | activity | duration] line (if they didn't say how long, estimate how long that usually takes); "
                "if it's unclear and relevant, just ask them naturally.",
        "wrong": "What you noted before (\"{note}\") was wrong, the user said; it has been cleared. ",
        "arrived": "they should have arrived at {where} by {time}",
        "ended": "\"{what} until {time}\" has ended",
        "this": "that", "at_now": "At {where} (noted {time}). {ended}; what they're doing now is unclear. ",
        "stale": "{span} ago they were at {where}; this may be out of date. ",
        "old": "\n(This was {span} ago and may be out of date — don't treat it as what they're doing now. {hint})",
        "busy": " Until then, judge progress by how long this usually takes — don't ask whether it's done after just a few minutes.",
        "saved": "Noted: {text}", "cleared": "Cleared",
        "teleport": "Not saved. They were at {origin} {span} ago, and {origin} → {place} takes at least {need}. "
                    "The times don't add up — ask them how they got there and where they are now; "
                    "once they confirm, write the marker again with a 4th field \"confirm\".",
        "warn_prefix": "Your last status wasn't saved: ",
    },
    "zh": {
        "unknown_place": "地点不确定", "on_way": "在路上：{a} → {b}", "until": "到", "eta": "预计到达",
        "left": "还有 {span}", "past": "已经过了 {span}", "by_user": "{time} 她自己改的", "by_model": "{time} 你记的",
        "today": "", "tomorrow": "明天 ", "yesterday": "昨天 ",
        "head": "【她的现在】", "none": "还没有记录。",
        "hint": "从她最近的消息看得出她现在在哪、在做什么，这次回复最后就写一行 [status: 地点 | 在做什么 | 多久] 记下来"
                "（她没说多久就按这件事通常要的时间估）；"
                "看不出来、又和话题有关时，再自然地问她。",
        "wrong": "你之前记的「{note}」，她说你记错了，已经清空。",
        "arrived": "她 {time} 应该已经到 {where} 了",
        "ended": "之前记的「{what} 到 {time}」已经结束了",
        "this": "这件事", "at_now": "在 {where}（{time} 记的）。{ended}，她现在在做什么不确定。",
        "stale": "{span}前记的是 {where}，可能已过时。",
        "old": "\n（这是 {span}前的记录，可能已过时，不要当成她现在的状态。{hint}）",
        "busy": "到点之前按这件事通常要的时间来判断进度，不要几分钟后就问她做完没有。",
        "saved": "已记下：{text}", "cleared": "已清空",
        "teleport": "没有记下。她上次在{origin}（{span}前），{origin}到{place}最快要 {need}，时间对不上。"
                    "先问她是怎么过去的、现在到底在哪；她确认之后再写一次，最后加一栏「确认」。",
        "warn_prefix": "你上一条想记的状态没有记下：",
    },
}

_HHMM = re.compile(r"^\s*(\d{1,2})[:：](\d{2})\s*$")
_ARROW = re.compile(r"\s*(?:→|->|—>|=>)\s*")


def parse_marker(body: str) -> Dict[str, object]:
    """`Home -> Station | taxi | 20 | confirm` -> dict of Tracker.update() arguments."""
    parts = [x.strip() for x in re.split(r"[|｜]", body)] + [""] * 4
    where, what, how_long, flag = parts[:4]
    args: Dict[str, object] = {"activity": what or None}
    if _ARROW.search(where):
        a, b = _ARROW.split(where, maxsplit=1)
        args["place"], args["destination"] = a.strip() or None, b.strip() or None
    else:
        args["place"] = where or None
    if _HHMM.match(how_long):
        args["until"] = how_long
    else:
        m = re.search(r"\d+(?:\.\d+)?", how_long)
        if m:
            n = float(m.group())
            args["minutes"] = n * 60 if re.search(r"小时|h", how_long, re.I) else n
    args["confirmed"] = "确认" in flag or "confirm" in flag.lower()
    return args


# ---------------------------------------------------------------- tracker
class Tracker:
    """Keeps the user's current status; all time maths and the teleport check live here.

    `tz` is the user's timezone (for "13:30" and for display); `now` can be passed to every
    method, which keeps tests deterministic.
    """

    def __init__(self, book: Optional[RouteBook] = None, store=None, tz: Optional[tzinfo] = None,
                 ttl_hours: float = 3.0, lang: str = "en", teleport_factor: float = 0.6) -> None:
        self.book = book or RouteBook()
        self.store = store or MemoryStore()
        self.tz = tz or datetime.now().astimezone().tzinfo
        self.ttl = timedelta(hours=ttl_hours)
        self.t = TEXT["zh" if lang == "zh" else "en"]
        self.lang = "zh" if lang == "zh" else "en"
        self.teleport_factor = teleport_factor
        self._warning: Optional[str] = None

    # ---------- helpers ----------
    def _now(self, now: Optional[datetime]) -> datetime:
        return (now or datetime.now(timezone.utc)).astimezone(self.tz)

    def _span(self, delta: timedelta) -> str:
        return fmt_minutes(max(1, round(delta.total_seconds() / 60)), self.lang)

    def _time(self, dt: datetime, now: datetime) -> str:
        dt = dt.astimezone(self.tz)
        day = {0: self.t["today"], 1: self.t["tomorrow"], -1: self.t["yesterday"]}.get(
            (dt.date() - now.date()).days, f"{dt:%m/%d} ")
        return f"{day}{dt:%H:%M}"

    def _until(self, until: Optional[str], minutes, now: datetime) -> Optional[datetime]:
        if minutes not in (None, ""):
            try:
                return now + timedelta(minutes=float(minutes))
            except (TypeError, ValueError):
                pass
        m = _HHMM.match(str(until or ""))
        if m and int(m[1]) < 24 and int(m[2]) < 60:
            dt = now.replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
            if dt < now - timedelta(minutes=30):          # 01:00 "until 06:30" is tomorrow
                dt += timedelta(days=1)
            return dt
        return None

    # ---------- reading ----------
    def current(self) -> Optional[Status]:
        st = self.store.current()
        return None if st is None or st.empty else st

    def describe(self, st: Optional[Status], now: Optional[datetime] = None, with_age: bool = True) -> str:
        """One line: `Library · studying · until 15:00 (1 h left)`."""
        if st is None or st.empty:
            return ""
        now, t = self._now(now), self.t
        where = t["on_way"].format(a=st.place or "?", b=st.destination) if st.destination else (st.place or t["unknown_place"])
        parts = [where] + ([st.activity] if st.activity else [])
        if st.until:
            tail = t["left"].format(span=self._span(st.until - now)) if st.until > now \
                else t["past"].format(span=self._span(now - st.until))
            lp, rp = ("(", ")") if self.lang == "en" else ("（", "）")
            parts.append(f"{t['eta'] if st.destination else t['until']} {self._time(st.until, now)} {lp}{tail}{rp}"
                         .replace(" （", "（"))
        text = " · ".join(parts)
        if st.note:
            text += (". " if self.lang == "en" else "。") + st.note
        if with_age:
            who = t["by_user"] if st.source == "user" else t["by_model"]
            text += (". " if self.lang == "en" else "。") + who.format(time=self._time(st.created_at, now))
        return text

    def context_block(self, now: Optional[datetime] = None) -> str:
        """The paragraph to put in the system prompt."""
        now, t = self._now(now), self.t
        raw = self.store.current()
        if raw is not None and raw.source == "wrong":
            return t["head"] + t["wrong"].format(note=raw.note or "?") + t["hint"]
        st = self.current()
        if st is None:
            return t["head"] + t["none"] + t["hint"]
        age = now - st.created_at
        place_fresh = age <= self.ttl or (st.until is not None and st.until > now)
        if st.until and st.until <= now:
            if st.destination:
                where = st.destination
                ended = t["arrived"].format(where=where, time=self._time(st.until, now))
            else:
                where = st.place or t["unknown_place"]
                ended = t["ended"].format(what=st.activity or t["this"], time=self._time(st.until, now))
            if place_fresh:
                ended = ended[0].upper() + ended[1:] if self.lang == "en" else ended
                return t["head"] + t["at_now"].format(where=where, time=self._time(st.created_at, now), ended=ended) + t["hint"]
            return t["head"] + t["stale"].format(span=self._span(age), where=where) + t["hint"]
        line = t["head"] + self.describe(st, now) + ("." if self.lang == "en" else "。")
        if st.activity and st.until and st.until > now and not st.destination:
            line += t["busy"]                      # don't rush: "are you done yet?" five minutes in
        if not place_fresh:
            line += t["old"].format(span=self._span(age), hint=t["hint"])
        return line

    # ---------- writing ----------
    def update(self, place: Optional[str] = None, activity: Optional[str] = None, *, until: Optional[str] = None,
               minutes=None, destination: Optional[str] = None, note: Optional[str] = None, source: str = "model",
               confirmed: bool = False, wrong: bool = False, now: Optional[datetime] = None) -> Result:
        now, book, t = self._now(now), self.book, self.t
        prev = self.current()
        clean = lambda s: (s or "").strip() or None  # noqa: E731
        place, activity, destination, note = clean(place), clean(activity), clean(destination), clean(note)
        place = book.match(place) or place if place else None
        destination = book.match(destination) or destination if destination else None

        if wrong and source == "user":            # the "that's wrong" button
            old = re.sub(r"\s?[（(][^（）()]*(?:left|ago|还有|已经过了)[^（）()]*[）)]", "", self.describe(prev, now, False)) if prev else None
            return Result(True, t["cleared"], self.store.add(Status(now, note=old, source="wrong")))

        arrived = bool(prev and prev.destination and prev.until and prev.until <= now)
        if not place and prev:
            if not destination:                    # only the activity changed: keep the place
                if prev.destination and not arrived:
                    place, destination = prev.place, prev.destination
                else:
                    place = prev.destination if arrived else prev.place
            else:                                  # "leaving for X": start from where they were
                place = prev.destination if arrived else prev.place

        end = self._until(until, minutes, now)
        if not end and prev and destination and destination == prev.destination and prev.until:
            end = prev.until                       # same trip: keep the ETA
        if not end and destination and place:
            mins = book.travel_minutes(place, destination)
            if mins:
                end = now + timedelta(minutes=mins)

        # teleport check (only for the model; the user is always right)
        if source == "model" and prev and place and not confirmed:
            origin = (prev.destination if arrived else prev.place)
            if origin and (book.match(origin) or origin) != (book.match(place) or place):
                need = book.min_minutes(origin, place)
                elapsed = now - prev.created_at
                if need and elapsed < timedelta(minutes=need * self.teleport_factor):
                    msg = t["teleport"].format(origin=origin, place=place, span=self._span(elapsed),
                                               need=fmt_minutes(need, self.lang))
                    return Result(False, msg)

        st = self.store.add(Status(now, place, activity, end, destination, note, source))
        return Result(True, t["saved"].format(text=self.describe(st, now, with_age=False)), st)

    def apply_marker(self, body: str, now: Optional[datetime] = None) -> Result:
        """Handle the model's `[status: …]`. A rejected update is kept as a warning for next turn."""
        res = self.update(**parse_marker(body), source="model", now=now)
        self._warning = None if res.ok else res.message
        return res

    def pop_warning(self) -> Optional[str]:
        """The rejection message to show the model on its next turn (once)."""
        w, self._warning = self._warning, None
        if not w:
            return None
        return self.t["warn_prefix"] + (w.split(". ", 1)[1] if self.lang == "en" else w.replace("没有记下。", ""))


MARKER = re.compile(r"\[\s*status\s*[:：]\s*([^\]\n]+)\]", re.IGNORECASE)


def extract_marker(reply: str) -> Tuple[str, Optional[str]]:
    """Split a model reply into (text without the marker, marker body or None)."""
    found = MARKER.findall(reply or "")
    return MARKER.sub("", reply or "").rstrip(), (found[-1].strip() if found else None)


__all__ += ["extract_marker", "MARKER", "TEXT"]
