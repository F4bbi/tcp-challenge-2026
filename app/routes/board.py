"""Tabellone per il proiettore: guscio + frammento dati aggiornato ogni 5 secondi."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Request

from .. import tournament as T
from ..main import get_conn, render

router = APIRouter()

VISTE = ("abbinamenti", "indice", "classifica")
# Sul proiettore ogni vista mostra tutte le righe in colonne affiancate (sul telefono diventano
# un'unica tabella). Si usano al massimo MAX_COLONNE colonne, con almeno RIGHE_MIN righe l'una;
# se le righe sono tante il CSS riduce il carattere per farle stare sullo schermo.
RIGHE_MIN = 16
MAX_COLONNE = {"abbinamenti": 2, "indice": 3, "classifica": 3}


def _chunks(items: list, size: int) -> list[list]:
    return [items[i:i + size] for i in range(0, len(items), size)] or [[]]


def _columns(items: list, max_cols: int) -> list[list]:
    """Divide in colonne bilanciate (es. 24 tavoli → 12 + 12, non 16 + 8)."""
    if not items:
        return [[]]
    rows = max(RIGHE_MIN, -(-len(items) // max_cols))
    ncols = -(-len(items) // rows)
    return _chunks(items, -(-len(items) // ncols))


def board_data(conn: sqlite3.Connection, override_rounds: int | None) -> dict:
    num_rounds = T.planned_rounds(conn, override_rounds)
    players = T.get_players(conn)
    labels, _ = T.labels(players)
    numero = T.open_round(conn)
    last = T.last_round(conn)
    mostrato = numero or (last or None)

    matches = T.round_matches(conn, mostrato) if mostrato else []
    tavoli = [m for m in matches if not m.is_bye]
    bye = next((m for m in matches if m.is_bye), None)
    mancanti = sum(1 for m in tavoli if not m.has_result)

    indice = []
    for m in tavoli:
        indice.append((labels[m.a.id], m.a, m.tavolo))
        indice.append((labels[m.b.id], m.b, m.tavolo))
    if bye:
        indice.append((labels[bye.a.id], bye.a, "BYE"))
    indice.sort(key=lambda x: (x[1].cognome.casefold(), x[1].nome.casefold(), x[1].id))

    classifica = T.standings(conn, players)
    by_id = {p.id: p for p in players}
    podio = T.podio(conn, override_rounds, classifica)

    presenti, iscritti = T.checkin_counts(conn)
    return {
        "checkin": last == 0,          # prima del round 1: conferma presenza
        "presenti": presenti,
        "iscritti": iscritti,
        "numero": numero,
        "mostrato": mostrato,
        "aperto": numero is not None,
        "concluso": numero is None and last >= num_rounds,
        "num_rounds": num_rounds,
        "labels": labels,
        "tavoli_colonne": _columns(tavoli, MAX_COLONNE["abbinamenti"]),
        "n_tavoli": len(tavoli),
        "mancanti": mancanti,
        "bye": bye,
        "indice_colonne": _columns(indice, MAX_COLONNE["indice"]),
        "classifica_colonne": _columns(classifica, MAX_COLONNE["classifica"]),
        "nascoste": podio.nascoste,   # posizioni del podio ancora da svelare: niente nome
        "players": by_id,
    }


@router.get("/")
@router.get("/tabellone")
def tabellone(request: Request, vista: str = "", conn=Depends(get_conn)):
    data = board_data(conn, request.app.state.settings.num_rounds)
    return render(request, "board/tabellone.html", vista_fissa=vista if vista in VISTE else "", **data)


@router.get("/tabellone/dati")
def tabellone_dati(request: Request, conn=Depends(get_conn)):
    data = board_data(conn, request.app.state.settings.num_rounds)
    resp = render(request, "board/_dati.html", **data)
    resp.headers["Cache-Control"] = "no-store"
    return resp
