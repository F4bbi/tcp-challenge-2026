from __future__ import annotations

from app.names import Persona, display_labels, surname_labels


def test_display_full_name():
    d = display_labels([Persona(1, "Mario", "Rossi"), Persona(2, "Luca", "Bianchi")])
    assert d == {1: "Mario Rossi", 2: "Luca Bianchi"}


def test_display_true_homonyms_numbered():
    d = display_labels([Persona(1, "Mario", "Rossi"), Persona(2, "Mario", "Rossi")])
    assert d == {1: "Mario Rossi", 2: "Mario Rossi (2)"}


def test_surname_progressive():
    s = surname_labels([
        Persona(1, "Mario", "Rossi"), Persona(2, "Luca", "Rossi"),
        Persona(3, "Anna", "Verdi"), Persona(4, "Anna", "Verdi"),
        Persona(5, "Marco", "Neri"), Persona(6, "Matteo", "Neri"), Persona(7, "Ugo", "Neri"),
        Persona(8, "Sara", "Bianchi"),
    ])
    assert s[1] == "Rossi M." and s[2] == "Rossi L."
    assert s[3] == "Verdi Anna" and s[4] == "Verdi Anna (2)"
    assert s[5] == "Neri Marco" and s[6] == "Neri Matteo" and s[7] == "Neri U."
    assert s[8] == "Bianchi"


def test_surname_case_insensitive():
    s = surname_labels([Persona(1, "Mario", "De Luca"), Persona(2, "Paolo", "de luca")])
    assert s == {1: "De Luca M.", 2: "de luca P."}
