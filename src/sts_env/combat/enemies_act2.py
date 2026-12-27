"""Enemy definitions for Act 2 (The City) hallway fights and elites (ascension 0).

Reference: sts_lightspeed
  - src/combat/MonsterSpecific.cpp  ``Monster::preBattleAction`` (~133),
    ``Monster::takeTurn`` (~337, move effects) and ``Monster::getMoveForRoll``
    (~1880, move selection).
  - src/combat/Monster.cpp  ``attackedUnblockedHelper`` (~339: Plated Armor,
    Flight, Malleable on-hit triggers), ``applyStartOfTurnPowers`` (~19:
    Barricade, Flight reset), ``applyEndOfTurnTriggers`` (~41: Malleable reset,
    Plated Armor block).
  - include/constants/MonsterIds.h  ``monsterHpRange`` (asc 0 column).

Conventions (same as :mod:`enemies`):
  - Pickers append the chosen move name to ``enemy.move_history`` — this mirrors
    C++ ``setMove`` which shifts ``moveHistory``.  ``lastMove``/``lastTwoMoves``
    therefore read ``move_history[-1]`` / ``[-2]``.
  - C++ ``setMove`` calls made *outside* a roll (Byrd grounded, Shelled Parasite
    plated armor broken) are modelled by ``EnemyState.forced_move``: an on-hit
    listener sets it and the engine immediately re-picks the intent; the picker
    consumes it first (no RNG used).
  - Move effects that the generic :class:`Intent` fields cannot express are
    registered with ``engine.register_move_hook`` (keyed by (enemy, move)); they
    run in ``Combat._resolve_enemy_intent`` and return False so the generic
    Intent resolution still runs (Centurion Defend, Mystic Heal/Buff, Chosen Hex,
    Snecko Perplexing Glare, Byrd Fly).

RNG note: like Act 1 we use the single combat RNG for ``aiRng`` rolls, so exact
sequences differ from sts_lightspeed but distributions and max-repeat rules match.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..helpers import roll_d100
from .enemies import EnemySpec, Intent, IntentType, register_enemy
from .engine import register_move_hook

if TYPE_CHECKING:
    from .engine import Combat
    from .rng import RNG
    from .state import CombatState, EnemyState


def _last_move(history: list[str], move: str) -> bool:
    return bool(history) and history[-1] == move


def _last_two_moves(history: list[str], move: str) -> bool:
    return len(history) >= 2 and history[-1] == move and history[-2] == move


def _choose(enemy: "EnemyState", name: str, table: dict[str, Intent]) -> Intent:
    enemy.move_history.append(name)
    return table[name]


def _find_ally(state: "CombatState", name: str, self_index: int) -> "EnemyState | None":
    for i, e in enumerate(state.enemies):
        if i != self_index and e.name == name and e.alive and not e.is_escaping:
            return e
    return None


def _heal_enemy(enemy: "EnemyState", amount: int) -> None:
    """Monster::heal — clamp to max HP (Monster.cpp ~269)."""
    if amount > 0 and enemy.alive:
        enemy.hp = min(enemy.max_hp, enemy.hp + amount)


_STUNNED = Intent(IntentType.STUN)


# ---------------------------------------------------------------------------
# Spheric Guardian
# ---------------------------------------------------------------------------
# HP 20 (fixed).  preBattle: Artifact 3, Barricade, 40 block.
# Fixed script (asc 0): Activate (25 block) → Attack/Debuff (10 dmg + Frail 5)
#   → Slam (10×2) → Harden (15 block + 10 dmg) → Slam → Harden → ...
# Source: MonsterSpecific.cpp ~255 (preBattle), ~1146 (takeTurn), ~2767 (first move).

_SPHERIC_GUARDIAN = EnemySpec("SphericGuardian", hp_min=20, hp_max=20)

_SG_INTENTS: dict[str, Intent] = {
    "Activate":     Intent(IntentType.DEFEND, block_gain=25),
    "AttackDebuff": Intent(IntentType.ATTACK_DEBUFF, damage=10, applies_frail=5),
    "Slam":         Intent(IntentType.ATTACK, damage=10, hits=2),
    "Harden":       Intent(IntentType.ATTACK_DEFEND, damage=10, block_gain=15),
}
_SG_NEXT = {"Activate": "AttackDebuff", "AttackDebuff": "Slam", "Slam": "Harden", "Harden": "Slam"}


def _spheric_guardian_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.artifact = 3
    enemy.powers.barricade = True
    enemy.block += 40


def _spheric_guardian_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    if not enemy.move_history:
        return _choose(enemy, "Activate", _SG_INTENTS)
    return _choose(enemy, _SG_NEXT[enemy.move_history[-1]], _SG_INTENTS)


register_enemy(_SPHERIC_GUARDIAN, _spheric_guardian_intent, _spheric_guardian_pre_battle)


# ---------------------------------------------------------------------------
# Chosen
# ---------------------------------------------------------------------------
# HP 95-99.  asc 0: Poke (5×2) first, Hex second, then
#   if last move was neither Debilitate nor Drain: roll<50 Debilitate else Drain
#   else: roll<40 Zap else Poke.
# Zap 18 | Drain: Weak 3 to player + 3 Strength | Debilitate 10 + Vulnerable 2 |
# Hex: player gains Hex | Poke 5×2.
# Source: MonsterSpecific.cpp ~616 (takeTurn), ~2207 (getMoveForRoll).

_CHOSEN = EnemySpec("Chosen", hp_min=95, hp_max=99)

_CH_INTENTS: dict[str, Intent] = {
    "Zap":        Intent(IntentType.ATTACK, damage=18),
    "Drain":      Intent(IntentType.DEBUFF, applies_weak=3, strength_gain=3),
    "Debilitate": Intent(IntentType.ATTACK_DEBUFF, damage=10, applies_vulnerable=2),
    "Hex":        Intent(IntentType.DEBUFF),
    "Poke":       Intent(IntentType.ATTACK, damage=5, hits=2),
}


def _chosen_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    history = enemy.move_history
    roll = roll_d100(rng)
    if not history:
        chosen = "Poke"
    elif len(history) == 1:          # lastMoveBefore(INVALID)
        chosen = "Hex"
    elif not _last_move(history, "Debilitate") and not _last_move(history, "Drain"):
        chosen = "Debilitate" if roll < 50 else "Drain"
    else:
        chosen = "Zap" if roll < 40 else "Poke"
    return _choose(enemy, chosen, _CH_INTENTS)


def _chosen_hex(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    combat._state.player_powers.hex = True
    return False


register_enemy(_CHOSEN, _chosen_intent)
register_move_hook("Chosen", "Hex", _chosen_hex)


# ---------------------------------------------------------------------------
# Shelled Parasite
# ---------------------------------------------------------------------------
# HP 68-72.  preBattle: Plated Armor 14 + 14 block.
# First move (asc 0): 50/50 Double Strike / Suck.
# Then: roll<20 → Fell unless last move was Fell (then re-roll 20..99);
#       roll<60 (or re-roll<60) → Double Strike unless last two were DS (→ Suck);
#       else Suck unless last two were Suck (→ Double Strike).
# Fell 18 + Frail 2 | Double Strike 6×2 | Suck 10 (heal by unblocked damage).
# When Plated Armor is broken by an attack: setMove(STUNNED); Stunned does
# setMove(FELL) then rollMove → next move rolls with Fell as the last move.
# Source: MonsterSpecific.cpp ~244, ~1052, ~2655; Monster.cpp ~352.

_SHELLED_PARASITE = EnemySpec("ShelledParasite", hp_min=68, hp_max=72)

_SP_INTENTS: dict[str, Intent] = {
    "Fell":         Intent(IntentType.ATTACK_DEBUFF, damage=18, applies_frail=2),
    "DoubleStrike": Intent(IntentType.ATTACK, damage=6, hits=2),
    "Suck":         Intent(IntentType.ATTACK, damage=10, vampire=True),
    "Stunned":      _STUNNED,
}


def _shelled_parasite_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.plated_armor = 14
    enemy.block += 14


def _shelled_parasite_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    if enemy.forced_move:
        name, enemy.forced_move = enemy.forced_move, ""
        return _choose(enemy, name, _SP_INTENTS)

    history = enemy.move_history
    if not history:
        return _choose(enemy, "DoubleStrike" if rng.random() < 0.5 else "Suck", _SP_INTENTS)

    if history[-1] == "Stunned":
        history.append("Fell")       # C++: setMove(FELL); rollMove(bc)

    roll = roll_d100(rng)
    roll2 = 100
    if roll < 20:
        if not _last_move(history, "Fell"):
            return _choose(enemy, "Fell", _SP_INTENTS)
        roll2 = rng.randint(20, 99)
    if roll < 60 or roll2 < 60:
        chosen = "Suck" if _last_two_moves(history, "DoubleStrike") else "DoubleStrike"
    else:
        chosen = "DoubleStrike" if _last_two_moves(history, "Suck") else "Suck"
    return _choose(enemy, chosen, _SP_INTENTS)


register_enemy(_SHELLED_PARASITE, _shelled_parasite_intent, _shelled_parasite_pre_battle)


# ---------------------------------------------------------------------------
# Byrd
# ---------------------------------------------------------------------------
# HP 25-31.  preBattle: Flight 3 (reset to 3 at start of each of its turns while
# flying; attack damage taken halved; -1 per unblocked hit; at 0 → STUNNED).
# First move: 37.5% Caw, else Peck.
# roll<50: Peck unless last two were Peck (→ 40% Swoop / 60% Caw)
# roll<70: Swoop unless last was Swoop (→ 37.5% Caw / 62.5% Peck)
# else:    Caw unless last was Caw (→ 28.57% Swoop / 71.43% Peck)
# Grounded cycle: Stunned → Headbutt (3) → Fly (Flight +3) → roll.
# Peck 1×5 | Swoop 12 | Caw +1 Strength.
# Source: MonsterSpecific.cpp ~230, ~534, ~2087; Monster.cpp ~28, ~362.

_BYRD = EnemySpec("Byrd", hp_min=25, hp_max=31)

_BY_INTENTS: dict[str, Intent] = {
    "Peck":     Intent(IntentType.ATTACK, damage=1, hits=5),
    "Swoop":    Intent(IntentType.ATTACK, damage=12),
    "Caw":      Intent(IntentType.BUFF, strength_gain=1),
    "Stunned":  _STUNNED,
    "Headbutt": Intent(IntentType.ATTACK, damage=3),
    "Fly":      Intent(IntentType.BUFF),
}

BYRD_FLIGHT = 3


def _byrd_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.flight = BYRD_FLIGHT


def _byrd_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    if enemy.forced_move:
        name, enemy.forced_move = enemy.forced_move, ""
        return _choose(enemy, name, _BY_INTENTS)

    history = enemy.move_history
    if history and history[-1] == "Stunned":
        return _choose(enemy, "Headbutt", _BY_INTENTS)
    if history and history[-1] == "Headbutt":
        return _choose(enemy, "Fly", _BY_INTENTS)

    if not history:
        return _choose(enemy, "Caw" if rng.random() < 0.375 else "Peck", _BY_INTENTS)

    roll = roll_d100(rng)
    if roll < 50:
        if _last_two_moves(history, "Peck"):
            chosen = "Swoop" if rng.random() < 0.4 else "Caw"
        else:
            chosen = "Peck"
    elif roll < 70:
        if _last_move(history, "Swoop"):
            chosen = "Caw" if rng.random() < 0.375 else "Peck"
        else:
            chosen = "Swoop"
    else:
        if _last_move(history, "Caw"):
            chosen = "Swoop" if rng.random() < 0.2857 else "Peck"
        else:
            chosen = "Caw"
    return _choose(enemy, chosen, _BY_INTENTS)


def _byrd_fly(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    enemy.powers.flight += BYRD_FLIGHT
    return False


register_enemy(_BYRD, _byrd_intent, _byrd_pre_battle)
register_move_hook("Byrd", "Fly", _byrd_fly)


# ---------------------------------------------------------------------------
# Centurion (+ Mystic)
# ---------------------------------------------------------------------------
# HP 76-80.  roll>=65 and not last-two Defend and not last-two Fury → Defend if
# Mystic alive else Fury; elif not last-two Slash → Slash; else Defend/Fury.
# Slash 12 | Fury 6×3 | Defend: Mystic gains 15 block (only if it is alive).
# Source: MonsterSpecific.cpp ~564 (takeTurn), ~2148 (getMoveForRoll).

_CENTURION = EnemySpec("Centurion", hp_min=76, hp_max=80)

_CE_INTENTS: dict[str, Intent] = {
    "Slash":  Intent(IntentType.ATTACK, damage=12),
    "Fury":   Intent(IntentType.ATTACK, damage=6, hits=3),
    "Defend": Intent(IntentType.DEFEND),
}
_CENTURION_DEFEND_BLOCK = 15


def _centurion_picker(
    enemy: "EnemyState", rng: "RNG", turn: int, state: "CombatState", enemy_index: int,  # noqa: ARG001
) -> Intent:
    history = enemy.move_history
    mystic_alive = _find_ally(state, "Mystic", enemy_index) is not None
    protect = "Defend" if mystic_alive else "Fury"
    roll = roll_d100(rng)
    if roll >= 65 and not _last_two_moves(history, "Defend") and not _last_two_moves(history, "Fury"):
        chosen = protect
    elif not _last_two_moves(history, "Slash"):
        chosen = "Slash"
    else:
        chosen = protect
    return _choose(enemy, chosen, _CE_INTENTS)


def _centurion_defend(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    mystic = _find_ally(combat._state, "Mystic", idx)
    if mystic is not None:
        mystic.block += _CENTURION_DEFEND_BLOCK
    return False


register_enemy(_CENTURION, context_picker=_centurion_picker)
register_move_hook("Centurion", "Defend", _centurion_defend)


# ---------------------------------------------------------------------------
# Mystic (Healer)
# ---------------------------------------------------------------------------
# HP 48-56.  If self or (alive) Centurion is missing >= 16 HP → Heal;
# elif roll>=40 and not last-two Attack/Debuff → Attack/Debuff;
# elif not last-two Buff → Buff; else Attack/Debuff.
# Heal: self and Centurion +16 HP | Buff: self and Centurion +2 Strength |
# Attack/Debuff: 8 dmg + Frail 2.
# Source: MonsterSpecific.cpp ~583 (takeTurn), ~2180 (getMoveForRoll).

_MYSTIC = EnemySpec("Mystic", hp_min=48, hp_max=56)

_MY_INTENTS: dict[str, Intent] = {
    "Heal":         Intent(IntentType.BUFF),
    "Buff":         Intent(IntentType.BUFF, strength_gain=2),
    "AttackDebuff": Intent(IntentType.ATTACK_DEBUFF, damage=8, applies_frail=2),
}
_MYSTIC_HEAL = 16
_MYSTIC_HEAL_NEED = 16
_MYSTIC_STR = 2


def _mystic_picker(
    enemy: "EnemyState", rng: "RNG", turn: int, state: "CombatState", enemy_index: int,  # noqa: ARG001
) -> Intent:
    history = enemy.move_history
    knight = _find_ally(state, "Centurion", enemy_index)
    roll = roll_d100(rng)
    if enemy.max_hp - enemy.hp >= _MYSTIC_HEAL_NEED or (
        knight is not None and knight.max_hp - knight.hp >= _MYSTIC_HEAL_NEED
    ):
        chosen = "Heal"
    elif roll >= 40 and not _last_two_moves(history, "AttackDebuff"):
        chosen = "AttackDebuff"
    elif not _last_two_moves(history, "Buff"):
        chosen = "Buff"
    else:
        chosen = "AttackDebuff"
    return _choose(enemy, chosen, _MY_INTENTS)


def _mystic_heal(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    knight = _find_ally(combat._state, "Centurion", idx)
    if knight is not None:
        _heal_enemy(knight, _MYSTIC_HEAL)
    _heal_enemy(enemy, _MYSTIC_HEAL)
    return False


def _mystic_buff(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    knight = _find_ally(combat._state, "Centurion", idx)
    if knight is not None:
        knight.powers.strength += _MYSTIC_STR   # own +2 via Intent.strength_gain
    return False


register_enemy(_MYSTIC, context_picker=_mystic_picker)
register_move_hook("Mystic", "Heal", _mystic_heal)
register_move_hook("Mystic", "Buff", _mystic_buff)


# ---------------------------------------------------------------------------
# Snake Plant
# ---------------------------------------------------------------------------
# HP 75-79.  preBattle: Malleable 3.
# roll<65: Chomp unless last two were Chomp (→ Spores);
# else: Spores unless last was Spores (→ Chomp).
# Chomp 7×3 | Enfeebling Spores: Frail 2 + Weak 2.
# Source: MonsterSpecific.cpp ~250, ~1111, ~2715.

_SNAKE_PLANT = EnemySpec("SnakePlant", hp_min=75, hp_max=79)

_SPL_INTENTS: dict[str, Intent] = {
    "Chomp":  Intent(IntentType.ATTACK, damage=7, hits=3),
    "Spores": Intent(IntentType.DEBUFF, applies_frail=2, applies_weak=2),
}
MALLEABLE_BASE = 3


def _snake_plant_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.malleable = MALLEABLE_BASE


def _snake_plant_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    history = enemy.move_history
    roll = roll_d100(rng)
    if roll < 65:
        chosen = "Spores" if _last_two_moves(history, "Chomp") else "Chomp"
    else:
        chosen = "Chomp" if _last_move(history, "Spores") else "Spores"
    return _choose(enemy, chosen, _SPL_INTENTS)


register_enemy(_SNAKE_PLANT, _snake_plant_intent, _snake_plant_pre_battle)


# ---------------------------------------------------------------------------
# Snecko
# ---------------------------------------------------------------------------
# HP 114-120.  First move Perplexing Glare (player Confused); then
# roll<40 or last two were Bite → Tail Whip, else Bite.
# Bite 15 | Tail Whip 8 + Vulnerable 2.
# Source: MonsterSpecific.cpp ~1125, ~2751.

_SNECKO = EnemySpec("Snecko", hp_min=114, hp_max=120)

_SN_INTENTS: dict[str, Intent] = {
    "PerplexingGlare": Intent(IntentType.DEBUFF),
    "Bite":            Intent(IntentType.ATTACK, damage=15),
    "TailWhip":        Intent(IntentType.ATTACK_DEBUFF, damage=8, applies_vulnerable=2),
}


def _snecko_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    history = enemy.move_history
    if not history:
        return _choose(enemy, "PerplexingGlare", _SN_INTENTS)
    roll = roll_d100(rng)
    chosen = "TailWhip" if roll < 40 or _last_two_moves(history, "Bite") else "Bite"
    return _choose(enemy, chosen, _SN_INTENTS)


def _snecko_glare(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    combat._state.player_powers.confused = True
    return False


register_enemy(_SNECKO, _snecko_intent)
register_move_hook("Snecko", "PerplexingGlare", _snecko_glare)


# ---------------------------------------------------------------------------
# Taskmaster (Slavers elite)
# ---------------------------------------------------------------------------
# HP 54-60.  Always Scouring Whip: 7 dmg + 1 Wound to discard (asc 0).
# Source: MonsterSpecific.cpp ~116 (HP), ~1214 (takeTurn), ~2839.

_TASKMASTER = EnemySpec("Taskmaster", hp_min=54, hp_max=60)

_TM_WHIP = Intent(IntentType.ATTACK_DEBUFF, damage=7, status_card_id="Wound", status_card_count=1)


def _taskmaster_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    enemy.move_history.append("ScouringWhip")
    return _TM_WHIP


register_enemy(_TASKMASTER, _taskmaster_intent)


# ---------------------------------------------------------------------------
# Book of Stabbing (elite)
# ---------------------------------------------------------------------------
# HP 160-164.  preBattle: Painful Stabs; stab count (misc) = 1.
# roll<15: Single Stab unless last move was Single Stab (→ ++count, Multi Stab);
# elif last two were Multi Stab → Single Stab; else ++count, Multi Stab.
# Multi Stab 6×count | Single Stab 21.  Every unblocked hit adds a Wound to discard.
# Source: MonsterSpecific.cpp ~179, ~459, ~2256; Player.cpp ~250 (Painful Stabs).

_BOOK_OF_STABBING = EnemySpec("BookOfStabbing", hp_min=160, hp_max=164)

_BOOK_SINGLE = Intent(IntentType.ATTACK, damage=21)
_BOOK_MULTI_DMG = 6


def _book_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.painful_stabs = True
    enemy.misc = 1


def _book_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    history = enemy.move_history
    roll = roll_d100(rng)
    if roll < 15:
        multi = _last_move(history, "SingleStab")
    else:
        multi = not _last_two_moves(history, "MultiStab")
    if multi:
        enemy.misc += 1
        history.append("MultiStab")
        return Intent(IntentType.ATTACK, damage=_BOOK_MULTI_DMG, hits=enemy.misc)
    history.append("SingleStab")
    return _BOOK_SINGLE


register_enemy(_BOOK_OF_STABBING, _book_intent, _book_pre_battle)
