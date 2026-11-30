from __future__ import annotations

import pytest

from whereabouts import KnownPlace, Locator, ReverseGeocoder, haversine_m


def test_haversine_known_distance():
    # one degree of latitude is about 111.2 km
    assert haversine_m(0, 0, 1, 0) == pytest.approx(111_195, rel=1e-3)
    assert haversine_m(10, 20, 10, 20) == 0


def test_known_place_wins_and_picks_the_closest(book):
    loc = Locator(book)
    fix = loc.locate(47.6554, -122.3037)
    assert (fix.name, fix.source, fix.area) == ("Maple Hall", "known", "Campus")
    assert fix.distance_m < 120


def test_outside_every_radius_without_geocoder(book):
    assert Locator(book).locate(0, 0).source == "none"


def test_bad_coordinates(book):
    with pytest.raises(ValueError):
        Locator(book).locate(123, 0)


class FakeHTTP:
    def __init__(self, payload):
        self.payload, self.urls, self.headers = payload, [], []

    def __call__(self, url, headers, timeout):
        self.urls.append(url)
        self.headers.append(headers)
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


OSM = {"name": "", "address": {"cafe": "x", "amenity": "Blue Kettle Cafe", "neighbourhood": "Old Pier",
                               "city": "Harbor City", "country": "Wonderland"}}


def test_reverse_geocoder_rounds_caches_and_sends_user_agent(book):
    http = FakeHTTP(OSM)
    geo = ReverseGeocoder("whereabouts-tests/0.1 (test@example.com)", fetch=http, min_interval=0)
    loc = Locator(book, geo)
    fix = loc.locate(40.123456, -70.987654)
    assert (fix.name, fix.source, fix.city, fix.area) == ("Blue Kettle Cafe", "osm", "Harbor City", "Harbor City")
    assert "lat=40.123" in http.urls[0] and "lon=-70.988" in http.urls[0]       # rounded before sending
    assert http.headers[0]["User-Agent"].startswith("whereabouts-tests")
    loc.locate(40.12349, -70.98761)                                              # same rounded cell
    assert len(http.urls) == 1


def test_reverse_geocoder_failure_is_just_unknown(book):
    geo = ReverseGeocoder("whereabouts-tests/0.1", fetch=FakeHTTP(OSError("offline")), min_interval=0)
    assert Locator(book, geo).locate(1, 1).source == "none"
    geo2 = ReverseGeocoder("whereabouts-tests/0.1", fetch=FakeHTTP({"error": "Unable to geocode"}), min_interval=0)
    assert Locator(book, geo2).locate(1, 1).source == "none"


def test_user_agent_is_required():
    with pytest.raises(ValueError):
        ReverseGeocoder("")
    with pytest.raises(ValueError):
        ReverseGeocoder("Python-urllib/3.12")


def test_known_places_can_be_passed_directly():
    loc = Locator(places=[KnownPlace("Office", 51.5, -0.12, 200)])
    assert loc.locate(51.5005, -0.1201).name == "Office"
