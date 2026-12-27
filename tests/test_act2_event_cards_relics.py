"""Cards, relics and the Intangible power introduced for the Act 2 events."""

from __future__ import annotations

from sts_env.combat import Combat
from sts_env.combat.card import Card
from sts_env.combat.cards import RITUAL_DAGGER_BONUS_KEY, is_ethereal
from sts_env.combat.player_state import PlayerState
from sts_env.combat.state import Action
from sts_env.run import builder
from sts_env.run.character import Character


def _combat(*, relics=(), deck=None, enemies=("JawWorm",), seed=1, hp=80, relic_data=None) -> Combat:
    ps = PlayerState(
        deck=list(deck or ["Defend"] * 10),
        relics=["BurningBlood", *relics],
        player_hp=hp,
        relic_data=dict(relic_data or {}),
    )
    return Combat(ps, list(enemies), seed)


def _hand(combat: Combat, *card_ids: str) -> None:
    combat._state.piles.hand = [Card(c) for c in card_ids]


def _beefy(combat: Combat, hp: int = 500) -> None:
    for e in combat._state.enemies:
        e.hp = e.max_hp = hp


def _play(combat: Combat, idx: int = 0, target: int = 0) -> None:
    combat.step(Action.play_card(idx, target))


# ---------------------------------------------------------------------------
# Intangible / Apparition
# ---------------------------------------------------------------------------


class TestIntangible:
    def test_apparition_caps_enemy_attack_at_1_for_one_round(self):
        c = _combat()  # Jaw Worm opens with Chomp (11)
        _hand(c, "Apparition")
        _play(c)
        s = c._state
        assert s.player_powers.intangible == 1
        hp = s.player_hp
        c.step(Action.end_turn())
        assert hp - s.player_hp == 1
        assert s.player_powers.intangible == 0  # worn off at end of round

    def test_without_intangible_full_damage(self):
        c = _combat()
        hp = c._state.player_hp
        c.step(Action.end_turn())
        assert hp - c._state.player_hp == 11

    def test_hp_loss_capped_at_1(self):
        c = _combat()
        c._state.player_powers.intangible = 1
        _hand(c, "JAX")
        hp = c._state.player_hp
        _play(c)
        assert hp - c._state.player_hp == 1
        assert c._state.player_powers.strength == 2

    def test_apparition_is_ethereal_upgrade_is_not(self):
        assert is_ethereal(Card("Apparition"))
        assert not is_ethereal(Card("Apparition+"))
        c = _combat()
        _hand(c, "Apparition", "Apparition+")
        c.step(Action.end_turn())
        exhausted = [x.card_id for x in c._state.piles.exhaust]
        assert exhausted == ["Apparition"]
        assert "Apparition+" in [x.card_id for x in c._state.piles.discard + c._state.piles.hand + c._state.piles.draw]

    def test_apparition_exhausts_when_played(self):
        c = _combat()
        _hand(c, "Apparition+")
        _play(c)
        assert [x.card_id for x in c._state.piles.exhaust] == ["Apparition+"]


# ---------------------------------------------------------------------------
# Bite / J.A.X. / Ritual Dagger
# ---------------------------------------------------------------------------


class TestEventCards:
    def test_bite_deals_7_heals_2(self):
        c = _combat(hp=50)
        _beefy(c)
        _hand(c, "Bite")
        _play(c)
        assert c._state.enemies[0].hp == 493
        assert c._state.player_hp == 52

    def test_bite_upgraded(self):
        c = _combat(hp=50)
        _beefy(c)
        _hand(c, "Bite+")
        _play(c)
        assert c._state.enemies[0].hp == 492 and c._state.player_hp == 53

    def test_jax(self):
        c = _combat()
        _hand(c, "JAX", "JAX+")
        _play(c)
        _play(c)
        assert c._state.player_hp == 74
        assert c._state.player_powers.strength == 5

    def test_ritual_dagger_damage_and_exhaust(self):
        c = _combat()
        _beefy(c)
        _hand(c, "RitualDagger")
        _play(c)
        assert c._state.enemies[0].hp == 485
        assert [x.card_id for x in c._state.piles.exhaust] == ["RitualDagger"]
        assert c._state.relic_data.get(RITUAL_DAGGER_BONUS_KEY, 0) == 0

    def test_ritual_dagger_fatal_grows_permanently(self):
        ch = Character.ironclad()
        ch.deck = ["Defend"] * 10
        combat = builder.build_combat("monster", "jaw_worm", 4, character=ch)
        s = combat._state
        s.enemies[0].hp = 10
        _hand(combat, "RitualDagger")
        _play(combat)
        assert s.enemies[0].hp <= 0
        assert s.relic_data[RITUAL_DAGGER_BONUS_KEY] == 3
        builder.sync_combat_counters(ch, combat)
        assert ch.relic_data[RITUAL_DAGGER_BONUS_KEY] == 3

        # Next combat: 15 + 3 damage; upgraded kill adds 5.
        nxt = builder.build_combat("monster", "jaw_worm", 5, character=ch)
        _beefy(nxt)
        _hand(nxt, "RitualDagger+")
        _play(nxt)
        assert nxt._state.enemies[0].hp == 500 - 18
        nxt._state.enemies[0].hp = 1
        _hand(nxt, "RitualDagger+")
        _play(nxt)
        assert nxt._state.relic_data[RITUAL_DAGGER_BONUS_KEY] == 8

    def test_ritual_dagger_bonus_is_clone_safe(self):
        c = _combat(relic_data={RITUAL_DAGGER_BONUS_KEY: 6})
        c._state.enemies[0].hp = 5
        _hand(c, "RitualDagger")
        clone = c.clone()
        _play(c)
        assert c._state.relic_data[RITUAL_DAGGER_BONUS_KEY] == 9
        assert clone._state.relic_data[RITUAL_DAGGER_BONUS_KEY] == 6

    def test_ritual_dagger_minion_kill_does_not_grow(self):
        c = _combat()
        e = c._state.enemies[0]
        e.hp = 5
        e.powers.minion = True
        _hand(c, "RitualDagger")
        _play(c)
        assert c._state.relic_data.get(RITUAL_DAGGER_BONUS_KEY, 0) == 0

    def test_special_cards_not_in_random_colorless_pool(self):
        from sts_env.combat.card_pools import colorless_pool

        pool = set(colorless_pool())
        assert not pool & {"Apparition", "Bite", "JAX", "RitualDagger"}


# ---------------------------------------------------------------------------
# Relics
# ---------------------------------------------------------------------------


class TestNecronomicon:
    def test_first_2plus_cost_attack_played_twice_once_per_turn(self):
        c = _combat(relics=("Necronomicon",))
        _beefy(c)
        s = c._state
        s.energy = 10
        _hand(c, "Bludgeon", "Bludgeon", "Strike")
        _play(c)
        assert s.enemies[0].hp == 500 - 64
        _play(c)
        assert s.enemies[0].hp == 500 - 96  # second 2+ attack this turn: once
        c.step(Action.end_turn())
        _beefy(c)
        s.energy = 10
        _hand(c, "Bludgeon")
        _play(c)
        assert s.enemies[0].hp == 500 - 64  # resets next turn

    def test_one_cost_attack_not_doubled(self):
        c = _combat(relics=("Necronomicon",))
        _beefy(c)
        c._state.energy = 10
        _hand(c, "Strike", "Bludgeon")
        _play(c)
        assert c._state.enemies[0].hp == 494
        _play(c)
        assert c._state.enemies[0].hp == 494 - 64  # still available after 1-cost

    def test_without_relic_single(self):
        c = _combat()
        _beefy(c)
        _hand(c, "Bludgeon")
        _play(c)
        assert c._state.enemies[0].hp == 468


class TestMutagenicStrength:
    def test_plus3_strength_lost_at_end_of_turn(self):
        c = _combat(relics=("MutagenicStrength",))
        assert c._state.player_powers.strength == 3
        c.step(Action.end_turn())
        assert c._state.player_powers.strength == 0


class TestRedMask:
    def test_weak_on_all_enemies(self):
        c = builder.build_combat("event", "masked_bandits_event", 2, character=PlayerState(relics=["RedMask"]))
        assert [e.powers.weak for e in c._state.enemies] == [1, 1, 1]


class TestEnchiridion:
    def test_zero_cost_power_in_hand(self):
        from sts_env.combat.cards import CardType

        c = _combat(relics=("Enchiridion",))
        powers = [x for x in c._state.piles.hand if x.spec.card_type == CardType.POWER]
        assert len(powers) == 1
        assert powers[0].effective_cost(c._state.energy) == 0


class TestBloodyIdol:
    def test_heal_5_on_gold_gain(self):
        ch = Character.ironclad()
        ch.player_hp = 50
        ch.add_relic("BloodyIdol")
        ch.gain_gold(10)
        assert ch.gold == 109 and ch.player_hp == 55

    def test_no_heal_without_relic(self):
        ch = Character.ironclad()
        ch.player_hp = 50
        ch.gain_gold(10)
        assert ch.player_hp == 50

    def test_altar_swap_activates_bloody_idol(self):
        from sts_env.run.events import resolve_event
        from sts_env.run.rng_streams import RunRNG

        ch = Character.ironclad()
        ch.add_relic("Golden Idol")
        ch.player_hp = 40
        resolve_event("Forgotten Altar", 0, ch, RunRNG(1), 20)
        ch.gain_gold(1)
        assert ch.player_hp == 45
