"""Behavioural tests for the Ironclad boss relics (C++ sts_lightspeed, A0)."""

from __future__ import annotations

import pytest

from sts_env.combat import Combat
from sts_env.combat.card import Card
from sts_env.combat.card_pools import curse_pool, pool
from sts_env.combat.cards import CardColor, Rarity
from sts_env.combat.engine import damage_player
from sts_env.combat.player_state import PlayerState
from sts_env.combat.relic_state import ENERGY_RELICS
from sts_env.combat.state import Action, ActionType
from sts_env.run import builder
from sts_env.run import relics as relics_mod
from sts_env.run.character import Character
from sts_env.run.orchestrator import (
    RunResult,
    _apply_combat_rewards,
    _execute_rest_choice,
    _on_boss_relic_obtained,
)
from sts_env.run.rewards import (
    COMMON_RELICS,
    RARE_RELICS,
    UNCOMMON_RELICS,
    roll_boss_relic_choices,
    roll_card_rewards,
)
from sts_env.run.rng_streams import RunRNG
from sts_env.run.rooms import RestChoice, RestResult
from sts_env.run.shop import buy_potion, generate_shop
from sts_env.run.treasure import open_treasure
from sts_env.combat.rng import RNG

RED_CARDS = set(
    pool(CardColor.RED, Rarity.COMMON)
    + pool(CardColor.RED, Rarity.UNCOMMON)
    + pool(CardColor.RED, Rarity.RARE)
)


def _combat(relics, enemies=("JawWorm",), deck=None, *, seed=7, is_elite=False, **kw) -> Combat:
    ps = PlayerState(deck=list(deck or ["Strike"] * 10), relics=list(relics), **kw)
    return Combat(ps, list(enemies), seed, is_elite)


def _end_turn(combat: Combat):
    obs, _, _ = combat.step(Action.end_turn())
    return obs


def _all_cards(combat: Combat) -> list[str]:
    p = combat._state.piles
    return [c.card_id for c in p.draw + p.hand + p.discard + p.exhaust]


class ScriptedAgent:
    """Minimal RunAgentProtocol stand-in with scripted decisions."""

    def __init__(self, transforms=(), removes=(), card_pick="first", rest=None):
        self.transforms = list(transforms)
        self.removes = list(removes)
        self.card_pick = card_pick
        self.rest = rest
        self.calls: list[tuple[str, dict]] = []

    def pick_card_to_transform(self, character, **kwargs):
        self.calls.append(("transform", kwargs))
        return self.transforms.pop(0) if self.transforms else None

    def pick_card_to_remove(self, character, **kwargs):
        self.calls.append(("remove", kwargs))
        return self.removes.pop(0) if self.removes else None

    def pick_card(self, character, card_choices, upcoming, seed, **kwargs):
        self.calls.append(("card", {"choices": list(card_choices)}))
        if self.card_pick == "first" and card_choices:
            return card_choices[0]
        return None

    def pick_potion_to_discard(self, character, new_potion, **kwargs):
        return new_potion

    def pick_rest_choice(self, character, **kwargs):
        return self.rest

    def pick_boss_relic(self, character, choices):
        return choices[0] if choices else None


# ---------------------------------------------------------------------------
# Energy
# ---------------------------------------------------------------------------


class TestEnergy:
    def test_base_energy_is_three(self):
        c = _combat([])
        assert c.observe().energy == 3
        assert _end_turn(c).energy == 3

    @pytest.mark.parametrize("relic", sorted(ENERGY_RELICS))
    def test_energy_relic_adds_one_every_turn_including_first(self, relic):
        c = _combat([relic])
        assert c.observe().energy == 4
        assert _end_turn(c).energy == 4

    def test_energy_relics_stack(self):
        c = _combat(["BustedCrown", "Sozu", "VelvetChoker", "CoffeeDripper"])
        assert c.observe().energy == 7
        assert _end_turn(c).energy == 7

    def test_energy_relic_set_matches_cpp(self):
        assert ENERGY_RELICS == {
            "BustedCrown", "CoffeeDripper", "CursedKey", "Ectoplasm", "FusionHammer",
            "MarkOfPain", "PhilosophersStone", "RunicDome", "Sozu", "VelvetChoker",
        }

    def test_energy_loss_still_applies_on_top(self):
        c = _combat(["BustedCrown"])
        c._state.energy_loss_next_turn = 1
        assert _end_turn(c).energy == 3


class TestSlaversCollar:
    def test_no_bonus_in_hallway(self):
        c = _combat(["SlaversCollar"])
        assert c.observe().energy == 3
        assert _end_turn(c).energy == 3

    def test_bonus_in_elite(self):
        c = _combat(["SlaversCollar"], is_elite=True)
        assert c.observe().energy == 4
        assert _end_turn(c).energy == 4

    def test_bonus_in_boss_built_by_run_builder(self):
        char = Character(relics=["SlaversCollar"])
        c = builder.build_combat("boss", "hexaghost", 3, character=char)
        assert c._state.is_boss
        assert c.observe().energy == 4
        assert _end_turn(c).energy == 4

    def test_hallway_built_by_run_builder_has_no_bonus(self):
        char = Character(relics=["SlaversCollar"])
        c = builder.build_combat("monster", "jaw_worm", 3, character=char)
        assert not c._state.is_boss
        assert c.observe().energy == 3

    def test_pantograph_now_sees_boss_flag(self):
        char = Character(relics=["Pantograph"], player_hp=40)
        c = builder.build_combat("boss", "hexaghost", 3, character=char)
        assert c.observe().player_hp == 65


# ---------------------------------------------------------------------------
# Combat effects
# ---------------------------------------------------------------------------


class TestVelvetChoker:
    def _seven_angers(self, relics):
        c = _combat(relics, deck=["Strike"] * 10)
        c._state.piles.hand = [Card("Anger") for _ in range(8)]
        return c

    def _play_first(self, c: Combat):
        act = next(a for a in c.valid_actions() if a.action_type == ActionType.PLAY_CARD)
        c.step(act)

    def test_sixth_card_is_last_playable(self):
        c = self._seven_angers(["VelvetChoker"])
        for _ in range(6):
            self._play_first(c)
        plays = [a for a in c.valid_actions() if a.action_type == ActionType.PLAY_CARD]
        assert plays == []
        assert Action.end_turn() in c.valid_actions()

    def test_limit_resets_next_turn(self):
        c = self._seven_angers(["VelvetChoker"])
        for _ in range(6):
            self._play_first(c)
        _end_turn(c)
        assert any(a.action_type == ActionType.PLAY_CARD for a in c.valid_actions())

    def test_no_limit_without_relic(self):
        c = self._seven_angers([])
        for _ in range(7):
            self._play_first(c)
        assert any(a.action_type == ActionType.PLAY_CARD for a in c.valid_actions())


class TestRunicPyramid:
    def test_hand_kept_and_ethereal_exhausted(self):
        c = _combat(["RunicPyramid"], deck=["Defend"] * 20)
        state = c._state
        state.piles.hand = [Card("Strike"), Card("Strike"), Card("Dazed")]
        _end_turn(c)
        hand = [card.card_id for card in state.piles.hand]
        assert hand.count("Strike") == 2
        assert "Dazed" not in hand
        assert [card.card_id for card in state.piles.exhaust] == ["Dazed"]
        assert hand.count("Defend") == 5  # normal draw on top of the kept cards

    def test_hand_capped_at_ten(self):
        c = _combat(["RunicPyramid"], deck=["Defend"] * 30)
        _end_turn(c)  # 5 kept + 5 drawn
        assert len(c._state.piles.hand) == 10
        _end_turn(c)
        assert len(c._state.piles.hand) == 10

    def test_without_relic_hand_is_discarded(self):
        c = _combat([], deck=["Defend"] * 20)
        c._state.piles.hand = [Card("Strike")]
        _end_turn(c)
        assert "Strike" not in [card.card_id for card in c._state.piles.hand]


class TestRunicCube:
    def test_draws_on_self_hp_loss(self):
        c = _combat(["RunicCube"], deck=["Defend"] * 20)
        state = c._state
        state.piles.hand = [Card("Bloodletting")]
        c.step(Action.play_card(0))
        assert [card.card_id for card in state.piles.hand] == ["Defend"]
        assert state.player_hp == 77

    def test_draws_on_attack_damage(self):
        c = _combat(["RunicCube"], deck=["Defend"] * 20)
        before = len(c._state.piles.hand)
        damage_player(c._state, 5)
        assert len(c._state.piles.hand) == before + 1

    def test_no_draw_when_fully_blocked(self):
        c = _combat(["RunicCube"], deck=["Defend"] * 20)
        c._state.player_block = 10
        before = len(c._state.piles.hand)
        damage_player(c._state, 5)
        assert len(c._state.piles.hand) == before

    def test_no_draw_without_relic(self):
        c = _combat([], deck=["Defend"] * 20)
        c._state.piles.hand = [Card("Bloodletting")]
        c.step(Action.play_card(0))
        assert c._state.piles.hand == []


class TestMarkOfPain:
    def test_two_wounds_in_draw_pile_after_opening_hand(self):
        c = _combat(["MarkOfPain"], deck=["Strike"] * 10)
        draw = [card.card_id for card in c._state.piles.draw]
        hand = [card.card_id for card in c._state.piles.hand]
        assert draw.count("Wound") == 2
        assert "Wound" not in hand
        assert c.observe().energy == 4

    def test_no_wounds_without_relic(self):
        assert "Wound" not in _all_cards(_combat([]))


class TestPhilosophersStone:
    def test_all_enemies_start_with_one_strength(self):
        c = _combat(["PhilosophersStone"], enemies=("Cultist", "JawWorm"))
        assert [e.powers.strength for e in c._state.enemies] == [1, 1]
        assert [e.powers["strength"] for e in c.observe().enemies] == [1, 1]

    def test_no_strength_without_relic(self):
        c = _combat([], enemies=("JawWorm",))
        assert c._state.enemies[0].powers.strength == 0

    def test_enemy_attack_deals_one_more(self):
        dmg = {}
        for relics in ([], ["PhilosophersStone"]):
            c = _combat(relics, enemies=("JawWorm",), seed=1)
            dmg[bool(relics)] = c.observe().enemies[0].intent_damage_effective
        assert dmg[True] == dmg[False] + 1

    def test_split_slimes_get_strength(self):
        c = _combat(["PhilosophersStone"], enemies=("AcidSlimeL", "Empty"),
                    deck=["Strike"] * 10)
        slime = c._state.enemies[0]
        slime.hp = slime.max_hp // 2 + 3
        c._state.piles.hand = [Card("Strike")]
        c.step(Action.play_card(0, 0))
        _end_turn(c)
        names = [e.name for e in c._state.enemies]
        assert names == ["AcidSlimeM", "AcidSlimeM"]
        assert [e.powers.strength for e in c._state.enemies] == [1, 1]


class TestRunicDome:
    def test_observation_hides_intents(self):
        c = _combat(["RunicDome"])
        for e in c.observe().enemies:
            assert e.intent_type == "HIDDEN"
            assert e.intent_damage == 0
            assert e.intent_damage_effective == 0
            assert e.intent_hits == 0
            assert e.intent_block_gain == 0
        assert c.observe().energy == 4

    def test_intents_still_resolve_and_internals_visible(self):
        c = _combat(["RunicDome"], seed=1)
        plain = _combat([], seed=1)
        assert c._intents == plain._intents  # planners cloning Combat still see these
        assert c.clone()._intents == plain._intents
        _end_turn(c)
        _end_turn(plain)
        assert c._state.player_hp == plain._state.player_hp

    def test_visible_without_relic(self):
        assert _combat([]).observe().enemies[0].intent_type != "HIDDEN"


class TestCloneIndependence:
    def test_clone_keeps_relic_energy_and_is_independent(self):
        c = _combat(["BustedCrown", "SlaversCollar", "VelvetChoker"], is_elite=True)
        c._state.piles.hand = [Card("Anger") for _ in range(8)]
        for _ in range(6):
            c.step(Action.play_card(0, 0))
        clone = c.clone()
        assert clone.observe().energy == c.observe().energy == 6
        assert not any(a.action_type == ActionType.PLAY_CARD for a in clone.valid_actions())
        _end_turn(clone)
        assert clone.observe().energy == 6
        assert any(a.action_type == ActionType.PLAY_CARD for a in clone.valid_actions())
        # original untouched
        assert c._state.turn == 0
        assert not any(a.action_type == ActionType.PLAY_CARD for a in c.valid_actions())


class TestHpLossDoesNotEatPlatedArmor:
    def test_self_damage_keeps_plated_armor(self):
        c = _combat([], deck=["Defend"] * 10)
        c._state.player_powers.plated_armor = 4
        c._state.piles.hand = [Card("Bloodletting")]
        c.step(Action.play_card(0))
        assert c._state.player_powers.plated_armor == 4


# ---------------------------------------------------------------------------
# Potions: Sacred Bark / Sozu
# ---------------------------------------------------------------------------


class TestSacredBark:
    def test_block_potion_doubled(self):
        c = _combat(["SacredBark"], potions=["BlockPotion"])
        c.step(Action.use_potion(0))
        assert c._state.player_block == 24

    def test_discovery_potion_gives_two_copies(self):
        c = _combat(["SacredBark"], potions=["AttackPotion"])
        hand_before = len(c._state.piles.hand)
        obs, _, _ = c.step(Action.use_potion(0))
        assert obs.pending_choices
        chosen = obs.pending_choices[0].card_id
        c.step(Action.choose_card(0))
        hand = [card.card_id for card in c._state.piles.hand]
        assert len(hand) == hand_before + 2
        assert hand.count(chosen) >= 2

    def test_discovery_potion_one_copy_without_bark(self):
        c = _combat([], potions=["AttackPotion"])
        hand_before = len(c._state.piles.hand)
        c.step(Action.use_potion(0))
        c.step(Action.choose_card(0))
        assert len(c._state.piles.hand) == hand_before + 1


class TestSozu:
    def test_add_potion_blocked(self):
        char = Character(relics=["BurningBlood", "Sozu"])
        char.add_potion("BlockPotion")
        assert char.potions == []

    def test_combat_reward_potion_blocked(self):
        # White Beast Statue forces a potion drop.
        for relics, expect in ((["WhiteBeastStatue"], 1), (["WhiteBeastStatue", "Sozu"], 0)):
            char = Character(relics=["BurningBlood", *relics])
            _apply_combat_rewards(
                char, RunResult(False, 0, 0, 0, 0, 0, 0), "monster", 1, RunRNG(5),
                ScriptedAgent(card_pick=None), reward_floor=3,
            )
            assert len(char.potions) == expect

    def test_shop_potion_purchase_refused(self):
        char = Character(relics=["BurningBlood", "Sozu"], gold=999)
        inv = generate_shop(RunRNG(3), 5, char)
        assert buy_potion(inv, 0, char) is None
        assert char.gold == 999 and char.potions == []

    def test_entropic_brew_in_combat_blocked(self):
        c = _combat(["Sozu"], potions=["EntropicBrew"])
        c.step(Action.use_potion(0))
        assert c._state.potions == []


# ---------------------------------------------------------------------------
# Gold: Ectoplasm
# ---------------------------------------------------------------------------


class TestEctoplasm:
    def test_gain_gold_blocked_but_spending_works(self):
        char = Character(relics=["BurningBlood", "Ectoplasm"], gold=100)
        char.gain_gold(50)
        assert char.gold == 100
        from sts_env.run.relic_hooks import spend_gold_at_shop

        spend_gold_at_shop(char, 30)
        assert char.gold == 70

    def test_combat_reward_gold_blocked(self):
        char = Character(relics=["BurningBlood", "Ectoplasm"], gold=100)
        _apply_combat_rewards(
            char, RunResult(False, 0, 0, 0, 0, 0, 0), "elite", 1, RunRNG(5),
            ScriptedAgent(card_pick=None), reward_floor=3,
        )
        assert char.gold == 100

    def test_treasure_gold_blocked(self):
        # Find a seed whose chest has gold, then compare with Ectoplasm.
        for seed in range(50):
            plain = Character()
            if open_treasure(plain, RunRNG(seed), 4).gold_found > 0:
                break
        char = Character(relics=["BurningBlood", "Ectoplasm"], gold=10)
        open_treasure(char, RunRNG(seed), 4)
        assert char.gold == 10

    def test_ceramic_fish_and_maw_bank_blocked(self):
        char = Character(relics=["BurningBlood", "Ectoplasm"], gold=10)
        char.add_relic("CeramicFish")
        char.add_card("Anger")
        from sts_env.run.map import RoomType
        from sts_env.run.relic_hooks import relics_on_enter_room

        char.add_relic("MawBank")
        relics_on_enter_room(char, RoomType.MONSTER)
        assert char.gold == 10

    def test_hand_of_greed_in_combat_blocked(self):
        c = _combat(["Ectoplasm"], gold=10)
        c._state.enemies[0].hp = 1
        c._state.piles.hand = [Card("HandOfGreed")]
        c._state.energy = 5
        c.step(Action.play_card(0, 0))
        assert c.gold == 10


# ---------------------------------------------------------------------------
# Rest sites: Coffee Dripper / Fusion Hammer
# ---------------------------------------------------------------------------


class TestRestRestrictions:
    def test_coffee_dripper_blocks_rest(self):
        char = Character(relics=["BurningBlood", "CoffeeDripper"], player_hp=40)
        res = _execute_rest_choice(ScriptedAgent(rest=RestResult(RestChoice.REST)), char)
        assert char.player_hp == 40
        assert res.choice == RestChoice.UPGRADE  # falls back to Smith
        assert any(c.endswith("+") for c in char.deck)

    def test_fusion_hammer_blocks_smith(self):
        char = Character(relics=["BurningBlood", "FusionHammer"], player_hp=40)
        res = _execute_rest_choice(
            ScriptedAgent(rest=RestResult(RestChoice.UPGRADE, card_upgraded="Bash")), char
        )
        assert "Bash" in char.deck and "Bash+" not in char.deck
        assert res.choice == RestChoice.REST
        assert char.player_hp == 64

    def test_both_relics_leave_nothing_to_do(self):
        char = Character(relics=["BurningBlood", "FusionHammer", "CoffeeDripper"], player_hp=40)
        deck_before = list(char.deck)
        res = _execute_rest_choice(ScriptedAgent(rest=RestResult(RestChoice.REST)), char)
        assert res.hp_healed == 0 and char.player_hp == 40 and char.deck == deck_before

    def test_helpers(self):
        assert not relics_mod.can_rest(["CoffeeDripper"])
        assert not relics_mod.can_upgrade(["FusionHammer"])


# ---------------------------------------------------------------------------
# Rewards: Black Star / Busted Crown / Cursed Key
# ---------------------------------------------------------------------------


class TestBlackStar:
    @pytest.mark.parametrize("seed", [1, 2, 3])
    def test_elite_drops_two_relics(self, seed):
        gained = {}
        for has_star in (False, True):
            base = ["BurningBlood"] + (["BlackStar"] if has_star else [])
            char = Character(relics=list(base))
            _apply_combat_rewards(
                char, RunResult(False, 0, 0, 0, 0, 0, 0), "elite", 1, RunRNG(seed),
                ScriptedAgent(card_pick=None), reward_floor=6,
            )
            gained[has_star] = [r for r in char.relics if r not in base]
        assert len(gained[False]) == 1
        assert len(gained[True]) == 2
        assert gained[True][0] == gained[False][0]  # first relic unchanged
        assert not set(gained[True]) & {"Girya", "PeacePipe", "Shovel"} - {gained[True][0]}

    def test_hallway_still_no_relic(self):
        char = Character(relics=["BurningBlood", "BlackStar"])
        _apply_combat_rewards(
            char, RunResult(False, 0, 0, 0, 0, 0, 0), "monster", 1, RunRNG(1),
            ScriptedAgent(card_pick=None), reward_floor=6,
        )
        assert char.relics == ["BurningBlood", "BlackStar"]


class TestBustedCrown:
    def test_card_rewards_offer_one_card(self):
        char = Character()
        char.add_relic("BustedCrown")
        cards, _ = roll_card_rewards(RNG(4), event_bus=char.event_bus)
        assert len(cards) == 1

    def test_with_question_card_offers_two(self):
        char = Character()
        char.add_relic("QuestionCard")
        char.add_relic("BustedCrown")
        cards, _ = roll_card_rewards(RNG(4), event_bus=char.event_bus)
        assert len(cards) == 2


class TestCursedKey:
    def test_chest_adds_curse(self):
        char = Character(relics=["BurningBlood", "CursedKey"])
        res = open_treasure(char, RunRNG(11), 8)
        assert res.curse_found in curse_pool()
        assert char.deck.count(res.curse_found) == 1
        assert len(char.deck) == 11

    def test_chest_contents_unchanged_by_key(self):
        a = Character()
        b = Character(relics=["BurningBlood", "CursedKey"])
        ra, rb = open_treasure(a, RunRNG(11), 8), open_treasure(b, RunRNG(11), 8)
        assert (ra.relic_found, ra.gold_found) == (rb.relic_found, rb.gold_found)
        assert ra.curse_found is None

    def test_no_curse_without_key(self):
        char = Character()
        open_treasure(char, RunRNG(11), 8)
        assert not set(char.deck) & set(curse_pool())


# ---------------------------------------------------------------------------
# Pickup effects
# ---------------------------------------------------------------------------


def _obtain(relic, agent=None, char=None, seed=9):
    char = char or Character()
    agent = agent or ScriptedAgent()
    result = RunResult(False, 0, 0, 0, 0, 0, 0)
    _on_boss_relic_obtained(agent, char, relic, RunRNG(seed), 16, result=result)
    return char, agent, result


class TestPickupEffects:
    def test_astrolabe_transforms_and_upgrades_three_chosen(self):
        agent = ScriptedAgent(transforms=["Strike", "Strike", "Defend"])
        char, agent, _ = _obtain("Astrolabe", agent)
        assert len(char.deck) == 10
        assert char.deck.count("Strike") == 3 and char.deck.count("Defend") == 3
        new = char.deck[-3:]
        assert all(c.endswith("+") for c in new)
        assert all(c.rstrip("+") in RED_CARDS for c in new)
        kinds = [k for k, _ in agent.calls]
        assert kinds == ["transform"] * 3
        assert agent.calls[0][1]["purpose"] == "Astrolabe"
        assert agent.calls[2][1]["picks_remaining"] == 1

    def test_astrolabe_invalid_pick_falls_back(self):
        agent = ScriptedAgent(transforms=["NotACard", None, "Bash"])
        char, _, _ = _obtain("Astrolabe", agent)
        assert len(char.deck) == 10
        assert "Bash" not in char.deck
        assert sum(c.endswith("+") for c in char.deck) == 3

    def test_empty_cage_removes_two_chosen(self):
        agent = ScriptedAgent(removes=["Strike", "Defend"])
        char, _, _ = _obtain("EmptyCage", agent)
        assert len(char.deck) == 8
        assert char.deck.count("Strike") == 4 and char.deck.count("Defend") == 3

    def test_empty_cage_cannot_remove_curse_of_the_bell(self):
        char = Character()
        char.deck.append("CurseOfTheBell")
        agent = ScriptedAgent(removes=["CurseOfTheBell", "Strike"])
        char, _, _ = _obtain("EmptyCage", agent, char)
        assert "CurseOfTheBell" in char.deck
        assert len(char.deck) == 9

    def test_tiny_house(self):
        char = Character(player_hp=50, gold=10)
        char, agent, result = _obtain("TinyHouse", char=char)
        assert char.player_max_hp == 85 and char.player_hp == 55
        assert char.gold == 60
        assert len(char.potions) == 1 and result.potions_gained == char.potions
        assert sum(c.endswith("+") for c in char.deck) == 1
        offered = agent.calls[-1][1]["choices"]
        assert len(offered) == 3
        assert len(char.deck) == 11 and char.deck[-1] == offered[0]
        assert result.cards_added == [offered[0]]

    def test_tiny_house_card_can_be_skipped(self):
        char, _, _ = _obtain("TinyHouse", ScriptedAgent(card_pick=None))
        assert len(char.deck) == 10

    def test_calling_bell(self):
        char, _, _ = _obtain("CallingBell")
        assert "CurseOfTheBell" in char.deck
        extra = [r for r in char.relics if r not in ("BurningBlood", "CallingBell")]
        assert len(extra) == 3
        assert extra[0] in COMMON_RELICS
        assert extra[1] in UNCOMMON_RELICS
        assert extra[2] in RARE_RELICS
        assert not set(extra) & {"BottledFlame", "BottledLightning", "BottledTornado", "Whetstone"}

    def test_pandoras_box(self):
        char = Character()
        char.deck[0] = "Strike+"
        char, _, _ = _obtain("PandorasBox", char=char)
        assert len(char.deck) == 10
        assert "Bash" in char.deck
        assert not any(c.rstrip("+") in ("Strike", "Defend") for c in char.deck)
        assert all(c in RED_CARDS for c in char.deck if c != "Bash")

    def test_pickups_deterministic_per_seed(self):
        a, _, _ = _obtain("PandorasBox", seed=3)
        b, _, _ = _obtain("PandorasBox", seed=3)
        assert a.deck == b.deck

    def test_black_blood_replaces_burning_blood(self):
        char, _, _ = _obtain("BlackBlood")
        assert char.relics == ["BlackBlood"]
        char.player_hp = 50
        relics_mod.on_combat_end(char)
        assert char.player_hp == 62

    def test_black_blood_only_offered_with_burning_blood(self):
        offered = set()
        for s in range(200):
            offered |= set(roll_boss_relic_choices(RNG(s), owned=["Vajra"]))
        assert "BlackBlood" not in offered
        offered = set()
        for s in range(200):
            offered |= set(roll_boss_relic_choices(RNG(s), owned=["BurningBlood"]))
        assert "BlackBlood" in offered

    def test_boss_reward_flow_runs_pickup_decisions(self):
        class Picker(ScriptedAgent):
            def pick_boss_relic(self, character, choices):
                self.offered = list(choices)
                return "EmptyCage" if "EmptyCage" in choices else None

        for seed in range(100):
            agent = Picker(removes=["Strike", "Strike"], card_pick=None)
            char = Character()
            _apply_combat_rewards(
                char, RunResult(False, 0, 0, 0, 0, 0, 0), "boss", 1, RunRNG(seed),
                agent, reward_floor=16,
            )
            if "EmptyCage" in agent.offered:
                break
        assert "EmptyCage" in char.relics
        assert char.deck.count("Strike") == 3 and len(char.deck) == 8

    def test_simple_relic_just_added(self):
        char, agent, _ = _obtain("RunicDome")
        assert char.relics == ["BurningBlood", "RunicDome"]
        assert agent.calls == []
