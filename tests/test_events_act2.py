"""Act 2 event pool: outcomes, gates, multi-page flows and event combats.

Values follow sts_lightspeed GameContext::setupEvent / chooseEventOption at
ascension 0 (deviations documented in run/events_act2.py).
"""

from __future__ import annotations

import pytest

from sts_env.combat import enemies as enemies_mod
from sts_env.run import builder
from sts_env.run import event_room
from sts_env.run.character import Character
from sts_env.run.event_room import available_view, run_event_room
from sts_env.run.events import event_pool, get_event, random_event, resolve_event
from sts_env.run.events_act2 import (
    CURSED_TOME_BOOKS,
    LIBRARY_CARD_COUNT,
    fraction_max_hp,
    library_offer,
)
from sts_env.run.orchestrator import RunResult
from sts_env.run.rewards import ALL_RELICS, RARE_RELICS, UNCOMMON_RELICS
from sts_env.run.rng_streams import RunRNG
from sts_env.combat.card_pools import pool
from sts_env.combat.cards import CardColor, Rarity

FLOOR = 20  # an Act 2 floor key

ACT2_EVENTS = [
    "Pleading Vagrant", "Ancient Writing", "Old Beggar", "Colosseum", "Cursed Tome",
    "Augmenter", "Forgotten Altar", "Council of Ghosts", "Masked Bandits", "The Nest",
    "The Library", "The Mausoleum", "Vampires",
]


def _char(**kw) -> Character:
    c = Character.ironclad()
    c.act = 2
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def _resolve(event_id: str, idx: int, c: Character, seed: int = 1) -> str:
    return resolve_event(event_id, idx, c, RunRNG(seed), FLOOR)


def _choice_labels(event_id: str, c: Character) -> list[str]:
    view, _ = available_view(get_event(event_id), c)
    return [ch.label for ch in view.choices]


# ---------------------------------------------------------------------------
# Pool + appearance gates
# ---------------------------------------------------------------------------


class TestPool:
    def test_act2_pool_is_cpp_events_plus_shrines(self):
        keys = event_pool(2)
        assert [k for k in keys if k in ACT2_EVENTS] == ACT2_EVENTS
        assert "Big Fish" not in keys and "Golden Idol" not in keys
        for shrine in ("Match and Keep", "Golden Shrine", "Wheel of Change"):
            assert shrine in keys

    def test_pages_never_rolled(self):
        for act in (1, 2, 3):
            assert not [k for k in event_pool(act) if " - " in k]

    def test_act1_pool_has_no_act2_events(self):
        assert not set(event_pool(1)) & set(ACT2_EVENTS)

    def test_old_beggar_needs_75_gold(self):
        poor = _char(gold=74)
        rich = _char(gold=75)
        picked_poor = {random_event(RunRNG(s), FLOOR, act=2, character=poor, map_row=10).event_id for s in range(300)}
        picked_rich = {random_event(RunRNG(s), FLOOR, act=2, character=rich, map_row=10).event_id for s in range(300)}
        assert "Old Beggar" not in picked_poor
        assert "Old Beggar" in picked_rich

    def test_colosseum_needs_map_row_above_7(self):
        c = _char()
        early = {random_event(RunRNG(s), FLOOR, act=2, character=c, map_row=7).event_id for s in range(300)}
        late = {random_event(RunRNG(s), FLOOR, act=2, character=c, map_row=8).event_id for s in range(300)}
        assert "Colosseum" not in early
        assert "Colosseum" in late

    def test_seen_events_excluded(self):
        c = _char()
        seen = [e for e in event_pool(2) if e != "The Nest"]
        assert random_event(RunRNG(3), FLOOR, seen, act=2, character=c, map_row=10).event_id == "The Nest"


class TestFractionMaxHp:
    def test_round_is_half_away_from_zero(self):
        assert fraction_max_hp(_char(player_max_hp=82), 0.25, "round") == 21  # 20.5

    def test_float32_product(self):
        c = _char(player_max_hp=80)
        assert fraction_max_hp(c, 0.3, "ceil") == 24
        assert fraction_max_hp(c, 0.33, "round") == 26


# ---------------------------------------------------------------------------
# Per-event outcomes
# ---------------------------------------------------------------------------


class TestPleadingVagrant:
    def test_pay_85_gold_for_relic(self):
        c = _char(gold=100)
        _resolve("Pleading Vagrant", 0, c)
        assert c.gold == 15
        assert len(c.relics) == 2 and c.relics[1] in ALL_RELICS

    def test_rob_gives_relic_and_shame(self):
        c = _char(gold=10)
        _resolve("Pleading Vagrant", 1, c)
        assert c.gold == 10 and len(c.relics) == 2 and "Shame" in c.deck

    def test_leave(self):
        c = _char()
        before = (list(c.deck), list(c.relics), c.gold)
        _resolve("Pleading Vagrant", 2, c)
        assert (c.deck, c.relics, c.gold) == before

    def test_pay_hidden_below_85_gold(self):
        assert len(_choice_labels("Pleading Vagrant", _char(gold=84))) == 2
        assert len(_choice_labels("Pleading Vagrant", _char(gold=85))) == 3


class TestAncientWriting:
    def test_simplicity_upgrades_strikes_and_defends_only(self):
        c = _char()
        c.deck = ["Strike", "Strike+", "Defend", "Bash", "Anger"]
        _resolve("Ancient Writing", 1, c)
        assert c.deck == ["Strike+", "Strike+", "Defend+", "Bash", "Anger"]

    def test_elegance_requests_removal(self):
        ch = get_event("Ancient Writing").choices[0]
        assert ch.requires_card_removal


class TestOldBeggar:
    def test_pay_75_and_remove(self):
        c = _char(gold=80)
        _resolve("Old Beggar", 0, c)
        assert c.gold == 5
        assert get_event("Old Beggar").choices[0].requires_card_removal


class TestCursedTome:
    def test_page_chain_and_hp_costs(self):
        c = _char(player_hp=60)
        assert get_event("Cursed Tome").choices[0].next_page == "Cursed Tome - Page 1"
        page = "Cursed Tome - Page 1"
        for expected in (1, 2, 3):
            hp = c.player_hp
            _resolve(page, 0, c)
            assert hp - c.player_hp == expected
            page = get_event(page).choices[0].next_page
        assert page == "Cursed Tome - Final Page"
        hp = c.player_hp
        _resolve(page, 0, c)
        assert hp - c.player_hp == 10
        assert c.relics[-1] in CURSED_TOME_BOOKS

    def test_all_books_reachable(self):
        books = set()
        for seed in range(40):
            c = _char()
            _resolve("Cursed Tome - Final Page", 0, c, seed=seed)
            books.add(c.relics[-1])
        assert books == set(CURSED_TOME_BOOKS)

    def test_stop_costs_3(self):
        c = _char(player_hp=50)
        _resolve("Cursed Tome - Final Page", 1, c)
        assert c.player_hp == 47 and c.relics == ["BurningBlood"]

    def test_necronomicon_brings_necronomicurse(self):
        c = _char()
        c.add_relic("Necronomicon")
        assert "Necronomicurse" in c.deck


class TestAugmenter:
    def test_jax(self):
        c = _char()
        _resolve("Augmenter", 0, c)
        assert c.deck[-1] == "JAX"

    def test_mutagenic_strength(self):
        c = _char()
        _resolve("Augmenter", 2, c)
        assert "MutagenicStrength" in c.relics

    def test_transform_two_needs_two_transformable(self):
        ch = get_event("Augmenter").choices[1]
        assert ch.requires_card_transform and ch.transform_count == 2
        c = _char()
        c.deck = ["Strike", "AscendersBane"]
        assert len(_choice_labels("Augmenter", c)) == 2
        c.deck = ["Strike", "Defend"]
        assert len(_choice_labels("Augmenter", c)) == 3


class TestForgottenAltar:
    def test_offer_needs_golden_idol(self):
        assert len(_choice_labels("Forgotten Altar", _char())) == 2
        c = _char()
        c.add_relic("Golden Idol")
        assert len(_choice_labels("Forgotten Altar", c)) == 3

    def test_offer_swaps_idol_in_place(self):
        c = _char()
        c.add_relic("Golden Idol")
        c.add_relic("Vajra")
        _resolve("Forgotten Altar", 0, c)
        assert c.relics == ["BurningBlood", "BloodyIdol", "Vajra"]

    def test_sacrifice_gain_5_max_lose_25pct_rounded(self):
        c = _char(player_hp=80, player_max_hp=80)
        _resolve("Forgotten Altar", 1, c)
        assert c.player_max_hp == 85
        assert c.player_hp == 80 + 5 - 20

    def test_desecrate_decay(self):
        c = _char()
        _resolve("Forgotten Altar", 2, c)
        assert c.deck[-1] == "Decay"


class TestCouncilOfGhosts:
    def test_accept_halves_max_hp_and_gives_5_apparitions(self):
        c = _char(player_hp=70, player_max_hp=81)
        _resolve("Council of Ghosts", 0, c)
        assert c.player_max_hp == 81 - 41  # ceil(40.5)
        assert c.player_hp == 40
        assert c.deck.count("Apparition") == 5

    def test_refuse(self):
        c = _char()
        _resolve("Council of Ghosts", 1, c)
        assert c.player_max_hp == 80 and "Apparition" not in c.deck


class TestMaskedBanditsChoices:
    def test_pay_loses_all_gold(self):
        c = _char(gold=137)
        _resolve("Masked Bandits", 0, c)
        assert c.gold == 0

    def test_fight_choice_declares_cpp_rewards(self):
        combat = get_event("Masked Bandits").choices[1].combat
        assert combat.encounter_id == "masked_bandits_event"
        assert combat.gold == (25, 35) and combat.relics == ("RedMask",)
        assert combat.standard_rewards is False


class TestTheNest:
    def test_smash_and_grab(self):
        c = _char(gold=10)
        _resolve("The Nest", 0, c)
        assert c.gold == 109

    def test_stay_in_line(self):
        c = _char(player_hp=50)
        _resolve("The Nest", 1, c)
        assert c.player_hp == 44 and c.deck[-1] == "RitualDagger"


class TestTheLibrary:
    def test_sleep_heals_33pct_rounded(self):
        c = _char(player_hp=30, player_max_hp=80)
        _resolve("The Library", 1, c)
        assert c.player_hp == 56

    def test_offer_is_20_unique_class_cards(self):
        c = _char()
        from sts_env.combat.cards import get_spec

        offer = library_offer(c, RunRNG(5).derive("x"))
        assert len(offer) == LIBRARY_CARD_COUNT == len(set(offer))
        assert all(get_spec(card).color == CardColor.RED for card in offer)
        assert all(get_spec(card).rarity != Rarity.BASIC for card in offer)


class TestTheMausoleum:
    def test_open_always_relic_writhe_half_the_time(self):
        writhe = 0
        for seed in range(60):
            c = _char()
            _resolve("The Mausoleum", 0, c, seed=seed)
            assert len(c.relics) == 2
            writhe += "Writhe" in c.deck
        assert 10 < writhe < 50

    def test_leave(self):
        c = _char()
        _resolve("The Mausoleum", 1, c)
        assert c.relics == ["BurningBlood"] and "Writhe" not in c.deck


class TestVampires:
    def test_accept_loses_30pct_max_hp_and_replaces_strikes(self):
        c = _char(player_hp=80, player_max_hp=80)
        c.deck = ["Strike", "Strike+", "Defend", "Bash"]
        _resolve("Vampires", 1, c)
        assert c.player_max_hp == 56 and c.player_hp == 56
        assert c.deck == ["Defend", "Bash"] + ["Bite"] * 5

    def test_blood_vial_option(self):
        c = _char()
        assert len(_choice_labels("Vampires", c)) == 2
        c.add_relic("BloodVial")
        assert len(_choice_labels("Vampires", c)) == 3
        _resolve("Vampires", 0, c)
        assert "BloodVial" not in c.relics and c.player_max_hp == 80
        assert "Strike" not in c.deck and c.deck.count("Bite") == 5

    def test_refuse(self):
        c = _char()
        deck = list(c.deck)
        _resolve("Vampires", 2, c)
        assert c.deck == deck


# ---------------------------------------------------------------------------
# Event room (the orchestrator's EVENT handling) with a scripted agent
# ---------------------------------------------------------------------------


class _ScriptedAgent:
    """Answers pick_event_choice from a script and records every call."""

    def __init__(self, choices, *, card_pick=0, transform=None, remove=None):
        self.choices = list(choices)
        self.event_calls: list[tuple[str, list[str], dict]] = []
        self.card_offers: list[list[str]] = []
        self.card_pick = card_pick
        self.transform = list(transform or [])
        self.remove = remove
        self.battles: list[list[str]] = []

    def pick_event_choice(self, event, character, **kwargs):
        self.event_calls.append((event.event_id, [c.label for c in event.choices], kwargs))
        return self.choices.pop(0)

    def run_battle(self, combat):
        # Win instantly without taking damage.
        self.battles.append([e.name for e in combat._state.enemies])
        for e in combat._state.enemies:
            e.hp = 0
        return 0

    def pick_card(self, character, card_choices, upcoming, seed, **kwargs):
        self.card_offers.append(list(card_choices))
        if self.card_pick is None or not card_choices:
            return None
        return card_choices[self.card_pick]

    def pick_card_to_remove(self, character, **kwargs):
        return self.remove

    def pick_card_to_transform(self, character, **kwargs):
        return self.transform.pop(0) if self.transform else None

    def pick_card_to_upgrade(self, character, **kwargs):
        return None

    def pick_potion_to_discard(self, character, new_potion, **kwargs):
        return new_potion


def _result() -> RunResult:
    return RunResult(
        victory=False, floors_cleared=0, total_floors=0, final_hp=80, max_hp=80,
        damage_taken_total=0, max_hp_gained_total=0,
    )


def _run_room(monkeypatch, event_id, agent, character=None, row=10):
    monkeypatch.setattr(event_room, "random_event", lambda *a, **k: get_event(event_id))
    c = character or _char()
    res = _result()
    died, attrs = run_event_room(
        agent, c, RunRNG(7), res, act=2, fkey=17 + row, position=(row, 0),
        sts_map=None, path=[(row, 0)], step_idx=0,
    )
    return c, res, died, attrs


def _needs(name):
    if name not in enemies_mod._SPECS:
        pytest.skip(f"enemy {name} not registered yet")


class TestEventRoom:
    def test_gated_choice_hidden_and_index_mapped(self, monkeypatch):
        agent = _ScriptedAgent([0])  # first *visible* choice = Rob
        c, _, died, attrs = _run_room(monkeypatch, "Pleading Vagrant", agent, _char(gold=20))
        assert not died
        assert len(agent.event_calls[0][1]) == 2
        assert "Shame" in c.deck and c.gold == 20
        assert attrs["choice_idx"] == 1

    def test_cursed_tome_full_read(self, monkeypatch):
        agent = _ScriptedAgent([0, 0, 0, 0, 0])
        c, res, died, attrs = _run_room(monkeypatch, "Cursed Tome", agent, _char(player_hp=70))
        ids = [call[0] for call in agent.event_calls]
        assert ids == [
            "Cursed Tome", "Cursed Tome - Page 1", "Cursed Tome - Page 2",
            "Cursed Tome - Page 3", "Cursed Tome - Final Page",
        ]
        assert "reset_budget" not in agent.event_calls[0][2]
        assert all(call[2]["reset_budget"] is False for call in agent.event_calls[1:])
        assert c.player_hp == 70 - 16
        assert c.relics[-1] in CURSED_TOME_BOOKS
        assert c.seen_events == ["Cursed Tome"]
        assert res.encounter_types == ["event"] and res.floors_cleared == 1
        assert attrs["event_id"] == "Cursed Tome"

    def test_cursed_tome_can_kill(self, monkeypatch):
        agent = _ScriptedAgent([0, 0, 0])
        c, res, died, _ = _run_room(monkeypatch, "Cursed Tome", agent, _char(player_hp=3))
        assert died and c.player_hp == 0 and res.final_hp == 0
        assert len(agent.event_calls) == 3  # stopped after page 2 killed

    def test_library_pick_from_20(self, monkeypatch):
        agent = _ScriptedAgent([0], card_pick=3)
        c, _, _, _ = _run_room(monkeypatch, "The Library", agent)
        assert len(agent.card_offers) == 1 and len(agent.card_offers[0]) == 20
        assert c.deck[-1] == agent.card_offers[0][3]

    def test_library_skip(self, monkeypatch):
        agent = _ScriptedAgent([0], card_pick=None)
        c, _, _, _ = _run_room(monkeypatch, "The Library", agent)
        assert len(c.deck) == 10

    def test_augmenter_transforms_two(self, monkeypatch):
        agent = _ScriptedAgent([1], transform=["Strike", "Defend"])
        c, _, _, _ = _run_room(monkeypatch, "Augmenter", agent)
        assert c.deck.count("Strike") == 4 and c.deck.count("Defend") == 3
        assert len(c.deck) == 10

    def test_old_beggar_pays_and_removes(self, monkeypatch):
        agent = _ScriptedAgent([0], remove="Strike")
        c, _, _, _ = _run_room(monkeypatch, "Old Beggar", agent, _char(gold=100))
        assert c.gold == 25 and c.deck.count("Strike") == 4

    def test_masked_bandits_pay(self, monkeypatch):
        agent = _ScriptedAgent([0])
        c, _, _, _ = _run_room(monkeypatch, "Masked Bandits", agent, _char(gold=50))
        assert c.gold == 0 and not agent.battles

    def test_masked_bandits_fight(self, monkeypatch):
        agent = _ScriptedAgent([1], card_pick=0)
        c, res, died, attrs = _run_room(monkeypatch, "Masked Bandits", agent, _char(gold=50))
        assert not died
        assert agent.battles == [["Pointy", "Romeo", "Bear"]]
        assert 75 <= c.gold <= 85  # 25-35 bonus, no base combat gold
        assert "RedMask" in c.relics
        assert len(agent.card_offers) == 1 and c.deck[-1] == agent.card_offers[0][0]
        assert c.potions == []  # C++ reward: no potion roll
        assert res.cards_added == [c.deck[-1]]
        assert "Pointy" in attrs["enemies"]

    def test_colosseum_cowardice(self, monkeypatch):
        agent = _ScriptedAgent([0, 0])
        c, _, died, _ = _run_room(monkeypatch, "Colosseum", agent, _char(gold=0))
        assert not died
        assert agent.battles == [["BlueSlaver", "RedSlaver"]]
        assert agent.card_offers == [] and c.gold == 0 and c.relics == ["BurningBlood"]
        assert agent.event_calls[1][0] == "Colosseum - Victory?"
        assert agent.event_calls[1][2]["reset_budget"] is False

    def test_colosseum_victory(self, monkeypatch):
        _needs("Taskmaster")
        agent = _ScriptedAgent([0, 1], card_pick=0)
        c, res, died, _ = _run_room(monkeypatch, "Colosseum", agent, _char(gold=0))
        assert not died
        assert agent.battles == [["BlueSlaver", "RedSlaver"], ["Taskmaster", "GremlinNob"]]
        assert c.gold == 100
        assert c.relics[1] in RARE_RELICS and c.relics[2] in UNCOMMON_RELICS
        assert len(agent.card_offers) == 1
        assert len(res.combat_log) == 2

    def test_act1_event_unchanged_shape(self, monkeypatch):
        # Living Wall: identity view, no reset_budget kwarg, removal pick.
        agent = _ScriptedAgent([0], remove="Strike")
        c, res, died, attrs = _run_room(monkeypatch, "Living Wall", agent)
        assert agent.event_calls[0][2].keys() == {"sts_map", "current_position"}
        assert c.deck.count("Strike") == 4
        assert attrs["event_result"] == "LIVING_WALL_REMOVE"


class TestRunActEventIntegration:
    def test_run_act_event_branch_drives_act2_event(self, monkeypatch):
        """_run_act's EVENT rooms go through run_event_room (The Nest forced)."""
        from sts_env.run.orchestrator import run_act1
        from tests.test_orchestrator import _MockAgent

        monkeypatch.setattr(event_room, "random_event", lambda *a, **k: get_event("The Nest"))

        class _Agent(_MockAgent):
            def pick_event_choice(self, event, character, **kwargs):
                return 1  # Stay in Line: Ritual Dagger

        for seed in range(20):
            result = run_act1(seed, _Agent())
            n_events = result.encounter_types.count("event")
            if n_events:
                break
        assert n_events
        nest_rooms = [r for r in result.room_log if r.room_type == "event"]
        assert len(nest_rooms) == n_events
        for room in nest_rooms:
            values = {(ch.field, ch.value) for ch in room.changes}
            assert any(v == "RitualDagger" for _, v in values), room.changes


# ---------------------------------------------------------------------------
# Event combats
# ---------------------------------------------------------------------------


def _random_policy_finish(combat, seed=0, max_steps=2000):
    import random

    rnd = random.Random(seed)
    for _ in range(max_steps):
        if combat.observe().done:
            return combat.observe()
        combat.step(rnd.choice(combat.valid_actions()))
    raise AssertionError("combat did not finish")


class TestEventCombats:
    def test_masked_bandits_builds_and_finishes(self):
        combat = builder.build_combat("event", "masked_bandits_event", 11)
        names = [(e.name, e.max_hp) for e in combat._state.enemies]
        assert [n for n, _ in names] == ["Pointy", "Romeo", "Bear"]
        assert names[0][1] == 30 and 35 <= names[1][1] <= 39 and 38 <= names[2][1] <= 42
        obs = _random_policy_finish(combat)
        assert obs.done

    def test_bandit_scripts(self):
        c = Character.ironclad()
        c.player_hp = c.player_max_hp = 999
        combat = builder.build_combat("event", "masked_bandits_event", 3, character=c)
        s = combat._state
        intents = [i.intent_type.name for i in combat._intents]
        assert intents == ["ATTACK", "BUFF", "DEBUFF"]  # Pointy 5x2, Romeo Mock, Bear Hug
        assert combat._intents[0].damage == 5 and combat._intents[0].hits == 2
        from sts_env.combat.state import Action

        combat.step(Action.end_turn())
        assert s.player_powers.dexterity == -2  # Bear Hug
        assert [e.move_history[-1] for e in s.enemies] == ["Attack", "AgonizingSlash", "Lunge"]
        combat.step(Action.end_turn())
        assert s.player_powers.weak >= 1  # Agonizing Slash
        assert s.enemies[2].block == 9    # Lunge block
        assert [e.move_history[-1] for e in s.enemies] == ["Attack", "CrossSlash", "Maul"]

    def test_colosseum_slavers_builds(self):
        combat = builder.build_combat("event", "colosseum_slavers_event", 2)
        assert [e.name for e in combat._state.enemies] == ["BlueSlaver", "RedSlaver"]
        assert not combat._state.is_elite

    def test_colosseum_nobs_builds(self):
        _needs("Taskmaster")
        combat = builder.build_combat("event", "colosseum_nobs_event", 2)
        assert [e.name for e in combat._state.enemies] == ["Taskmaster", "GremlinNob"]
