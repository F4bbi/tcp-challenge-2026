#!/usr/bin/env python3
"""Test di carico: N client inviano risultati in parallelo; si verifica che nessuno vada perso
e che per ogni tavolo valga uno e un solo invio (gli studenti non possono correggere).

Avvia un server uvicorn vero su un DB temporaneo, importa N giocatori e genera un round (N/2 tavoli).
Ogni giocatore è un client: i due giocatori dello stesso tavolo partono nello stesso istante
(barriera) e ognuno prova a inviare il risultato più volte, anche con esiti diversi.
Alla fine verifica sul DB che:
  - per ogni tavolo esattamente un invio sia stato accettato (303) e tutti gli altri rifiutati (409);
  - ogni tavolo abbia un risultato, identico all'unico invio accettato;
  - lo storico `result_log` contenga esattamente gli invii accettati (nessuno perso, nessuno in più).

Uso:
    .venv/bin/python scripts/load_test.py                # 50 client (25 tavoli), 4 invii ciascuno
    .venv/bin/python scripts/load_test.py --clienti 64 --invii 10
"""

from __future__ import annotations

import argparse
import os
import random
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import tournament as T  # noqa: E402
from app.db import connect, init_db  # noqa: E402

PERSONALI = ("vinto", "pari", "perso")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_ready(url: str, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise RuntimeError("il server non è partito")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clienti", type=int, default=50, help="client paralleli = giocatori, 2 per tavolo (default 50)")
    ap.add_argument("--invii", type=int, default=4, help="invii per client (default 4)")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="tcp-load-"))
    db_path = tmp / "load.db"
    init_db(db_path)
    conn = connect(db_path)
    n_players = args.clienti + args.clienti % 2      # pari: nessun bye
    csv_text = "\n".join(f"{300000 + i};Nome{i};Cognome{i:03d}" for i in range(n_players))
    assert not T.import_players_csv(conn, csv_text).errori
    T.set_tutti_presenti(conn)                        # check-in di tutti
    assert T.generate_round(conn, 1, seed=args.seed).ok
    tables = conn.execute(
        """SELECT m.id, a.matricola AS ma, b.matricola AS mb FROM matches m
           JOIN players a ON a.id = m.player_a JOIN players b ON b.id = m.player_b ORDER BY m.tavolo"""
    ).fetchall()
    assert len(tables) == n_players // 2
    conn.close()

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, TCP_ADMIN_PASSWORD="load", TCP_DB_PATH=str(db_path),
               TCP_BACKUP_DIR=str(tmp / "backups"), TCP_SECRET_KEY="x")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT, env=env,
    )
    try:
        wait_ready(base + "/")
        print(f"Server su {base} · DB {db_path}")
        print(f"{n_players} client ({len(tables)} tavoli) × {args.invii} invii = "
              f"{n_players * args.invii} richieste in parallelo…")

        barrier = threading.Barrier(n_players)
        sent: list[tuple[int, str, str, str]] = []   # accettati: (match_id, lato, andata, ritorno) personali
        rejected = 0
        errors: list[str] = []
        latencies: list[float] = []
        lock = threading.Lock()

        def client(idx: int, row, lato: str) -> None:
            nonlocal rejected
            rng = random.Random(args.seed * 1000 + idx * 2 + (lato == "B"))
            matricola = row["ma"] if lato == "A" else row["mb"]
            with httpx.Client(base_url=base, timeout=30, follow_redirects=False) as http:
                barrier.wait()
                for _ in range(args.invii):
                    andata, ritorno = rng.choice(PERSONALI), rng.choice(PERSONALI)
                    t0 = time.perf_counter()
                    try:
                        r = http.post("/partita/invia", data={"m": matricola, "match_id": row["id"],
                                                              "andata": andata, "ritorno": ritorno})
                    except httpx.HTTPError as e:
                        with lock:
                            errors.append(f"tavolo {idx + 1}: {e!r}")
                        continue
                    dt = time.perf_counter() - t0
                    with lock:
                        latencies.append(dt)
                        if r.status_code == 303:
                            sent.append((row["id"], lato, andata, ritorno))
                        elif r.status_code == 409 and "già registrato" in r.text:
                            rejected += 1
                        else:
                            errors.append(f"tavolo {idx + 1}: HTTP {r.status_code}")

        threads = [threading.Thread(target=client, args=(i, row, lato))
                   for i, row in enumerate(tables) for lato in ("A", "B")]
        t0 = time.perf_counter()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        elapsed = time.perf_counter() - t0
    finally:
        server.terminate()
        server.wait(timeout=10)

    # ---------------------------------------------------------------- verifiche
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    from app.outcomes import to_canonical
    expected = Counter((mid, to_canonical(a, lato), to_canonical(r, lato), lato) for mid, lato, a, r in sent)
    logged = Counter((row["match_id"], row["esito_andata"], row["esito_ritorno"], row["inserito_da"])
                     for row in db.execute("SELECT * FROM result_log"))
    missing_in_log = expected - logged
    extra_in_log = logged - expected

    n_results = db.execute("SELECT COUNT(*) FROM results").fetchone()[0]
    per_table = Counter(mid for mid, *_ in sent)
    not_one = [mid for mid in (row["id"] for row in tables) if per_table[mid] != 1]
    mismatched = db.execute(
        """SELECT r.match_id FROM results r
           JOIN (SELECT match_id, MAX(id) AS last_id FROM result_log GROUP BY match_id) l ON l.match_id = r.match_id
           JOIN result_log x ON x.id = l.last_id
           WHERE x.esito_andata <> r.esito_andata OR x.esito_ritorno <> r.esito_ritorno OR x.inserito_da <> r.inserito_da"""
    ).fetchall()

    total = n_players * args.invii
    print()
    print(f"Tempo totale:            {elapsed:.2f} s  ({total / elapsed:.0f} richieste/s)")
    if latencies:
        lat = sorted(latencies)
        print(f"Latenza p50 / p95 / max: {statistics.median(lat) * 1000:.0f} / "
              f"{lat[int(len(lat) * .95) - 1] * 1000:.0f} / {lat[-1] * 1000:.0f} ms")
    print(f"Invii accettati:         {len(sent)}  (attesi {len(tables)}, uno per tavolo)")
    print(f"Invii rifiutati (409):   {rejected}  (attesi {total - len(tables)})")
    print(f"Tavoli con ≠ 1 invio:    {len(not_one)}")
    print(f"Invii nello storico:     {sum(logged.values())}  (persi: {sum(missing_in_log.values())}, "
          f"inattesi: {sum(extra_in_log.values())})")
    print(f"Tavoli con risultato:    {n_results}/{len(tables)}")
    print(f"Risultato ≠ invio:       {len(mismatched)}")
    for e in errors[:10]:
        print("  errore:", e)

    ok = (not errors and not not_one and len(sent) == len(tables) and rejected == total - len(tables)
          and not missing_in_log and not extra_in_log and n_results == len(tables) and not mismatched)
    print("\nESITO:", "OK — nessun risultato perso" if ok else "FALLITO")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
