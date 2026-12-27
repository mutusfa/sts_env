"""Act 2 summoner enemies: Gremlin Leader (elite) and the bosses Bronze Automaton
(+ Bronze Orbs), The Collector (+ Torch Heads) and The Champ.

Reference (ascension 0): sts_lightspeed
  - src/combat/MonsterSpecific.cpp  — getMoveForRoll (move AI), takeTurn
    (move effects), preBattleAction, spawnBronzeOrbs, stasisAction
  - src/combat/Actions.cpp          — SummonGremlins, SpawnTorchHeads
  - src/combat/Monster.cpp          — die (minion leader victory, Stasis
    return), applyEndOfTurnTriggers (Metallicize), removeDebuffs
  - include/constants/MonsterIds.h  — HP ranges

Effects that Intent fields cannot express (summons, ally buffs, Stasis,
Metallicize gain, Anger's debuff removal) are implemented as move hooks
registered with ``engine.register_move_hook`` and keyed by
``(enemy_name, move_name)``; ``move_name`` is the entry the picker appended to
``enemy.move_history``.  Hooks return True when they fully handle the move and
False to let the generic Intent resolution (damage/block/strength/debuffs)
run afterwards.

RNG note: as elsewhere in this package a single combat RNG replaces C++'s
aiRng / monsterHpRng / cardRandomRng, so sequences differ from sts_lightspeed
for the same seed while distributions and constraints match.  A d100 roll is
consumed wherever C++ calls rollMove / noOpRollMove.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..helpers import roll_d100
from .enemies import EnemySpec, Intent, IntentType, register_enemy
from .engine import register_move_hook
from .events import Event, listener
from .listeners_enemies import ENEMY_SUBSCRIPTIONS

if TYPE_CHECKING:
    from .engine import Combat
    from .rng import RNG
    from .state import CombatState, EnemyState


def _last_move(history: list[str], move: str) -> bool:
    return bool(history) and history[-1] == move


def _last_move_before(history: list[str], move: str) -> bool:
    return len(history) >= 2 and history[-2] == move


def _last_two_moves(history: list[str], move: str) -> bool:
    return len(history) >= 2 and history[-1] == move and history[-2] == move


def _alive_count(state: "CombatState") -> int:
    """C++ ``monsters.monstersAlive``: enemies neither dead nor escaped."""
    return sum(
        1 for e in state.enemies
        if e.name != "Empty" and e.alive and not e.is_escaping
    )


# Gremlin pool used by both the Gremlin Leader encounter and Rally.
# Source: MonsterGroup.cpp MonsterGroup::getGremlin (rng.random(7)).
GREMLIN_POOL: tuple[str, ...] = (
    "MadGremlin", "MadGremlin",
    "SneakyGremlin", "SneakyGremlin",
    "FatGremlin", "FatGremlin",
    "ShieldGremlin",
    "GremlinWizard",
)


def pick_gremlin(rng: "RNG") -> str:
    return GREMLIN_POOL[rng.randint(0, len(GREMLIN_POOL) - 1)]


# ---------------------------------------------------------------------------
# Gremlin Leader (Elite)
# ---------------------------------------------------------------------------
# HP 140-148.  Lives in slot 3; minions occupy slots 0-2.  MINION_LEADER.
# Moves (asc 0):
#   Rally     — summon 2 gremlins into open slots (search order 1, 2, 0)
#   Encourage — every non-dying minion in slots 0-2: +3 Strength, +6 Block;
#               the leader itself: +3 Strength
#   Stab      — 6 x 3
# Move AI depends on the number of alive gremlins in slots 0-2.
# Source: MonsterSpecific.cpp getMoveForRoll GREMLIN_LEADER (~2332),
#         takeTurn GREMLIN_LEADER_* (~712), Actions.cpp SummonGremlins.

_GREMLIN_LEADER = EnemySpec("GremlinLeader", hp_min=140, hp_max=148)

_GL_RALLY = Intent(IntentType.BUFF)
_GL_ENCOURAGE = Intent(IntentType.BUFF, strength_gain=3)
_GL_STAB = Intent(IntentType.ATTACK, damage=6, hits=3)
_GL_INTENTS = {"Rally": _GL_RALLY, "Encourage": _GL_ENCOURAGE, "Stab": _GL_STAB}

_GL_ENCOURAGE_MINION_BLOCK = 6
_GL_ENCOURAGE_STRENGTH = 3


def _alive_gremlin_count(state: "CombatState") -> int:
    """Source: MonsterSpecific.cpp Monster::getAliveGremlinCount (slots 0-2, !isDying)."""
    return sum(1 for e in state.enemies[:3] if e.hp > 0)


def _gremlin_leader_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.minion_leader = True


def _gremlin_leader_picker(
    enemy: "EnemyState", rng: "RNG", turn: int, state: "CombatState", enemy_index: int,  # noqa: ARG001
) -> Intent:
    h = enemy.move_history
    roll = roll_d100(rng)
    alive = _alive_gremlin_count(state)

    if alive == 0:
        if roll < 75:
            chosen = "Stab" if _last_move(h, "Rally") else "Rally"
        elif _last_move(h, "Stab"):
            chosen = "Rally"
        else:
            chosen = "Stab"
    elif alive == 1:
        if roll < 50:
            if _last_move(h, "Rally"):
                chosen = "Encourage" if rng.randint(50, 99) < 80 else "Stab"
            else:
                chosen = "Rally"
        elif roll < 80:
            chosen = "Stab" if _last_move(h, "Encourage") else "Encourage"
        elif _last_move(h, "Stab"):
            chosen = "Rally" if rng.randint(0, 80) < 50 else "Encourage"
        else:
            chosen = "Stab"
    else:
        if roll < 66:
            chosen = "Stab" if _last_move(h, "Encourage") else "Encourage"
        elif _last_move(h, "Stab"):
            chosen = "Encourage"
        else:
            chosen = "Stab"

    h.append(chosen)
    return _GL_INTENTS[chosen]


def _gremlin_leader_rally(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    state = combat._state
    open_slots = [s for s in (1, 2) if state.enemies[s].hp <= 0]
    if len(open_slots) < 2 and state.enemies[0].hp <= 0:
        open_slots.append(0)
    for slot in open_slots[:2]:
        combat._summon_enemy(pick_gremlin(state.rng), slot, minion=True)
    return True


def _gremlin_leader_encourage(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    state = combat._state
    state.rng.randint(0, 2)  # C++ aiRng.random(0, 2) for the in-game quote
    for minion in state.enemies[:3]:
        if minion.hp > 0:
            minion.powers.strength += _GL_ENCOURAGE_STRENGTH
            minion.block += _GL_ENCOURAGE_MINION_BLOCK
    return False  # generic resolution applies the leader's own +3 Strength


register_enemy(
    _GREMLIN_LEADER,
    pre_battle=_gremlin_leader_pre_battle,
    context_picker=_gremlin_leader_picker,
)
register_move_hook("GremlinLeader", "Rally", _gremlin_leader_rally)
register_move_hook("GremlinLeader", "Encourage", _gremlin_leader_encourage)


# ---------------------------------------------------------------------------
# Bronze Automaton (Boss)
# ---------------------------------------------------------------------------
# HP 300.  Pre-battle: Artifact 3, MINION_LEADER.  Lives in slot 1.
# Fixed script (setMove), asc 0:
#   SpawnOrbs → Flail → Boost → Flail → Boost → HyperBeam → Stunned → Flail → …
#   Flail 7x2; Boost +3 Strength, +9 Block; Hyper Beam 45; Stunned does nothing.
#   Boost alternates its follow-up (misc = "last Boost led to Flail").
# Source: MonsterSpecific.cpp takeTurn BRONZE_AUTOMATON_* (~473),
#         preBattleAction (~219), spawnBronzeOrbs (~3395).

_BRONZE_AUTOMATON = EnemySpec("BronzeAutomaton", hp_min=300, hp_max=300)

_BA_INTENTS = {
    "SpawnOrbs": Intent(IntentType.BUFF),
    "Flail":     Intent(IntentType.ATTACK, damage=7, hits=2),
    "Boost":     Intent(IntentType.DEFEND, block_gain=9, strength_gain=3),
    "HyperBeam": Intent(IntentType.ATTACK, damage=45, hits=1),
    "Stunned":   Intent(IntentType.BUFF),
}


def _bronze_automaton_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.artifact = 3
    enemy.powers.minion_leader = True


def _bronze_automaton_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    roll_d100(rng)  # rollMove / noOpRollMove consume an aiRng value
    h = enemy.move_history
    if not h:
        chosen = "SpawnOrbs"
    else:
        last = h[-1]
        if last in ("SpawnOrbs", "Stunned"):
            chosen = "Flail"
        elif last == "Flail":
            chosen = "Boost"
        elif last == "Boost":
            if enemy.misc:  # lastBoostWasFlail
                chosen = "HyperBeam"
                enemy.misc = 0
            else:
                chosen = "Flail"
                enemy.misc = 1
        else:  # HyperBeam (asc 19 would go to Boost)
            chosen = "Stunned"
    h.append(chosen)
    return _BA_INTENTS[chosen]


def _bronze_automaton_spawn_orbs(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    combat._summon_enemy("BronzeOrb", 0, minion=True)
    combat._summon_enemy("BronzeOrb", 2, minion=True)
    return True


register_enemy(_BRONZE_AUTOMATON, _bronze_automaton_intent, _bronze_automaton_pre_battle)
register_move_hook("BronzeAutomaton", "SpawnOrbs", _bronze_automaton_spawn_orbs)


# ---------------------------------------------------------------------------
# Bronze Orb (minion)
# ---------------------------------------------------------------------------
# HP 52-58.  misc = "has used Stasis".
#   roll >= 25 and Stasis unused          → Stasis
#   roll >= 70 and not 2x Support Beam    → Support Beam (Automaton +12 Block)
#   not 2x Beam                           → Beam (8)
#   else                                  → Support Beam
# Stasis: take a card from the draw pile (discard pile if draw is empty) —
# highest present rarity tier Rare > Uncommon > Common, uniformly among that
# tier; uniformly among all cards if none of those tiers is present.  The card
# leaves combat and returns to hand (discard if hand full) when the orb dies.
# Source: MonsterSpecific.cpp getMoveForRoll BRONZE_ORB (~2067), takeTurn
#         BRONZE_ORB_* (~515), stasisHelper / stasisAction / returnStasisCard.

_BRONZE_ORB = EnemySpec("BronzeOrb", hp_min=52, hp_max=58)

_BO_SUPPORT_BLOCK = 12
_BO_INTENTS = {
    "Beam":        Intent(IntentType.ATTACK, damage=8, hits=1),
    "SupportBeam": Intent(IntentType.DEFEND, ally_block_gain=_BO_SUPPORT_BLOCK),
    "Stasis":      Intent(IntentType.DEBUFF),
}


def _bronze_orb_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    h = enemy.move_history
    roll = roll_d100(rng)
    if not enemy.misc and roll >= 25:
        chosen = "Stasis"
    elif roll >= 70 and not _last_two_moves(h, "SupportBeam"):
        chosen = "SupportBeam"
    elif not _last_two_moves(h, "Beam"):
        chosen = "Beam"
    else:
        chosen = "SupportBeam"
    h.append(chosen)
    return _BO_INTENTS[chosen]


def select_stasis_index(cards: list, rng: "RNG") -> int:
    """Index of the card Stasis removes from *cards* (non-empty).

    Source: MonsterSpecific.cpp stasisHelper.  C++ stable-sorts the target-tier
    candidates by card id before a uniform pick; the sort only changes which
    RNG value maps to which card, so a uniform pick in pile order is
    distributionally identical.
    """
    from .cards import Rarity

    for tier in (Rarity.RARE, Rarity.UNCOMMON, Rarity.COMMON):
        candidates = [i for i, c in enumerate(cards) if c.spec.rarity == tier]
        if candidates:
            return candidates[rng.randint(0, len(candidates) - 1)]
    return rng.randint(0, len(cards) - 1)


def _bronze_orb_stasis(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    state = combat._state
    piles = state.piles
    pile = piles.draw if piles.draw else piles.discard
    if pile:
        card = pile.pop(select_stasis_index(pile, state.rng))
        enemy.stasis_card = card
    enemy.misc = 1  # haveUsedStasis (set even when both piles were empty)
    return True


def _bronze_orb_support_beam(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    # C++ adds block to monsters.arr[1] (the Automaton's fixed slot).
    for e in combat._state.enemies:
        if e.name == "BronzeAutomaton" and e.alive:
            e.block += _BO_SUPPORT_BLOCK
            break
    return True


register_enemy(_BRONZE_ORB, _bronze_orb_intent)
register_move_hook("BronzeOrb", "Stasis", _bronze_orb_stasis)
register_move_hook("BronzeOrb", "SupportBeam", _bronze_orb_support_beam)


# ---------------------------------------------------------------------------
# The Collector (Boss) + Torch Head (minion)
# ---------------------------------------------------------------------------
# Collector HP 282, MINION_LEADER, lives in slot 2.
#   first turn                    → Spawn
#   monster turn number == 3      → Mega Debuff (Weak 3, Vulnerable 3, Frail 3)
#   roll <= 25 and canSpawn       → Spawn   (canSpawn: alive < 3, last != Spawn)
#   roll <= 70 and not 2x Fireball→ Fireball (18)
#   last == Buff                  → Fireball
#   else                          → Buff (alive Torch Heads in slots 0-1 +3 Str;
#                                         self +3 Str, +15 Block)
# Spawn fills (3 - alive) Torch Heads: slots [1 if slot 1 dying else 0, 0].
# Torch Head: HP 38-40, always Tackle (7).
# Source: MonsterSpecific.cpp getMoveForRoll THE_COLLECTOR (~2900), takeTurn
#         THE_COLLECTOR_* / TORCH_HEAD_TACKLE (~1290), Actions.cpp
#         SpawnTorchHeads.

_COLLECTOR = EnemySpec("TheCollector", hp_min=282, hp_max=282)
_TORCH_HEAD = EnemySpec("TorchHead", hp_min=38, hp_max=40)

_COLLECTOR_BUFF_STRENGTH = 3
_TC_INTENTS = {
    "Spawn":      Intent(IntentType.BUFF),
    "Fireball":   Intent(IntentType.ATTACK, damage=18, hits=1),
    "Buff":       Intent(IntentType.DEFEND, block_gain=15, strength_gain=_COLLECTOR_BUFF_STRENGTH),
    "MegaDebuff": Intent(IntentType.DEBUFF, applies_weak=3, applies_vulnerable=3, applies_frail=3),
}
_TH_TACKLE = Intent(IntentType.ATTACK, damage=7, hits=1)


def _collector_pre_battle(enemy: "EnemyState", state: "CombatState") -> None:  # noqa: ARG001
    enemy.powers.minion_leader = True


def _collector_picker(
    enemy: "EnemyState", rng: "RNG", turn: int, state: "CombatState", enemy_index: int,  # noqa: ARG001
) -> Intent:
    h = enemy.move_history
    roll = roll_d100(rng)
    if not h:
        chosen = "Spawn"
    elif turn == 3:  # bc.getMonsterTurnNumber() == 3 → used on the 4th turn
        chosen = "MegaDebuff"
    else:
        can_spawn = _alive_count(state) < 3 and not _last_move(h, "Spawn")
        if roll <= 25 and can_spawn:
            chosen = "Spawn"
        elif roll <= 70 and not _last_two_moves(h, "Fireball"):
            chosen = "Fireball"
        elif _last_move(h, "Buff"):
            chosen = "Fireball"
        else:
            chosen = "Buff"
    h.append(chosen)
    return _TC_INTENTS[chosen]


def _collector_spawn(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    state = combat._state
    spawn_count = 3 - _alive_count(state)
    slots = (1 if state.enemies[1].hp <= 0 else 0, 0)
    for i in range(max(0, min(spawn_count, 2))):
        combat._summon_enemy("TorchHead", slots[i], minion=True)
    return True


def _collector_buff(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    for torch in combat._state.enemies[:2]:
        if torch.hp > 0:
            torch.powers.strength += _COLLECTOR_BUFF_STRENGTH
    return False  # generic: self +3 Strength, +15 Block


def _torch_head_intent(enemy: "EnemyState", rng: "RNG", turn: int) -> Intent:  # noqa: ARG001
    enemy.move_history.append("Tackle")
    return _TH_TACKLE


register_enemy(_COLLECTOR, pre_battle=_collector_pre_battle, context_picker=_collector_picker)
register_enemy(_TORCH_HEAD, _torch_head_intent)
register_move_hook("TheCollector", "Spawn", _collector_spawn)
register_move_hook("TheCollector", "Buff", _collector_buff)


# ---------------------------------------------------------------------------
# The Champ (Boss)
# ---------------------------------------------------------------------------
# HP 420.  misc bits: 0x3 = Defensive Stance uses (max 2), 0x4 = phase 2.
# Phase 1:
#   hp < max_hp/2                         → Anger (enter phase 2)
#   (monster turn number + 1) % 4 == 0    → Taunt (Weak 2, Vulnerable 2)
# Phase 2:
#   last != Execute and before-last != Execute → Execute (10 x 2)
# Then (both phases):
#   roll <= 15, last != Def. Stance, uses < 2 → Defensive Stance (+15 Block,
#                                                 +5 Metallicize)
#   roll <= 30, last not Gloat/Def. Stance    → Gloat (+3 Strength)
#   roll <= 55, last != Face Slap             → Face Slap (12, Frail 2, Vuln 2)
#   last != Heavy Slash                       → Heavy Slash (16)
#   else                                      → Face Slap
# Anger: remove debuffs (negative Strength, Weak, Vulnerable, …), +6 Strength.
# Metallicize: gain block at end of the Champ's turn.
# Source: MonsterSpecific.cpp getMoveForRoll THE_CHAMP (~2844), takeTurn
#         THE_CHAMP_* (~1231); Monster.cpp removeDebuffs, applyEndOfTurnTriggers.

_CHAMP = EnemySpec("Champ", hp_min=420, hp_max=420)

_CHAMP_METALLICIZE = 5
_CH_INTENTS = {
    "HeavySlash":       Intent(IntentType.ATTACK, damage=16, hits=1),
    "DefensiveStance":  Intent(IntentType.DEFEND, block_gain=15),
    "Execute":          Intent(IntentType.ATTACK, damage=10, hits=2),
    "FaceSlap":         Intent(IntentType.ATTACK_DEBUFF, damage=12, hits=1,
                               applies_frail=2, applies_vulnerable=2),
    "Gloat":            Intent(IntentType.BUFF, strength_gain=3),
    "Taunt":            Intent(IntentType.DEBUFF, applies_weak=2, applies_vulnerable=2),
    "Anger":            Intent(IntentType.BUFF, strength_gain=6),
}
_CHAMP_PHASE2 = 0x4
_CHAMP_STANCE_MASK = 0x3


def _champ_picker(
    enemy: "EnemyState", rng: "RNG", turn: int, state: "CombatState", enemy_index: int,  # noqa: ARG001
) -> Intent:
    h = enemy.move_history
    roll = roll_d100(rng)
    chosen: str | None = None

    if enemy.misc & _CHAMP_PHASE2:
        if not _last_move(h, "Execute") and not _last_move_before(h, "Execute"):
            chosen = "Execute"
    elif enemy.hp < enemy.max_hp // 2:
        enemy.misc |= _CHAMP_PHASE2
        chosen = "Anger"
    elif (turn + 1) % 4 == 0:
        chosen = "Taunt"

    if chosen is None:
        stance_uses = enemy.misc & _CHAMP_STANCE_MASK
        if roll <= 15 and not _last_move(h, "DefensiveStance") and stance_uses < 2:
            enemy.misc += 1
            chosen = "DefensiveStance"
        elif roll <= 30 and not _last_move(h, "Gloat") and not _last_move(h, "DefensiveStance"):
            chosen = "Gloat"
        elif roll <= 55 and not _last_move(h, "FaceSlap"):
            chosen = "FaceSlap"
        elif not _last_move(h, "HeavySlash"):
            chosen = "HeavySlash"
        else:
            chosen = "FaceSlap"

    h.append(chosen)
    return _CH_INTENTS[chosen]


def _champ_defensive_stance(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    enemy.powers.enemy_metallicize += _CHAMP_METALLICIZE
    return False  # generic: +15 Block


def _champ_anger(combat: "Combat", enemy: "EnemyState", intent: Intent, idx: int) -> bool:  # noqa: ARG001
    """Monster::removeDebuffs, then generic resolution adds +6 Strength."""
    p = enemy.powers
    p.strength_loss_this_turn = 0  # remove Shackled: the strength is NOT given back
    if p.strength < 0:
        p.strength = 0
    p.vulnerable = 0
    p.weak = 0
    if hasattr(p, "poison"):
        p.poison = 0
    return False


@listener(Event.TURN_END, "champ_metallicize", subscriptions=[(ENEMY_SUBSCRIPTIONS, "Champ")])
def _champ_metallicize(state: "CombatState", owner, payload: dict) -> None:  # noqa: ARG001
    """Enemy Metallicize: block at end of the enemy's turn (Monster.cpp
    applyEndOfTurnTriggers).  Name-subscribed for the Champ only so the
    sleeping-Lagavulin use of ``enemy_metallicize`` is untouched."""
    if not isinstance(owner, int):
        return
    enemy = state.enemies[owner]
    if enemy.alive and enemy.powers.enemy_metallicize > 0:
        enemy.block += enemy.powers.enemy_metallicize


register_enemy(_CHAMP, context_picker=_champ_picker)
register_move_hook("Champ", "DefensiveStance", _champ_defensive_stance)
register_move_hook("Champ", "Anger", _champ_anger)
