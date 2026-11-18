"""Simulazione di tornei interi con l'algoritmo di abbinamento puro."""

from __future__ import annotations

import random
from collections import Counter

import pytest

from app.pairing import PairingPlayer, pair_round
from app.standings import MatchRec, PlayerRef, compute_standings, game_rows_from_matches

SEEDS = range(150)
ROUNDS = 6


def random_result(rng: random.Random) -> tuple[str, str]:
    return rng.choice("ABP"), rng.choice("ABP")


def simulate(n: int, seed: int, rounds: int = ROUNDS, withdraw: bool = False):
    """Simula un torneo. Restituisce (matches, controlli per round)."""
    rng = random.Random(seed)
    refs = {i: PlayerRef(i, f"N{i}", f"C{i:03d}") for i in range(1, n + 1)}
    withdrawn: set[int] = set()
    matches: list[MatchRec] = []
    checks = []

    for rnd in range(1, rounds + 1):
        if withdraw and rnd in (3, 5):
            # ritira un paio di giocatori a caso a metà torneo
            for pid in rng.sample(sorted(set(refs) - withdrawn), 2):
                withdrawn.add(pid)
                refs[pid] = PlayerRef(pid, refs[pid].nome, refs[pid].cognome, True)

        table = compute_standings(refs.values(), game_rows_from_matches(matches))
        order = [s.player_id for s in table if s.player_id not in withdrawn]

        opponents = {pid: set() for pid in refs}
        had_bye, balance, last = set(), Counter(), {}
        for m in matches:
            if m.player_b is None:
                had_bye.add(m.player_a)
                continue
            opponents[m.player_a].add(m.player_b)
            opponents[m.player_b].add(m.player_a)
            balance[m.player_a] += 1
            balance[m.player_b] -= 1
            last[m.player_a], last[m.player_b] = "A", "B"
        pts = {s.player_id: s.punti for s in table}
        inputs = [PairingPlayer(pid, frozenset(opponents[pid]), pid in had_bye, balance[pid], last.get(pid), pts[pid])
                  for pid in order]

        pairing = pair_round(inputs, rnd, rng)
        checks.append((rnd, order, set(had_bye), opponents, pairing))
        for a, b in pairing.pairs:
            matches.append(MatchRec(rnd, a, b, *random_result(rng)))
        if pairing.bye is not None:
            matches.append(MatchRec(rnd, pairing.bye, None))
    return matches, checks


@pytest.mark.parametrize("n", [40, 49, 50, 64])
@pytest.mark.parametrize("withdraw", [False, True])
def test_full_tournaments(n, withdraw):
    role_deviation = Counter()
    for seed in SEEDS:
        matches, checks = simulate(n, seed, withdraw=withdraw)

        for rnd, order, had_bye, opponents, pairing in checks:
            # nessuna rivincita
            assert pairing.rematches == 0
            for a, b in pairing.pairs:
                assert b not in opponents[a], f"rivincita {a}-{b} al round {rnd} (seed {seed})"
            # ogni attivo esattamente una volta; nessun ritirato
            seen = [x for pair in pairing.pairs for x in pair] + ([pairing.bye] if pairing.bye else [])
            assert sorted(seen) == sorted(order), f"round {rnd} seed {seed}"
            # bye: solo se dispari, al più basso in classifica che non l'ha avuto
            if len(order) % 2 == 0:
                assert pairing.bye is None
            else:
                assert pairing.bye is not None
                assert pairing.bye not in had_bye
                if rnd > 1:
                    expected = next(pid for pid in reversed(order) if pid not in had_bye)
                    assert pairing.bye == expected, f"bye a {pairing.bye}, atteso {expected} (seed {seed})"

        # massimo un bye a testa
        byes = Counter(m.player_a for m in matches if m.player_b is None)
        assert all(c == 1 for c in byes.values())

        # ruoli bilanciati: |volte A − volte B|
        bal = Counter()
        played = Counter()
        for m in matches:
            if m.player_b is not None:
                bal[m.player_a] += 1
                bal[m.player_b] -= 1
                played[m.player_a] += 1
                played[m.player_b] += 1
        for pid in played:
            role_deviation[abs(bal[pid])] += 1

    total = sum(role_deviation.values())
    # con 6 sfide il saldo è pari (0, 2, ...); con 5 (bye o ritiro) dispari (1, 3, ...)
    # Saldo 3 (es. 1 volta server su 5) è possibile solo quando le ultime coppie in fondo
    # sono obbligate dal vincolo "nessuna rivincita": deve restare un evento rarissimo.
    assert max(role_deviation) <= 3, role_deviation
    assert role_deviation[3] / total < 0.001, role_deviation
    assert (role_deviation[0] + role_deviation[1]) / total >= 0.85, role_deviation


def test_first_round_is_random():
    players = [PairingPlayer(i) for i in range(1, 41)]
    p1 = pair_round(players, 1, random.Random(1)).pairs
    p2 = pair_round(players, 1, random.Random(2)).pairs
    assert p1 != p2
    assert len(p1) == 20


def test_first_round_odd_has_bye():
    players = [PairingPlayer(i) for i in range(1, 50)]
    p = pair_round(players, 1, random.Random(0))
    assert p.bye is not None and len(p.pairs) == 24


def test_adjacent_pairing_from_top():
    players = [PairingPlayer(i) for i in range(1, 9)]
    p = pair_round(players, 2, random.Random(0))
    assert [tuple(sorted(x)) for x in p.pairs] == [(1, 2), (3, 4), (5, 6), (7, 8)]


def test_avoids_rematch():
    opp = {1: {2}, 2: {1}}
    players = [PairingPlayer(i, frozenset(opp.get(i, ()))) for i in range(1, 5)]
    p = pair_round(players, 2, random.Random(0))
    assert p.rematches == 0
    assert sorted(tuple(sorted(x)) for x in p.pairs) == [(1, 3), (2, 4)]


def test_backtracking_deep_dead_end():
    # Abbinamento greedy 1-2, 3-4, 5-6 fallirebbe: 5 e 6 si sono già affrontati.
    opp = {5: {6}, 6: {5}}
    players = [PairingPlayer(i, frozenset(opp.get(i, ()))) for i in range(1, 7)]
    p = pair_round(players, 2, random.Random(0))
    assert p.rematches == 0
    for a, b in p.pairs:
        assert {a, b} != {5, 6}
    # resta il più "adiacente" possibile: 1-2 invariato
    assert set(p.pairs[0]) == {1, 2}


def test_bye_skips_candidate_if_it_blocks_pairing():
    # dispari; il più basso (3) non ha avuto il bye, ma se lo prende restano 1-2 già affrontati.
    opp = {1: {2}, 2: {1}}
    players = [PairingPlayer(1, frozenset(opp[1])), PairingPlayer(2, frozenset(opp[2])), PairingPlayer(3)]
    p = pair_round(players, 2, random.Random(0))
    assert p.bye in (1, 2)
    assert p.rematches == 0


def test_role_balance_preferred():
    a = PairingPlayer(1, role_balance=1, last_role="A")
    b = PairingPlayer(2, role_balance=-1, last_role="B")
    p = pair_round([a, b], 3, random.Random(0))
    assert p.pairs == [(2, 1)]  # chi era più spesso client fa il server


def test_role_alternates_on_tie():
    a = PairingPlayer(1, role_balance=0, last_role="A")
    b = PairingPlayer(2, role_balance=0, last_role="B")
    p = pair_round([a, b], 3, random.Random(0))
    assert p.pairs == [(2, 1)]


@pytest.mark.parametrize("n", [2, 3, 8])
def test_small_tournaments_terminate(n):
    """Nei tornei piccoli le rivincite possono essere inevitabili: l'algoritmo deve comunque
    produrre un abbinamento completo, senza doppioni, e segnalare le rivincite."""
    for seed in range(30):
        _, checks = simulate(n, seed)
        for rnd, order, had_bye, opponents, pairing in checks:
            seen = [x for pair in pairing.pairs for x in pair] + ([pairing.bye] if pairing.bye else [])
            assert sorted(seen) == sorted(order)
            real = sum(1 for a, b in pairing.pairs if b in opponents[a])
            assert real == pairing.rematches


def test_withdrawn_excluded_by_caller():
    players = [PairingPlayer(i) for i in (1, 2, 4, 5)]
    p = pair_round(players, 2, random.Random(0))
    assert {x for pair in p.pairs for x in pair} == {1, 2, 4, 5}
