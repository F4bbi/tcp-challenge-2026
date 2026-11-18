"""Configurazione da variabili d'ambiente."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    admin_password: str
    secret_key: str
    db_path: Path
    backup_dir: Path
    num_rounds: int | None = None   # None = automatico: ⌈log₂(giocatori attivi)⌉, fissato al round 1
    root_path: str = ""
    nome_torneo: str = "TCP Challenge 2026"

    @classmethod
    def from_env(cls) -> "Settings":
        password = os.environ.get("TCP_ADMIN_PASSWORD", "")
        if not password:
            raise RuntimeError("Variabile d'ambiente TCP_ADMIN_PASSWORD obbligatoria")
        raw_rounds = os.environ.get("TCP_NUM_ROUNDS", "").strip()
        rounds = int(raw_rounds) if raw_rounds else None
        if rounds is not None and rounds < 1:
            raise RuntimeError("TCP_NUM_ROUNDS deve essere >= 1 (o vuota per il calcolo automatico)")
        return cls(
            admin_password=password,
            # Se manca, chiave casuale: al riavvio l'admin deve rifare il login.
            secret_key=os.environ.get("TCP_SECRET_KEY") or secrets.token_hex(32),
            db_path=Path(os.environ.get("TCP_DB_PATH", "data/torneo.db")),
            backup_dir=Path(os.environ.get("TCP_BACKUP_DIR", "backups")),
            num_rounds=rounds,
            root_path=os.environ.get("TCP_ROOT_PATH", "").rstrip("/"),
            nome_torneo=os.environ.get("TCP_NOME_TORNEO", "TCP Challenge 2026"),
        )
