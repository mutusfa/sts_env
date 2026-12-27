"""Burn end-of-turn damage and Metamorphosis, against sts_lightspeed.

Burn: BattleContext.cpp useNoTriggerCard -> DamagePlayer(up ? 4 : 2, selfDamage).
Metamorphosis: PutRandomCardsInDrawPile(ATTACK, up ? 5 : 3), cost 2 (Cards.h).
"""

from __future__ import annotations

from sts_env.combat.card import Card
from sts_env.combat.cards import INFERNAL_BLADE_ATTACKS, get_spec
from sts_env.combat.engine import Combat
from sts_env.combat.player_state import PlayerState
from sts_env.combat.state import Action


def _cultist_combat(hand: list[str], *, block: int = 0) -> Combat:
    # Cultist opens with Incantation (no damage), isolating end-of-turn effects.
    combat = Combat(PlayerState(deck=["Strike"] * 5, relics=[]), ["Cultist"], 3)
    s = combat._state
    s.piles.hand = [Card(c) for c in hand]
    s.piles.draw = [Card("Strike") for _ in range(10)]
    s.player_block = block
    return combat


def test_burn_in_hand_deals_2_and_upgraded_4_at_end_of_turn() -> None:
    combat = _cultist_combat(["Burn", "Burn+", "Strike"])
    hp = combat._state.player_hp
    combat.step(Action.end_turn())
    assert combat._state.player_hp == hp - 6


def test_burn_damage_is_blocked() -> None:
    combat = _cultist_combat(["Burn"], block=5)
    hp = combat._state.player_hp
    combat.step(Action.end_turn())
    assert combat._state.player_hp == hp


def test_burn_in_draw_pile_does_nothing() -> None:
    combat = _cultist_combat(["Strike"])
    combat._state.piles.draw.insert(5, Card("Burn"))
    hp = combat._state.player_hp
    combat.step(Action.end_turn())
    assert combat._state.player_hp == hp


def test_burn_counts_as_self_damage_for_rupture() -> None:
    combat = _cultist_combat(["Burn"])
    combat._state.player_powers.rupture = 1
    combat.step(Action.end_turn())
    assert combat._state.player_powers.strength == 1


def test_metamorphosis_costs_2_and_upgrade_adds_5_not_cheaper() -> None:
    assert get_spec("Metamorphosis").cost == 2
    for card_id, expected in (("Metamorphosis", 3), ("Metamorphosis+", 5)):
        combat = _cultist_combat([card_id])
        combat._state.piles.draw = []
        combat._state.energy = 2
        combat.step(Action.play_card(0, 0))
        created = combat._state.piles.draw
        assert len(created) == expected
        assert combat._state.energy == 0  # upgrade doesn't reduce the cost
        for c in created:
            assert c.base_id in INFERNAL_BLADE_ATTACKS  # combat Attack pool only
            assert c.effective_cost(combat._state.energy) == 0
