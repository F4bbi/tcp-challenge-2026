-- TCP Challenge 2026 — schema SQLite.
-- La classifica NON è salvata: si deriva sempre da matches + results (view v_game_points).

CREATE TABLE IF NOT EXISTS players (
    id          INTEGER PRIMARY KEY,
    matricola   TEXT    NOT NULL UNIQUE,
    nome        TEXT    NOT NULL,
    cognome     TEXT    NOT NULL,
    ritirato    INTEGER NOT NULL DEFAULT 0 CHECK (ritirato IN (0, 1)),
    presente    INTEGER NOT NULL DEFAULT 0 CHECK (presente IN (0, 1)),  -- check-in prima del round 1
    escluso     INTEGER NOT NULL DEFAULT 0 CHECK (escluso IN (0, 1)),   -- non presente al round 1: fuori dal torneo
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Impostazioni del torneo decise durante il gioco (es. numero di round, fissato al round 1).
CREATE TABLE IF NOT EXISTS torneo (
    chiave  TEXT PRIMARY KEY,
    valore  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rounds (
    numero      INTEGER PRIMARY KEY CHECK (numero >= 1),
    stato       TEXT    NOT NULL CHECK (stato IN ('aperto', 'chiuso')),
    seed        INTEGER NOT NULL,
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    closed_at   TEXT
);

-- Al massimo un round aperto alla volta.
CREATE UNIQUE INDEX IF NOT EXISTS rounds_un_solo_aperto ON rounds (stato) WHERE stato = 'aperto';

CREATE TABLE IF NOT EXISTS matches (
    id          INTEGER PRIMARY KEY,
    round       INTEGER NOT NULL REFERENCES rounds (numero),
    tavolo      INTEGER,                                   -- NULL solo per il bye
    player_a    INTEGER NOT NULL REFERENCES players (id),  -- server all'andata
    player_b    INTEGER REFERENCES players (id),           -- NULL = bye
    UNIQUE (round, tavolo),
    CHECK (player_a <> player_b),
    CHECK ((player_b IS NULL) = (tavolo IS NULL))
);

-- Un giocatore non può comparire due volte nello stesso round: la PK lo garantisce,
-- e la tabella è riempita automaticamente dal trigger qui sotto.
CREATE TABLE IF NOT EXISTS participations (
    round       INTEGER NOT NULL,
    player_id   INTEGER NOT NULL REFERENCES players (id),
    match_id    INTEGER NOT NULL REFERENCES matches (id),
    PRIMARY KEY (round, player_id)
);

CREATE TRIGGER IF NOT EXISTS matches_partecipazioni AFTER INSERT ON matches
BEGIN
    INSERT INTO participations (round, player_id, match_id) VALUES (NEW.round, NEW.player_a, NEW.id);
    INSERT INTO participations (round, player_id, match_id)
        SELECT NEW.round, NEW.player_b, NEW.id WHERE NEW.player_b IS NOT NULL;
END;

CREATE TRIGGER IF NOT EXISTS matches_immutabili BEFORE UPDATE OF round, player_a, player_b ON matches
BEGIN
    SELECT RAISE(ABORT, 'gli abbinamenti non si modificano');
END;

CREATE TABLE IF NOT EXISTS results (
    match_id        INTEGER PRIMARY KEY REFERENCES matches (id),
    esito_andata    TEXT NOT NULL CHECK (esito_andata IN ('A', 'B', 'P')),
    esito_ritorno   TEXT NOT NULL CHECK (esito_ritorno IN ('A', 'B', 'P')),
    inserito_da     TEXT NOT NULL CHECK (inserito_da IN ('A', 'B', 'admin')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TRIGGER IF NOT EXISTS results_no_bye BEFORE INSERT ON results
WHEN (SELECT player_b FROM matches WHERE id = NEW.match_id) IS NULL
BEGIN
    SELECT RAISE(ABORT, 'il bye non ha risultato');
END;

-- Storico append-only di ogni invio (studenti e admin): utile in caso di contestazioni.
CREATE TABLE IF NOT EXISTS result_log (
    id              INTEGER PRIMARY KEY,
    match_id        INTEGER NOT NULL REFERENCES matches (id),
    esito_andata    TEXT NOT NULL,
    esito_ritorno   TEXT NOT NULL,
    inserito_da     TEXT NOT NULL CHECK (inserito_da IN ('A', 'B', 'admin')),
    origine         TEXT,
    ts              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS result_log_match ON result_log (match_id, id);

-- Una riga per (giocatore, sfida). Sfida senza risultato = 0 punti (0–0 a round chiuso).
-- Bye = 2 punti, 0 gare vinte, nessun avversario.
DROP VIEW IF EXISTS v_game_points;
CREATE VIEW v_game_points AS
SELECT m.id AS match_id, m.round, m.player_a AS player_id, m.player_b AS opponent_id, 'A' AS lato,
       CASE WHEN m.player_b IS NULL THEN 2.0
            WHEN r.match_id IS NULL THEN 0.0
            ELSE (CASE r.esito_andata WHEN 'A' THEN 1.0 WHEN 'P' THEN 0.5 ELSE 0.0 END)
               + (CASE r.esito_ritorno WHEN 'A' THEN 1.0 WHEN 'P' THEN 0.5 ELSE 0.0 END)
       END AS punti,
       CASE WHEN r.match_id IS NULL THEN 0
            ELSE (r.esito_andata = 'A') + (r.esito_ritorno = 'A') END AS gare_vinte,
       (m.player_b IS NULL OR r.match_id IS NOT NULL) AS ha_risultato
FROM matches m LEFT JOIN results r ON r.match_id = m.id
UNION ALL
SELECT m.id, m.round, m.player_b, m.player_a, 'B',
       CASE WHEN r.match_id IS NULL THEN 0.0
            ELSE (CASE r.esito_andata WHEN 'B' THEN 1.0 WHEN 'P' THEN 0.5 ELSE 0.0 END)
               + (CASE r.esito_ritorno WHEN 'B' THEN 1.0 WHEN 'P' THEN 0.5 ELSE 0.0 END)
       END,
       CASE WHEN r.match_id IS NULL THEN 0
            ELSE (r.esito_andata = 'B') + (r.esito_ritorno = 'B') END,
       (r.match_id IS NOT NULL)
FROM matches m LEFT JOIN results r ON r.match_id = m.id
WHERE m.player_b IS NOT NULL;
