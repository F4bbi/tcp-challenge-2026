"""Classifica e spareggi. Funzioni pure: nessun accesso al DB.

Ingresso: una riga `GameRow` per ogni (giocatore, sfida) — è esattamente ciò che restituisce
la view SQL `v_game_points`. La funzione `game_rows_from_matches` produce le stesse righe
in Python (usata nei test e nelle simulazioni).

Criteri, in ordine:
  1. punti
  2. Buchholz: somma dei punti attuali degli avversari affrontati (il bye non contribuisce)
  3. scontro diretto: tra i giocatori ancora pari su (punti, Buchholz), mini-classifica con i
     soli incontri fra loro — applicato SOLO se tutti i giocatori del gruppo si sono affrontati
     tra loro (per due giocatori: se si sono incontrati); altrimenti il criterio viene saltato
  4. numero di gare vinte
Pari su tutto: stessa posizione, ordine alfabetico per cognome e nome.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import Iterable

from .outcomes import PUNTI_BYE, games_won, match_points


@dataclass(frozen=True)
class GameRow:
    player_id: int
    round: int
    opponent_id: int | None  # None = bye
    punti: float
    gare_vinte: int
    ha_risultato: bool


@dataclass(frozen=True)
class MatchRec:
    """Una sfida con il suo eventuale risultato (None = non ancora inserito / 0–0)."""
    round: int
    player_a: int
    player_b: int | None
    andata: str | None = None
    ritorno: str | None = None


@dataclass(frozen=True)
class PlayerRef:
    id: int
    nome: str = ""
    cognome: str = ""
    ritirato: bool = False


@dataclass
class StandingRow:
    player_id: int
    posizione: int = 0
    punti: float = 0.0
    buchholz: float = 0.0
    scontro_diretto: float | None = None  # None = criterio non applicato
    gare_vinte: int = 0
    sfide: int = 0  # sfide disputate (bye esclusi)
    bye: int = 0
    ritirato: bool = False
    avversari: list[int] = field(default_factory=list)


def game_rows_from_matches(matches: Iterable[MatchRec]) -> list[GameRow]:
    rows: list[GameRow] = []
    for m in matches:
        if m.player_b is None:
            rows.append(GameRow(m.player_a, m.round, None, PUNTI_BYE, 0, True))
            continue
        if m.andata is None or m.ritorno is None:
            rows.append(GameRow(m.player_a, m.round, m.player_b, 0.0, 0, False))
            rows.append(GameRow(m.player_b, m.round, m.player_a, 0.0, 0, False))
            continue
        pa, pb = match_points(m.andata, m.ritorno)
        rows.append(GameRow(m.player_a, m.round, m.player_b, pa, games_won(m.andata, m.ritorno, "A"), True))
        rows.append(GameRow(m.player_b, m.round, m.player_a, pb, games_won(m.andata, m.ritorno, "B"), True))
    return rows


def compute_standings(players: Iterable[PlayerRef], rows: Iterable[GameRow]) -> list[StandingRow]:
    players = list(players)
    rows = list(rows)
    info = {p.id: p for p in players}
    table: dict[int, StandingRow] = {p.id: StandingRow(player_id=p.id, ritirato=p.ritirato) for p in players}

    for r in rows:
        st = table.get(r.player_id)
        if st is None:  # riga di un giocatore sconosciuto: ignorata
            continue
        st.punti += r.punti
        st.gare_vinte += r.gare_vinte
        if r.opponent_id is None:
            st.bye += 1
        else:
            st.sfide += 1
            st.avversari.append(r.opponent_id)

    for st in table.values():
        st.buchholz = sum(table[o].punti for o in st.avversari if o in table)

    # Scontro diretto, per gruppi pari su (punti, Buchholz).
    groups: dict[tuple[float, float], list[int]] = {}
    for st in table.values():
        groups.setdefault((st.punti, st.buchholz), []).append(st.player_id)
    for members in groups.values():
        if len(members) < 2:
            continue
        mset = set(members)
        met = {(r.player_id, r.opponent_id) for r in rows if r.player_id in mset and r.opponent_id in mset}
        if not all((a, b) in met for a, b in combinations(members, 2)):
            continue
        mini = {pid: 0.0 for pid in members}
        for r in rows:
            if r.player_id in mset and r.opponent_id in mset:
                mini[r.player_id] += r.punti
        for pid in members:
            table[pid].scontro_diretto = mini[pid]

    def merit(st: StandingRow) -> tuple:
        return (-st.punti, -st.buchholz, -(st.scontro_diretto or 0.0), -st.gare_vinte)

    def alpha(st: StandingRow) -> tuple:
        p = info[st.player_id]
        return (p.cognome.casefold(), p.nome.casefold(), p.id)

    ordered = sorted(table.values(), key=lambda s: (merit(s), alpha(s)))
    prev = None
    for i, st in enumerate(ordered, start=1):
        key = merit(st)
        st.posizione = i if key != prev else ordered[i - 2].posizione
        prev = key
    return ordered
