"""Relic active/disable helpers shared by combat and run layers."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .state import CombatState

_DEFAULT_DATA_ON_OBTAIN: dict[str, int] = {
    "MawBank": 1,
    "Omamori": 2,
    "LizardTail": 1,
    "TinyChest": 0,
    "Matryoshka": 2,
    "NeowsLament": 3,
}


def default_relic_data(relic_id: str) -> int:
    return _DEFAULT_DATA_ON_OBTAIN.get(relic_id, 1)


# ---------------------------------------------------------------------------
# Energy per turn (C++ Player::energyPerTurn, set in BattleContext::init)
# ---------------------------------------------------------------------------

BASE_ENERGY_PER_TURN = 3

# Boss relics that unconditionally add +1 to energyPerTurn (C++ battle-start
# relic switch: ++p.energyPerTurn).  They stack.
ENERGY_RELICS: frozenset[str] = frozenset({
    "BustedCrown",
    "CoffeeDripper",
    "CursedKey",
    "Ectoplasm",
    "FusionHammer",
    "MarkOfPain",
    "PhilosophersStone",
    "RunicDome",
    "Sozu",
    "VelvetChoker",
})


def energy_per_turn_for(
    relics: frozenset[str] | list[str] | set[str],
    *,
    is_elite: bool = False,
    is_boss: bool = False,
) -> int:
    """Max energy granted at the start of each player turn.

    ``3 + one per owned ENERGY_RELICS`` plus Slaver's Collar in elite/boss
    rooms (C++ ``room == ELITE || room == BOSS``).
    """
    energy = BASE_ENERGY_PER_TURN
    energy += sum(1 for r in ENERGY_RELICS if r in relics)
    if "SlaversCollar" in relics and (is_elite or is_boss):
        energy += 1
    return energy


def energy_per_turn(state: CombatState) -> int:
    """Energy per turn for *state* (computed — nothing extra to clone)."""
    return energy_per_turn_for(state.relics, is_elite=state.is_elite, is_boss=state.is_boss)


# Velvet Choker: C++ BattleContext::isCardPlayAllowed (cardsPlayedThisTurn >= 6).
VELVET_CHOKER_LIMIT = 6


def card_play_limit_reached(state: CombatState) -> bool:
    return (
        "VelvetChoker" in state.relics
        and state.player_powers.cards_played_this_turn >= VELVET_CHOKER_LIMIT
    )


def apply_spawn_relics(state: CombatState, enemy) -> None:
    """Relic effects on a monster that enters combat after battle start.

    Philosopher's Stone gives every spawned monster 1 Strength (C++ split
    slimes, summoned gremlins, torch heads, reptomancer daggers, darkling
    reincarnate all call ``buff<STRENGTH>(1)`` when the player has it).
    Call this for every mid-combat spawn.
    """
    if "PhilosophersStone" in state.relics:
        enemy.powers.strength += 1


def gain_combat_gold(state: CombatState, amount: int) -> None:
    """In-combat gold gain (C++ Player::gainGold) — blocked by Ectoplasm."""
    if amount <= 0 or "Ectoplasm" in state.relics:
        return
    state.gold += amount


def relic_active(
    relic_id: str,
    *,
    owned: list[str] | frozenset[str],
    relic_data: dict[str, int],
    combat_disabled: set[str] | None = None,
) -> bool:
    if relic_id not in owned:
        return False
    if relic_data.get(relic_id, default_relic_data(relic_id)) == 0:
        return False
    if combat_disabled is not None and relic_id in combat_disabled:
        return False
    return True


def disable_relic_combat(relic_id: str, state: CombatState) -> None:
    state.relic_combat_disabled.add(relic_id)


def clear_combat_disabled(state: CombatState) -> None:
    state.relic_combat_disabled.clear()
