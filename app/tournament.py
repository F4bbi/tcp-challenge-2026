"""Servizi del torneo: collante tra SQLite e la logica pura (pairing, standings, outcomes)."""

from __future__ import annotations

import csv
import io
import random
import re
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .db import immediate
from .names import Persona, display_labels, surname_labels
from .outcomes import CANONICI, PERSONALI, fmt_points, match_points, to_canonical
from .pairing import PairingPlayer, pair_round
from .standings import GameRow, PlayerRef, StandingRow, compute_standings


# --------------------------------------------------------------------------- giocatori

@dataclass(frozen=True)
class Player:
    id: int
    matricola: str
    nome: str
    cognome: str
    ritirato: bool
    presente: bool = False   # ha fatto il check-in prima del round 1
    escluso: bool = False    # non presente alla generazione del round 1: fuori dal torneo

    @property
    def persona(self) -> Persona:
        return Persona(self.id, self.nome, self.cognome)

    @property
    def nome_completo(self) -> str:
        return f"{self.nome} {self.cognome}"


def _player(row: sqlite3.Row) -> Player:
    return Player(row["id"], row["matricola"], row["nome"], row["cognome"], bool(row["ritirato"]),
                  bool(row["presente"]), bool(row["escluso"]))


def normalize_matricola(raw: str) -> str:
    return re.sub(r"\s+", "", raw or "")


def get_players(conn: sqlite3.Connection, include_esclusi: bool = False) -> list[Player]:
    """Giocatori in ordine alfabetico. Gli esclusi (non presenti al round 1) non fanno parte del
    torneo: non compaiono in classifica né sul tabellone, salvo `include_esclusi=True`."""
    sql = "SELECT * FROM players" + ("" if include_esclusi else " WHERE escluso = 0")
    rows = conn.execute(sql + " ORDER BY cognome COLLATE NOCASE, nome COLLATE NOCASE, id")
    return [_player(r) for r in rows]


def get_player(conn: sqlite3.Connection, player_id: int) -> Player | None:
    row = conn.execute("SELECT * FROM players WHERE id = ?", (player_id,)).fetchone()
    return _player(row) if row else None


def get_player_by_matricola(conn: sqlite3.Connection, matricola: str) -> Player | None:
    m = normalize_matricola(matricola)
    if not m:
        return None
    row = conn.execute("SELECT * FROM players WHERE matricola = ?", (m,)).fetchone()
    return _player(row) if row else None


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def _validate_player(matricola: str, nome: str, cognome: str) -> str | None:
    if not matricola:
        return "matricola mancante"
    if len(matricola) > 32:
        return "matricola troppo lunga"
    if not nome:
        return "nome mancante"
    if not cognome:
        return "cognome mancante"
    return None


def set_ritirato(conn: sqlite3.Connection, player_id: int, ritirato: bool) -> None:
    with immediate(conn):
        conn.execute("UPDATE players SET ritirato = ? WHERE id = ? AND escluso = 0", (int(ritirato), player_id))


# --------------------------------------------------------------------------- check-in

class CheckinError(ValueError):
    pass


def torneo_iniziato(conn: sqlite3.Connection) -> bool:
    return last_round(conn) > 0


def set_presente(conn: sqlite3.Connection, player_id: int, presente: bool = True) -> None:
    """Check-in (o annullamento) di un giocatore: possibile solo prima del round 1."""
    with immediate(conn):
        if torneo_iniziato(conn):
            raise CheckinError("il torneo è già iniziato: la conferma della presenza non è più possibile")
        conn.execute("UPDATE players SET presente = ? WHERE id = ?", (int(presente), player_id))


def set_tutti_presenti(conn: sqlite3.Connection) -> int:
    """Admin: segna presenti tutti i giocatori non ritirati (es. appello fatto a voce)."""
    with immediate(conn):
        if torneo_iniziato(conn):
            raise CheckinError("il torneo è già iniziato")
        return conn.execute("UPDATE players SET presente = 1 WHERE ritirato = 0").rowcount


def checkin_counts(conn: sqlite3.Connection) -> tuple[int, int]:
    """(presenti, iscritti) tra i giocatori non ritirati."""
    row = conn.execute("SELECT COALESCE(SUM(presente), 0), COUNT(*) FROM players WHERE ritirato = 0").fetchone()
    return int(row[0]), int(row[1])


@dataclass
class ImportReport:
    importati: int = 0
    gia_presenti: list[str] = field(default_factory=list)
    errori: list[tuple[int, str]] = field(default_factory=list)


_HEADER_WORDS = {"matricola", "nome", "cognome"}
TORNEO_INIZIATO = "torneo già iniziato: l'import è possibile solo prima del round 1 (o dopo un reset)"


def import_players_csv(conn: sqlite3.Connection, text: str) -> ImportReport:
    """Colonne: matricola, nome, cognome. Separatore ',' o ';'. Colonne vuote in fondo alla riga
    (tipiche degli export di Excel) vengono ignorate.

    Header opzionale. Le matricole già presenti nel DB vengono saltate (re-import innocuo).
    Se c'è anche un solo errore non viene importato nulla.
    A torneo iniziato (dopo la generazione del round 1) l'import è bloccato: chi arriva dopo non
    partecipa. Torna possibile dopo un reset.
    """
    report = ImportReport()
    if last_round(conn) > 0:
        report.errori.append((0, TORNEO_INIZIATO))
        return report
    text = text.lstrip("﻿")
    first = text.splitlines()[0] if text.strip() else ""
    delimiter = ";" if first.count(";") > first.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)

    to_insert: list[tuple[str, str, str]] = []
    seen: dict[str, int] = {}
    for lineno, raw in enumerate(reader, start=1):
        cells = [c.strip() for c in raw]
        while cells and not cells[-1]:
            cells.pop()
        if not any(cells):
            continue
        if lineno == 1 and cells and cells[0].casefold() in _HEADER_WORDS:
            continue
        if len(cells) != 3:
            report.errori.append((lineno, f"attese 3 colonne (matricola, nome, cognome), trovate {len(cells)}"))
            continue
        matricola = normalize_matricola(cells[0])
        nome, cognome = _clean(cells[1]), _clean(cells[2])
        err = _validate_player(matricola, nome, cognome)
        if err:
            report.errori.append((lineno, err))
            continue
        if matricola in seen:
            report.errori.append((lineno, f"matricola {matricola} ripetuta (già alla riga {seen[matricola]})"))
            continue
        seen[matricola] = lineno
        to_insert.append((matricola, nome, cognome))

    if report.errori:
        return report

    with immediate(conn):
        if last_round(conn) > 0:   # il round 1 può essere stato generato nel frattempo
            report.errori.append((0, TORNEO_INIZIATO))
            return report
        for row in to_insert:
            if conn.execute("SELECT 1 FROM players WHERE matricola = ?", (row[0],)).fetchone():
                report.gia_presenti.append(row[0])
                continue
            conn.execute("INSERT INTO players (matricola, nome, cognome) VALUES (?, ?, ?)", row)
            report.importati += 1
    return report


# --------------------------------------------------------------------------- round e classifica

def open_round(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT numero FROM rounds WHERE stato = 'aperto'").fetchone()
    return row["numero"] if row else None


def last_round(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COALESCE(MAX(numero), 0) FROM rounds").fetchone()[0]


def list_rounds(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM rounds ORDER BY numero").fetchall()


def rounds_for(n_players: int) -> int:
    """Round necessari in un torneo svizzero: ⌈log₂(n)⌉ (almeno 1).

    Con questi round, se non ci sono pareggi, alla fine resta un solo giocatore a punteggio pieno.
    Es.: 2 → 1, 4 → 2, 5–8 → 3, 9–16 → 4, 17–32 → 5, 33–64 → 6.
    """
    return max(1, (n_players - 1).bit_length())


def planned_rounds(conn: sqlite3.Connection, override: int | None = None) -> int:
    """Numero di round del torneo.

    - `override` (TCP_NUM_ROUNDS) se impostato;
    - altrimenti il valore fissato alla generazione del round 1 (così ritiri e aggiunte a torneo
      in corso non lo cambiano);
    - prima del round 1, la stima sui giocatori attivi in questo momento.
    """
    if override:
        return override
    row = conn.execute("SELECT valore FROM torneo WHERE chiave = 'num_rounds'").fetchone()
    if row:
        return int(row[0])
    # stima prima del round 1: sui presenti, oppure su tutti gli iscritti se il check-in non è iniziato
    presenti, iscritti = checkin_counts(conn)
    return rounds_for(presenti or iscritti)


def rounds_fixed(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM torneo WHERE chiave = 'num_rounds'").fetchone() is not None


# --------------------------------------------------------------------------- podio a sorpresa

@dataclass
class Podio:
    """Stato dello svelamento del podio.

    Dall'inizio dell'ultimo round i nomi delle prime tre posizioni sono nascosti a tutti (tabellone e
    pagina studente). A torneo concluso l'admin li svela uno alla volta: terzo, secondo, primo.
    Con i pari merito si svela una posizione per volta (es. due terzi insieme); le posizioni che non
    esistono (es. nessun secondo se ci sono due primi) vengono saltate."""
    attivo: bool                  # l'ultimo round è stato generato: i nomi del podio sono nascosti
    concluso: bool                # ultimo round chiuso: si può svelare
    posizioni: list[int]          # posizioni del podio presenti in classifica, in ordine di svelamento
    svelati: int                  # quante di queste sono già state svelate
    conteggio: dict[int, int]     # quanti giocatori per ogni posizione del podio

    @property
    def nascoste(self) -> set[int]:
        return set(self.posizioni[self.svelati:]) if self.attivo else set()

    @property
    def prossima(self) -> int | None:
        if not self.concluso or self.svelati >= len(self.posizioni):
            return None
        return self.posizioni[self.svelati]


def podio(conn: sqlite3.Connection, override_rounds: int | None = None,
          table: list[StandingRow] | None = None) -> Podio:
    totale = planned_rounds(conn, override_rounds)
    last = last_round(conn)
    attivo = last > 0 and last >= totale
    concluso = attivo and open_round(conn) is None
    table = table if table is not None else standings(conn)
    conteggio: dict[int, int] = {}
    for r in table:
        if r.posizione <= 3:
            conteggio[r.posizione] = conteggio.get(r.posizione, 0) + 1
    row = conn.execute("SELECT valore FROM torneo WHERE chiave = 'podio_svelati'").fetchone()
    posizioni = sorted(conteggio, reverse=True)          # es. [3, 2, 1], oppure [3, 1] con due primi
    svelati = min(int(row[0]) if row else 0, len(posizioni))
    return Podio(attivo, concluso, posizioni, svelati, conteggio)


def svela_prossimo(conn: sqlite3.Connection, passo: int, override_rounds: int | None = None) -> bool:
    """Svela la prossima posizione del podio. `passo` è quante posizioni erano svelate quando
    l'admin ha visto il pulsante: un doppio clic non svela due posizioni insieme."""
    with immediate(conn):
        stato = podio(conn, override_rounds)
        if stato.prossima is None or stato.svelati != passo:
            return False
        conn.execute("INSERT OR REPLACE INTO torneo (chiave, valore) VALUES ('podio_svelati', ?)",
                     (str(passo + 1),))
        return True


def game_rows(conn: sqlite3.Connection) -> list[GameRow]:
    rows = conn.execute("SELECT player_id, round, opponent_id, punti, gare_vinte, ha_risultato FROM v_game_points")
    return [GameRow(r[0], r[1], r[2], float(r[3]), int(r[4]), bool(r[5])) for r in rows]


def standings(conn: sqlite3.Connection, players: list[Player] | None = None) -> list[StandingRow]:
    players = players if players is not None else get_players(conn)
    refs = [PlayerRef(p.id, p.nome, p.cognome, p.ritirato) for p in players]
    return compute_standings(refs, game_rows(conn))


def pairing_inputs(conn: sqlite3.Connection, active_ids: set[int],
                   punti: dict[int, float] | None = None) -> dict[int, PairingPlayer]:
    opponents: dict[int, set[int]] = {pid: set() for pid in active_ids}
    had_bye: set[int] = set()
    balance: dict[int, int] = {pid: 0 for pid in active_ids}
    last_role: dict[int, str] = {}
    for m in conn.execute("SELECT round, player_a, player_b FROM matches ORDER BY round"):
        a, b = m["player_a"], m["player_b"]
        if b is None:
            had_bye.add(a)
            continue
        for me, other, role in ((a, b, "A"), (b, a, "B")):
            if me in opponents:
                opponents[me].add(other)
                balance[me] += 1 if role == "A" else -1
                last_role[me] = role
    return {
        pid: PairingPlayer(pid, frozenset(opponents[pid]), pid in had_bye, balance[pid], last_role.get(pid),
                           (punti or {}).get(pid, 0.0))
        for pid in active_ids
    }


@dataclass
class GenerateOutcome:
    status: str  # 'creato' | 'gia_generato' | 'round_aperto' | 'torneo_concluso' | 'pochi_giocatori' | 'numero_errato'
    numero: int | None = None
    rivincite: int = 0

    @property
    def ok(self) -> bool:
        return self.status == "creato"


def generate_round(conn: sqlite3.Connection, numero_atteso: int, num_rounds: int | None = None,
                   seed: int | None = None) -> GenerateOutcome:
    """Genera il round `numero_atteso`. Idempotente: un secondo invio non crea nulla.

    `num_rounds` forza il numero di round; None = automatico (vedi `planned_rounds`).
    Alla generazione del round 1 il numero di round viene fissato nel DB."""
    with immediate(conn):
        if open_round(conn) is not None:
            return GenerateOutcome("round_aperto", open_round(conn))
        last = last_round(conn)
        if numero_atteso <= last:
            return GenerateOutcome("gia_generato", numero_atteso)
        if numero_atteso != last + 1:
            return GenerateOutcome("numero_errato", numero_atteso)
        if numero_atteso > planned_rounds(conn, num_rounds):
            return GenerateOutcome("torneo_concluso", last)

        players = get_players(conn)
        if numero_atteso == 1:
            # check-in: giocano solo i presenti; tutti gli altri escono dal torneo
            active = [p for p in players if p.presente and not p.ritirato]
        else:
            active = [p for p in players if not p.ritirato]
        if len(active) < 2:
            return GenerateOutcome("pochi_giocatori")
        if numero_atteso == 1:
            conn.execute("UPDATE players SET escluso = 1 WHERE presente = 0 OR ritirato = 1")
            players = [p for p in players if p.presente and not p.ritirato]

        seed = seed if seed is not None else secrets.randbits(31)
        rng = random.Random(seed)
        active_ids = {p.id for p in active}
        table = standings(conn, players)
        # ordine di classifica; a parità esatta di posizione, ordine casuale (riproducibile col seed)
        order = [s.player_id for s in sorted(
            (s for s in table if s.player_id in active_ids),
            key=lambda s: (s.posizione, rng.random()),
        )]
        inputs = pairing_inputs(conn, active_ids, {s.player_id: s.punti for s in table})
        pairing = pair_round([inputs[pid] for pid in order], numero_atteso, rng)

        if numero_atteso == 1:
            totale = num_rounds or rounds_for(len(active))
            conn.execute("INSERT OR REPLACE INTO torneo (chiave, valore) VALUES ('num_rounds', ?)", (str(totale),))
        conn.execute("INSERT INTO rounds (numero, stato, seed) VALUES (?, 'aperto', ?)", (numero_atteso, seed))
        for tavolo, (a, b) in enumerate(pairing.pairs, start=1):
            conn.execute("INSERT INTO matches (round, tavolo, player_a, player_b) VALUES (?, ?, ?, ?)",
                         (numero_atteso, tavolo, a, b))
        if pairing.bye is not None:
            conn.execute("INSERT INTO matches (round, tavolo, player_a, player_b) VALUES (?, NULL, ?, NULL)",
                         (numero_atteso, pairing.bye))
    return GenerateOutcome("creato", numero_atteso, pairing.rematches)


def missing_results(conn: sqlite3.Connection, numero: int) -> int:
    return conn.execute(
        """SELECT COUNT(*) FROM matches m LEFT JOIN results r ON r.match_id = m.id
           WHERE m.round = ? AND m.player_b IS NOT NULL AND r.match_id IS NULL""",
        (numero,),
    ).fetchone()[0]


def close_round(conn: sqlite3.Connection, numero: int) -> bool:
    """Chiude il round se è aperto. True se l'ha chiuso ora (idempotente)."""
    with immediate(conn):
        cur = conn.execute(
            "UPDATE rounds SET stato = 'chiuso', closed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE numero = ? AND stato = 'aperto'",
            (numero,),
        )
        return cur.rowcount == 1


def backup_db(conn: sqlite3.Connection, backup_dir: Path, label: str) -> Path:
    """Copia coerente del DB con VACUUM INTO (non può stare dentro una transazione)."""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"torneo-{label}-{stamp}.db"
    n = 1
    while target.exists():
        n += 1
        target = backup_dir / f"torneo-{label}-{stamp}-{n}.db"
    conn.execute("VACUUM INTO ?", (str(target),))
    return target


@dataclass
class CloseOutcome:
    chiuso: bool
    backup: Path | None = None
    backup_error: str | None = None
    generato: GenerateOutcome | None = None


def close_and_generate(conn: sqlite3.Connection, numero: int, num_rounds: int | None, backup_dir: Path,
                       seed: int | None = None) -> CloseOutcome:
    out = CloseOutcome(chiuso=close_round(conn, numero))
    if out.chiuso:
        try:
            out.backup = backup_db(conn, backup_dir, f"r{numero}")
        except (sqlite3.Error, OSError) as e:  # il backup non deve bloccare il torneo
            out.backup_error = str(e)
    if numero < planned_rounds(conn, num_rounds):
        out.generato = generate_round(conn, numero + 1, num_rounds, seed)
    return out


def reset(conn: sqlite3.Connection, backup_dir: Path, tieni_giocatori: bool = True) -> Path:
    """Azzera il torneo: round, abbinamenti, risultati, storico e numero di round fissato.

    Con `tieni_giocatori=False` cancella anche i giocatori. Prima fa sempre un backup completo,
    che viene restituito; se il backup fallisce non cancella nulla (l'eccezione risale)."""
    target = backup_db(conn, backup_dir, "prima-del-reset")
    with immediate(conn):
        for table in ("result_log", "results", "participations", "matches", "rounds", "torneo"):
            conn.execute(f"DELETE FROM {table}")
        if tieni_giocatori:
            conn.execute("UPDATE players SET ritirato = 0, presente = 0, escluso = 0")
        else:
            conn.execute("DELETE FROM players")
    return target


# --------------------------------------------------------------------------- risultati

class ResultError(ValueError):
    pass


RISULTATO_GIA_REGISTRATO = "risultato già registrato: per correzioni rivolgiti agli organizzatori"


def save_result(conn: sqlite3.Connection, match_id: int, andata: str, ritorno: str, inserito_da: str,
                origine: str | None = None, solo_round_aperto: bool = False,
                solo_se_vuoto: bool = False) -> None:
    """Salva il risultato + riga nello storico.

    Admin: UPSERT, può sempre sovrascrivere. Studenti (`solo_se_vuoto=True`): vale il primo invio
    del tavolo; il controllo sta dentro la transazione, quindi due invii simultanei non possono
    passare entrambi."""
    if andata not in CANONICI or ritorno not in CANONICI:
        raise ResultError("esito non valido")
    with immediate(conn):
        m = conn.execute(
            "SELECT m.player_b, r.stato FROM matches m JOIN rounds r ON r.numero = m.round WHERE m.id = ?",
            (match_id,),
        ).fetchone()
        if m is None:
            raise ResultError("sfida inesistente")
        if m["player_b"] is None:
            raise ResultError("il bye non ha risultato")
        if solo_round_aperto and m["stato"] != "aperto":
            raise ResultError("il round è chiuso")
        if solo_se_vuoto and conn.execute("SELECT 1 FROM results WHERE match_id = ?", (match_id,)).fetchone():
            raise ResultError(RISULTATO_GIA_REGISTRATO)
        conn.execute(
            """INSERT INTO results (match_id, esito_andata, esito_ritorno, inserito_da, updated_at)
               VALUES (?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
               ON CONFLICT (match_id) DO UPDATE SET
                   esito_andata = excluded.esito_andata,
                   esito_ritorno = excluded.esito_ritorno,
                   inserito_da = excluded.inserito_da,
                   updated_at = excluded.updated_at""",
            (match_id, andata, ritorno, inserito_da),
        )
        conn.execute(
            "INSERT INTO result_log (match_id, esito_andata, esito_ritorno, inserito_da, origine) VALUES (?, ?, ?, ?, ?)",
            (match_id, andata, ritorno, inserito_da, origine),
        )


def delete_result(conn: sqlite3.Connection, match_id: int, origine: str | None = None) -> bool:
    """Solo admin: riporta la sfida a "senza risultato". Resta traccia nello storico ('-')."""
    with immediate(conn):
        cur = conn.execute("DELETE FROM results WHERE match_id = ?", (match_id,))
        if cur.rowcount:
            conn.execute(
                "INSERT INTO result_log (match_id, esito_andata, esito_ritorno, inserito_da, origine) "
                "VALUES (?, '-', '-', 'admin', ?)", (match_id, origine))
        return cur.rowcount == 1


def submit_personal_result(conn: sqlite3.Connection, player_id: int, match_id: int, andata: str, ritorno: str,
                           origine: str | None = None) -> str:
    """Invio dello studente dal proprio punto di vista ('vinto'|'pari'|'perso').

    Restituisce il lato ('A'|'B') di chi ha inviato.
    """
    if andata not in PERSONALI or ritorno not in PERSONALI:
        raise ResultError("esito non valido")
    m = conn.execute("SELECT player_a, player_b FROM matches WHERE id = ?", (match_id,)).fetchone()
    if m is None or player_id not in (m["player_a"], m["player_b"]):
        raise ResultError("questa sfida non è tua")
    lato = "A" if player_id == m["player_a"] else "B"
    save_result(conn, match_id, to_canonical(andata, lato), to_canonical(ritorno, lato), lato,
                origine, solo_round_aperto=True, solo_se_vuoto=True)
    return lato


def result_history(conn: sqlite3.Connection, match_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM result_log WHERE match_id = ? ORDER BY id DESC", (match_id,)).fetchall()


# --------------------------------------------------------------------------- viste per le pagine

@dataclass
class MatchView:
    id: int
    round: int
    tavolo: int | None
    a: Player
    b: Player | None
    andata: str | None
    ritorno: str | None
    inserito_da: str | None
    updated_at: str | None

    @property
    def is_bye(self) -> bool:
        return self.b is None

    @property
    def has_result(self) -> bool:
        return self.andata is not None

    @property
    def punti(self) -> tuple[float, float] | None:
        if self.andata is None or self.ritorno is None:
            return None
        return match_points(self.andata, self.ritorno)

    @property
    def punteggio(self) -> str:
        p = self.punti
        return f"{fmt_points(p[0])}–{fmt_points(p[1])}" if p else ""


def round_matches(conn: sqlite3.Connection, numero: int) -> list[MatchView]:
    players = {p.id: p for p in get_players(conn)}
    rows = conn.execute(
        """SELECT m.*, r.esito_andata, r.esito_ritorno, r.inserito_da, r.updated_at
           FROM matches m LEFT JOIN results r ON r.match_id = m.id
           WHERE m.round = ? ORDER BY m.tavolo IS NULL, m.tavolo""",
        (numero,),
    )
    return [
        MatchView(r["id"], r["round"], r["tavolo"], players[r["player_a"]],
                  players.get(r["player_b"]) if r["player_b"] is not None else None,
                  r["esito_andata"], r["esito_ritorno"], r["inserito_da"], r["updated_at"])
        for r in rows
    ]


def match_for_player(conn: sqlite3.Connection, player_id: int, numero: int) -> MatchView | None:
    row = conn.execute("SELECT match_id FROM participations WHERE round = ? AND player_id = ?",
                       (numero, player_id)).fetchone()
    if row is None:
        return None
    return next((m for m in round_matches(conn, numero) if m.id == row[0]), None)


def labels(players: list[Player]) -> tuple[dict[int, str], dict[int, str]]:
    """(etichette di visualizzazione, etichette compatte per cognome)."""
    people = [p.persona for p in players]
    return display_labels(people), surname_labels(people)


# --------------------------------------------------------------------------- export CSV

def _csv(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    buf.write("﻿")  # BOM: Excel riconosce l'UTF-8
    csv.writer(buf, delimiter=";", lineterminator="\r\n").writerows(rows)
    return buf.getvalue()


def export_results_csv(conn: sqlite3.Connection) -> str:
    out = [["round", "tavolo", "matricola_a", "cognome_a", "nome_a", "matricola_b", "cognome_b", "nome_b",
            "esito_andata", "esito_ritorno", "punti_a", "punti_b", "inserito_da", "aggiornato"]]
    for (numero,) in conn.execute("SELECT numero FROM rounds ORDER BY numero").fetchall():
        for m in round_matches(conn, numero):
            p = m.punti
            if m.is_bye:
                pa, pb = "2", ""
            else:
                pa, pb = (fmt_points(p[0]), fmt_points(p[1])) if p else ("", "")
            out.append([
                str(m.round), "BYE" if m.is_bye else str(m.tavolo),
                m.a.matricola, m.a.cognome, m.a.nome,
                m.b.matricola if m.b else "", m.b.cognome if m.b else "", m.b.nome if m.b else "",
                m.andata or "", m.ritorno or "", pa, pb, m.inserito_da or "", m.updated_at or "",
            ])
    return _csv(out)


def missing_results_by_player(conn: sqlite3.Connection) -> dict[int, int]:
    """Per ogni giocatore, quante sue sfide (bye esclusi) non hanno un risultato registrato.
    Utile per scoprire chi se n'è andato durante una sfida senza dire niente."""
    rows = conn.execute(
        "SELECT player_id, SUM(NOT ha_risultato) FROM v_game_points WHERE opponent_id IS NOT NULL GROUP BY player_id"
    )
    return {pid: int(n or 0) for pid, n in rows}


def export_standings_csv(conn: sqlite3.Connection) -> str:
    players = get_players(conn)
    by_id = {p.id: p for p in players}
    out = [["posizione", "matricola", "cognome", "nome", "punti", "buchholz", "scontro_diretto",
            "gare_vinte", "sfide", "bye", "ritirato"]]
    for s in standings(conn, players):
        p = by_id[s.player_id]
        out.append([
            str(s.posizione), p.matricola, p.cognome, p.nome,
            fmt_points(s.punti), fmt_points(s.buchholz),
            "" if s.scontro_diretto is None else fmt_points(s.scontro_diretto),
            str(s.gare_vinte), str(s.sfide), str(s.bye), "sì" if s.ritirato else "",
        ])
    return _csv(out)


def bonus_players(conn: sqlite3.Connection) -> dict[int, bool]:
    """Chi prende il punto bonus: ha partecipato all'intera competizione, cioè
    - non è ritirato;
    - compare in tutti i round generati (sfida o bye: il bye conta come partecipazione);
    - tutte le sue sfide hanno un risultato registrato (nessuna lasciata a metà)."""
    rounds = last_round(conn)
    presenze = dict(conn.execute("SELECT player_id, COUNT(*) FROM participations GROUP BY player_id").fetchall())
    mancanti = missing_results_by_player(conn)
    return {
        p.id: rounds > 0 and not p.ritirato and presenze.get(p.id, 0) == rounds and mancanti.get(p.id, 0) == 0
        for p in get_players(conn, include_esclusi=True)
    }


def export_bonus_csv(conn: sqlite3.Connection) -> str:
    bonus = bonus_players(conn)
    out = [["nome", "cognome", "matricola", "bonus"]]
    for p in get_players(conn, include_esclusi=True):   # ordine alfabetico; gli esclusi hanno 0
        out.append([p.nome, p.cognome, p.matricola, "1" if bonus[p.id] else "0"])
    return _csv(out)
