"""Act 2 summoner encounters: Gremlin Leader (elite) and the three bosses.

Source: sts_lightspeed MonsterGroup.cpp / MonsterSpecific.cpp.
TODO(act2): stubs — implemented by the Act 2 bosses workstream."""

from __future__ import annotations

from .engine import Combat
from .player_state import PlayerState


def gremlin_leader(seed: int, character: PlayerState, *, is_elite: bool = True) -> Combat:
    raise NotImplementedError("gremlin_leader")


def automaton(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("automaton")


def collector(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("collector")


def champ(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("champ")

