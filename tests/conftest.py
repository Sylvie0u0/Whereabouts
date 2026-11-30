from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whereabouts import RouteBook  # noqa: E402

TZ = timezone(timedelta(hours=-5))


@pytest.fixture
def book() -> RouteBook:
    return RouteBook((ROOT / "examples" / "routes.txt").read_text(encoding="utf-8"))


@pytest.fixture
def t0() -> datetime:
    return datetime(2026, 3, 2, 12, 0, tzinfo=TZ)
