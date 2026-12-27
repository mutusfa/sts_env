"""Relic system for the Slay the Spire environment.

Simple registry pattern (mirrors cards.py and potions.py).

Each relic has:
  - A RelicSpec (static metadata: relic_id).
  - Handler functions called at specific hooks.

Run-layer hooks (rest/shop/obtain) live in relic_hooks.py; combat effects in
listeners_relics.py. Relic disable/charges use relic_data + relic_combat_disabled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable, Callable


@runtime_checkable
class CombatEndTarget(Protocol):
    """Duck-type accepted by on_combat_end: anything with relics + heal + hp."""
    relics: list[str]
    player_hp: int
    player_max_hp: int

    def heal(self, amount: int) -> None: ...


@dataclass(frozen=True)
class RelicSpec:
    relic_id: str


# Hook: called after winning a combat (before next floor starts)
CombatEndHook = Callable[[CombatEndTarget], None]

_SPECS: dict[str, RelicSpec] = {}
_COMBAT_END_HOOKS: dict[str, CombatEndHook] = {}


def _register(spec: RelicSpec, *, on_combat_end: CombatEndHook | None = None) -> None:
    _SPECS[spec.relic_id] = spec
    if on_combat_end is not None:
        _COMBAT_END_HOOKS[spec.relic_id] = on_combat_end


def get_spec(relic_id: str) -> RelicSpec:
    return _SPECS[relic_id]


def on_combat_end(run_state: CombatEndTarget) -> None:
    """Call on_combat_end hooks for all relics the player has.

    Accepts any object with ``.relics`` and ``.heal()`` — works with both
    ``RunState`` and ``Character``.
    """
    for relic_id in run_state.relics:
        hook = _COMBAT_END_HOOKS.get(relic_id)
        if hook is not None:
            hook(run_state)


# ---------------------------------------------------------------------------
# Relic definitions
# ---------------------------------------------------------------------------

# BurningBlood: Ironclad starter relic. Heal 6 HP after winning combat.
def _burning_blood_on_combat_end(run_state: CombatEndTarget) -> None:
    run_state.heal(6)


_register(
    RelicSpec("BurningBlood"),
    on_combat_end=_burning_blood_on_combat_end,
)

# BlackBlood: boss upgrade of Burning Blood. Heal 12 HP after winning combat.
def _black_blood_on_combat_end(run_state: CombatEndTarget) -> None:
    run_state.heal(12)


_register(
    RelicSpec("BlackBlood"),
    on_combat_end=_black_blood_on_combat_end,
)

# MeatOnTheBone: if HP ≤ 50% max at end of combat, heal 12.
def _meat_on_the_bone_on_combat_end(run_state: CombatEndTarget) -> None:
    if run_state.player_hp * 2 <= run_state.player_max_hp:
        run_state.heal(12)


_register(
    RelicSpec("MeatOnTheBone"),
    on_combat_end=_meat_on_the_bone_on_combat_end,
)

# ---------------------------------------------------------------------------
# Boss relics (registered as specs; combat-internal effects TBD)
# ---------------------------------------------------------------------------

# RedSkull: +3 Strength while HP <= 50% (combat-internal, needs engine hook)
_register(RelicSpec("RedSkull"))

# CentennialPuzzle: draw 3 cards first time you lose HP each combat (combat-internal)
_register(RelicSpec("CentennialPuzzle"))

# JuzuBracelet: ?-room monster outcomes become events (run-layer, relic_hooks.py)
_register(RelicSpec("JuzuBracelet"))

# Orichalcum: if you end turn with 0 block, gain 6 block (combat-internal)
_register(RelicSpec("Orichalcum"))

_register(RelicSpec("CeramicFish"))

# Boss relics.  Energy (+1/turn) lives in combat.relic_state.ENERGY_RELICS;
# pickup effects in relic_hooks.apply_relic_on_obtain and
# orchestrator._on_boss_relic_obtained.
# TinyHouse: upgrade 1 random card, +5 max HP, 50 gold, 1 potion, 1 card reward
_register(RelicSpec("TinyHouse"))

# BustedCrown: +1 energy; card rewards offer 2 fewer cards (run listeners_relics)
_register(RelicSpec("BustedCrown"))

# CoffeeDripper: +1 energy; can't Rest at rest sites
_register(RelicSpec("CoffeeDripper"))

# FusionHammer: +1 energy; can't Smith (upgrade) at rest sites
_register(RelicSpec("FusionHammer"))

# RingOfSerpents: draw 1 additional card each turn (combat-internal)
_register(RelicSpec("RingOfSerpents"))

# Anchor: gain 10 block at start of combat (combat-internal)
_register(RelicSpec("Anchor"))

# BagOfMarbles: apply 1 Vulnerable to all enemies at start of combat (combat-internal)
_register(RelicSpec("BagOfMarbles"))

# Lantern: gain 1 energy at start of combat (combat-internal)
_register(RelicSpec("Lantern"))

# Vajra: gain 1 strength at start of combat (combat-internal)
_register(RelicSpec("Vajra"))

# PreservedInsect: reduce enemy HP by 25% for elite encounters (combat-internal)
_register(RelicSpec("PreservedInsect"))

# ToyOrnithopter: heal 5 HP when a potion is used (combat-internal)
_register(RelicSpec("ToyOrnithopter"))

# ---------------------------------------------------------------------------
# Act 2 event relics (combat effects: combat/listeners_relics_events.py;
# Necronomicon replay: cards.play_card; BloodyIdol: run/listeners_relics.py)
# ---------------------------------------------------------------------------

_register(RelicSpec("RedMask"))            # Masked Bandits: 1 Weak to all enemies at combat start
_register(RelicSpec("MutagenicStrength"))  # Augmenter: +3 Strength, lost at end of turn 1
_register(RelicSpec("Necronomicon"))       # Cursed Tome: first 2+ cost Attack each turn played twice
_register(RelicSpec("Enchiridion"))        # Cursed Tome: random 0-cost Power in hand at combat start
_register(RelicSpec("NilrysCodex"))        # Cursed Tome: end-of-turn card choice (no effect yet)
_register(RelicSpec("BloodyIdol"))         # Forgotten Altar: heal 5 whenever you gain gold


# ---------------------------------------------------------------------------
# Helper: check if a relic restricts rest site options
# ---------------------------------------------------------------------------

def can_rest(relics: list[str]) -> bool:
    """Return False if CoffeeDripper prevents resting."""
    return "CoffeeDripper" not in relics


def can_upgrade(relics: list[str]) -> bool:
    """Return False if FusionHammer prevents upgrading."""
    return "FusionHammer" not in relics
