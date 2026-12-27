"""Act 2 event-only enemies: the Masked Bandits (Pointy, Romeo, Bear).

Reference (ascension 0): sts_lightspeed
  - src/combat/MonsterSpecific.cpp — takeTurn "RED MASK BOIS" (move effects and
    the fixed follow-up move each sets), getMoveForRoll (opening moves)
  - include/constants/MonsterIds.h — HP ranges

All three follow deterministic scripts (no AI roll):
  Pointy  30 HP     — Attack 5x2 every turn.
  Romeo   35-39 HP  — Mock (nothing), then Agonizing Slash (10 + Weak 2) and
                      Cross Slash (15) alternating.
  Bear    38-42 HP  — Bear Hug (player -2 Dexterity), then Lunge (9 + 9 block)
                      and Maul (18) alternating.

Bear HP: MonsterIds.h lists {38,52}, a typo — the real game (and the
ascension-7 row {40,44}) gives 38-42.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .enemies import EnemySpec, Intent, IntentType, register_enemy
from .engine import register_move_hook

if TYPE_CHECKING:
    from .engine import Combat
    from .rng import RNG
    from .state import EnemyState


# ---------------------------------------------------------------------------
# Pointy
# ---------------------------------------------------------------------------

_POINTY = EnemySpec("Pointy", hp_min=30, hp_max=30)
_POINTY_ATTACK = Intent(IntentType.ATTACK, damage=5, hits=2)


def _pointy_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    enemy.move_history.append("Attack")
    return _POINTY_ATTACK


register_enemy(_POINTY, _pointy_intent)


# ---------------------------------------------------------------------------
# Romeo
# ---------------------------------------------------------------------------

_ROMEO = EnemySpec("Romeo", hp_min=35, hp_max=39)
_ROMEO_INTENTS: dict[str, Intent] = {
    "Mock": Intent(IntentType.BUFF),
    "AgonizingSlash": Intent(IntentType.ATTACK_DEBUFF, damage=10, applies_weak=2),
    "CrossSlash": Intent(IntentType.ATTACK, damage=15),
}


def _romeo_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    history = enemy.move_history
    if not history:
        move = "Mock"
    elif history[-1] == "AgonizingSlash":
        move = "CrossSlash"
    else:  # after Mock or Cross Slash
        move = "AgonizingSlash"
    history.append(move)
    return _ROMEO_INTENTS[move]


register_enemy(_ROMEO, _romeo_intent)


# ---------------------------------------------------------------------------
# Bear
# ---------------------------------------------------------------------------

_BEAR = EnemySpec("Bear", hp_min=38, hp_max=42)
_BEAR_HUG_DEXTERITY = 2
_BEAR_INTENTS: dict[str, Intent] = {
    "BearHug": Intent(IntentType.DEBUFF),
    "Lunge": Intent(IntentType.ATTACK_DEFEND, damage=9, block_gain=9),
    "Maul": Intent(IntentType.ATTACK, damage=18),
}


def _bear_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    history = enemy.move_history
    if not history:
        move = "BearHug"
    elif history[-1] == "Lunge":
        move = "Maul"
    else:  # after Bear Hug or Maul
        move = "Lunge"
    history.append(move)
    return _BEAR_INTENTS[move]


def _bear_hug(combat: "Combat", enemy: "EnemyState", intent: Intent, enemy_index: int) -> bool:  # noqa: ARG001
    """Bear Hug: player loses 2 Dexterity (debuff — blocked by Artifact)."""
    from .powers import DebuffKind, apply_debuff

    state = combat._state
    apply_debuff(state, state.player_powers, DebuffKind.DEXTERITY_DOWN, _BEAR_HUG_DEXTERITY)
    return True


register_enemy(_BEAR, _bear_intent)
register_move_hook("Bear", "BearHug", _bear_hug)
