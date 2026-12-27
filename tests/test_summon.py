"""Generic SUMMON infrastructure in Combat (engine._summon_enemy / move hooks)
and minion-leader win condition.

C++ references: Actions.cpp SummonGremlins / SpawnTorchHeads,
MonsterSpecific.cpp spawnBronzeOrbs (spawned monsters roll a move at spawn and
do not act in the enemy phase they appear in), Monster.cpp Monster::die
(MINION_LEADER death → PLAYER_VICTORY).
"""

from __future__ import annotations

from sts_env.combat import Combat
from sts_env.combat.encounters_bosses_act2 import collector, gremlin_leader
from sts_env.combat.enemies_bosses_act2 import _GL_INTENTS, _TC_INTENTS, GREMLIN_POOL
from sts_env.combat.events import Event
from sts_env.combat.player_state import PlayerState
from sts_env.combat.state import Action

import pytest

BIG_HP = 10**6


def _ps(deck=None) -> PlayerState:
    return PlayerState(deck=list(deck or ["Defend"] * 10), player_hp=BIG_HP,
                       player_max_hp=BIG_HP, relics=[])


def _force(combat, idx, move, intent):
    combat._state.enemies[idx].move_history.append(move)
    combat._intents[idx] = intent


def _snapshot(c: Combat):
    st = c._state
    return (
        st.player_hp, st.turn,
        tuple((e.name, e.hp, e.block, e.powers.strength, e.powers.minion,
               tuple(e.move_history), e.is_escaping) for e in st.enemies),
        tuple(c._intents),
        tuple(x.card_id for x in st.piles.hand),
    )


class TestSummonEnemy:
    def test_fills_empty_slot_with_full_setup(self):
        c = Combat(_ps(), ["Empty", "Cultist"], seed=3)
        e = c._summon_enemy("MadGremlin", 0, minion=True)
        assert c._state.enemies[0] is e
        assert 20 <= e.hp <= 24 and e.hp == e.max_hp
        assert e.powers.minion
        assert e.powers.angry == 1  # pre-battle hook ran
        assert e.move_history == ["Scratch"]  # first intent picked
        assert c.observe().enemies[0].intent_type == "ATTACK"
        assert "tick_vulnerable" in c._state.subscribers[Event.TURN_START][0]
        # targetable now
        assert any(a.target_index == 0 for a in c.valid_actions())

    def test_refuses_live_slot(self):
        c = Combat(_ps(), ["Cultist"], seed=3)
        with pytest.raises(ValueError):
            c._summon_enemy("TorchHead", 0)

    def test_dead_slot_drops_stale_subscriptions(self):
        c = Combat(_ps(), ["AcidSlimeL", "Empty"], seed=3)
        st = c._state
        assert "slime_split" in st.subscribers[Event.HP_LOSS][0]
        st.enemies[0].hp = 0
        c._summon_enemy("TorchHead", 0)
        assert "slime_split" not in st.subscribers[Event.HP_LOSS][0]
        assert "tick_weak" in st.subscribers[Event.TURN_START][0]

    def test_summoned_vulnerable_ticks(self):
        c = Combat(_ps(), ["Empty", "Cultist"], seed=3)
        e = c._summon_enemy("TorchHead", 0)
        e.powers.vulnerable = 2
        c.step(Action.end_turn())  # summoned outside enemy phase → acts this round
        assert e.powers.vulnerable == 1
        assert e.move_history == ["Tackle", "Tackle"]


class TestSummonTiming:
    def test_rally_summons_into_open_slots_and_waits_a_turn(self):
        c = gremlin_leader(0, _ps())
        es = c._state.enemies
        es[1].hp = 0
        es[2].hp = 0
        _force(c, 3, "Rally", _GL_INTENTS["Rally"])
        c.step(Action.end_turn())
        es = c._state.enemies
        assert es[0].name == "Empty"
        for i in (1, 2):
            assert es[i].name in GREMLIN_POOL and es[i].alive and es[i].powers.minion
            assert len(es[i].move_history) == 1  # spawned with intent, did not act
        obs = c.observe()
        assert obs.enemies[1].intent_type != "NONE"
        hist = [list(es[i].move_history) for i in (1, 2)]
        c.step(Action.end_turn())
        for i, h in zip((1, 2), hist):
            assert len(c._state.enemies[i].move_history) == len(h) + 1  # acts next turn

    def test_rally_with_one_survivor_uses_slots_2_then_0(self):
        c = gremlin_leader(0, _ps())
        es = c._state.enemies
        survivor = es[1]
        es[2].hp = 0  # slot 1 alive, slot 2 dead → search order 1, 2, 0 picks 2 and 0
        _force(c, 3, "Rally", _GL_INTENTS["Rally"])
        c.step(Action.end_turn())
        es = c._state.enemies
        assert es[1] is survivor
        assert es[2].name in GREMLIN_POOL and es[2].alive
        assert es[0].name in GREMLIN_POOL and es[0].alive

    def test_collector_spawn_after_summoner_slot_order(self):
        """Torch heads land in slots before the Collector (2): intents must be
        installed even though those indices were already processed."""
        c = collector(8, _ps())
        c.step(Action.end_turn())
        obs = c.observe()
        assert obs.enemies[0].intent_type == "ATTACK"
        assert obs.enemies[1].intent_type == "ATTACK"
        assert obs.enemies[0].intent_damage == 7


class TestCloneDuringSummons:
    def test_clone_before_summon_is_independent(self):
        c = gremlin_leader(0, _ps())
        es = c._state.enemies
        es[1].hp = es[2].hp = 0
        _force(c, 3, "Rally", _GL_INTENTS["Rally"])
        clone = c.clone()
        before = _snapshot(c)
        clone.step(Action.end_turn())
        assert _snapshot(c) == before
        assert c._state.enemies[1].hp == 0
        assert clone._state.enemies[1].alive
        # Same action from the same state → identical result (RNG cloned too).
        c.step(Action.end_turn())
        assert _snapshot(c) == _snapshot(clone)

    def test_clone_after_summon_shares_nothing(self):
        c = collector(8, _ps())
        c.step(Action.end_turn())
        clone = c.clone()
        for a, b in zip(c._state.enemies, clone._state.enemies):
            assert a is not b and a.powers is not b.powers
            assert a.move_history is not b.move_history
        clone._state.enemies[0].hp = 0
        _force(clone, 2, "Spawn", _TC_INTENTS["Spawn"])
        clone.step(Action.end_turn())
        assert c._state.enemies[0].hp > 0
        assert len(c._state.enemies[0].move_history) == 1


class TestMinionLeader:
    def test_leader_dead_is_done_even_without_reap(self):
        c = gremlin_leader(0, _ps())
        c._state.enemies[3].hp = 0  # e.g. killed by a non-attack damage path
        assert c.observe().done
        assert c.valid_actions() == []

    def test_non_leader_multi_enemy_unchanged(self):
        c = Combat(_ps(), ["Cultist", "JawWorm"], seed=1)
        c._state.enemies[0].hp = 0
        assert not c.observe().done
