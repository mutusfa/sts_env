"""Act-generic run layer: per-act pools, queues, maps, floor keys."""

from __future__ import annotations

from sts_env.run.builder import _ENCOUNTER_FACTORY_MAP
from sts_env.run.encounter_queue import ACT_POOLS, EncounterQueue
from sts_env.run.events import event_pool
from sts_env.run.map import generate_map
from sts_env.run.character import Character, act_floor_offset
from sts_env.run.rng_streams import RunRNG


def test_every_pool_encounter_has_a_factory() -> None:
    for act, pools in ACT_POOLS.items():
        for enc_id in (*pools.weak, *pools.strong, *pools.elites, *pools.bosses):
            assert enc_id in _ENCOUNTER_FACTORY_MAP, (act, enc_id)


def test_act2_queue_has_two_weak_then_strong() -> None:
    pools = ACT_POOLS[2]
    for seed in range(50):
        q = EncounterQueue(RunRNG(seed), act=2)
        assert all(e in pools.weak for e in q.monster_list[:2])
        assert all(e in pools.strong for e in q.monster_list[2:])
        assert len(q.monster_list) == 2 + 1 + 12
        assert set(q.elite_list) <= set(pools.elites)
        assert q.boss in pools.bosses


def test_act2_possible_encounters_leave_weak_phase_after_two() -> None:
    q = EncounterQueue(RunRNG(0), act=2)
    poss = q.possible_encounters(["chosen"], [])
    assert poss["monster_weak"]
    poss = q.possible_encounters(["chosen", "three_byrds"], ["Slavers"])
    assert poss["monster_weak"] == []
    assert "Slavers" not in poss["elite"]
    assert poss["boss"] == q.boss


def test_act_streams_are_independent() -> None:
    rng = RunRNG(7)
    assert generate_map(7, act=1).nodes != generate_map(7, act=2).nodes
    q1, q2 = EncounterQueue(rng, act=1), EncounterQueue(rng, act=2)
    assert set(q1.monster_list).isdisjoint(q2.monster_list)


def test_floor_offsets_skip_boss_relic_room() -> None:
    assert act_floor_offset(1) == 0
    # Act 1 rows 0..15 are floors 1..16; floor 17 is the boss-relic room.
    assert act_floor_offset(2) + 1 == 18


def test_map_position_is_act_relative() -> None:
    c = Character.ironclad()
    assert c.map_position is None
    c.act, c.floor, c.map_x = 2, 18, 4
    assert c.map_position == (0, 4)
    c.act, c.floor, c.map_x = 1, 16, 3
    assert c.map_position == (15, 3)


def test_shrines_shared_but_act1_events_not_in_act2() -> None:
    act1, act2 = set(event_pool(1)), set(event_pool(2))
    assert {"Match and Keep", "Golden Shrine", "Wheel of Change"} <= act1 & act2
    assert "Big Fish" in act1 and "Big Fish" not in act2
