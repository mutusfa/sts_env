"""Act 2 event combats: Masked Bandits, Colosseum (Slavers, Nobs).

Source: sts_lightspeed MonsterGroup.cpp (MASKED_BANDITS_EVENT, COLOSSEUM_EVENT_*).
TODO(act2): stubs — implemented by the Act 2 events workstream."""

from __future__ import annotations

from .engine import Combat
from .player_state import PlayerState


def masked_bandits_event(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("masked_bandits_event")


def colosseum_slavers_event(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("colosseum_slavers_event")


def colosseum_nobs_event(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    raise NotImplementedError("colosseum_nobs_event")

