"""Triggered enemy mechanics for Act 2 (The City) hallway enemies and elites.

Handlers are subscribed by enemy name through ``ENEMY_SUBSCRIPTIONS`` (shared
with :mod:`listeners_enemies`); ``Combat.__init__`` wires CARD_PLAYED to the
player and every other event to the enemy's index.

Enemy HP_LOSS is only emitted by :func:`powers.attack_enemy` (attack damage
that got through block), which matches C++ ``Monster::attackedUnblockedHelper``
(Monster.cpp ~339) — the hook for Plated Armor, Flight and Malleable.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .events import Event, listener
from .listeners_enemies import ENEMY_SUBSCRIPTIONS

if TYPE_CHECKING:
    from .events import Owner
    from .state import CombatState


def _unblocked(state: "CombatState", owner: "Owner", payload: dict) -> int:
    if not isinstance(owner, int):
        return 0
    enemy = state.enemies[owner]
    return payload.get("hp_before", enemy.hp) - enemy.hp


# ---------------------------------------------------------------------------
# Plated Armor (enemy) — Shelled Parasite
# ---------------------------------------------------------------------------
# Monster.cpp ~352: on an unblocked attack hit, decrement Plated Armor; Shelled
# Parasite is stunned (setMove(SHELLED_PARASITE_STUNNED)) when it reaches 0.
# Monster.cpp ~51: at end of the monster turn gain block equal to Plated Armor.

@listener(Event.HP_LOSS, "enemy_plated_armor_hit", subscriptions=[(ENEMY_SUBSCRIPTIONS, "ShelledParasite")])
def _enemy_plated_armor_hit(state: "CombatState", owner: "Owner", payload: dict) -> None:
    if _unblocked(state, owner, payload) <= 0:
        return
    enemy = state.enemies[owner]
    if enemy.powers.plated_armor <= 0:
        return
    enemy.powers.plated_armor -= 1
    if enemy.powers.plated_armor == 0 and enemy.alive and enemy.name == "ShelledParasite":
        enemy.forced_move = "Stunned"


@listener(Event.TURN_END, "enemy_plated_armor_eot", subscriptions=[(ENEMY_SUBSCRIPTIONS, "ShelledParasite")])
def _enemy_plated_armor_eot(state: "CombatState", owner: "Owner", payload: dict) -> None:
    if not isinstance(owner, int):
        return
    enemy = state.enemies[owner]
    if enemy.alive and enemy.powers.plated_armor > 0:
        enemy.block += enemy.powers.plated_armor


# ---------------------------------------------------------------------------
# Flight — Byrd
# ---------------------------------------------------------------------------
# Damage halving lives in powers.calc_damage.  Monster.cpp ~362: each unblocked
# hit with damage > 0 removes one stack; at 1 → 0 the Byrd is grounded
# (setMove(BYRD_STUNNED)).  Monster.cpp ~28: while it still has Flight, the
# stacks are reset to 3 at the start of its turn.

@listener(Event.HP_LOSS, "byrd_flight_hit", subscriptions=[(ENEMY_SUBSCRIPTIONS, "Byrd")])
def _byrd_flight_hit(state: "CombatState", owner: "Owner", payload: dict) -> None:
    if _unblocked(state, owner, payload) <= 0:
        return
    enemy = state.enemies[owner]
    if enemy.powers.flight <= 0:
        return
    enemy.powers.flight -= 1
    if enemy.powers.flight == 0 and enemy.alive:
        enemy.forced_move = "Stunned"


@listener(Event.TURN_START, "byrd_flight_reset", subscriptions=[(ENEMY_SUBSCRIPTIONS, "Byrd")])
def _byrd_flight_reset(state: "CombatState", owner: "Owner", payload: dict) -> None:
    from .enemies_act2 import BYRD_FLIGHT

    if not isinstance(owner, int):
        return
    enemy = state.enemies[owner]
    if enemy.powers.flight > 0:
        enemy.powers.flight = BYRD_FLIGHT


# ---------------------------------------------------------------------------
# Malleable — Snake Plant
# ---------------------------------------------------------------------------
# Monster.cpp ~369: on an unblocked hit queue MonsterGainBlock(malleable)
# (addToBot — after the remaining hits already queued by the same card) and
# increase Malleable by 1.  Monster.cpp ~47: reset to 3 at end of monster turn.
# The block is deferred with a ThunkFrame, which the engine drains after the
# card / potion finishes resolving.

@listener(Event.HP_LOSS, "malleable_hit", subscriptions=[(ENEMY_SUBSCRIPTIONS, "SnakePlant")])
def _malleable_hit(state: "CombatState", owner: "Owner", payload: dict) -> None:
    from .pending import ThunkFrame

    if _unblocked(state, owner, payload) <= 0:
        return
    enemy = state.enemies[owner]
    amount = enemy.powers.malleable
    if amount <= 0:
        return
    enemy.powers.malleable = amount + 1
    idx = owner

    def _gain(s: "CombatState") -> None:
        e = s.enemies[idx]
        if e.alive:
            e.block += amount

    # Insert below any frames already on the stack so it resolves after the
    # current card's queued effects (LIFO stack ⇒ index 0 runs last).
    state.pending_stack.insert(0, ThunkFrame(run=_gain, label="malleable-block"))


@listener(Event.TURN_END, "malleable_reset", subscriptions=[(ENEMY_SUBSCRIPTIONS, "SnakePlant")])
def _malleable_reset(state: "CombatState", owner: "Owner", payload: dict) -> None:
    from .enemies_act2 import MALLEABLE_BASE
    from .engine import _drain_stack

    if not isinstance(owner, int):
        return
    _drain_stack(state)  # flush block queued during this enemy turn (e.g. Thorns)
    enemy = state.enemies[owner]
    if enemy.powers.malleable > 0:
        enemy.powers.malleable = MALLEABLE_BASE


# ---------------------------------------------------------------------------
# Hex — Chosen
# ---------------------------------------------------------------------------
# BattleContext.cpp ~1767/1846/1909: whenever the player uses a non-Attack card
# while Hexed, MakeTempCardInDrawPile(DAZED, 1, shuffleInto=true).

@listener(Event.CARD_PLAYED, "chosen_hex", subscriptions=[(ENEMY_SUBSCRIPTIONS, "Chosen")])
def _chosen_hex(state: "CombatState", owner: "Owner", payload: dict) -> None:
    from .card import Card
    from .cards import CardType

    if not state.player_powers.hex:
        return
    card = payload.get("card")
    if card is None or card.spec.card_type == CardType.ATTACK:
        return
    state.piles.spawn_shuffled_into_draw(Card("Dazed"), state, state.rng)
