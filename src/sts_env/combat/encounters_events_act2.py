"""Act 2 event combats: Masked Bandits, Colosseum (Slavers, Nobs).

Source: sts_lightspeed MonsterGroup.cpp (MASKED_BANDITS_EVENT,
COLOSSEUM_EVENT_SLAVERS, COLOSSEUM_EVENT_NOBS).  Event fights are never elite
fights (no elite relic, no elite-only relic triggers).
"""

from __future__ import annotations

from .engine import Combat
from .player_state import PlayerState


def masked_bandits_event(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """Masked Bandits: Pointy, Romeo, Bear."""
    return Combat(character, ["Pointy", "Romeo", "Bear"], seed, is_elite)


def colosseum_slavers_event(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """Colosseum, first fight: Blue Slaver + Red Slaver."""
    return Combat(character, ["BlueSlaver", "RedSlaver"], seed, is_elite)


def colosseum_nobs_event(seed: int, character: PlayerState, *, is_elite: bool = False) -> Combat:
    """Colosseum, optional second fight: Taskmaster + Gremlin Nob."""
    return Combat(character, ["Taskmaster", "GremlinNob"], seed, is_elite)
