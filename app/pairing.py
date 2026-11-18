"""Abbinamento svizzero. Funzioni pure: nessun accesso al DB.

- Ingresso: giocatori attivi (ritirati già esclusi) IN ORDINE DI CLASSIFICA.
- Accoppiamento adiacente dall'alto (1–2, 3–4, …) evitando rivincite, con backtracking.
  Dentro lo stesso gruppo di punteggio, a parità, si provano prima gli avversari con esigenza
  di ruolo complementare (uno deve fare il server, l'altro il client): l'ordine tra gruppi di
  punteggio non cambia (salvo per evitare saldi di ruolo ≥ 3, vedi `_candidate_order`).
- Bye (giocatori dispari): al più basso in classifica che non l'ha ancora avuto; se quella
  scelta rende impossibile l'abbinamento si prova il successivo.
- Ruoli: A = server all'andata. In ogni coppia fa A chi ha il saldo (volte A − volte B) più
  basso; a parità chi era B nell'ultima sfida; poi il più alto in classifica.
- Round 1: ordine casuale.

Esistenza: con n giocatori e r round già giocati ognuno ha affrontato al più r avversari,
quindi ha almeno n−1−r possibili avversari. Se n−1−r ≥ n/2 (es. n ≥ 14 con 6 round) per il
teorema di Dirac esiste un ciclo hamiltoniano nel grafo dei "non ancora affrontati" e quindi un
abbinamento perfetto senza rivincite: il backtracking lo trova sempre. Solo nei tornei molto
piccoli può non esistere: in quel caso si ammettono rivincite (`Pairing.rematches > 0`).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field


class PairingError(RuntimeError):
    pass


@dataclass(frozen=True)
class PairingPlayer:
    id: int
    opponents: frozenset[int] = frozenset()
    had_bye: bool = False
    role_balance: int = 0          # (volte A) − (volte B)
    last_role: str | None = None   # 'A' | 'B' | None (nessuna sfida giocata)
    punti: float = 0.0             # per riconoscere i gruppi di punteggio


@dataclass
class Pairing:
    pairs: list[tuple[int, int]] = field(default_factory=list)  # (A, B) in ordine di tavolo
    bye: int | None = None
    rematches: int = 0


NODE_BUDGET = 200_000


class _Budget:
    def __init__(self, n: int) -> None:
        self.left = n

    def tick(self) -> None:
        self.left -= 1
        if self.left < 0:
            raise _OutOfBudget()


class _OutOfBudget(Exception):
    pass


def _role_cost(p: PairingPlayer, q: PairingPlayer) -> int:
    """Massimo |saldo ruoli| dopo la sfida, con l'assegnazione migliore. 0 = perfetto."""
    a = max(abs(p.role_balance + 1), abs(q.role_balance - 1))
    b = max(abs(q.role_balance + 1), abs(p.role_balance - 1))
    return min(a, b)


def _candidate_order(order: list[int], by_id: dict[int, PairingPlayer]) -> dict[int, list[int]]:
    """Per ogni giocatore, gli altri nell'ordine in cui provarli come avversari:
    gruppo di punteggio (in ordine di classifica) → costo ruoli → posizione in classifica.
    Unica eccezione all'ordine dei gruppi: un abbinamento che porterebbe qualcuno a saldo
    ruoli ≥ 3 viene provato solo dopo i candidati del gruppo successivo."""
    rank = {pid: i for i, pid in enumerate(order)}
    group_rank: dict[float, int] = {}
    for pid in order:
        group_rank.setdefault(by_id[pid].punti, len(group_rank))
    out: dict[int, list[int]] = {}
    for pid in order:
        p = by_id[pid]
        others = [q for q in order if q != pid]
        def key(q: int) -> tuple[int, int, int]:
            cost = _role_cost(p, by_id[q])
            # un saldo ≥ 3 (es. 4 volte server su 5) è peggio di scendere di un gruppo
            return (group_rank[by_id[q].punti] + (cost >= 3), cost, rank[q])
        others.sort(key=key)
        out[pid] = others
    return out


def _perfect_matching(order: list[int], allowed: dict[int, set[int]], budget: _Budget,
                      candidates: dict[int, list[int]] | None = None) -> list[tuple[int, int]] | None:
    """Accoppiamento adiacente con backtracking: il primo libero prova i candidati in ordine.

    `failed` memorizza gli insiemi residui già dimostrati impossibili, così i vicoli ciechi
    non vengono riesplorati.
    """
    failed: set[frozenset[int]] = set()

    def rec(remaining: tuple[int, ...]) -> list[tuple[int, int]] | None:
        if not remaining:
            return []
        key = frozenset(remaining)
        if key in failed:
            return None
        budget.tick()
        p, rest = remaining[0], remaining[1:]
        rest_set = set(rest)
        tries = [q for q in candidates[p] if q in rest_set] if candidates else rest
        for q in tries:
            if q not in allowed[p]:
                continue
            new_rest = tuple(x for x in rest if x != q)
            rs = set(new_rest)
            if any(not (allowed[x] & rs) for x in new_rest):
                continue  # qualcuno resterebbe senza partner possibile
            sub = rec(new_rest)
            if sub is not None:
                return [(p, q)] + sub
        failed.add(key)
        return None

    return rec(tuple(order))


def _assign_roles(p: PairingPlayer, q: PairingPlayer) -> tuple[int, int]:
    """p è il più alto in classifica. Restituisce (A, B)."""
    if p.role_balance != q.role_balance:
        return (p.id, q.id) if p.role_balance < q.role_balance else (q.id, p.id)
    if p.last_role != q.last_role:
        # chi era B l'ultima volta fa A; chi non ha mai giocato conta come "neutro"
        if p.last_role == "B" or q.last_role == "A":
            return (p.id, q.id)
        if q.last_role == "B" or p.last_role == "A":
            return (q.id, p.id)
    return (p.id, q.id)


def pair_round(players: list[PairingPlayer], round_number: int, rng: random.Random | None = None) -> Pairing:
    rng = rng or random.Random()
    if len({p.id for p in players}) != len(players):
        raise PairingError("giocatori duplicati nell'elenco")
    if len(players) < 2:
        return Pairing(bye=players[0].id if players else None)

    ordered = list(players)
    if round_number == 1:
        rng.shuffle(ordered)
    by_id = {p.id: p for p in ordered}
    ids = [p.id for p in ordered]

    if len(ids) % 2 == 1:
        no_bye = [pid for pid in reversed(ids) if not by_id[pid].had_bye]
        bye_candidates = no_bye or list(reversed(ids))
    else:
        bye_candidates = [None]

    def attempt(allow_rematch: bool) -> Pairing | None:
        budget = _Budget(NODE_BUDGET)
        for bye in bye_candidates:
            order = [pid for pid in ids if pid != bye]
            oset = set(order)
            if allow_rematch:
                allowed = {pid: oset - {pid} for pid in order}
            else:
                allowed = {pid: (oset - {pid}) - by_id[pid].opponents for pid in order}
            try:
                pairs = _perfect_matching(order, allowed, budget, _candidate_order(order, by_id))
            except _OutOfBudget:
                return None
            if pairs is not None:
                return _finish(pairs, bye)
        return None

    def _finish(pairs: list[tuple[int, int]], bye: int | None) -> Pairing:
        out = Pairing(bye=bye)
        for p, q in pairs:
            out.pairs.append(_assign_roles(by_id[p], by_id[q]))
            if q in by_id[p].opponents:
                out.rematches += 1
        return out

    result = attempt(allow_rematch=False)
    if result is None:
        result = _pair_minimizing_rematches(ids, by_id, bye_candidates[0], _finish)
    return result


def _pair_minimizing_rematches(ids, by_id, bye, finish) -> Pairing:
    """Ripiego per tornei piccoli: accoppiamento adiacente in cui i non-rivincita hanno priorità.

    Greedy con riordino dei candidati: prima chi non è ancora stato affrontato, poi gli altri.
    Sempre risolvibile perché ogni coppia è ammessa.
    """
    order = [pid for pid in ids if pid != bye]
    pairs: list[tuple[int, int]] = []
    remaining = list(order)
    while remaining:
        p = remaining.pop(0)
        fresh = [q for q in remaining if q not in by_id[p].opponents]
        q = fresh[0] if fresh else remaining[0]
        remaining.remove(q)
        pairs.append((p, q))
    return finish(pairs, bye)
