from __future__ import annotations

from whereabouts import RouteBook, fmt_minutes


def test_parse_units_and_notes():
    b = RouteBook("A -> B = 15 min walk\nB → C = 1.5 h train\nC - D = 20分钟坐车\nD -> E = 7\nnot a route\n# comment")
    assert [(r.a, r.b, r.minutes, r.note) for r in b.routes] == [
        ("A", "B", 15, "walk"), ("B", "C", 90, "train"), ("C", "D", 20, "坐车"), ("D", "E", 7, "")]


def test_unit_needs_a_word_boundary():
    # "m" must not eat the start of a note word
    assert RouteBook("A -> B = 15 museum ride").routes[0].minutes == 15
    assert RouteBook("A -> B = 15 museum ride").routes[0].note == "museum ride"


def test_match_alias_case_and_substring(book):
    assert book.match("宿舍") == "Maple Hall"
    assert book.match("my room") == "Maple Hall"
    assert book.match("library") == "Library"
    assert book.match("pier") == "Pier 9"
    assert book.match("nowhere") is None
    assert book.match("") is None


def test_ambiguous_substring_is_not_guessed():
    b = RouteBook("North Gym -> South Gym = 5 min")
    assert b.match("gym") is None


def test_shortest_path_goes_through_other_places(book):
    assert book.travel_minutes("dorm", "dorm") == 0
    assert book.travel_minutes("Library", "Science Center") == 8
    assert book.travel_minutes("Maple Hall", "Pier 9") == 25 + 150 + 15
    assert book.travel_minutes("Library", "Pier 9") == 12 + 25 + 150 + 15
    assert book.travel_minutes("Library", "Atlantis") is None


def test_areas(book):
    assert book.area_of("Library") == "Campus"
    assert book.area_of("the noodle place downtown") == "Harbor City"
    assert book.area_of("a cafe on campus") == "Campus"
    assert book.area_of("somewhere else") is None
    # unknown places: fall back to the fastest link between the two areas
    assert book.min_minutes("a cafe on campus", "a bar downtown") == 25 + 150


def test_with_routes_skips_known_pairs_and_junk(book):
    new, n = book.with_routes(["Library -> Maple Hall = 3 min", "Gym -> Library = 6 min", "hello", "X -> X = 1 min"])
    assert n == 1
    assert new.travel_minutes("Gym", "dorm") == 6 + 12
    assert book.travel_minutes("Gym", "dorm") is None      # the original is unchanged


def test_known_places_from_text(book):
    names = [p.name for p in book.known_places]
    assert names == ["Maple Hall", "Library"]
    assert book.known_places[1].radius_m == 80


def test_fmt_minutes():
    assert fmt_minutes(45) == "45 min"
    assert fmt_minutes(60) == "1 h"
    assert fmt_minutes(135, "zh") == "2 小时 15 分钟"
