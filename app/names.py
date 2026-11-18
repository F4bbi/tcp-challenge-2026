"""Etichette dei giocatori per la visualizzazione, con disambiguazione degli omonimi."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class Persona:
    id: int
    nome: str
    cognome: str


def _dedup(labels: dict[int, str]) -> dict[int, str]:
    """Aggiunge ' (2)', ' (3)'... alle etichette ancora identiche (ordine per id, stabile)."""
    counts = Counter(v.casefold() for v in labels.values())
    seen: Counter[str] = Counter()
    out: dict[int, str] = {}
    for pid in sorted(labels):
        lab = labels[pid]
        key = lab.casefold()
        if counts[key] > 1:
            seen[key] += 1
            if seen[key] > 1:
                lab = f"{lab} ({seen[key]})"
        out[pid] = lab
    return out


def display_labels(people: Iterable[Persona]) -> dict[int, str]:
    """'Nome Cognome'; gli omonimi veri vengono numerati: 'Mario Rossi (2)'."""
    return _dedup({p.id: f"{p.nome} {p.cognome}" for p in people})


def surname_labels(people: Iterable[Persona]) -> dict[int, str]:
    """Forma compatta per indici e viste strette: 'Rossi', disambiguata progressivamente
    'Rossi M.' -> 'Rossi Mario' -> 'Rossi Mario (2)'."""
    people = list(people)
    by_surname: dict[str, list[Persona]] = {}
    for p in people:
        by_surname.setdefault(p.cognome.strip().casefold(), []).append(p)

    labels: dict[int, str] = {}
    for group in by_surname.values():
        if len(group) == 1:
            p = group[0]
            labels[p.id] = p.cognome.strip()
            continue
        initials = Counter(p.nome.strip()[:1].casefold() for p in group)
        for p in group:
            if initials[p.nome.strip()[:1].casefold()] == 1:
                labels[p.id] = f"{p.cognome.strip()} {p.nome.strip()[:1].upper()}."
            else:
                labels[p.id] = f"{p.cognome.strip()} {p.nome.strip()}"
    return _dedup(labels)
