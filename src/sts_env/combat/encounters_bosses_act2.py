"""Act 2 summoner encounters: Gremlin Leader (elite) and the three bosses.

Slot layouts mirror sts_lightspeed MonsterGroup.cpp so summons land in the
same indices; slots that will be summoned into are pre-allocated as "Empty"
(see slimes / Slime Boss in encounters.py):

  Gremlin Leader : [Empty, gremlin, gremlin, GremlinLeader]  (arr[1..2] minions, leader arr[3])
  Automaton      : [Empty, BronzeAutomaton, Empty]           (orbs spawn into 0 and 2)
  Collector      : [Empty, Empty, TheCollector]              (torch heads spawn into 0/1)
  Champ          : [Champ]

Source: MonsterGroup.cpp createMonsters (GREMLIN_LEADER, AUTOMATON, COLLECTOR,
CHAMP); enemy logic lives in enemies_bosses_act2.py.
"""

from __future__ import annotations

from . import enemies_bosses_act2 as _act2b  # registers specs + move hooks
from .encounters import _COMP_SEED_SALT
from .engine import Combat
from .player_state import PlayerState
from .rng import RNG


def gremlin_leader(seed: int, character: PlayerState, *, is_elite: bool = True) -> Combat:
    """Gremlin Leader with two random minion gremlins (getGremlin, with replacement).

    Source: MonsterGroup.cpp GREMLIN_LEADER — arr[1], arr[2] = getGremlin(miscRng)
    with MINION; arr[3] = GREMLIN_LEADER; arr[0] left open for Rally.
    """
    comp_rng = RNG(seed ^ _COMP_SEED_SALT)
    g1 = _act2b.pick_gremlin(comp_rng)
    g2 = _act2b.pick_gremlin(comp_rng)
    combat = Combat(character, ["Empty", g1, g2, "GremlinLeader"], seed, is_elite)
    for slot in (1, 2):
        combat._state.enemies[slot].powers.minion = True
    return combat


def automaton(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """Bronze Automaton in slot 1; slots 0 and 2 reserved for Bronze Orbs."""
    return Combat(character, ["Empty", "BronzeAutomaton", "Empty"], seed, is_elite)


def collector(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """The Collector in slot 2; slots 0 and 1 reserved for Torch Heads."""
    return Combat(character, ["Empty", "Empty", "TheCollector"], seed, is_elite)


def champ(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    return Combat(character, ["Champ"], seed, is_elite)
