"""Act 2 summoner encounters: Gremlin Leader, Bronze Automaton (+Orbs),
The Collector (+Torch Heads), The Champ.

Expected numbers/move rules: sts_lightspeed MonsterSpecific.cpp (asc 0).
"""

from __future__ import annotations

import random

import pytest

from sts_env.combat.card import Card
from sts_env.combat.encounters_bosses_act2 import automaton, champ, collector, gremlin_leader
from sts_env.combat.enemies import Intent, IntentType, pick_intent_with_state
from sts_env.combat.enemies_bosses_act2 import (
    GREMLIN_POOL,
    _BA_INTENTS,
    _BO_INTENTS,
    _CH_INTENTS,
    _GL_INTENTS,
    _TC_INTENTS,
    select_stasis_index,
)
from sts_env.combat.engine import return_stasis_card
from sts_env.combat.player_state import PlayerState
from sts_env.combat.rng import RNG
from sts_env.combat.state import Action, ActionType
from sts_env.run.builder import build_combat

BIG_HP = 10**6


def _ps(deck=None, hp=BIG_HP) -> PlayerState:
    return PlayerState(
        deck=list(deck) if deck is not None else ["Defend"] * 10,
        player_hp=hp, player_max_hp=hp, relics=[],
    )


def _force(combat, idx: int, move: str, intent) -> None:
    """Make enemy *idx* resolve *move* on the next enemy phase."""
    combat._state.enemies[idx].move_history.append(move)
    combat._intents[idx] = intent


def _end_turns(combat, n: int) -> None:
    for _ in range(n):
        combat.step(Action.end_turn())


def _play_first(combat, card_id: str, target: int) -> None:
    hand = combat._state.piles.hand
    hi = next(i for i, c in enumerate(hand) if c.card_id == card_id)
    combat.step(Action.play_card(hi, target))


# ---------------------------------------------------------------------------
# Composition / HP
# ---------------------------------------------------------------------------

class TestComposition:
    def test_gremlin_leader_layout_and_hp(self):
        for seed in range(20):
            c = gremlin_leader(seed, _ps())
            es = c._state.enemies
            assert es[0].name == "Empty"
            assert es[1].name in GREMLIN_POOL and es[2].name in GREMLIN_POOL
            assert es[1].powers.minion and es[2].powers.minion
            assert es[3].name == "GremlinLeader"
            assert 140 <= es[3].hp <= 148
            assert es[3].powers.minion_leader and not es[3].powers.minion
            assert c._state.is_elite

    def test_automaton_layout(self):
        c = automaton(1, _ps())
        es = c._state.enemies
        assert [e.name for e in es] == ["Empty", "BronzeAutomaton", "Empty"]
        assert es[1].hp == 300
        assert es[1].powers.artifact == 3
        assert es[1].powers.minion_leader

    def test_collector_layout(self):
        c = collector(1, _ps())
        es = c._state.enemies
        assert [e.name for e in es] == ["Empty", "Empty", "TheCollector"]
        assert es[2].hp == 282 and es[2].powers.minion_leader

    def test_champ_hp(self):
        c = champ(1, _ps())
        assert c._state.enemies[0].hp == 420

    @pytest.mark.parametrize("etype,eid", [
        ("elite", "Gremlin Leader"), ("boss", "automaton"), ("boss", "collector"), ("boss", "champ"),
    ])
    def test_builder_flags(self, etype, eid):
        c = build_combat(etype, eid, 3)
        assert c._state.is_elite == (etype == "elite")
        assert c._state.is_boss == (etype == "boss")


# ---------------------------------------------------------------------------
# Gremlin Leader
# ---------------------------------------------------------------------------

class TestGremlinLeader:
    def _picks(self, c, n=300, last=None):
        rng = RNG(7)
        leader = c._state.enemies[3]
        out = []
        for _ in range(n):
            leader.move_history = [last] if last else []
            pick_intent_with_state(leader, rng, 1, c._state, 3)
            out.append(leader.move_history[-1])
        return out

    def test_never_rallies_with_two_gremlins(self):
        c = gremlin_leader(0, _ps())
        picks = self._picks(c)
        assert "Rally" not in picks
        assert {"Encourage", "Stab"} <= set(picks)
        assert "Encourage" not in self._picks(c, last="Encourage")
        assert set(self._picks(c, last="Stab")) == {"Encourage"}

    def test_alone_rallies_but_not_twice(self):
        c = gremlin_leader(0, _ps())
        c._state.enemies[1].hp = 0
        c._state.enemies[2].hp = 0
        picks = self._picks(c)
        assert set(picks) == {"Rally", "Stab"}
        assert set(self._picks(c, last="Rally")) == {"Stab"}
        assert set(self._picks(c, last="Stab")) == {"Rally"}

    def test_encourage_buffs_minions_and_self(self):
        c = gremlin_leader(0, _ps())
        es = c._state.enemies
        before = [e.powers.strength for e in es]
        _force(c, 3, "Encourage", _GL_INTENTS["Encourage"])
        # Neutralise minion moves (a Shield Gremlin could shield the leader).
        for i in (1, 2):
            c._intents[i] = Intent(IntentType.BUFF)
        c.step(Action.end_turn())
        assert es[3].powers.strength == before[3] + 3
        for i in (1, 2):
            assert es[i].powers.strength == before[i] + 3
            assert es[i].block == 6
        assert es[3].block == 0  # leader gets no block from Encourage

    def test_stab_hits_three_times(self):
        c = gremlin_leader(0, _ps())
        es = c._state.enemies
        es[1].hp = es[2].hp = 0  # isolate the leader's damage
        _force(c, 3, "Stab", _GL_INTENTS["Stab"])
        hp0 = c._state.player_hp
        c.step(Action.end_turn())
        assert hp0 - c._state.player_hp == 18

    def test_leader_death_ends_combat_and_minions_flee(self):
        c = gremlin_leader(0, _ps(deck=["Strike"] * 10))
        es = c._state.enemies
        es[3].hp, es[3].block = 1, 0
        _play_first(c, "Strike", 3)
        obs = c.observe()
        assert obs.done and not obs.player_dead
        assert c.valid_actions() == []
        assert es[1].is_escaping and es[2].is_escaping

    def test_killing_minions_does_not_end_combat(self):
        c = gremlin_leader(0, _ps(deck=["Strike"] * 10))
        es = c._state.enemies
        es[1].hp, es[2].hp = 0, 1
        es[2].block = 0
        _play_first(c, "Strike", 2)
        assert not c.observe().done


# ---------------------------------------------------------------------------
# Bronze Automaton + Bronze Orb
# ---------------------------------------------------------------------------

class TestBronzeAutomaton:
    def test_script(self):
        c = automaton(5, _ps())
        _end_turns(c, 12)
        assert c._state.enemies[1].move_history == [
            "SpawnOrbs", "Flail", "Boost", "Flail", "Boost", "HyperBeam", "Stunned",
            "Flail", "Boost", "Flail", "Boost", "HyperBeam", "Stunned",
        ]

    def test_spawn_orbs_turn_one(self):
        c = automaton(5, _ps())
        hp0 = c._state.player_hp
        c.step(Action.end_turn())
        es = c._state.enemies
        assert es[0].name == "BronzeOrb" and es[2].name == "BronzeOrb"
        for i in (0, 2):
            assert 52 <= es[i].hp <= 58 and es[i].powers.minion
            assert len(es[i].move_history) == 1  # rolled, did not act
        assert c._state.player_hp == hp0  # Spawn deals nothing; orbs idle
        obs = c.observe()
        assert obs.enemies[0].powers["minion"] is True

    def test_boost_hyperbeam_and_stun(self):
        c = automaton(5, _ps())
        c.step(Action.end_turn())  # spawn
        for i in (0, 2):
            c._state.enemies[i].hp = 0  # isolate the automaton
        a = c._state.enemies[1]
        losses = []
        for _ in range(6):  # Flail, Boost, Flail, Boost, HyperBeam, Stunned
            hp0 = c._state.player_hp
            c.step(Action.end_turn())
            losses.append(hp0 - c._state.player_hp)
            if a.move_history[-2] == "Boost":
                assert a.block == 9
        assert losses == [14, 0, 7 * 2 + 3 * 2, 0, 45 + 6, 0]
        assert a.powers.strength == 6

    def test_orb_beam_and_support_beam(self):
        c = automaton(5, _ps())
        c.step(Action.end_turn())
        es = c._state.enemies
        es[2].hp = 0
        _force(c, 0, "SupportBeam", _BO_INTENTS["SupportBeam"])
        _force(c, 1, "Boost", _BA_INTENTS["Boost"])
        c.step(Action.end_turn())
        assert es[1].block == 9 + 12
        _force(c, 0, "Beam", _BO_INTENTS["Beam"])
        _force(c, 1, "Stunned", _BA_INTENTS["Stunned"])
        hp0 = c._state.player_hp
        c.step(Action.end_turn())
        assert hp0 - c._state.player_hp == 8

    def test_orb_uses_stasis_at_most_once(self):
        c = automaton(9, _ps())
        _end_turns(c, 25)
        for i in (0, 2):
            assert c._state.enemies[i].move_history.count("Stasis") <= 1

    def test_automaton_death_wins_with_orbs_alive(self):
        c = automaton(5, _ps(deck=["Strike"] * 10))
        c.step(Action.end_turn())
        es = c._state.enemies
        es[1].hp, es[1].block = 1, 0
        _play_first(c, "Strike", 1)
        assert c.observe().done
        assert es[0].alive and es[0].is_escaping


class TestStasis:
    def _after_spawn(self, deck=None):
        c = automaton(5, _ps(deck=deck or ["Strike"] * 10))
        c.step(Action.end_turn())
        c._state.enemies[2].hp = 0  # only orb 0 matters
        _force(c, 1, "Stunned", _BA_INTENTS["Stunned"])
        return c

    def test_takes_rarest_card_from_draw_and_returns_on_death(self):
        c = self._after_spawn()
        st = c._state
        st.piles.draw = [Card("Strike"), Card("Anger"), Card("Bludgeon"), Card("Dropkick")]
        _force(c, 0, "Stasis", _BO_INTENTS["Stasis"])
        c.step(Action.end_turn())
        orb = st.enemies[0]
        assert orb.stasis_card is not None and orb.stasis_card.card_id == "Bludgeon"
        assert orb.misc == 1
        all_cards = st.piles.draw + st.piles.hand + st.piles.discard + st.piles.exhaust
        assert "Bludgeon" not in [x.card_id for x in all_cards]
        assert c.observe().enemies[0].powers["stasis_card"] == "Bludgeon"

        orb.hp, orb.block = 1, 0
        _play_first(c, "Strike", 0)
        assert orb.stasis_card is None
        assert "Bludgeon" in [x.card_id for x in st.piles.hand]

    def test_uses_discard_when_draw_empty(self):
        c = self._after_spawn()
        st = c._state
        st.piles.hand = []
        st.piles.draw = []
        st.piles.discard = [Card("Strike"), Card("Anger"), Card("Strike")]
        _force(c, 0, "Stasis", _BO_INTENTS["Stasis"])
        c.step(Action.end_turn())
        assert st.enemies[0].stasis_card.card_id == "Anger"

    def test_noop_when_no_cards(self):
        c = self._after_spawn()
        st = c._state
        st.piles.hand, st.piles.draw, st.piles.discard = [], [], []
        _force(c, 0, "Stasis", _BO_INTENTS["Stasis"])
        c.step(Action.end_turn())
        assert st.enemies[0].stasis_card is None
        assert st.enemies[0].misc == 1  # still counts as used

    def test_selection_tiers(self):
        rng = RNG(0)
        cards = [Card("Strike"), Card("Anger"), Card("Dropkick"), Card("Defend")]
        assert all(select_stasis_index(cards, rng) == 2 for _ in range(20))
        cards = [Card("Strike"), Card("Anger"), Card("Defend")]
        assert all(select_stasis_index(cards, rng) == 1 for _ in range(20))
        basics = [Card("Strike"), Card("Defend"), Card("Bash")]
        assert {select_stasis_index(basics, rng) for _ in range(60)} == {0, 1, 2}

    def test_return_to_discard_when_hand_full(self):
        c = self._after_spawn()
        st = c._state
        orb = st.enemies[0]
        orb.stasis_card = Card("Bludgeon")
        st.piles.hand = [Card("Strike") for _ in range(10)]
        orb.hp = 0
        return_stasis_card(st, orb)
        assert st.piles.discard[-1].card_id == "Bludgeon"
        assert len(st.piles.hand) == 10

    def test_clone_independent_with_stasis_card(self):
        c = self._after_spawn()
        st = c._state
        st.piles.draw = [Card("Strike"), Card("Bludgeon")]
        _force(c, 0, "Stasis", _BO_INTENTS["Stasis"])
        c.step(Action.end_turn())
        clone = c.clone()
        cst = clone._state
        assert cst.enemies[0].stasis_card is not st.enemies[0].stasis_card
        assert cst.enemies[0].stasis_card.card_id == "Bludgeon"
        cst.enemies[0].hp, cst.enemies[0].block = 1, 0
        _play_first(clone, "Strike", 0)
        assert "Bludgeon" in [x.card_id for x in cst.piles.hand]
        assert st.enemies[0].stasis_card.card_id == "Bludgeon"
        assert "Bludgeon" not in [x.card_id for x in st.piles.hand]


# ---------------------------------------------------------------------------
# The Collector + Torch Head
# ---------------------------------------------------------------------------

class TestCollector:
    def test_spawn_then_mega_debuff_turn_four(self):
        c = collector(2, _ps())
        assert c.observe().enemies[2].intent_type == "BUFF"
        hp0 = c._state.player_hp
        c.step(Action.end_turn())
        es = c._state.enemies
        assert es[0].name == "TorchHead" and es[1].name == "TorchHead"
        for i in (0, 1):
            assert 38 <= es[i].hp <= 40 and es[i].powers.minion
            assert es[i].move_history == ["Tackle"]
        assert c._state.player_hp == hp0
        _end_turns(c, 3)
        assert es[2].move_history[0] == "Spawn"
        assert es[2].move_history[3] == "MegaDebuff"

    def test_mega_debuff_values(self):
        c = collector(2, _ps())
        c.step(Action.end_turn())
        _force(c, 2, "MegaDebuff", _TC_INTENTS["MegaDebuff"])
        c.step(Action.end_turn())
        p = c._state.player_powers
        # applied during the enemy phase, then the player's own tick has not run yet
        assert (p.weak, p.vulnerable, p.frail) == (3, 3, 3)

    def test_torch_head_tackle(self):
        c = collector(2, _ps())
        c.step(Action.end_turn())
        es = c._state.enemies
        es[1].hp = 0
        _force(c, 2, "Buff", _TC_INTENTS["Buff"])
        hp0 = c._state.player_hp
        c.step(Action.end_turn())
        assert hp0 - c._state.player_hp == 7
        assert es[0].powers.strength == 3
        assert es[2].powers.strength == 3 and es[2].block == 15

    def test_resummon_fills_dead_slot(self):
        c = collector(2, _ps())
        c.step(Action.end_turn())
        es = c._state.enemies
        es[1].hp = 0  # one torch head dead
        _force(c, 2, "Spawn", _TC_INTENTS["Spawn"])
        c.step(Action.end_turn())
        assert es[1] is not None and c._state.enemies[1].alive
        assert c._state.enemies[1].name == "TorchHead"
        assert c._state.enemies[1].move_history == ["Tackle"]
        assert len(c._state.enemies[0].move_history) == 2  # survivor acted this round

    def test_no_spawn_when_two_torch_heads_alive(self):
        c = collector(2, _ps())
        _end_turns(c, 30)
        h = c._state.enemies[2].move_history
        assert "Spawn" not in h[1:]  # nobody died → never re-summons

    def test_collector_death_ends_combat(self):
        c = collector(2, _ps(deck=["Strike"] * 10))
        c.step(Action.end_turn())
        es = c._state.enemies
        es[2].hp, es[2].block = 1, 0
        _play_first(c, "Strike", 2)
        assert c.observe().done


# ---------------------------------------------------------------------------
# The Champ
# ---------------------------------------------------------------------------

class TestChamp:
    def test_taunt_every_fourth_turn(self):
        c = champ(4, _ps())
        _end_turns(c, 8)
        h = c._state.enemies[0].move_history
        assert h[3] == "Taunt" and h[7] == "Taunt"

    def test_defensive_stance_block_and_metallicize(self):
        c = champ(4, _ps())
        ch = c._state.enemies[0]
        _force(c, 0, "DefensiveStance", _CH_INTENTS["DefensiveStance"])
        c.step(Action.end_turn())
        assert ch.powers.enemy_metallicize == 5
        assert ch.block == 15 + 5
        assert c.observe().enemies[0].powers["enemy_metallicize"] == 5
        _force(c, 0, "Gloat", _CH_INTENTS["Gloat"])
        c.step(Action.end_turn())
        assert ch.block == 5 and ch.powers.strength == 3

    def test_defensive_stance_at_most_twice(self):
        for seed in range(5):
            c = champ(seed, _ps())
            _end_turns(c, 60)
            assert c._state.enemies[0].move_history.count("DefensiveStance") <= 2

    def test_face_slap_and_taunt_debuffs(self):
        c = champ(4, _ps())
        _force(c, 0, "FaceSlap", _CH_INTENTS["FaceSlap"])
        hp0 = c._state.player_hp
        c.step(Action.end_turn())
        p = c._state.player_powers
        assert hp0 - c._state.player_hp == 12
        assert (p.frail, p.vulnerable) == (2, 2)

    def test_anger_phase_then_execute_cycle(self):
        c = champ(4, _ps())
        ch = c._state.enemies[0]
        ch.hp = 209  # < 420 // 2
        ch.powers.weak = 5
        ch.powers.vulnerable = 5
        ch.powers.strength = -3
        _force(c, 0, "HeavySlash", _CH_INTENTS["HeavySlash"])
        c.step(Action.end_turn())
        assert ch.move_history[-1] == "Anger"
        c.step(Action.end_turn())
        assert ch.powers.weak == 0 and ch.powers.vulnerable == 0
        assert ch.powers.strength == 6
        assert ch.misc & 0x4
        _end_turns(c, 7)
        post = ch.move_history[ch.move_history.index("Anger") + 1:]
        assert post[0] == "Execute"
        for i, m in enumerate(post):
            if i % 3 == 0:
                assert m == "Execute"
            else:
                assert m != "Execute"
        assert "Taunt" not in post and "Anger" not in post

    def test_execute_hits_twice(self):
        c = champ(4, _ps())
        _force(c, 0, "Execute", _CH_INTENTS["Execute"])
        hp0 = c._state.player_hp
        c.step(Action.end_turn())
        assert hp0 - c._state.player_hp == 20

    def test_anger_not_before_half(self):
        c = champ(4, _ps())
        c._state.enemies[0].hp = 210
        _end_turns(c, 3)
        assert "Anger" not in c._state.enemies[0].move_history


# ---------------------------------------------------------------------------
# Smoke: builder + seeded random policy terminates deterministically
# ---------------------------------------------------------------------------

def _random_run(etype: str, eid: str, seed: int, cap: int = 5000):
    c = build_combat(etype, eid, seed)
    r = random.Random(seed * 31 + 7)
    trace = []
    steps = 0
    while not c.observe().done and steps < cap:
        acts = c.valid_actions()
        a = r.choice(acts)
        c.step(a)
        trace.append((a.action_type, a.hand_index, a.target_index, c._state.player_hp,
                      tuple(e.hp for e in c._state.enemies)))
        steps += 1
    return c, trace


@pytest.mark.parametrize("etype,eid", [
    ("elite", "Gremlin Leader"), ("boss", "automaton"), ("boss", "collector"), ("boss", "champ"),
])
@pytest.mark.parametrize("seed", [0, 11])
def test_random_policy_smoke(etype, eid, seed):
    c1, t1 = _random_run(etype, eid, seed)
    c2, t2 = _random_run(etype, eid, seed)
    assert c1.observe().done, "combat did not finish within the step cap"
    assert t1 == t2
    assert c1.observe() == c2.observe()
