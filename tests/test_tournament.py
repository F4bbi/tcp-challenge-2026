"""Servizi con SQLite: vincoli, idempotenza, UPSERT, backup, coerenza view/Python."""

from __future__ import annotations

import random
import sqlite3
import threading

import pytest

from app import tournament as T
from app.db import connect, immediate, init_db
from app.standings import MatchRec, PlayerRef, compute_standings, game_rows_from_matches


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "torneo.db"
    init_db(path)
    return path


@pytest.fixture
def conn(db_path):
    c = connect(db_path)
    yield c
    c.close()


def add_players(conn, n, start=0):
    """Importa n giocatori via CSV (l'unico modo per aggiungerli) e restituisce i loro id."""
    matricole = [f"{100000 + i}" for i in range(start, start + n)]
    report = T.import_players_csv(conn, "\n".join(f"{m};Nome{i};Cognome{i:03d}"
                                                  for i, m in zip(range(start, start + n), matricole)))
    assert not report.errori, report.errori
    T.set_tutti_presenti(conn)   # check-in di tutti, come farebbe l'admin
    return [T.get_player_by_matricola(conn, m).id for m in matricole]


def test_pragmas(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_init_is_idempotent(db_path):
    init_db(db_path)
    init_db(db_path)


def test_import_blocked_after_round_one_and_reopened_by_reset(conn, tmp_path):
    add_players(conn, 4)
    T.generate_round(conn, 1)
    rep = T.import_players_csv(conn, "555;Ritardatario;Rossi")
    assert rep.importati == 0 and rep.errori and "torneo già iniziato" in rep.errori[0][1]
    assert T.get_player_by_matricola(conn, "555") is None
    T.reset(conn, tmp_path, tieni_giocatori=True)
    assert T.import_players_csv(conn, "555;Ritardatario;Rossi").importati == 1


def test_import_csv_semicolon_bom_header(conn):
    text = "﻿matricola;nome;cognome\n111;Mario;Rossi\n222;Anna;Bianchi\n\n"
    rep = T.import_players_csv(conn, text)
    assert rep.importati == 2 and not rep.errori
    assert T.get_player_by_matricola(conn, "222").cognome == "Bianchi"
    # re-import: nessun duplicato, nessun errore
    rep = T.import_players_csv(conn, text)
    assert rep.importati == 0 and rep.gia_presenti == ["111", "222"]


def test_import_csv_trailing_empty_columns(conn):
    """Export di Excel: ';' finale o colonne vuote in fondo vengono ignorati."""
    rep = T.import_players_csv(conn, "matricola;nome;cognome;\n111;Mario;Rossi;\n222;Anna Maria;De Luca;;\n")
    assert rep.importati == 2 and not rep.errori
    assert T.get_player_by_matricola(conn, "222").nome == "Anna Maria"


def test_import_csv_rejects_extra_columns(conn):
    rep = T.import_players_csv(conn, "111;Mario;Rossi;m4r10\n")
    assert rep.errori and rep.errori[0][0] == 1 and "3 colonne" in rep.errori[0][1]
    assert T.get_players(conn) == []


def test_import_csv_errors_import_nothing(conn):
    rep = T.import_players_csv(conn, "111,Mario,Rossi\n222,Anna\n111,Ugo,Neri\n")
    assert [e[0] for e in rep.errori] == [2, 3]
    assert rep.importati == 0 and T.get_players(conn) == []


def test_generate_round_is_idempotent(conn):
    add_players(conn, 10)
    assert T.generate_round(conn, 1, 6).status == "creato"
    assert T.generate_round(conn, 1, 6).status == "round_aperto"
    assert conn.execute("SELECT COUNT(*) FROM rounds").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 5
    T.close_round(conn, 1)
    assert T.generate_round(conn, 1, 6).status == "gia_generato"
    assert T.generate_round(conn, 3, 6).status == "numero_errato"
    assert T.generate_round(conn, 2, 6).status == "creato"


def test_generate_round_concurrent_double_click(db_path):
    c = connect(db_path)
    add_players(c, 40)
    c.close()
    results, barrier = [], threading.Barrier(8)

    def click():
        cc = connect(db_path)
        barrier.wait()
        results.append(T.generate_round(cc, 1, 6).status)
        cc.close()

    threads = [threading.Thread(target=click) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["creato"] + ["round_aperto"] * 7
    c = connect(db_path)
    assert c.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 20


def test_db_rejects_player_twice_in_round(conn):
    a, b, c = add_players(conn, 3)
    conn.execute("INSERT INTO rounds (numero, stato, seed) VALUES (1, 'aperto', 0)")
    conn.execute("INSERT INTO matches (round, tavolo, player_a, player_b) VALUES (1, 1, ?, ?)", (a, b))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO matches (round, tavolo, player_a, player_b) VALUES (1, 2, ?, ?)", (c, a))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO matches (round, tavolo, player_a, player_b) VALUES (1, NULL, ?, NULL)", (b,))
    with pytest.raises(sqlite3.IntegrityError):  # stesso tavolo
        conn.execute("INSERT INTO matches (round, tavolo, player_a, player_b) VALUES (1, 1, ?, NULL)", (c,))


def test_only_one_open_round(conn):
    conn.execute("INSERT INTO rounds (numero, stato, seed) VALUES (1, 'aperto', 0)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO rounds (numero, stato, seed) VALUES (2, 'aperto', 0)")


def test_matches_are_immutable(conn):
    add_players(conn, 4)
    T.generate_round(conn, 1, 6)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE matches SET player_b = player_a")


def test_bye_has_no_result(conn):
    add_players(conn, 3)
    T.generate_round(conn, 1, 6)
    bye = conn.execute("SELECT id FROM matches WHERE player_b IS NULL").fetchone()[0]
    with pytest.raises(T.ResultError):
        T.save_result(conn, bye, "A", "A", "admin")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO results (match_id, esito_andata, esito_ritorno, inserito_da) VALUES (?, 'A','A','admin')", (bye,))


def _first_match(conn):
    return conn.execute("SELECT * FROM matches WHERE player_b IS NOT NULL ORDER BY tavolo LIMIT 1").fetchone()


def test_upsert_last_write_wins_and_log(conn):
    add_players(conn, 4)
    T.generate_round(conn, 1, 6)
    m = _first_match(conn)
    T.save_result(conn, m["id"], "A", "A", "A")
    T.save_result(conn, m["id"], "B", "P", "B")
    r = conn.execute("SELECT * FROM results WHERE match_id = ?", (m["id"],)).fetchone()
    assert (r["esito_andata"], r["esito_ritorno"], r["inserito_da"]) == ("B", "P", "B")
    assert conn.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 1
    assert len(T.result_history(conn, m["id"])) == 2


def test_submit_from_a_and_from_b(conn):
    add_players(conn, 4)
    T.generate_round(conn, 1, 6)
    m = _first_match(conn)
    # B dichiara: ho vinto l'andata, pareggio al ritorno → canonico: vince B, pareggio
    assert T.submit_personal_result(conn, m["player_b"], m["id"], "vinto", "pari") == "B"
    r = conn.execute("SELECT esito_andata, esito_ritorno, inserito_da FROM results WHERE match_id = ?",
                     (m["id"],)).fetchone()
    assert tuple(r) == ("B", "P", "B")


def test_first_submission_wins_admin_can_override(conn):
    add_players(conn, 4)
    T.generate_round(conn, 1, 6)
    m = _first_match(conn)
    T.submit_personal_result(conn, m["player_a"], m["id"], "vinto", "pari")
    # né l'avversario né lo stesso giocatore possono più modificarlo
    for pid in (m["player_b"], m["player_a"]):
        with pytest.raises(T.ResultError, match="già registrato"):
            T.submit_personal_result(conn, pid, m["id"], "vinto", "vinto")
    r = conn.execute("SELECT esito_andata, esito_ritorno FROM results WHERE match_id = ?", (m["id"],)).fetchone()
    assert tuple(r) == ("A", "P")
    assert len(T.result_history(conn, m["id"])) == 1       # i tentativi rifiutati non finiscono nello storico
    # l'admin corregge; dopo una cancellazione lo studente può di nuovo inviare
    T.save_result(conn, m["id"], "B", "B", "admin")
    assert T.match_for_player(conn, m["player_a"], 1).andata == "B"
    T.delete_result(conn, m["id"])
    T.submit_personal_result(conn, m["player_b"], m["id"], "pari", "pari")


def test_simultaneous_submissions_only_one_wins(db_path):
    c = connect(db_path)
    add_players(c, 2)
    T.generate_round(c, 1)
    m = _first_match(c)
    c.close()
    results, barrier = [], threading.Barrier(10)

    def send(i):
        cc = connect(db_path)
        pid = m["player_a"] if i % 2 else m["player_b"]
        barrier.wait()
        try:
            T.submit_personal_result(cc, pid, m["id"], "vinto", "perso")
            results.append("ok")
        except T.ResultError:
            results.append("rifiutato")
        cc.close()

    threads = [threading.Thread(target=send, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok"] + ["rifiutato"] * 9


def test_delete_result(conn):
    add_players(conn, 4)
    T.generate_round(conn, 1, 6)
    m = _first_match(conn)
    T.save_result(conn, m["id"], "A", "A", "admin")
    assert T.delete_result(conn, m["id"])
    assert not T.delete_result(conn, m["id"])
    assert T.missing_results(conn, 1) == 2
    assert [r["esito_andata"] for r in T.result_history(conn, m["id"])] == ["-", "A"]


def test_submit_rejects_other_players_match_and_closed_round(conn):
    ids = add_players(conn, 4)
    T.generate_round(conn, 1, 6)
    m = _first_match(conn)
    other = next(i for i in ids if i not in (m["player_a"], m["player_b"]))
    with pytest.raises(T.ResultError):
        T.submit_personal_result(conn, other, m["id"], "vinto", "vinto")
    T.close_round(conn, 1)
    with pytest.raises(T.ResultError, match="chiuso"):
        T.submit_personal_result(conn, m["player_a"], m["id"], "vinto", "vinto")
    # l'admin può sempre modificare
    T.save_result(conn, m["id"], "A", "A", "admin")


def test_close_round_and_backup(conn, tmp_path):
    add_players(conn, 6)
    T.generate_round(conn, 1, 6)
    out = T.close_and_generate(conn, 1, 6, tmp_path / "backups")
    assert out.chiuso and out.backup and out.backup.exists()
    assert out.generato.status == "creato"
    b = sqlite3.connect(out.backup)
    assert b.execute("SELECT COUNT(*) FROM matches WHERE round = 1").fetchone()[0] == 3
    b.close()
    # doppio clic: niente nuova chiusura, niente backup, niente round 3
    again = T.close_and_generate(conn, 1, 6, tmp_path / "backups")
    assert not again.chiuso and again.backup is None and again.generato.status == "round_aperto"
    assert T.last_round(conn) == 2


def test_tournament_ends(conn, tmp_path):
    add_players(conn, 4)
    T.generate_round(conn, 1, 2)
    T.close_and_generate(conn, 1, 2, tmp_path)
    out = T.close_and_generate(conn, 2, 2, tmp_path)
    assert out.chiuso and out.generato is None
    assert T.generate_round(conn, 3, 2).status == "torneo_concluso"


def test_withdrawn_not_paired(conn):
    ids = add_players(conn, 6)
    T.set_ritirato(conn, ids[0], True)
    T.generate_round(conn, 1, 6)
    in_round = {r[0] for r in conn.execute("SELECT player_id FROM participations WHERE round = 1")}
    assert ids[0] not in in_round and len(in_round) == 5


@pytest.mark.parametrize("n,seed", [(40, 1), (49, 2), (50, 3)])
def test_full_tournament_through_db(conn, tmp_path, n, seed):
    rng = random.Random(seed)
    add_players(conn, n)
    T.generate_round(conn, 1, 6, seed=seed)
    for rnd in range(1, 7):
        for m in conn.execute("SELECT id FROM matches WHERE round = ? AND player_b IS NOT NULL", (rnd,)).fetchall():
            if rng.random() < 0.97:  # qualche tavolo resta senza risultato (0–0)
                T.save_result(conn, m["id"], rng.choice("ABP"), rng.choice("ABP"), "admin")
        out = T.close_and_generate(conn, rnd, 6, tmp_path / "b", seed=seed + rnd)
        assert out.chiuso
        if rnd < 6:
            assert out.generato.ok and out.generato.rivincite == 0

    pairs = conn.execute("SELECT player_a, player_b FROM matches WHERE player_b IS NOT NULL").fetchall()
    keys = [frozenset((a, b)) for a, b in pairs]
    assert len(keys) == len(set(keys)), "rivincita"
    byes = conn.execute("SELECT player_a, COUNT(*) FROM matches WHERE player_b IS NULL GROUP BY player_a").fetchall()
    assert all(c == 1 for _, c in byes)
    assert len(list((tmp_path / "b").iterdir())) == 6

    # la view SQL e il calcolo Python danno la stessa classifica
    recs = [MatchRec(r["round"], r["player_a"], r["player_b"], r["esito_andata"], r["esito_ritorno"])
            for r in conn.execute("SELECT m.*, r.esito_andata, r.esito_ritorno FROM matches m "
                                  "LEFT JOIN results r ON r.match_id = m.id")]
    players = [PlayerRef(p.id, p.nome, p.cognome, p.ritirato) for p in T.get_players(conn)]
    expected = compute_standings(players, game_rows_from_matches(recs))
    assert [(s.player_id, s.punti, s.buchholz, s.posizione) for s in T.standings(conn)] == \
           [(s.player_id, s.punti, s.buchholz, s.posizione) for s in expected]


def test_view_points_all_nine_combinations(conn):
    from app.outcomes import match_points
    ids = add_players(conn, 18)
    conn.execute("INSERT INTO rounds (numero, stato, seed) VALUES (1, 'aperto', 0)")
    combos = [(x, y) for x in "ABP" for y in "ABP"]
    for t, (x, y) in enumerate(combos):
        a, b = ids[2 * t], ids[2 * t + 1]
        mid = conn.execute("INSERT INTO matches (round, tavolo, player_a, player_b) VALUES (1, ?, ?, ?)",
                           (t + 1, a, b)).lastrowid
        T.save_result(conn, mid, x, y, "admin")
        pts = dict(conn.execute("SELECT lato, punti FROM v_game_points WHERE match_id = ?", (mid,)).fetchall())
        assert (pts["A"], pts["B"]) == match_points(x, y)


def test_exports(conn):
    add_players(conn, 5)
    T.generate_round(conn, 1, 6)
    m = _first_match(conn)
    T.save_result(conn, m["id"], "A", "P", "admin")
    res = T.export_results_csv(conn)
    assert res.startswith("﻿round;tavolo;")
    assert "BYE" in res and ";1,5;0,5;" in res
    cls = T.export_standings_csv(conn)
    assert cls.startswith("﻿posizione;matricola;") and len(cls.strip().splitlines()) == 6


def _bonus_rows(conn):
    import csv as _csv
    import io as _io
    return list(_csv.DictReader(_io.StringIO(T.export_bonus_csv(conn).lstrip("\ufeff")), delimiter=";"))


def test_standings_csv_unchanged_columns(conn):
    add_players(conn, 2)
    header = T.export_standings_csv(conn).lstrip("\ufeff").splitlines()[0]
    assert header == "posizione;matricola;cognome;nome;punti;buchholz;scontro_diretto;gare_vinte;sfide;bye;ritirato"


def test_bonus_csv(conn, tmp_path):
    ids = add_players(conn, 7)
    assert all(r["bonus"] == "0" for r in _bonus_rows(conn))          # torneo non iniziato: nessun bonus
    T.generate_round(conn, 1, 2, seed=1)                                # 7 giocatori: 3 tavoli + 1 bye
    T.close_and_generate(conn, 1, 2, tmp_path)                         # round 1 chiuso SENZA risultati
    # round 2: tutti i tavoli con risultato
    for (mid,) in conn.execute("SELECT id FROM matches WHERE round = 2 AND player_b IS NOT NULL").fetchall():
        T.save_result(conn, mid, "A", "B", "admin")
    T.close_and_generate(conn, 2, 2, tmp_path)
    # tutti hanno una sfida del round 1 senza risultato, tranne chi al round 1 aveva il bye
    # (al round 2 ha giocato e il risultato c'è) → solo lui prende il bonus
    bye1 = conn.execute("SELECT player_a FROM matches WHERE round = 1 AND player_b IS NULL").fetchone()[0]
    rows = {r["matricola"]: r for r in _bonus_rows(conn)}
    mat = {p.id: p.matricola for p in T.get_players(conn)}
    assert rows[mat[bye1]]["bonus"] == "1"
    assert all(r["bonus"] == "0" for m_, r in rows.items() if m_ != mat[bye1])
    # l'admin inserisce i risultati mancanti del round 1 → bonus per tutti
    for (mid,) in conn.execute("SELECT id FROM matches WHERE round = 1 AND player_b IS NOT NULL").fetchall():
        T.save_result(conn, mid, "P", "P", "admin")
    assert all(r["bonus"] == "1" for r in _bonus_rows(conn))
    # chi si ritira perde il bonus
    T.set_ritirato(conn, ids[0], True)
    rows = {r["matricola"]: r for r in _bonus_rows(conn)}
    assert rows[mat[ids[0]]]["bonus"] == "0"
    assert list(rows[mat[ids[1]]].keys()) == ["nome", "cognome", "matricola", "bonus"]


def test_bonus_requires_every_round(conn, tmp_path):
    """Chi salta un round (ritirato e poi riattivato) non prende il bonus."""
    ids = add_players(conn, 4)
    T.set_ritirato(conn, ids[0], True)
    T.generate_round(conn, 1, 2)
    for (mid,) in conn.execute("SELECT id FROM matches WHERE round = 1 AND player_b IS NOT NULL").fetchall():
        T.save_result(conn, mid, "A", "A", "admin")
    T.set_ritirato(conn, ids[0], False)
    T.close_and_generate(conn, 1, 2, tmp_path)
    for (mid,) in conn.execute("SELECT id FROM matches WHERE round = 2 AND player_b IS NOT NULL").fetchall():
        T.save_result(conn, mid, "A", "A", "admin")
    T.close_round(conn, 2)
    rows = {r["matricola"]: r["bonus"] for r in _bonus_rows(conn)}
    mat = {p.id: p.matricola for p in T.get_players(conn, include_esclusi=True)}
    assert rows[mat[ids[0]]] == "0"       # ritirato prima del round 1 → escluso, ma presente nel CSV con 0
    assert sum(v == "1" for v in rows.values()) >= 1


def test_immediate_rolls_back(conn):
    with pytest.raises(RuntimeError):
        with immediate(conn):
            conn.execute("INSERT INTO players (matricola, nome, cognome) VALUES ('9', 'a', 'b')")
            raise RuntimeError
    assert T.get_players(conn) == []


@pytest.mark.parametrize("n,attesi", [(1, 1), (2, 1), (3, 2), (4, 2), (5, 3), (8, 3), (9, 4), (16, 4),
                                      (17, 5), (32, 5), (33, 6), (40, 6), (49, 6), (64, 6), (65, 7)])
def test_rounds_for_is_ceil_log2(n, attesi):
    assert T.rounds_for(n) == attesi


def test_auto_rounds_fixed_at_round_one(conn, tmp_path):
    ids = add_players(conn, 9)
    assert T.planned_rounds(conn) == 4 and not T.rounds_fixed(conn)   # stima prima di iniziare
    T.set_ritirato(conn, ids[8], True)
    assert T.planned_rounds(conn) == 3                                 # 8 attivi: la stima cambia
    assert T.generate_round(conn, 1).ok
    assert T.planned_rounds(conn) == 3 and T.rounds_fixed(conn)       # fissato su 8 attivi
    # ritiri e riattivazioni a torneo in corso non cambiano il numero di round
    T.set_ritirato(conn, ids[0], True)
    T.set_ritirato(conn, ids[1], True)
    T.set_ritirato(conn, ids[8], False)
    assert T.planned_rounds(conn) == 3
    for rnd in (1, 2):
        out = T.close_and_generate(conn, rnd, None, tmp_path)
        assert out.generato.ok
    out = T.close_and_generate(conn, 3, None, tmp_path)
    assert out.chiuso and out.generato is None
    assert T.generate_round(conn, 4).status == "torneo_concluso"


def test_override_wins_over_auto(conn):
    add_players(conn, 8)
    assert T.planned_rounds(conn, 5) == 5
    T.generate_round(conn, 1, 5)
    assert T.planned_rounds(conn, 5) == 5
    assert T.planned_rounds(conn) == 5   # fissato nel DB col valore forzato


@pytest.mark.parametrize("n", range(2, 21))
def test_small_tournaments_with_log2_rounds_through_db(conn, tmp_path, n):
    """Tornei di prova con pochi giocatori: ⌈log₂ n⌉ round, nessuna rivincita."""
    rng = random.Random(n)
    add_players(conn, n)
    T.generate_round(conn, 1, seed=n)
    total = T.planned_rounds(conn)
    assert total == T.rounds_for(n)
    for rnd in range(1, total + 1):
        for (mid,) in conn.execute("SELECT id FROM matches WHERE round = ? AND player_b IS NOT NULL", (rnd,)).fetchall():
            T.save_result(conn, mid, rng.choice("ABP"), rng.choice("ABP"), "admin")
        out = T.close_and_generate(conn, rnd, None, tmp_path / "b", seed=n * 10 + rnd)
        if rnd < total:
            assert out.generato.ok and out.generato.rivincite == 0, f"n={n} round {rnd + 1}"
    assert T.last_round(conn) == total


def test_reset_keeps_players(conn, tmp_path):
    ids = add_players(conn, 6)
    T.set_ritirato(conn, ids[0], True)
    T.generate_round(conn, 1)
    m = _first_match(conn)
    T.save_result(conn, m["id"], "A", "A", "admin")
    backup = T.reset(conn, tmp_path / "b", tieni_giocatori=True)
    assert backup.exists()
    for table in ("rounds", "matches", "participations", "results", "result_log", "torneo"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    players = T.get_players(conn)
    assert len(players) == 6 and not any(p.ritirato or p.presente or p.escluso for p in players)
    # il backup contiene ancora il torneo
    b = sqlite3.connect(backup)
    assert b.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 1
    b.close()
    # si riparte dal check-in: senza presenti il round 1 non parte
    assert T.generate_round(conn, 1).status == "pochi_giocatori"
    T.set_tutti_presenti(conn)
    assert T.generate_round(conn, 1).ok


def test_reset_everything(conn, tmp_path):
    add_players(conn, 4)
    T.generate_round(conn, 1)
    T.reset(conn, tmp_path, tieni_giocatori=False)
    assert T.get_players(conn) == [] and T.last_round(conn) == 0


def _play_all(conn, tmp_path, total, esiti=None):
    """Gioca tutti i round; lascia aperto l'ultimo (con i risultati inseriti)."""
    rng = random.Random(7)
    T.generate_round(conn, 1, total, seed=1)
    for rnd in range(1, total + 1):
        for (mid,) in conn.execute("SELECT id FROM matches WHERE round = ? AND player_b IS NOT NULL", (rnd,)).fetchall():
            a, r = esiti(rnd, mid) if esiti else (rng.choice("AB"), rng.choice("AB"))
            T.save_result(conn, mid, a, r, "admin")
        if rnd < total:
            T.close_and_generate(conn, rnd, total, tmp_path, seed=rnd + 1)


def test_podio_hidden_from_last_round_and_revealed_one_by_one(conn, tmp_path):
    add_players(conn, 8)
    T.generate_round(conn, 1, 3, seed=1)
    assert not T.podio(conn, 3).attivo and T.podio(conn, 3).nascoste == set()   # torneo in corso
    T.reset(conn, tmp_path)
    T.set_tutti_presenti(conn)
    _play_all(conn, tmp_path, 3)
    stato = T.podio(conn, 3)
    assert stato.attivo and not stato.concluso                 # ultimo round aperto: nomi già nascosti
    assert stato.nascoste == set(stato.posizioni) and stato.prossima is None
    assert not T.svela_prossimo(conn, 0, 3)                   # non si svela a round aperto
    T.close_round(conn, 3)
    stato = T.podio(conn, 3)
    assert stato.concluso and stato.posizioni[0] == max(stato.posizioni)
    ordine = []
    while (p := T.podio(conn, 3)).prossima is not None:
        passo = p.svelati
        ordine.append(p.prossima)
        assert T.svela_prossimo(conn, passo, 3)
        assert not T.svela_prossimo(conn, passo, 3)            # doppio clic: nessun effetto
        assert p.prossima not in T.podio(conn, 3).nascoste
    assert ordine == sorted(ordine, reverse=True) and ordine[-1] == 1
    assert T.podio(conn, 3).nascoste == set()
    # il reset riparte da zero
    T.reset(conn, tmp_path)
    assert T.podio(conn).svelati == 0


def test_podio_ties_skip_missing_positions():
    stato = T.Podio(attivo=True, concluso=True, posizioni=[3, 1], svelati=0, conteggio={1: 2, 3: 1})
    assert stato.prossima == 3 and stato.nascoste == {1, 3}
    stato.svelati = 1
    assert stato.prossima == 1 and stato.nascoste == {1}
    stato.svelati = 2
    assert stato.prossima is None and stato.nascoste == set()


def test_checkin_only_present_players_play(conn):
    rep = T.import_players_csv(conn, "\n".join(f"{200 + i};Nome{i};Cognome{i}" for i in range(10)))
    assert rep.importati == 10
    ids = [p.id for p in T.get_players(conn)]
    assert T.checkin_counts(conn) == (0, 10) and T.planned_rounds(conn) == 4   # stima su tutti gli iscritti
    for pid in ids[:6]:
        T.set_presente(conn, pid)
    T.set_presente(conn, ids[5], False)                        # annullata
    assert T.checkin_counts(conn) == (5, 10) and T.planned_rounds(conn) == 3   # stima sui presenti
    assert T.generate_round(conn, 1).ok
    giocano = {r[0] for r in conn.execute("SELECT player_id FROM participations WHERE round = 1")}
    assert giocano == set(ids[:5])
    # gli altri escono dal torneo: niente classifica, niente tabellone, bonus 0
    assert {p.id for p in T.get_players(conn)} == set(ids[:5])
    assert {s.player_id for s in T.standings(conn)} == set(ids[:5])
    esclusi = [p for p in T.get_players(conn, include_esclusi=True) if p.escluso]
    assert {p.id for p in esclusi} == set(ids[5:])
    assert len(_bonus_rows(conn)) == 10
    assert T.planned_rounds(conn) == 3                          # fissato sui 5 presenti
    # dopo il round 1 il check-in è chiuso e gli esclusi non rientrano
    with pytest.raises(T.CheckinError):
        T.set_presente(conn, ids[7])
    with pytest.raises(T.CheckinError):
        T.set_tutti_presenti(conn)
    T.set_ritirato(conn, ids[7], False)
    assert T.get_player(conn, ids[7]).escluso


def test_checkin_withdrawn_before_start_is_excluded(conn):
    ids = add_players(conn, 4)                 # tutti presenti
    T.set_ritirato(conn, ids[0], True)         # ritirato prima di iniziare
    assert T.checkin_counts(conn) == (3, 3)
    T.generate_round(conn, 1)
    assert T.get_player(conn, ids[0]).escluso
    assert ids[0] not in {s.player_id for s in T.standings(conn)}


def test_migration_adds_checkin_columns(tmp_path):
    path = tmp_path / "vecchio.db"
    old = sqlite3.connect(path)
    old.execute("""CREATE TABLE players (id INTEGER PRIMARY KEY, matricola TEXT NOT NULL UNIQUE,
                   nome TEXT NOT NULL, cognome TEXT NOT NULL, ritirato INTEGER NOT NULL DEFAULT 0,
                   created_at TEXT NOT NULL DEFAULT '')""")
    old.execute("INSERT INTO players (matricola, nome, cognome) VALUES ('1', 'Mario', 'Rossi')")
    old.commit()
    old.close()
    init_db(path)
    init_db(path)                               # idempotente
    c = connect(path)
    p = T.get_player_by_matricola(c, "1")
    assert p.nome == "Mario" and not p.presente and not p.escluso
    c.close()
