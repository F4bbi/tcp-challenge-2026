"""Classifica e spareggi su casi costruiti a mano."""

from __future__ import annotations

from app.standings import MatchRec, PlayerRef, compute_standings, game_rows_from_matches


def P(*ids, ritirati=()):
    return [PlayerRef(i, f"Nome{i}", f"Cognome{i}", i in ritirati) for i in ids]


def table(players, matches):
    rows = compute_standings(players, game_rows_from_matches(matches))
    return rows, {r.player_id: r for r in rows}


def test_points_for_each_outcome():
    _, t = table(P(1, 2, 3, 4, 5, 6), [
        MatchRec(1, 1, 2, "A", "A"),   # 2–0
        MatchRec(1, 3, 4, "A", "P"),   # 1,5–0,5
        MatchRec(1, 5, 6, "A", "B"),   # 1–1
    ])
    assert (t[1].punti, t[2].punti) == (2, 0)
    assert (t[3].punti, t[4].punti) == (1.5, 0.5)
    assert (t[5].punti, t[6].punti) == (1, 1)
    assert (t[1].gare_vinte, t[3].gare_vinte, t[4].gare_vinte, t[5].gare_vinte) == (2, 1, 0, 1)


def test_missing_result_is_zero_zero_but_counts_as_played():
    _, t = table(P(1, 2), [MatchRec(1, 1, 2)])
    assert t[1].punti == t[2].punti == 0
    assert t[1].avversari == [2] and t[1].sfide == 1


def test_bye_two_points_no_buchholz_no_wins():
    _, t = table(P(1, 2, 3), [MatchRec(1, 1, 2, "A", "A"), MatchRec(1, 3, None)])
    assert t[3].punti == 2 and t[3].bye == 1 and t[3].gare_vinte == 0
    assert t[3].buchholz == 0 and t[3].sfide == 0


def test_buchholz_uses_current_opponent_points():
    # R1: 1 batte 2, 3 batte 4. R2: 1 batte 3, 2 batte 4.
    _, t = table(P(1, 2, 3, 4), [
        MatchRec(1, 1, 2, "A", "A"), MatchRec(1, 3, 4, "A", "A"),
        MatchRec(2, 1, 3, "A", "A"), MatchRec(2, 2, 4, "A", "A"),
    ])
    assert t[1].punti == 4 and t[1].buchholz == 2 + 2   # avversari 2 (2 pt) e 3 (2 pt)
    assert t[4].buchholz == 2 + 2                     # avversari 3 e 2


def test_buchholz_breaks_tie():
    # 1 e 3 hanno 2 punti; l'avversario di 1 (2) ha poi fatto punti, quello di 3 (4) no.
    rows, t = table(P(1, 2, 3, 4, 5, 6), [
        MatchRec(1, 1, 2, "A", "A"), MatchRec(1, 3, 4, "A", "A"), MatchRec(1, 5, 6, "P", "P"),
        MatchRec(2, 2, 5, "A", "A"), MatchRec(2, 4, 6, "B", "B"),
    ])
    assert t[1].punti == t[3].punti == 2
    assert t[1].buchholz > t[3].buchholz
    order = [r.player_id for r in rows]
    assert order.index(1) < order.index(3)


def test_head_to_head_applied_when_tied():
    # Simmetria costruita: 1 e 2 si sono affrontati (2 vince 1,5–0,5) e hanno identici punti e Buchholz.
    # R1: 1-2 (2 vince 1,5–0,5), 3-4 (3 vince 1,5–0,5)
    # R2: 1-4 (1 vince 1,5–0,5), 2-3 (3 vince 1,5–0,5)  -> 1=2, 2=2, 3=3, 4=1
    # R3: 1-3 (1 vince 2–0),     2-4 (2 vince 2–0)      -> 1=4, 2=4, 3=3, 4=1
    # Buchholz: 1 -> 2(4)+4(1)+3(3)=8 ; 2 -> 1(4)+3(3)+4(1)=8   pari!
    rows, t = table(P(1, 2, 3, 4), [
        MatchRec(1, 1, 2, "B", "P"), MatchRec(1, 3, 4, "A", "P"),
        MatchRec(2, 1, 4, "A", "P"), MatchRec(2, 2, 3, "B", "P"),
        MatchRec(3, 1, 3, "A", "A"), MatchRec(3, 2, 4, "A", "A"),
    ])
    assert (t[1].punti, t[1].buchholz) == (t[2].punti, t[2].buchholz) == (4, 8)
    assert t[2].scontro_diretto == 1.5 and t[1].scontro_diretto == 0.5
    order = [r.player_id for r in rows]
    assert order[:2] == [2, 1]
    assert t[2].posizione == 1 and t[1].posizione == 2


def test_head_to_head_skipped_if_not_all_met_then_games_won():
    # 1 e 2 pari su punti e Buchholz ma non si sono mai incontrati -> si passa alle gare vinte.
    # 1: vince 1–1 con due vittorie? no: 1–1 = 1 vinta 1 persa (gare vinte 1)
    # 2: due pareggi = 1 punto (gare vinte 0)
    rows, t = table(P(1, 2, 3, 4), [
        MatchRec(1, 1, 3, "A", "B"),   # 1–1, 1 gara vinta a testa
        MatchRec(1, 2, 4, "P", "P"),   # 1–1, 0 gare vinte
    ])
    assert t[1].punti == t[2].punti == 1 and t[1].buchholz == t[2].buchholz == 1
    assert t[1].scontro_diretto is None and t[2].scontro_diretto is None
    order = [r.player_id for r in rows]
    assert order.index(1) < order.index(2)
    assert order.index(3) < order.index(4)


def test_full_tie_same_position_alphabetical():
    players = [PlayerRef(1, "Zeno", "Verdi"), PlayerRef(2, "Anna", "Bianchi"),
               PlayerRef(3, "Carlo", "Rossi"), PlayerRef(4, "Dario", "Neri")]
    rows, t = table(players, [MatchRec(1, 1, 3, "P", "P"), MatchRec(1, 2, 4, "P", "P")])
    assert all(r.posizione == 1 for r in rows)
    assert [r.player_id for r in rows] == [2, 4, 3, 1]  # Bianchi, Neri, Rossi, Verdi


def test_positions_after_tie():
    rows, _ = table(P(1, 2, 3, 4), [MatchRec(1, 1, 2, "A", "A"), MatchRec(1, 3, 4, "A", "A")])
    # 1 e 3: 2 punti, Buchholz 0, non si sono incontrati, 2 gare vinte -> pari (pos 1)
    assert [r.posizione for r in rows] == [1, 1, 3, 3]


def test_withdrawn_stay_in_standings_and_count_for_buchholz():
    _, t = table(P(1, 2, ritirati=(2,)), [MatchRec(1, 1, 2, "B", "B")])
    assert t[2].ritirato and t[2].punti == 2
    assert t[1].buchholz == 2


def test_no_matches():
    rows, _ = table(P(1, 2, 3), [])
    assert [r.posizione for r in rows] == [1, 1, 1]
