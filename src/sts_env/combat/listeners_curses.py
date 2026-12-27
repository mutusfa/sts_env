"""Curse card event listeners (EOT effects, Pain, exhaust replication)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .events import Event, listener

if TYPE_CHECKING:
    from .state import CombatState
    from .events import Owner

# Always subscribed at combat start (see Combat.__init__).
CURSE_TURN_END_LISTENERS = ("burn_eot", "doubt_eot", "decay_eot", "shame_eot", "regret_eot")
CURSE_CARD_PLAYED_LISTENERS = ("pain_curse",)
CURSE_EXHAUST_LISTENERS = ("necronomicurse_exhaust", "curse_of_the_bell_exhaust")


def _lose_hp(state: "CombatState", amount: int, *, self_damage: bool = False) -> None:
    from .engine import lose_hp

    lose_hp(state, amount, self_damage=self_damage)


@listener(Event.TURN_END, "burn_eot", subscriptions=[])
def _burn_eot(state: CombatState, owner: Owner, payload: dict) -> None:
    """Burn in hand at end of turn: take 2 (4 upgraded) damage, blockable.

    Source: BattleContext.cpp useNoTriggerCard BURN ->
    DamagePlayer(isUpgraded ? 4 : 2, selfDamage=true).
    """
    if owner != "player":
        return
    from .engine import damage_player

    for card in list(state.piles.hand):
        if card.base_id == "Burn":
            damage_player(state, 4 if card.upgraded else 2, self_damage=True)


@listener(Event.TURN_END, "doubt_eot", subscriptions=[])
def _doubt_eot(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner != "player":
        return
    for card in state.piles.hand:
        if card.base_id == "Doubt":
            state.player_powers.weak += 1


@listener(Event.TURN_END, "decay_eot", subscriptions=[])
def _decay_eot(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner != "player":
        return
    for card in state.piles.hand:
        if card.base_id == "Decay":
            _lose_hp(state, 2, self_damage=True)  # C++ DamagePlayer(2, true)


@listener(Event.TURN_END, "shame_eot", subscriptions=[])
def _shame_eot(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner != "player":
        return
    for card in state.piles.hand:
        if card.base_id == "Shame":
            state.player_powers.frail += 1


@listener(Event.TURN_END, "regret_eot", subscriptions=[])
def _regret_eot(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner != "player":
        return
    hand_size = len(state.piles.hand)
    for card in state.piles.hand:
        if card.base_id == "Regret":
            _lose_hp(state, hand_size, self_damage=True)  # C++ PlayerLoseHp(n, true)


@listener(Event.CARD_PLAYED, "pain_curse", subscriptions=[])
def _pain_on_card_played(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner != "player":
        return
    played = payload.get("card")
    if played is None:
        return
    if played.base_id == "Pain":
        pain_count = sum(1 for c in state.piles.hand if c.base_id == "Pain") - 1
    else:
        pain_count = sum(1 for c in state.piles.hand if c.base_id == "Pain")
    for _ in range(pain_count):
        _lose_hp(state, 1)


@listener(Event.CARD_EXHAUSTED, "necronomicurse_exhaust", subscriptions=[])
def _necronomicurse_exhaust(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner != "player":
        return
    card = payload.get("card")
    if card is None or card.base_id != "Necronomicurse":
        return
    from .card import Card

    state.piles.spawn_to_hand(Card("Necronomicurse"), state)


@listener(Event.CARD_EXHAUSTED, "curse_of_the_bell_exhaust", subscriptions=[])
def _curse_of_the_bell_exhaust(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner != "player":
        return
    card = payload.get("card")
    if card is None or card.base_id != "CurseOfTheBell":
        return
    from .card import Card

    state.piles.spawn_to_hand(Card("CurseOfTheBell"), state)
