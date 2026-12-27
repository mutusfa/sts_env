"""Behavioural tests for the Ironclad cards added to match sts_lightspeed's pool.

True Grit, Clash, Perfected Strike, Infernal Blade, Intimidate, Blood for
Blood, Rupture, Fire Breathing, Evolve, Barricade — plus the exhaust/turn
powers that must be wired in a real ``Combat`` (Dark Embrace, Feel No Pain,
Combust).  Every test drives a real ``Combat`` (real subscriptions) and sets
up piles directly.  C++ sources are cited in the card handlers.
"""

from __future__ import annotations

import pytest

from sts_env.combat.card import Card
from sts_env.combat.cards import (
    INFERNAL_BLADE_ATTACKS,
    CardColor,
    CardType,
    Rarity,
    get_spec,
)
from sts_env.combat.card_pools import typed_pool
from sts_env.combat.enemies import Intent, IntentType
from sts_env.combat.engine import Combat, lose_hp
from sts_env.combat.player_state import PlayerState
from sts_env.combat.state import Action, ActionType


def _combat(
    hand: list[str],
    draw: list[str] | None = None,
    discard: list[str] | None = None,
    exhaust: list[str] | None = None,
    enemies: tuple[str, ...] = ("Cultist",),
    energy: int = 3,
    enemy_hp: int = 200,
    seed: int = 7,
) -> Combat:
    """Real Combat (all subscriptions wired) with piles replaced by the given ones."""
    combat = Combat(PlayerState(deck=["Strike"] * 5, relics=[]), list(enemies), seed)
    s = combat._state
    s.piles.hand = [Card(c) for c in hand]
    s.piles.draw = [Card(c) for c in (draw or [])]
    s.piles.discard = [Card(c) for c in (discard or [])]
    s.piles.exhaust = [Card(c) for c in (exhaust or [])]
    s.energy = energy
    for e in s.enemies:
        e.hp = e.max_hp = enemy_hp
        e.block = 0
    return combat


def _play(combat: Combat, card_id: str, target: int = 0):
    hand = combat._state.piles.hand
    idx = next(i for i, c in enumerate(hand) if c.card_id == card_id)
    return combat.step(Action.play_card(idx, target))


def _hand_ids(combat: Combat) -> list[str]:
    return [c.card_id for c in combat._state.piles.hand]


def _playable_ids(combat: Combat) -> set[str]:
    hand = combat._state.piles.hand
    return {
        hand[a.hand_index].card_id
        for a in combat.valid_actions()
        if a.action_type == ActionType.PLAY_CARD
    }


# ---------------------------------------------------------------------------
# True Grit
# ---------------------------------------------------------------------------

class TestTrueGrit:
    def test_base_blocks_and_exhausts_one_random_hand_card(self) -> None:
        combat = _combat(["TrueGrit", "Strike", "Defend", "Bash"])
        _play(combat, "TrueGrit")
        s = combat._state
        assert s.player_block == 7
        assert len(s.piles.exhaust) == 1
        exhausted = s.piles.exhaust[0].card_id
        assert exhausted in {"Strike", "Defend", "Bash"}
        assert sorted(_hand_ids(combat) + [exhausted]) == ["Bash", "Defend", "Strike"]
        assert [c.card_id for c in s.piles.discard] == ["TrueGrit"]
        assert not s.pending_stack  # no choice for the base card

    def test_base_random_pick_varies_with_seed(self) -> None:
        picks = set()
        for seed in range(20):
            combat = _combat(["TrueGrit", "Strike", "Defend", "Bash"], seed=seed)
            _play(combat, "TrueGrit")
            picks.add(combat._state.piles.exhaust[0].card_id)
        assert picks == {"Strike", "Defend", "Bash"}

    def test_base_with_empty_hand_only_blocks(self) -> None:
        combat = _combat(["TrueGrit"])
        _play(combat, "TrueGrit")
        assert combat._state.player_block == 7
        assert combat._state.piles.exhaust == []

    def test_exhaust_fires_feel_no_pain(self) -> None:
        combat = _combat(["FeelNoPain", "TrueGrit", "Strike"])
        _play(combat, "FeelNoPain")
        _play(combat, "TrueGrit")
        assert combat._state.player_block == 7 + 3

    def test_upgraded_lets_player_choose(self) -> None:
        combat = _combat(["TrueGrit+", "Strike", "Defend", "Bash"])
        obs, _, _ = _play(combat, "TrueGrit+")
        assert combat._state.player_block == 9
        assert obs.pending_choice_kind == "truegrit"
        assert [c.card_id for c in obs.pending_choices] == ["Strike", "Defend", "Bash"]
        assert combat._state.piles.exhaust == []
        combat.step(Action.choose_card(2))  # Bash
        assert [c.card_id for c in combat._state.piles.exhaust] == ["Bash"]
        assert _hand_ids(combat) == ["Strike", "Defend"]

    def test_upgraded_single_card_is_exhausted_without_a_choice(self) -> None:
        combat = _combat(["TrueGrit+", "Defend"])
        obs, _, _ = _play(combat, "TrueGrit+")
        assert obs.pending_choice_kind == ""
        assert [c.card_id for c in combat._state.piles.exhaust] == ["Defend"]
        assert combat._state.piles.hand == []


# ---------------------------------------------------------------------------
# Clash
# ---------------------------------------------------------------------------

class TestClash:
    def test_unplayable_with_a_non_attack_in_hand(self) -> None:
        combat = _combat(["Clash", "Strike", "Defend"])
        assert "Clash" not in _playable_ids(combat)
        assert "Strike" in _playable_ids(combat)
        with pytest.raises(ValueError, match="Clash"):
            _play(combat, "Clash")

    def test_playable_when_hand_is_all_attacks(self) -> None:
        combat = _combat(["Clash", "Strike", "Bash"], energy=0)
        assert "Clash" in _playable_ids(combat)  # costs 0
        _play(combat, "Clash")
        assert combat._state.enemies[0].hp == 200 - 14

    def test_alone_in_hand_is_playable_and_upgrade_adds_4(self) -> None:
        combat = _combat(["Clash+"])
        _play(combat, "Clash+")
        assert combat._state.enemies[0].hp == 200 - 18

    def test_becomes_playable_after_the_skill_leaves_hand(self) -> None:
        combat = _combat(["Clash", "Defend"])
        assert "Clash" not in _playable_ids(combat)
        _play(combat, "Defend")
        assert "Clash" in _playable_ids(combat)


# ---------------------------------------------------------------------------
# Perfected Strike
# ---------------------------------------------------------------------------

class TestPerfectedStrike:
    def test_counts_strikes_in_every_pile_and_itself(self) -> None:
        # Strike cards: PerfectedStrike (played) + Strike, TwinStrike (hand)
        # + PommelStrike (draw) + WildStrike (discard) + Strike+ (exhaust) = 6
        combat = _combat(
            ["PerfectedStrike", "Strike", "TwinStrike", "Defend"],
            draw=["PommelStrike", "Bash"],
            discard=["WildStrike", "Defend"],
            exhaust=["Strike+"],
        )
        _play(combat, "PerfectedStrike")
        assert combat._state.enemies[0].hp == 200 - (6 + 2 * 6)

    def test_upgraded_adds_3_per_strike(self) -> None:
        combat = _combat(["PerfectedStrike+", "Strike"], draw=["Strike"])
        _play(combat, "PerfectedStrike+")
        assert combat._state.enemies[0].hp == 200 - (6 + 3 * 3)

    def test_alone_counts_only_itself(self) -> None:
        combat = _combat(["PerfectedStrike", "Defend"], draw=["Bash"])
        _play(combat, "PerfectedStrike")
        assert combat._state.enemies[0].hp == 200 - 8

    def test_strength_applies_to_the_total(self) -> None:
        combat = _combat(["PerfectedStrike", "Strike"])
        combat._state.player_powers.strength = 3
        _play(combat, "PerfectedStrike")
        assert combat._state.enemies[0].hp == 200 - (6 + 2 * 2 + 3)

    def test_costs_two(self) -> None:
        combat = _combat(["PerfectedStrike"], energy=1)
        assert "PerfectedStrike" not in _playable_ids(combat)


# ---------------------------------------------------------------------------
# Infernal Blade
# ---------------------------------------------------------------------------

class TestInfernalBlade:
    def test_attack_pool_is_cpp_combat_attack_pool(self) -> None:
        """28 Ironclad attacks, no Basic cards, no healing (Feed, Reaper)."""
        reward_attacks = {
            cid
            for r in (Rarity.COMMON, Rarity.UNCOMMON, Rarity.RARE)
            for cid in typed_pool(CardColor.RED, CardType.ATTACK, r)
        }
        assert len(INFERNAL_BLADE_ATTACKS) == 28
        assert set(INFERNAL_BLADE_ATTACKS) == reward_attacks - {"Feed", "Reaper"}

    def test_adds_a_random_attack_costing_zero_this_turn(self) -> None:
        combat = _combat(["InfernalBlade", "Defend"])
        _play(combat, "InfernalBlade")
        s = combat._state
        assert [c.card_id for c in s.piles.exhaust] == ["InfernalBlade"]
        assert s.energy == 2
        assert len(s.piles.hand) == 2
        new = s.piles.hand[-1]
        assert new.card_id in INFERNAL_BLADE_ATTACKS
        assert new.spec.card_type == CardType.ATTACK
        assert new.effective_cost(s.energy) == 0 or new.spec.x_cost

    def test_zero_cost_is_for_this_turn_only(self) -> None:
        combat = _combat(["InfernalBlade"], draw=["Defend"] * 10)
        _play(combat, "InfernalBlade")
        new = combat._state.piles.hand[-1]
        combat.step(Action.end_turn())
        assert new.cost_override is None
        assert new.effective_cost() == get_spec(new.card_id).cost

    def test_random_card_varies_with_seed(self) -> None:
        seen = set()
        for seed in range(30):
            combat = _combat(["InfernalBlade"], seed=seed)
            _play(combat, "InfernalBlade")
            seen.add(combat._state.piles.hand[-1].card_id)
        assert len(seen) > 5

    def test_upgrade_costs_zero(self) -> None:
        combat = _combat(["InfernalBlade+"], energy=0)
        assert "InfernalBlade+" in _playable_ids(combat)
        assert "InfernalBlade" not in _playable_ids(_combat(["InfernalBlade"], energy=0))

    def test_full_hand_sends_the_card_to_discard(self) -> None:
        """Reachable via Havoc/Mayhem (card played from the draw pile)."""
        from sts_env.combat.cards import _infernal_blade_custom

        combat = _combat(["Defend"] * 10)
        _infernal_blade_custom(combat._state, -1, 0, 0)
        s = combat._state
        assert len(s.piles.hand) == 10
        assert s.piles.discard[-1].card_id in INFERNAL_BLADE_ATTACKS
        assert s.piles.discard[-1].cost_override is None


# ---------------------------------------------------------------------------
# Intimidate
# ---------------------------------------------------------------------------

class TestIntimidate:
    def test_weakens_all_enemies_and_exhausts(self) -> None:
        combat = _combat(["Intimidate"], enemies=("Cultist", "JawWorm"), energy=0)
        _play(combat, "Intimidate")
        s = combat._state
        assert [e.powers.weak for e in s.enemies] == [1, 1]
        assert [c.card_id for c in s.piles.exhaust] == ["Intimidate"]
        assert s.energy == 0

    def test_upgraded_applies_two(self) -> None:
        combat = _combat(["Intimidate+"], enemies=("Cultist", "JawWorm"))
        _play(combat, "Intimidate+")
        assert [e.powers.weak for e in combat._state.enemies] == [2, 2]

    def test_respects_artifact(self) -> None:
        combat = _combat(["Intimidate"], enemies=("Cultist", "JawWorm"))
        combat._state.enemies[0].powers.artifact = 1
        _play(combat, "Intimidate")
        e0, e1 = combat._state.enemies
        assert (e0.powers.weak, e0.powers.artifact) == (0, 0)
        assert e1.powers.weak == 1


# ---------------------------------------------------------------------------
# Blood for Blood
# ---------------------------------------------------------------------------

def _bfb_costs(combat: Combat) -> dict[str, list[int]]:
    p = combat._state.piles
    return {
        name: [c.effective_cost() for c in pile if c.base_id == "BloodForBlood"]
        for name, pile in (("hand", p.hand), ("draw", p.draw),
                           ("discard", p.discard), ("exhaust", p.exhaust))
    }


class TestBloodForBlood:
    def test_base_cost_and_damage(self) -> None:
        combat = _combat(["BloodForBlood"], energy=4)
        _play(combat, "BloodForBlood")
        assert combat._state.enemies[0].hp == 200 - 18
        assert combat._state.energy == 0

    def test_upgraded_costs_3_and_deals_22(self) -> None:
        combat = _combat(["BloodForBlood+"], energy=3)
        _play(combat, "BloodForBlood+")
        assert combat._state.enemies[0].hp == 200 - 22

    def test_every_copy_outside_exhaust_gets_cheaper_per_hp_loss(self) -> None:
        combat = _combat(
            ["BloodForBlood", "Bloodletting"],
            draw=["BloodForBlood+"],
            discard=["BloodForBlood"],
            exhaust=["BloodForBlood"],
        )
        _play(combat, "Bloodletting")  # one HP-loss event
        assert _bfb_costs(combat) == {
            "hand": [3], "draw": [2], "discard": [3], "exhaust": [4],
        }
        lose_hp(combat._state, 1)
        lose_hp(combat._state, 1)
        assert _bfb_costs(combat)["hand"] == [1]

    def test_enemy_attack_damage_counts_and_cost_floors_at_zero(self) -> None:
        combat = _combat(["BloodForBlood"], enemies=("JawWorm",))
        s = combat._state
        for _ in range(6):
            lose_hp(s, 1)
        assert _bfb_costs(combat)["hand"] == [0]
        # An enemy hit that gets through block also counts (C++ hpWasLost).
        combat2 = _combat(["Defend"], draw=["BloodForBlood"] * 2, enemies=("JawWorm",))
        combat2._intents[0] = Intent(IntentType.ATTACK, damage=5)
        hp = combat2._state.player_hp
        combat2.step(Action.end_turn())
        assert combat2._state.player_hp < hp
        assert sorted(_bfb_costs(combat2)["hand"]) == [3, 3]

    def test_blocked_damage_does_not_count(self) -> None:
        combat = _combat(["BloodForBlood"])
        combat._state.player_block = 50
        from sts_env.combat.engine import damage_player

        damage_player(combat._state, 10)
        assert _bfb_costs(combat)["hand"] == [4]

    def test_clone_independence(self) -> None:
        combat = _combat(["BloodForBlood"])
        clone = combat.clone()
        lose_hp(clone._state, 1)
        assert _bfb_costs(clone)["hand"] == [3]
        assert _bfb_costs(combat)["hand"] == [4]


# ---------------------------------------------------------------------------
# Rupture
# ---------------------------------------------------------------------------

class TestRupture:
    def test_card_self_damage_grants_strength(self) -> None:
        combat = _combat(["Rupture", "Bloodletting", "Hemokinesis"], energy=5)
        _play(combat, "Rupture")
        assert combat._state.player_powers.rupture == 1
        _play(combat, "Bloodletting")
        assert combat._state.player_powers.strength == 1
        _play(combat, "Hemokinesis")
        assert combat._state.player_powers.strength == 2
        # Hemokinesis' hit already benefits from the Strength gained by its HP loss
        assert combat._state.enemies[0].hp == 200 - (15 + 2)

    def test_upgraded_grants_two(self) -> None:
        combat = _combat(["Rupture+", "Bloodletting"])
        _play(combat, "Rupture+")
        _play(combat, "Bloodletting")
        assert combat._state.player_powers.strength == 2

    def test_non_card_hp_loss_does_not_count(self) -> None:
        combat = _combat(["Rupture", "Pain"])
        _play(combat, "Rupture")  # Pain in hand: lose 1 HP (C++ selfDamage=false)
        s = combat._state
        assert s.player_hp == 79
        lose_hp(s, 3)  # generic HP loss (Brutality, Pain ...)
        from sts_env.combat.engine import damage_player

        damage_player(s, 5)  # attack damage
        assert s.player_powers.strength == 0

    def test_combust_self_damage_counts(self) -> None:
        combat = _combat(["Rupture", "Combust"], draw=["Defend"] * 10)
        _play(combat, "Rupture")
        _play(combat, "Combust")
        combat.step(Action.end_turn())  # Cultist turn 1 = Incantation, no attack
        assert combat._state.player_powers.strength == 1


# ---------------------------------------------------------------------------
# Fire Breathing
# ---------------------------------------------------------------------------

class TestFireBreathing:
    def test_drawing_status_and_curse_damages_all_enemies(self) -> None:
        combat = _combat(
            ["FireBreathing", "BattleTrance"],
            draw=["Wound", "Strike", "Doubt", "Defend"],
            enemies=("Cultist", "JawWorm"),
        )
        _play(combat, "FireBreathing")
        s = combat._state
        assert s.player_powers.fire_breathing == 6
        s.player_powers.strength = 5  # non-attack damage ignores Strength
        s.enemies[1].block = 4
        _play(combat, "BattleTrance")  # draws Wound, Strike, Doubt
        assert [e.hp for e in s.enemies] == [200 - 12, 200 - 8]

    def test_normal_draw_does_nothing_and_upgrade_deals_10(self) -> None:
        combat = _combat(["FireBreathing+", "BattleTrance"], draw=["Strike", "Dazed", "Defend"])
        _play(combat, "FireBreathing+")
        _play(combat, "BattleTrance")
        assert combat._state.enemies[0].hp == 200 - 10

    def test_triggers_on_start_of_turn_draw_and_can_kill(self) -> None:
        combat = _combat(["FireBreathing"], draw=["Slimed"] + ["Strike"] * 9, enemy_hp=6)
        _play(combat, "FireBreathing")
        obs, _, _ = combat.step(Action.end_turn())
        assert combat._state.enemies[0].hp <= 0
        assert obs.done and not obs.player_dead


# ---------------------------------------------------------------------------
# Evolve
# ---------------------------------------------------------------------------

class TestEvolve:
    def test_drawing_a_status_draws_one_more(self) -> None:
        combat = _combat(["Evolve", "BattleTrance"],
                         draw=["Wound", "Strike", "Defend", "Bash", "Anger"])
        _play(combat, "Evolve")
        _play(combat, "BattleTrance")
        assert _hand_ids(combat) == ["Wound", "Strike", "Defend", "Bash"]

    def test_upgraded_draws_two_and_chains(self) -> None:
        combat = _combat(["Evolve+", "BattleTrance"],
                         draw=["Strike", "Strike", "Dazed", "Wound", "Bash", "Anger", "Cleave"])
        _play(combat, "Evolve+")
        _play(combat, "BattleTrance")
        # 3 drawn (Strike, Strike, Dazed) → Dazed draws 2 (Wound, Bash) →
        # Wound draws 2 (Anger, Cleave)
        assert _hand_ids(combat) == ["Strike", "Strike", "Dazed", "Wound", "Bash", "Anger", "Cleave"]

    def test_curses_do_not_trigger(self) -> None:
        combat = _combat(["Evolve", "BattleTrance"], draw=["Doubt", "Strike", "Defend", "Bash"])
        _play(combat, "Evolve")
        _play(combat, "BattleTrance")
        assert _hand_ids(combat) == ["Doubt", "Strike", "Defend"]


# ---------------------------------------------------------------------------
# Barricade
# ---------------------------------------------------------------------------

class TestBarricade:
    def test_block_carries_over_turns(self) -> None:
        # Cultist opens with Incantation (no attack), so block is untouched.
        combat = _combat(["Barricade", "Defend"], draw=["Strike"] * 10, energy=4)
        _play(combat, "Barricade")
        _play(combat, "Defend")
        assert combat._state.player_block == 5
        combat.step(Action.end_turn())
        assert combat._state.player_block == 5

    def test_without_barricade_block_is_wiped(self) -> None:
        combat = _combat(["Defend"], draw=["Strike"] * 10)
        _play(combat, "Defend")
        combat.step(Action.end_turn())
        assert combat._state.player_block == 0

    def test_costs_three_upgraded_two(self) -> None:
        assert "Barricade" not in _playable_ids(_combat(["Barricade"], energy=2))
        assert "Barricade+" in _playable_ids(_combat(["Barricade+"], energy=2))


# ---------------------------------------------------------------------------
# Powers: observation + clone independence
# ---------------------------------------------------------------------------

def test_new_powers_are_observed() -> None:
    combat = _combat(["Rupture", "FireBreathing", "Evolve", "Barricade+"], energy=10)
    for cid in ("Rupture", "FireBreathing", "Evolve", "Barricade+"):
        obs, _, _ = _play(combat, cid)
    pp = obs.player_powers
    assert (pp["rupture"], pp["fire_breathing"], pp["evolve"], pp["barricade"]) == (1, 6, 1, True)


def test_new_powers_clone_independently() -> None:
    combat = _combat(["Rupture", "FireBreathing", "Evolve", "Barricade+", "Bloodletting"],
                     draw=["Wound", "Strike"], energy=10)
    for cid in ("Rupture", "FireBreathing", "Evolve", "Barricade+"):
        _play(combat, cid)
    clone = combat.clone()
    cp = clone._state.player_powers
    assert (cp.rupture, cp.fire_breathing, cp.evolve, cp.barricade) == (1, 6, 1, True)
    # Mutate the clone; the original is untouched.
    cp.rupture, cp.fire_breathing, cp.evolve, cp.barricade = 5, 50, 3, False
    _play(clone, "Bloodletting")
    assert clone._state.player_powers.strength == 5
    op = combat._state.player_powers
    assert (op.rupture, op.fire_breathing, op.evolve, op.barricade) == (1, 6, 1, True)
    assert op.strength == 0
    # The original's listeners still fire with its own stacks.
    _play(combat, "Bloodletting")
    assert combat._state.player_powers.strength == 1


# ---------------------------------------------------------------------------
# Exhaust / turn powers are wired in a real Combat
# ---------------------------------------------------------------------------

class TestPowersWiredInCombat:
    def test_dark_embrace_draws_on_exhaust(self) -> None:
        combat = _combat(["DarkEmbrace", "SeeingRed"], draw=["Strike", "Defend"])
        _play(combat, "DarkEmbrace")
        _play(combat, "SeeingRed")  # exhausts → draw 1
        assert _hand_ids(combat) == ["Strike"]

    def test_dark_embrace_is_uncommon_and_upgrade_costs_one(self) -> None:
        assert get_spec("DarkEmbrace").rarity == Rarity.UNCOMMON
        assert Card("DarkEmbrace").effective_cost() == 2
        assert Card("DarkEmbrace+").effective_cost() == 1

    def test_combust_hits_at_end_of_turn(self) -> None:
        combat = _combat(["Combust"], draw=["Strike"] * 10)
        _play(combat, "Combust")
        hp = combat._state.player_hp
        combat.step(Action.end_turn())
        assert combat._state.player_hp == hp - 1
        assert combat._state.enemies[0].hp == 200 - 5
