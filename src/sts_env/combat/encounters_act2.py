"""Act 2 (The City) hallway and elite encounter factories (ascension 0).

Source: sts_lightspeed MonsterGroup.cpp ``MonsterGroup::createMonsterGroup``
(~170-470) / MonsterEncounters.h.

Every Act 2 hallway/elite encounter in MonsterGroup.cpp has a fixed
composition (plain ``createMonster`` calls, no ``miscRng`` draws), so unlike
some Act 1 factories none of these needs the composition RNG
(``RNG(seed ^ _COMP_SEED_SALT)``).  Slot order mirrors the C++ ``createMonster``
order, which matters for index-dependent AI (Sentry's first move).
Enemy specs/AI live in :mod:`enemies_act2`; Cultist, FungiBeast, Sentry,
Looter, Mugger, BlueSlaver and RedSlaver are reused from :mod:`enemies`.
"""

from __future__ import annotations

from .engine import Combat
from .player_state import PlayerState


# ---------------------------------------------------------------------------
# Weak pool
# ---------------------------------------------------------------------------

def spheric_guardian(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::SPHERIC_GUARDIAN."""
    return Combat(character, ["SphericGuardian"], seed, is_elite)


def chosen(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::CHOSEN."""
    return Combat(character, ["Chosen"], seed, is_elite)


def shell_parasite(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::SHELL_PARASITE."""
    return Combat(character, ["ShelledParasite"], seed, is_elite)


def three_byrds(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::THREE_BYRDS."""
    return Combat(character, ["Byrd", "Byrd", "Byrd"], seed, is_elite)


def two_thieves(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::TWO_THIEVES: Looter then Mugger."""
    return Combat(character, ["Looter", "Mugger"], seed, is_elite)


# ---------------------------------------------------------------------------
# Strong pool
# ---------------------------------------------------------------------------

def chosen_and_byrds(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::CHOSEN_AND_BYRDS: one Byrd then Chosen (a single Byrd in C++)."""
    return Combat(character, ["Byrd", "Chosen"], seed, is_elite)


def sentry_and_sphere(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::SENTRY_AND_SPHERE: Sentry (slot 0 → opens with Bolt) + Spheric Guardian."""
    return Combat(character, ["Sentry", "SphericGuardian"], seed, is_elite)


def cultist_and_chosen(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::CULTIST_AND_CHOSEN."""
    return Combat(character, ["Cultist", "Chosen"], seed, is_elite)


def three_cultist(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::THREE_CULTIST."""
    return Combat(character, ["Cultist", "Cultist", "Cultist"], seed, is_elite)


def shelled_parasite_and_fungi(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::SHELLED_PARASITE_AND_FUNGI."""
    return Combat(character, ["ShelledParasite", "FungiBeast"], seed, is_elite)


def snecko(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::SNECKO."""
    return Combat(character, ["Snecko"], seed, is_elite)


def snake_plant(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::SNAKE_PLANT."""
    return Combat(character, ["SnakePlant"], seed, is_elite)


def centurion_and_healer(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """MonsterEncounter::CENTURION_AND_HEALER: Centurion (slot 0) + Mystic (slot 1)."""
    return Combat(character, ["Centurion", "Mystic"], seed, is_elite)


# ---------------------------------------------------------------------------
# Elites
# ---------------------------------------------------------------------------

def slavers(seed: int, character: PlayerState, *, is_elite: bool = True) -> Combat:
    """MonsterEncounter::SLAVERS: Blue Slaver, Taskmaster, Red Slaver."""
    return Combat(character, ["BlueSlaver", "Taskmaster", "RedSlaver"], seed, is_elite)


def book_of_stabbing(seed: int, character: PlayerState, *, is_elite: bool = True) -> Combat:
    """MonsterEncounter::BOOK_OF_STABBING."""
    return Combat(character, ["BookOfStabbing"], seed, is_elite)
