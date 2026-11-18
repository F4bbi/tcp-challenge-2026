"""Inversione del punto di vista e formattazione."""

from __future__ import annotations

import itertools

import pytest

from app.outcomes import (describe_score, fmt_points, game_points, match_points, to_canonical,
                          to_personal)


@pytest.mark.parametrize("personale,lato,atteso", [
    ("vinto", "A", "A"), ("perso", "A", "B"), ("pari", "A", "P"),
    ("vinto", "B", "B"), ("perso", "B", "A"), ("pari", "B", "P"),
])
def test_to_canonical(personale, lato, atteso):
    assert to_canonical(personale, lato) == atteso


@pytest.mark.parametrize("personale", ["vinto", "pari", "perso"])
@pytest.mark.parametrize("lato", ["A", "B"])
def test_roundtrip(personale, lato):
    assert to_personal(to_canonical(personale, lato), lato) == personale


def test_a_and_b_agree_on_same_reality():
    """Se A dice 'ho vinto' e B dice 'ho perso' il risultato canonico è lo stesso."""
    inverse = {"vinto": "perso", "perso": "vinto", "pari": "pari"}
    for pa, pr in itertools.product(["vinto", "pari", "perso"], repeat=2):
        from_a = (to_canonical(pa, "A"), to_canonical(pr, "A"))
        from_b = (to_canonical(inverse[pa], "B"), to_canonical(inverse[pr], "B"))
        assert from_a == from_b


@pytest.mark.parametrize("andata,ritorno,atteso", [
    ("A", "A", (2, 0)), ("A", "P", (1.5, 0.5)), ("A", "B", (1, 1)),
    ("P", "A", (1.5, 0.5)), ("P", "P", (1, 1)), ("P", "B", (0.5, 1.5)),
    ("B", "A", (1, 1)), ("B", "P", (0.5, 1.5)), ("B", "B", (0, 2)),
])
def test_match_points_all_nine(andata, ritorno, atteso):
    assert match_points(andata, ritorno) == atteso
    assert sum(match_points(andata, ritorno)) == 2


def test_game_points():
    assert game_points("A", "A") == 1 and game_points("A", "B") == 0 and game_points("P", "B") == 0.5


def test_fmt_points():
    assert [fmt_points(x) for x in (0, 0.5, 1, 1.5, 2, 10.5)] == ["0", "0,5", "1", "1,5", "2", "10,5"]


def test_describe_score_from_each_side():
    assert describe_score("A", "P", "A") == "1,5 a 0,5"
    assert describe_score("A", "P", "B") == "0,5 a 1,5"
    assert describe_score("A", "B", "B") == "1 a 1"


def test_invalid_values():
    with pytest.raises(ValueError):
        to_canonical("boh", "A")
    with pytest.raises(ValueError):
        to_canonical("vinto", "C")
    with pytest.raises(ValueError):
        to_personal("X", "A")
