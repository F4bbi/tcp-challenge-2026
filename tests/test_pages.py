"""Smoke test delle pagine con TestClient: flusso admin, studente, tabellone."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app import tournament as T
from app.config import Settings
from app.db import connect
from app.main import create_app

CSV = "matricola;nome;cognome\n100001;Mario;Rossi\n100002;Luca;Rossi\n100003;Anna;Bianchi\n" \
      "100004;Sara;Verdi\n100005;Ugo;D'Angelo\n"


@pytest.fixture
def settings(tmp_path):
    return Settings(admin_password="segreta", secret_key="k" * 32, db_path=tmp_path / "t.db",
                    backup_dir=tmp_path / "backups", num_rounds=3)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), follow_redirects=False) as c:
        yield c


@pytest.fixture
def admin(client):
    r = client.post("/admin/login", data={"password": "segreta"})
    assert r.status_code == 303
    return client


@pytest.fixture
def conn(settings):
    c = connect(settings.db_path)
    yield c
    c.close()


def setup_round(admin):
    r = admin.post("/admin/giocatori/import", data={"testo": CSV})
    assert "Importati 5 giocatori" in r.text
    admin.post("/admin/giocatori/presenti-tutti")      # check-in di tutti
    r = admin.post("/admin/round/genera", data={"numero": 1})
    assert r.status_code == 303 and "msg=creato" in r.headers["location"]


def test_admin_requires_login(client):
    for url in ("/admin", "/admin/giocatori", "/admin/export/classifica.csv", "/admin/export/bonus.csv", "/admin/round/1"):
        r = client.get(url)
        assert r.status_code == 303 and r.headers["location"].endswith("/admin/login")
    assert client.post("/admin/round/genera", data={"numero": 1}).status_code == 303


def test_admin_wrong_password(client):
    r = client.post("/admin/login", data={"password": "no"})
    assert r.status_code == 401 and "Password errata" in r.text


def test_admin_pages_render(admin, conn):
    setup_round(admin)
    assert "Round 1" in admin.get("/admin").text
    assert "D&#39;Angelo" in admin.get("/admin/giocatori").text
    assert admin.get("/admin/round/1").status_code == 200
    mid = conn.execute("SELECT id FROM matches WHERE player_b IS NOT NULL LIMIT 1").fetchone()[0]
    assert admin.get(f"/admin/sfida/{mid}").status_code == 200
    r = admin.get("/admin/export/risultati.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    r = admin.get("/admin/export/bonus.csv")
    assert r.status_code == 200 and 'filename="bonus.csv"' in r.headers["content-disposition"]
    assert r.text.lstrip("\ufeff").startswith("nome;cognome;matricola;bonus")
    assert "bonus.csv" in admin.get("/admin").text


def test_double_generate_click(admin, conn):
    setup_round(admin)
    r = admin.post("/admin/round/genera", data={"numero": 1})
    assert "msg=round_aperto" in r.headers["location"]
    assert conn.execute("SELECT COUNT(*) FROM rounds").fetchone()[0] == 1


def test_close_warns_when_results_missing(admin, conn, settings):
    setup_round(admin)
    r = admin.post("/admin/round/chiudi", data={"numero": 1})
    assert r.status_code == 200 and "valgono <b>0–0</b>" in r.text
    assert T.open_round(conn) == 1
    r = admin.post("/admin/round/chiudi", data={"numero": 1, "conferma": 1})
    assert r.status_code == 303
    assert T.open_round(conn) == 2
    assert len(list(settings.backup_dir.iterdir())) == 1
    # doppio clic sulla conferma: nessun effetto
    admin.post("/admin/round/chiudi", data={"numero": 1, "conferma": 1})
    assert T.open_round(conn) == 2 and T.last_round(conn) == 2


def _player_match(conn, matricola):
    p = T.get_player_by_matricola(conn, matricola)
    return p, T.match_for_player(conn, p.id, T.open_round(conn))


def test_student_flow_and_point_of_view(admin, client, conn):
    setup_round(admin)
    # un giocatore che non ha il bye, sul lato B
    row = conn.execute("SELECT m.id, a.matricola AS ma, b.matricola AS mb FROM matches m "
                       "JOIN players a ON a.id = m.player_a JOIN players b ON b.id = m.player_b LIMIT 1").fetchone()

    r = client.post("/identifica", data={"matricola": row["mb"]})
    assert r.status_code == 303
    r = client.get(r.headers["location"])
    assert "Sei " in r.text and 'data-remember="' + row["mb"] in r.text

    r = client.get(f"/partita?m={row['mb']}")
    assert "Tavolo" in r.text and "Inserisci il risultato" in r.text
    assert re.search(r"Andata</span><span class=\"v client\">CLIENT", r.text)  # B è client all'andata

    r = client.get(f"/partita/andata?m={row['mb']}")
    assert r.status_code == 200 and "Com'è andata da CLIENT?" in r.text     # B: client all'andata
    r = client.get(f"/partita/ritorno?m={row['mb']}&andata=vinto")
    assert r.status_code == 200 and "Com'è andata da SERVER?" in r.text     # ...e server al ritorno
    r = client.get(f"/partita/riepilogo?m={row['mb']}&andata=vinto&ritorno=pari")
    assert "1,5 a 0,5" in r.text and "non potrai più modificarlo" in r.text

    r = client.post("/partita/invia", data={"m": row["mb"], "match_id": row["id"], "andata": "vinto", "ritorno": "pari"})
    assert r.status_code == 303 and "ok=1" in r.headers["location"]
    res = conn.execute("SELECT esito_andata, esito_ritorno, inserito_da FROM results WHERE match_id = ?",
                       (row["id"],)).fetchone()
    assert tuple(res) == ("B", "P", "B")  # B ha vinto l'andata

    # l'avversario (A) vede il risultato dal suo punto di vista, senza poterlo correggere
    r = client.get(f"/partita?m={row['ma']}")
    assert "ESTABLISHED" in r.text and "0,5 a 1,5" in r.text
    assert "Correggi" not in r.text and "avvisa gli organizzatori" in r.text
    assert "Inserisci il risultato" not in r.text
    # lo studente che ha inviato vede "Hai già registrato"
    assert "Hai già registrato" in client.get(f"/partita?m={row['mb']}").text
    # le schermate di inserimento rimandano alla partita; un nuovo invio viene rifiutato
    for who in (row["ma"], row["mb"]):
        r = client.get(f"/partita/andata?m={who}")
        assert r.status_code == 303 and "/partita?m=" in r.headers["location"]
    r = client.post("/partita/invia", data={"m": row["ma"], "match_id": row["id"], "andata": "vinto", "ritorno": "vinto"})
    assert r.status_code == 409 and "già registrato" in r.text
    res = conn.execute("SELECT esito_andata, esito_ritorno FROM results WHERE match_id = ?", (row["id"],)).fetchone()
    assert tuple(res) == ("B", "P")


def test_forwarded_header_cannot_forge_origin(admin, client, conn):
    setup_round(admin)
    row = conn.execute("""SELECT m.id, p.matricola FROM matches m JOIN players p ON p.id = m.player_a
                          WHERE m.player_b IS NOT NULL LIMIT 1""").fetchone()
    r = client.post("/partita/invia", data={"m": row["matricola"], "match_id": row["id"], "andata": "vinto", "ritorno": "pari"},
                    headers={"X-Forwarded-For": "203.0.113.9"})
    assert r.status_code == 303
    log = conn.execute("SELECT origine FROM result_log WHERE match_id = ?", (row["id"],)).fetchone()
    assert log["origine"] == "testclient"


def test_student_errors(admin, client, conn):
    r = client.post("/identifica", data={"matricola": "999999"})
    assert r.status_code == 404 and "matricola non registrata" in r.text
    admin.post("/admin/giocatori/import", data={"testo": CSV})
    r = client.get("/partita?m=100001")
    assert "Conferma la tua presenza" in r.text                # prima del round 1: check-in
    admin.post("/admin/giocatori/presenti-tutti")
    admin.post("/admin/round/genera", data={"numero": 1})
    bye = conn.execute("SELECT p.matricola FROM matches m JOIN players p ON p.id = m.player_a "
                       "WHERE m.player_b IS NULL").fetchone()[0]
    r = " ".join(client.get(f"/partita?m={bye}").text.split())
    assert "questo turno riposi" in r and "2 punti" in r
    testo = re.sub(r"<[^>]+>", "", r)
    assert "Non andare via! Il torneo continua, al prossimo round avrai un avversario." in testo
    assert "Ricarica" not in testo
    # passi di inserimento non disponibili per il bye
    assert client.get(f"/partita/andata?m={bye}").status_code == 303


def test_student_cannot_submit_for_others_or_closed(admin, client, conn):
    setup_round(admin)
    m = conn.execute("SELECT id FROM matches WHERE player_b IS NOT NULL ORDER BY tavolo LIMIT 1").fetchone()[0]
    outsider = conn.execute("SELECT p.matricola FROM players p WHERE p.id NOT IN "
                            "(SELECT player_a FROM matches WHERE id = ? UNION SELECT player_b FROM matches WHERE id = ?)",
                            (m, m)).fetchone()[0]
    r = client.post("/partita/invia", data={"m": outsider, "match_id": m, "andata": "vinto", "ritorno": "vinto"})
    assert r.status_code == 409 and "non è tua" in r.text
    assert conn.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 0


def test_root_is_board_and_student_form_moved(client):
    r = client.get("/")
    assert r.status_code == 200 and 'id="board"' in r.text and 'href="/inserisci"' in r.text
    assert ">Conferma presenza</a>" in r.text      # prima del round 1 il pulsante è il check-in
    r = client.get("/inserisci")
    assert r.status_code == 200 and "Qual è la tua matricola" in r.text
    assert 'href="/?vista=classifica"' in client.get("/?vista=classifica").text


def test_board(admin, client):
    r = client.get("/tabellone")
    assert r.status_code == 200 and "LISTEN" in r.text
    setup_round(admin)
    r = client.get("/tabellone")
    assert "Abbinamenti round <b>1</b>" in r.text and "mancano 2 tavoli" in r.text
    assert '<th class="c-tav">Tavolo</th>' in r.text and "Server ↑" not in r.text and "Client ↑" not in r.text
    assert "Dove gioco" in r.text and "Mario Rossi" in r.text and "Luca Rossi" in r.text
    r = client.get("/tabellone/dati")
    assert r.status_code == 200 and "<html" not in r.text and r.headers["cache-control"] == "no-store"
    # nessuna matricola sul tabellone
    assert "100001" not in r.text


def test_admin_edit_any_round(admin, conn):
    setup_round(admin)
    admin.post("/admin/round/chiudi", data={"numero": 1, "conferma": 1})
    m = conn.execute("SELECT id FROM matches WHERE round = 1 AND player_b IS NOT NULL LIMIT 1").fetchone()[0]
    r = admin.post(f"/admin/sfida/{m}", data={"andata": "A", "ritorno": "A"})
    assert r.status_code == 303
    assert conn.execute("SELECT inserito_da FROM results WHERE match_id = ?", (m,)).fetchone()[0] == "admin"
    admin.post(f"/admin/sfida/{m}", data={"azione": "cancella"})
    assert conn.execute("SELECT COUNT(*) FROM results WHERE match_id = ?", (m,)).fetchone()[0] == 0


def test_withdraw_player_and_no_manual_add(admin, conn):
    admin.post("/admin/giocatori/import", data={"testo": CSV})
    pid = T.get_player_by_matricola(conn, "100001").id
    admin.post(f"/admin/giocatori/{pid}/ritiro", data={"ritirato": 1})
    assert T.get_player(conn, pid).ritirato
    page = admin.get("/admin/giocatori").text
    assert "Aggiungi giocatore" not in page and "Importa" in page
    r = admin.post("/admin/giocatori/aggiungi", data={"matricola": "42", "nome": "Ada", "cognome": "Lovelace"})
    assert r.status_code in (404, 405) and T.get_player_by_matricola(conn, "42") is None


def test_import_hidden_and_blocked_once_tournament_started(admin, conn):
    setup_round(admin)
    page = admin.get("/admin/giocatori").text
    assert "Torneo iniziato" in page and 'action="/admin/giocatori/import"' not in page
    r = admin.post("/admin/giocatori/import", data={"testo": "777;Tardi;Rossi"})
    assert "torneo già iniziato" in r.text and T.get_player_by_matricola(conn, "777") is None


def test_import_csv_file_upload_with_errors(admin, conn):
    r = admin.post("/admin/giocatori/import", files={"file": ("g.csv", b"1,Mario\n", "text/csv")})
    assert "Import annullato" in r.text and "riga 1" in r.text
    assert T.get_players(conn) == []


def test_reset_requires_confirmation(admin, conn, settings):
    setup_round(admin)
    r = admin.post("/admin/reset", data={"modo": "torneo", "conferma": "reset"})
    assert "msg=reset_conferma" in r.headers["location"]
    assert T.last_round(conn) == 1
    r = admin.post("/admin/reset", data={"modo": "torneo", "conferma": "RESET"})
    assert "msg=reset_torneo" in r.headers["location"]
    assert T.last_round(conn) == 0 and len(T.get_players(conn)) == 5
    assert any(f.name.startswith("torneo-prima-del-reset") for f in settings.backup_dir.iterdir())
    r = admin.post("/admin/reset", data={"modo": "tutto", "conferma": "RESET"})
    assert "msg=reset_tutto" in r.headers["location"] and T.get_players(conn) == []
    assert "Reset" in admin.get("/admin").text


def test_reset_needs_login(client, conn):
    r = client.post("/admin/reset", data={"modo": "tutto", "conferma": "RESET"})
    assert r.status_code == 303 and r.headers["location"].endswith("/admin/login")


def test_podium_only_when_tournament_is_over(admin, client, conn):
    setup_round(admin)          # 5 giocatori → 3 round
    assert "podio-1" not in client.get("/?vista=classifica").text
    for rnd in (1, 2, 3):
        for (mid,) in conn.execute("SELECT id FROM matches WHERE round = ? AND player_b IS NOT NULL", (rnd,)).fetchall():
            T.save_result(conn, mid, "A", "P", "admin")
        admin.post("/admin/round/chiudi", data={"numero": rnd, "conferma": 1})
    r = client.get("/?vista=classifica")
    assert "Classifica <b>finale</b>" in r.text
    assert 'class="podio podio-1"' in r.text
    assert 'class="top3"' not in r.text


def test_podium_reveal_from_admin(admin, client, conn):
    setup_round(admin)          # 5 giocatori → 3 round
    for rnd in (1, 2, 3):
        for (mid,) in conn.execute("SELECT id FROM matches WHERE round = ? AND player_b IS NOT NULL", (rnd,)).fetchall():
            T.save_result(conn, mid, "A", "B" if mid % 2 else "A", "admin")
        if rnd < 3:
            admin.post("/admin/round/chiudi", data={"numero": rnd, "conferma": 1})
    # ultimo round aperto: nomi del podio già nascosti, sul tabellone e per lo studente
    stato = T.podio(conn)
    assert stato.attivo and "? ? ?" in client.get("/?vista=classifica").text
    top = next(r for r in T.standings(conn) if r.posizione == 1)
    mat = T.get_player(conn, top.player_id).matricola
    assert "Classifica live" not in client.get(f"/partita?m={mat}").text
    admin.post("/admin/round/chiudi", data={"numero": 3, "conferma": 1})
    # pulsanti terzo → secondo → primo (saltando le posizioni che non esistono), poi spariscono
    attesi = {3: "Mostra terz", 2: "Mostra second", 1: "Mostra prim"}
    for pos in T.podio(conn).posizioni:
        page = admin.get("/admin").text
        assert attesi[pos] in page
        n_nascosti = client.get("/?vista=classifica").text.count("? ? ?")
        admin.post("/admin/podio", data={"passo": T.podio(conn).svelati})
        assert client.get("/?vista=classifica").text.count("? ? ?") < n_nascosti
    page = admin.get("/admin").text
    assert "Mostra terz" not in page and "Mostra second" not in page and "Mostra prim" not in page
    assert "? ? ?" not in client.get("/?vista=classifica").text
    assert "Classifica live: 1°" in client.get(f"/partita?m={mat}").text


def test_podium_reveal_needs_login(client):
    r = client.post("/admin/podio", data={"passo": 0})
    assert r.status_code == 303 and r.headers["location"].endswith("/admin/login")


def _riga_classifica(html, posizione):
    """La riga <tr> della classifica con quella posizione (la prima trovata)."""
    m = re.search(r'<tr[^>]*>\s*<td class="c-pos num">%d</td>(.*?)</tr>' % posizione, html, re.S)
    assert m, f"riga {posizione} non trovata"
    return m.group(1)


def test_podium_hides_points_until_revealed(admin, client, conn):
    setup_round(admin)          # 5 giocatori → 3 round
    for rnd in (1, 2, 3):
        for (mid,) in conn.execute("SELECT id FROM matches WHERE round = ? AND player_b IS NOT NULL", (rnd,)).fetchall():
            T.save_result(conn, mid, "A", "A", "admin")
        admin.post("/admin/round/chiudi", data={"numero": rnd, "conferma": 1})
    primo = next(r for r in T.standings(conn) if r.posizione == 1)
    punti = f'<td class="c-pt num">{T.fmt_points(primo.punti)}</td>'
    riga = _riga_classifica(client.get("/?vista=classifica").text, 1)
    assert "? ? ?" in riga and punti not in riga and re.search(r"\d", re.sub(r"<[^>]+>", "", riga)) is None
    # dopo aver svelato tutto il podio la riga mostra di nuovo nome e punti
    while T.podio(conn).prossima is not None:
        admin.post("/admin/podio", data={"passo": T.podio(conn).svelati})
    riga = _riga_classifica(client.get("/?vista=classifica").text, 1)
    assert "? ? ?" not in riga and punti in riga


def test_bye_in_last_round(admin, client, conn):
    setup_round(admin)          # 5 giocatori → 3 round
    for rnd in (1, 2):
        admin.post("/admin/round/chiudi", data={"numero": rnd, "conferma": 1})
    bye = conn.execute("SELECT p.matricola FROM matches m JOIN players p ON p.id = m.player_a "
                       "WHERE m.round = 3 AND m.player_b IS NULL").fetchone()[0]
    r = " ".join(client.get(f"/partita?m={bye}").text.split())
    assert "questo turno riposi" in r and "ultimo round" in r and "Non andare via" not in r


def test_checkin_flow(admin, client, conn):
    admin.post("/admin/giocatori/import", data={"testo": CSV})
    # tabellone: pulsante e contatore dei presenti
    board = client.get("/").text
    assert ">Conferma presenza</a>" in board and "presenti 0/5" in board
    # lo studente conferma l'identità e con lo stesso tocco la presenza
    r = client.get("/conferma?m=100001")
    assert "Sì, confermo la presenza" in r.text and 'action="/presenza"' in r.text
    r = client.post("/presenza", data={"m": "100001"})
    assert r.status_code == 303
    assert T.get_player_by_matricola(conn, "100001").presente
    assert "Ci sei!" in client.get("/partita?m=100001").text
    client.post("/presenza", data={"m": "100002"})
    assert "presenti 2/5" in client.get("/").text
    # admin: chi non ha confermato viene escluso, ma solo dopo conferma esplicita
    assert "presenti" in admin.get("/admin").text
    r = admin.post("/admin/round/genera", data={"numero": 1})
    assert r.status_code == 200 and "verranno esclusi" in r.text and T.last_round(conn) == 0
    admin.post(f"/admin/giocatori/{T.get_player_by_matricola(conn, '100003').id}/presenza", data={"presente": 1})
    r = admin.post("/admin/round/genera", data={"numero": 1, "conferma": 1})
    assert "msg=creato" in r.headers["location"]
    in_gioco = {r[0] for r in conn.execute("SELECT p.matricola FROM participations x JOIN players p ON p.id = x.player_id")}
    assert in_gioco == {"100001", "100002", "100003"}
    # escluso: messaggio chiaro, assente da tabellone, pulsante torna "Invia"
    escluso = T.get_player_by_matricola(conn, "100004")
    assert "Non partecipi al torneo" in client.get("/partita?m=100004").text
    board = client.get("/?vista=classifica").text
    assert escluso.cognome not in board and ">Invia</a>" in board and "Conferma presenza" not in board
    # dopo l'inizio niente più check-in
    client.post("/presenza", data={"m": "100005"})
    assert not T.get_player_by_matricola(conn, "100005").presente
    assert "Sì, sono io" in client.get("/conferma?m=100001").text
    r = admin.post(f"/admin/giocatori/{escluso.id}/presenza", data={"presente": 1})
    assert "msg=checkin_chiuso" in r.headers["location"]
    assert "escluso (non presente)" in admin.get("/admin/giocatori").text


def test_generate_without_absentees_needs_no_confirmation(admin, conn):
    admin.post("/admin/giocatori/import", data={"testo": CSV})
    admin.post("/admin/giocatori/presenti-tutti")
    r = admin.post("/admin/round/genera", data={"numero": 1})
    assert r.status_code == 303 and "msg=creato" in r.headers["location"]
