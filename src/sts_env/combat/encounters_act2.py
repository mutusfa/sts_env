"""Act 2 (The City) hallway and elite encounter factories (ascension 0).

Source: sts_lightspeed MonsterGroup.cpp / MonsterEncounters.h.
TODO(act2): stubs — implemented by the Act 2 hallway workstream."""

from __future__ import annotations

from .engine import Combat
from .player_state import PlayerState


def spheric_guardian(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("spheric_guardian")


def chosen(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("chosen")


def shell_parasite(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("shell_parasite")


def three_byrds(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("three_byrds")


def two_thieves(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("two_thieves")


def chosen_and_byrds(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("chosen_and_byrds")


def sentry_and_sphere(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("sentry_and_sphere")


def cultist_and_chosen(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("cultist_and_chosen")


def three_cultist(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("three_cultist")


def shelled_parasite_and_fungi(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("shelled_parasite_and_fungi")


def snecko(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("snecko")


def snake_plant(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("snake_plant")


def centurion_and_healer(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("centurion_and_healer")


def slavers(seed: int, character: PlayerState, *, is_elite: bool = True) -> Combat:
    raise NotImplementedError("slavers")


def book_of_stabbing(seed: int, character: PlayerState, *, is_elite: bool = True) -> Combat:
    raise NotImplementedError("book_of_stabbing")

