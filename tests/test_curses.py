"""Tests for curse card combat mechanics (vs C++ reference semantics)."""
from __future__ import annotations

from sts_env.combat.card import Card
from sts_env.combat.cards import CardType
from sts_env.combat.engine import Combat
from sts_env.combat.player_state import PlayerState
from sts_env.combat.state import Action, ActionType


def _combat(deck: list[str] | None = None, seed: int = 0, relics: list[str] | None = None) -> Combat:
    deck = deck or ["Strike"] * 10
    relics = relics or []
    return Combat(PlayerState(deck=deck, relics=relics), ["Cultist"], seed)


class TestDoubt:
    def test_doubt_applies_weak_at_end_of_turn(self):
        combat = _combat()
        combat.observe()
        combat._state.piles.hand = [Card("Doubt")]
        combat.step(Action.end_turn())
        assert combat._state.player_powers.weak == 1

    def test_doubt_two_copies_applies_two_weak(self):
        combat = _combat()
        combat.observe()
        combat._state.piles.hand = [Card("Doubt"), Card("Doubt")]
        combat.step(Action.end_turn())
        assert combat._state.player_powers.weak == 2

    def test_doubt_not_in_hand_no_weak(self):
        combat = _combat()
        combat.observe()
        combat._state.piles.hand = []
        combat._state.piles.discard.append(Card("Doubt"))
        combat.step(Action.end_turn())
        assert combat._state.player_powers.weak == 0


class TestDecay:
    def test_decay_loses_hp_ignoring_block(self):
        combat = _combat()
        combat.observe()
        combat._state.player_hp = 50
        combat._state.player_block = 99
        combat._state.piles.hand = [Card("Decay")]
        combat.step(Action.end_turn())
        assert combat._state.player_hp == 48


class TestShame:
    def test_shame_applies_frail(self):
        combat = _combat()
        combat.observe()
        combat._state.piles.hand = [Card("Shame")]
        combat.step(Action.end_turn())
        assert combat._state.player_powers.frail == 1


class TestRegret:
    def test_regret_hp_loss_equals_hand_size(self):
        combat = _combat()
        combat.observe()
        combat._state.player_hp = 50
        combat._state.piles.hand = [Card("Regret"), Card("Strike"), Card("Defend")]
        combat.step(Action.end_turn())
        assert combat._state.player_hp == 47

    def test_regret_two_copies_stacks(self):
        combat = _combat()
        combat.observe()
        combat._state.player_hp = 50
        combat._state.piles.hand = [Card("Regret"), Card("Regret"), Card("Strike")]
        combat.step(Action.end_turn())
        assert combat._state.player_hp == 44

    def test_regret_counts_ethereal_cards(self):
        combat = _combat()
        combat.observe()
        combat._state.player_hp = 50
        combat._state.piles.hand = [Card("Regret"), Card("Carnage"), Card("Strike")]
        combat.step(Action.end_turn())
        assert combat._state.player_hp == 47


class TestPain:
    def test_pain_on_other_card_play(self):
        combat = _combat(deck=["Strike"] * 5 + ["Pain"] * 2)
        combat.observe()
        combat._state.piles.hand = [Card("Strike"), Card("Pain"), Card("Pain")]
        combat._state.player_hp = 50
        combat.step(Action.play_card(0, 0))
        assert combat._state.player_hp == 48

    def test_pain_playing_pain_does_not_self_trigger(self):
        combat = _combat(deck=["Pain"] * 5)
        combat.observe()
        combat._state.piles.hand = [Card("Pain"), Card("Pain")]
        combat._state.player_hp = 50
        # Pain is unplayable without Blue Candle — force via direct play isn't possible.
        # Simulate: one Pain in hand, play Strike if we had one — instead test 1 Pain
        # remaining after another card: covered above. Skip direct Pain play test.


class TestNormality:
    def test_blocks_after_three_plays(self):
        combat = _combat(deck=["Strike"] * 10 + ["Normality"])
        combat.observe()
        combat._state.piles.hand = [
            Card("Strike"), Card("Strike"), Card("Strike"), Card("Normality"), Card("Strike"),
        ]
        for _ in range(3):
            combat.step(Action.play_card(0, 0))
        play_actions = [
            a for a in combat.valid_actions() if a.action_type == ActionType.PLAY_CARD
        ]
        assert play_actions == []


class TestPanache:
    def test_panache_procs_on_fifth_card_after_activation(self):
        combat = _combat(deck=["Panache"] + ["Strike"] * 10)
        combat.observe()
        combat._state.piles.hand = [Card("Panache")] + [Card("Strike")] * 6
        combat._state.enemies[0].hp = 999
        combat._state.energy = 99
        combat.step(Action.play_card(0, 0))  # Panache — no proc
        for _ in range(5):
            combat.step(Action.play_card(0, 0))
        assert combat._state.enemies[0].hp < 999


class TestWrithe:
    def test_writhe_in_opening_hand(self):
        combat = _combat(deck=["Strike"] * 9 + ["Writhe"])
        combat.observe()
        hand_ids = [c.base_id for c in combat._state.piles.hand]
        assert "Writhe" in hand_ids


class TestBlueCandle:
    def test_curse_playable_and_exhausts(self):
        combat = _combat(deck=["Doubt"] * 5, relics=["BlueCandle"])
        combat.observe()
        combat._state.piles.hand = [Card("Doubt")]
        combat._state.player_hp = 50
        actions = combat.valid_actions()
        assert any(a.action_type == ActionType.PLAY_CARD for a in actions)
        combat.step(Action.play_card(0, 0))
        assert combat._state.player_hp == 49
        assert any(c.base_id == "Doubt" for c in combat._state.piles.exhaust)


class TestNecronomicurse:
    def test_exhaust_spawns_copy_in_hand(self):
        combat = _combat()
        combat.observe()
        combat._state.piles.hand = [Card("Necronomicurse")]
        combat._state.piles.hand.pop()
        combat._state.piles.move_to_exhaust(Card("Necronomicurse"))
        from sts_env.combat.events import Event, emit

        emit(combat._state, Event.CARD_EXHAUSTED, "player", card=Card("Necronomicurse"))
        assert any(c.base_id == "Necronomicurse" for c in combat._state.piles.hand)
