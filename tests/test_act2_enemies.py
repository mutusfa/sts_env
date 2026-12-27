"""Act 2 (The City) hallway enemies, Slavers / Book of Stabbing elites and the
Snecko Eye relic.  Numbers are asc-0 values from sts_lightspeed
(MonsterSpecific.cpp / Monster.cpp / MonsterIds.h)."""

from __future__ import annotations

import random

import pytest

from sts_env.combat import Action, Combat
from sts_env.combat import encounters_act2 as enc2
from sts_env.combat import enemies_act2 as e2
from sts_env.combat.card import Card
from sts_env.combat.enemies import Intent, IntentType, get_spec, pick_intent, pick_intent_with_state, roll_hp
from sts_env.combat.player_state import PlayerState
from sts_env.combat.rng import RNG
from sts_env.combat.state import EnemyState
from sts_env.run.builder import build_combat


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ps(deck: list[str] | None = None, **kw) -> PlayerState:
    return PlayerState(deck=deck or ["Strike"] * 10, relics=kw.pop("relics", []), **kw)


def _hand(c: Combat, *card_ids: str, energy: int = 10) -> None:
    s = c._state
    s.piles.hand = [Card(cid) for cid in card_ids]
    s.energy = energy


def _play(c: Combat, hand_index: int = 0, target: int = 0) -> None:
    c.step(Action.play_card(hand_index, target))


def _force(c: Combat, idx: int, move: str, intent: Intent) -> None:
    """Install a specific move as the enemy's current intent (as a picker would)."""
    c._state.enemies[idx].move_history.append(move)
    c._intents[idx] = intent


def _end_turn(c: Combat) -> None:
    c.step(Action.end_turn())


def _moves(name: str, seed: int, n: int = 60) -> list[str]:
    enemy = EnemyState(name=name, hp=100, max_hp=100)
    rng = RNG(seed)
    for t in range(n):
        pick_intent(enemy, rng, t)
    return enemy.move_history


def _max_run(seq: list[str], move: str) -> int:
    best = cur = 0
    for m in seq:
        cur = cur + 1 if m == move else 0
        best = max(best, cur)
    return best


def _count_cards(c: Combat, card_id: str) -> int:
    p = c._state.piles
    return sum(1 for pile in (p.draw, p.hand, p.discard, p.exhaust) for x in pile if x.card_id == card_id)


# ---------------------------------------------------------------------------
# HP ranges (MonsterIds.h monsterHpRange, asc 0 column)
# ---------------------------------------------------------------------------

_HP = {
    "SphericGuardian": (20, 20), "Chosen": (95, 99), "ShelledParasite": (68, 72),
    "Byrd": (25, 31), "Centurion": (76, 80), "Mystic": (48, 56), "SnakePlant": (75, 79),
    "Snecko": (114, 120), "Taskmaster": (54, 60), "BookOfStabbing": (160, 164),
    "Looter": (44, 48), "Mugger": (48, 52), "Sentry": (38, 42),
}


@pytest.mark.parametrize("name,rng_range", sorted(_HP.items()))
def test_hp_range(name, rng_range):
    lo, hi = rng_range
    spec = get_spec(name)
    assert (spec.hp_min, spec.hp_max) == (lo, hi)
    rolls = {roll_hp(name, RNG(s)) for s in range(400)}
    assert min(rolls) == lo and max(rolls) == hi


# ---------------------------------------------------------------------------
# Move patterns
# ---------------------------------------------------------------------------

def test_spheric_guardian_script():
    seq = _moves("SphericGuardian", 0, 7)
    assert seq == ["Activate", "AttackDebuff", "Slam", "Harden", "Slam", "Harden", "Slam"]


@pytest.mark.parametrize("seed", range(20))
def test_chosen_pattern(seed):
    seq = _moves("Chosen", seed)
    assert seq[:2] == ["Poke", "Hex"]
    assert "Hex" not in seq[2:]
    for prev, cur in zip(seq[2:], seq[3:]):
        if prev in ("Debilitate", "Drain"):
            assert cur in ("Zap", "Poke")
        else:
            assert cur in ("Debilitate", "Drain")


@pytest.mark.parametrize("seed", range(20))
def test_shelled_parasite_pattern(seed):
    seq = _moves("ShelledParasite", seed)
    assert seq[0] in ("DoubleStrike", "Suck")
    assert _max_run(seq, "Fell") <= 1
    assert _max_run(seq, "DoubleStrike") <= 2
    assert _max_run(seq, "Suck") <= 2
    assert {"Fell", "DoubleStrike", "Suck"} <= set(seq)


@pytest.mark.parametrize("seed", range(20))
def test_byrd_pattern(seed):
    seq = _moves("Byrd", seed)
    assert seq[0] in ("Caw", "Peck")
    assert _max_run(seq, "Peck") <= 2
    assert _max_run(seq, "Swoop") <= 1
    assert _max_run(seq, "Caw") <= 1


@pytest.mark.parametrize("seed", range(20))
def test_snake_plant_pattern(seed):
    seq = _moves("SnakePlant", seed)
    assert _max_run(seq, "Chomp") <= 2
    assert _max_run(seq, "Spores") <= 1


@pytest.mark.parametrize("seed", range(20))
def test_snecko_pattern(seed):
    seq = _moves("Snecko", seed)
    assert seq[0] == "PerplexingGlare"
    assert "PerplexingGlare" not in seq[1:]
    assert _max_run(seq, "Bite") <= 2


@pytest.mark.parametrize("seed", range(20))
def test_book_of_stabbing_pattern(seed):
    enemy = EnemyState(name="BookOfStabbing", hp=160, max_hp=160)
    enemy.misc = 1
    rng = RNG(seed)
    hits = []
    for t in range(40):
        intent = pick_intent(enemy, rng, t)
        if enemy.move_history[-1] == "MultiStab":
            assert intent.damage == 6
            hits.append(intent.hits)
        else:
            assert intent.damage == 21 and intent.hits == 1
    seq = enemy.move_history
    assert _max_run(seq, "MultiStab") <= 2
    assert _max_run(seq, "SingleStab") <= 1
    # Multi-stab hit count escalates by one every Multi Stab, starting at 2.
    assert hits == list(range(2, 2 + len(hits)))


def test_taskmaster_always_whips():
    seq = _moves("Taskmaster", 0, 10)
    assert set(seq) == {"ScouringWhip"}


@pytest.mark.parametrize("seed", range(10))
def test_centurion_pattern_depends_on_mystic(seed):
    c = enc2.centurion_and_healer(seed, _ps())
    s = c._state
    cent = s.enemies[0]
    rng = RNG(seed)
    for t in range(40):
        pick_intent_with_state(cent, rng, t, s, 0)
    seq = list(cent.move_history)
    assert "Fury" not in seq
    assert _max_run(seq, "Slash") <= 2 and _max_run(seq, "Defend") <= 2
    s.enemies[1].hp = 0  # Mystic dead → Fury replaces Defend
    cent.move_history.clear()
    for t in range(40):
        pick_intent_with_state(cent, rng, t, s, 0)
    assert "Defend" not in cent.move_history
    assert _max_run(cent.move_history, "Fury") <= 2


@pytest.mark.parametrize("seed", range(10))
def test_mystic_pattern(seed):
    c = enc2.centurion_and_healer(seed, _ps())
    s = c._state
    mystic = s.enemies[1]
    mystic.move_history.clear()
    rng = RNG(seed)
    for t in range(40):
        pick_intent_with_state(mystic, rng, t, s, 1)
    seq = mystic.move_history
    assert "Heal" not in seq  # nobody missing >= 16 HP
    assert _max_run(seq, "AttackDebuff") <= 2 and _max_run(seq, "Buff") <= 2
    s.enemies[0].hp = s.enemies[0].max_hp - 16
    pick_intent_with_state(mystic, rng, 41, s, 1)
    assert seq[-1] == "Heal"


def test_sentry_opens_with_bolt_in_sentry_and_sphere():
    c = enc2.sentry_and_sphere(0, _ps())
    assert c._state.enemies[0].move_history == ["Bolt"]
    assert c._state.enemies[1].move_history == ["Activate"]


# ---------------------------------------------------------------------------
# Mechanics
# ---------------------------------------------------------------------------

def test_spheric_guardian_barricade_and_artifact():
    c = enc2.spheric_guardian(0, _ps(["Bash"] * 10))
    sg = c._state.enemies[0]
    assert sg.block == 40 and sg.powers.artifact == 3 and sg.powers.barricade
    _hand(c, "Bash")
    _play(c)                      # 8 dmg into block; Vulnerable eaten by Artifact
    assert sg.block == 32 and sg.powers.vulnerable == 0 and sg.powers.artifact == 2
    _end_turn(c)                  # Activate: +25, block NOT wiped
    assert sg.block == 57


def test_byrd_flight_halves_damage_and_grounds():
    c = enc2.three_byrds(0, _ps())
    s = c._state
    byrd = s.enemies[0]
    hp0 = byrd.hp
    _hand(c, "Strike", "Strike", "Strike", "Strike")
    _play(c)
    assert byrd.hp == hp0 - 3 and byrd.powers.flight == 2
    _play(c)
    _play(c)
    assert byrd.powers.flight == 0 and byrd.hp == hp0 - 9
    obs = c.observe()
    assert obs.enemies[0].intent_type == "STUN" and obs.enemies[0].powers["flight"] == 0
    _play(c)                      # grounded → full damage
    assert byrd.hp == hp0 - 15
    _end_turn(c)                  # Stunned: no attack; next is Headbutt
    assert byrd.move_history[-1] == "Headbutt" and byrd.powers.flight == 0
    assert c._intents[0].damage == 3
    _end_turn(c)                  # Headbutt → Fly
    assert byrd.move_history[-1] == "Fly"
    _end_turn(c)                  # Fly: Flight back to 3
    assert byrd.powers.flight == 3


def test_byrd_flight_resets_at_start_of_its_turn():
    c = enc2.three_byrds(1, _ps())
    byrd = c._state.enemies[0]
    _hand(c, "Strike")
    _play(c)
    assert byrd.powers.flight == 2
    _end_turn(c)
    assert byrd.powers.flight == 3


def test_byrd_blocked_hit_keeps_flight():
    c = enc2.three_byrds(2, _ps())
    byrd = c._state.enemies[0]
    byrd.block = 10
    _hand(c, "Strike")
    _play(c)
    assert byrd.powers.flight == 3 and byrd.block == 7


def test_shelled_parasite_plated_armor_and_stun():
    c = enc2.shell_parasite(0, _ps())
    sp = c._state.enemies[0]
    assert sp.powers.plated_armor == 14 and sp.block == 14
    sp.block = 0
    _hand(c, "Strike", "Strike")
    _play(c)
    assert sp.powers.plated_armor == 13
    assert c._intents[0].intent_type != IntentType.STUN
    sp.powers.plated_armor = 1
    _play(c)
    assert sp.powers.plated_armor == 0
    assert c._intents[0].intent_type == IntentType.STUN and sp.move_history[-1] == "Stunned"
    hp = c._state.player_hp
    _end_turn(c)
    assert c._state.player_hp == hp       # stunned: no attack
    # C++ STUNNED: setMove(FELL); rollMove → Fell recorded, next move rolled after it
    assert sp.move_history[-3:-1] == ["Stunned", "Fell"]
    assert sp.move_history[-1] in ("DoubleStrike", "Suck")


def test_shelled_parasite_plated_armor_block_at_end_of_its_turn():
    c = enc2.shell_parasite(3, _ps())
    sp = c._state.enemies[0]
    _end_turn(c)
    assert sp.block == 14


def test_shelled_parasite_suck_heals_by_unblocked_damage():
    c = enc2.shell_parasite(0, _ps())
    s = c._state
    sp = s.enemies[0]
    sp.hp = sp.max_hp - 30
    _force(c, 0, "Suck", e2._SP_INTENTS["Suck"])
    s.player_block = 4
    _end_turn(c)
    assert sp.hp == sp.max_hp - 30 + 6


def test_snake_plant_malleable_grows_defers_and_resets():
    c = enc2.snake_plant(0, _ps(["TwinStrike"] * 10))
    s = c._state
    sp = s.enemies[0]
    hp0 = sp.hp
    _hand(c, "TwinStrike", "Strike", "Strike")
    _play(c)                      # 5x2: both hits land, block queued after the card
    assert sp.hp == hp0 - 10
    assert sp.block == 3 + 4 and sp.powers.malleable == 5
    _play(c)                      # 6 vs 7 block: fully blocked → no trigger
    assert sp.block == 1 and sp.powers.malleable == 5
    _play(c)                      # 6 vs 1 block: 5 unblocked → +5 block
    assert sp.hp == hp0 - 15 and sp.block == 5 and sp.powers.malleable == 6
    _end_turn(c)
    assert sp.powers.malleable == 3


def test_chosen_hex_adds_dazed_on_non_attack():
    c = enc2.chosen(0, _ps(["Strike"] * 5 + ["Defend"] * 5))
    s = c._state
    _force(c, 0, "Hex", e2._CH_INTENTS["Hex"])
    _end_turn(c)
    assert s.player_powers.hex and c.observe().player_powers["hex"]
    _hand(c, "Strike", "Defend")
    _play(c)                      # Attack: no Dazed
    assert _count_cards(c, "Dazed") == 0
    _play(c)                      # Skill: Dazed shuffled into draw pile
    assert sum(1 for x in s.piles.draw if x.card_id == "Dazed") == 1


def test_chosen_drain_weak_and_strength():
    c = enc2.chosen(0, _ps())
    _force(c, 0, "Drain", e2._CH_INTENTS["Drain"])
    _end_turn(c)
    assert c._state.enemies[0].powers.strength == 3
    assert c._state.player_powers.weak == 3


def test_book_painful_stabs_wounds_only_on_unblocked_hits():
    c = enc2.book_of_stabbing(0, _ps())
    s = c._state
    s.enemies[0].misc = 3
    _force(c, 0, "MultiStab", Intent(IntentType.ATTACK, damage=6, hits=3))
    s.player_block = 12           # first two hits blocked
    _end_turn(c)
    assert _count_cards(c, "Wound") == 1


def test_taskmaster_scouring_whip_wound_to_discard():
    c = enc2.slavers(0, _ps())
    _end_turn(c)
    assert sum(1 for x in c._state.piles.discard if x.card_id == "Wound") == 1


def test_snecko_glare_confuses_and_randomises_costs():
    c = enc2.snecko(0, _ps(["Strike"] * 20))
    assert c._intents[0].intent_type == IntentType.DEBUFF
    _end_turn(c)
    s = c._state
    assert s.player_powers.confused and c.observe().player_powers["confused"]
    costs = []
    for _ in range(6):
        for card in s.piles.hand:
            assert card.cost_override_duration == "combat"
            costs.append(card.effective_cost(s.energy))
        _end_turn(c)
        if c.observe().done:
            break
    assert set(costs) <= {0, 1, 2, 3} and len(set(costs)) > 1


def test_confused_skips_unplayable_status():
    c = enc2.snecko(0, _ps(["Wound"] * 10))
    c._state.player_powers.confused = True
    _end_turn(c)
    assert all(card.cost_override is None for card in c._state.piles.hand)


def test_mystic_heal_buff_and_centurion_defend():
    c = enc2.centurion_and_healer(0, _ps())
    s = c._state
    cent, mystic = s.enemies
    cent.hp = cent.max_hp - 20
    mystic.hp = mystic.max_hp - 5
    _force(c, 0, "Slash", e2._CE_INTENTS["Slash"])
    _force(c, 1, "Heal", e2._MY_INTENTS["Heal"])
    _end_turn(c)
    assert cent.hp == cent.max_hp - 4 and mystic.hp == mystic.max_hp
    _force(c, 0, "Defend", e2._CE_INTENTS["Defend"])
    _force(c, 1, "Buff", e2._MY_INTENTS["Buff"])
    _end_turn(c)
    # Block given by Centurion (acting first) survives Mystic's turn start.
    assert mystic.block == 15
    assert cent.powers.strength == 2 and mystic.powers.strength == 2


def test_two_thieves_steal_fifteen_each():
    c = enc2.two_thieves(0, _ps(gold=100))
    _end_turn(c)
    assert c._state.gold == 70
    assert [e.gold_stolen for e in c._state.enemies] == [15, 15]


# ---------------------------------------------------------------------------
# Snecko Eye
# ---------------------------------------------------------------------------

def test_snecko_eye_draws_two_extra_and_confuses():
    c = Combat(_ps(["Strike"] * 20, relics=["SneckoEye"]), ["Cultist"], seed=0)
    s = c._state
    assert len(s.piles.hand) == 7 and s.player_powers.confused
    assert all(card.cost_override_duration == "combat" for card in s.piles.hand)
    _end_turn(c)
    assert len(s.piles.hand) == 7


def test_no_snecko_eye_draws_five():
    c = Combat(_ps(["Strike"] * 20), ["Cultist"], seed=0)
    assert len(c._state.piles.hand) == 5 and not c._state.player_powers.confused


# ---------------------------------------------------------------------------
# Clone independence
# ---------------------------------------------------------------------------

def test_clone_independent_flight_and_forced_move():
    c = enc2.three_byrds(0, _ps())
    _hand(c, "Strike", "Strike", "Strike")
    k = c.clone()
    for _ in range(3):
        _play(k)
    assert k._state.enemies[0].powers.flight == 0 and k._intents[0].intent_type == IntentType.STUN
    assert c._state.enemies[0].powers.flight == 3 and c._intents[0].intent_type != IntentType.STUN
    c._state.enemies[1].forced_move = "Stunned"
    assert c.clone()._state.enemies[1].forced_move == "Stunned"


def test_clone_independent_plated_armor_and_malleable():
    c = enc2.shell_parasite(0, _ps())
    c._state.enemies[0].block = 0
    _hand(c, "Strike")
    k = c.clone()
    _play(k)
    assert k._state.enemies[0].powers.plated_armor == 13
    assert c._state.enemies[0].powers.plated_armor == 14

    c = enc2.snake_plant(0, _ps())
    _hand(c, "Strike")
    k = c.clone()
    _play(k)
    assert k._state.enemies[0].powers.malleable == 4 and k._state.enemies[0].block == 3
    assert c._state.enemies[0].powers.malleable == 3 and c._state.enemies[0].block == 0


def test_clone_independent_hex_confused_and_stabs():
    c = enc2.chosen(0, _ps(["Defend"] * 10))
    c._state.player_powers.hex = True
    _hand(c, "Defend")
    k = c.clone()
    k._state.player_powers.confused = True
    _play(k)
    assert _count_cards(k, "Dazed") == 1 and _count_cards(c, "Dazed") == 0
    assert not c._state.player_powers.confused

    c = enc2.book_of_stabbing(0, _ps())
    k = c.clone()
    _end_turn(k)
    assert _count_cards(c, "Wound") == 0
    assert k._state.enemies[0].misc >= c._state.enemies[0].misc


# ---------------------------------------------------------------------------
# Smoke: every factory builds via the run builder and a seeded random policy
# finishes deterministically.
# ---------------------------------------------------------------------------

_ENCOUNTERS = [
    ("monster", "spheric_guardian"), ("monster", "chosen"), ("monster", "shell_parasite"),
    ("monster", "three_byrds"), ("monster", "two_thieves"), ("monster", "chosen_and_byrds"),
    ("monster", "sentry_and_sphere"), ("monster", "cultist_and_chosen"),
    ("monster", "three_cultist"), ("monster", "shelled_parasite_and_fungi"),
    ("monster", "snecko"), ("monster", "snake_plant"), ("monster", "centurion_and_healer"),
    ("elite", "Slavers"), ("elite", "Book of Stabbing"),
]


def _random_rollout(etype: str, eid: str, seed: int, relics: list[str]) -> list[tuple]:
    ps = PlayerState(relics=relics)
    c = build_combat(etype, eid, seed, character=ps)
    r = random.Random(seed)
    trace = []
    for _ in range(3000):
        obs = c.observe()
        trace.append((obs.player_hp, obs.turn, tuple((e.hp, e.block, e.intent_type) for e in obs.enemies)))
        if obs.done:
            return trace
        c.step(r.choice(c.valid_actions()))
    raise AssertionError(f"{eid} seed {seed} did not finish within the step cap")


@pytest.mark.parametrize("etype,eid", _ENCOUNTERS)
@pytest.mark.parametrize("seed", [0, 1])
def test_encounter_random_rollout_deterministic(etype, eid, seed):
    relics = ["SneckoEye"] if seed else ["BurningBlood"]
    a = _random_rollout(etype, eid, seed, relics)
    b = _random_rollout(etype, eid, seed, relics)
    assert a == b
    assert a[-1][0] <= 0 or all(hp <= 0 for hp, _, _ in a[-1][2]) or eid == "two_thieves"
