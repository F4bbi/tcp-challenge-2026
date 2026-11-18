"""Esiti delle gare: conversione punto di vista <-> formato canonico, punteggi, formattazione.

Formato canonico salvato nel DB, per ciascuna gara (andata e ritorno):
    'A' = ha vinto il giocatore A, 'B' = ha vinto il giocatore B, 'P' = pareggio.

Formato "personale", come lo inserisce lo studente dal proprio punto di vista:
    'vinto' | 'pari' | 'perso'
"""

from __future__ import annotations

from typing import Literal

Canonico = Literal["A", "B", "P"]
Personale = Literal["vinto", "pari", "perso"]
Lato = Literal["A", "B"]

CANONICI: tuple[str, ...] = ("A", "B", "P")
PERSONALI: tuple[str, ...] = ("vinto", "pari", "perso")

ETICHETTE_PERSONALI = {"vinto": "Ho vinto", "pari": "Pareggio", "perso": "Ho perso"}

PUNTI_BYE = 2.0


def altro_lato(lato: Lato) -> Lato:
    return "B" if lato == "A" else "A"


def to_canonical(personale: str, lato: Lato) -> Canonico:
    """Converte l'esito dichiarato da chi gioca sul `lato` indicato nel formato A/B/P."""
    if lato not in ("A", "B"):
        raise ValueError(f"lato non valido: {lato!r}")
    if personale == "pari":
        return "P"
    if personale == "vinto":
        return lato
    if personale == "perso":
        return altro_lato(lato)
    raise ValueError(f"esito non valido: {personale!r}")


def to_personal(canonico: str, lato: Lato) -> Personale:
    """Inverso di `to_canonical`: come vede l'esito chi gioca sul `lato` indicato."""
    if lato not in ("A", "B"):
        raise ValueError(f"lato non valido: {lato!r}")
    if canonico == "P":
        return "pari"
    if canonico == lato:
        return "vinto"
    if canonico == altro_lato(lato):
        return "perso"
    raise ValueError(f"esito non valido: {canonico!r}")


def game_points(canonico: str, lato: Lato) -> float:
    """Punti di una singola gara per chi gioca sul `lato` indicato."""
    return {"vinto": 1.0, "pari": 0.5, "perso": 0.0}[to_personal(canonico, lato)]


def match_points(andata: str, ritorno: str) -> tuple[float, float]:
    """Punti della sfida (andata + ritorno) come coppia (punti_A, punti_B)."""
    return (
        game_points(andata, "A") + game_points(ritorno, "A"),
        game_points(andata, "B") + game_points(ritorno, "B"),
    )


def games_won(andata: str, ritorno: str, lato: Lato) -> int:
    return int(andata == lato) + int(ritorno == lato)


def fmt_points(x: float) -> str:
    """Formatta un punteggio all'italiana: 2 -> '2', 1.5 -> '1,5', 0.5 -> '0,5'."""
    if float(x).is_integer():
        return str(int(x))
    return f"{x:.1f}".replace(".", ",")


def describe_score(andata: str, ritorno: str, lato: Lato) -> str:
    """Punteggio della sfida dal punto di vista di `lato` (prima i suoi punti), es. '1,5 a 0,5'."""
    pa, pb = match_points(andata, ritorno)
    mine, theirs = (pa, pb) if lato == "A" else (pb, pa)
    return f"{fmt_points(mine)} a {fmt_points(theirs)}"
