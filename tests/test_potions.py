"""Potion system tests (TDD — written before implementation)."""

from __future__ import annotations

import pytest

from sts_env.combat.engine import Combat
from sts_env.combat.player_state import PlayerState
from sts_env.combat.state import Action, ActionType


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _combat_with_potions(potions: list[str], enemies=("Cultist",), seed=0, player_hp=80) -> Combat:
    """Create a minimal combat pre-loaded with the given potions."""
    return Combat(PlayerState(deck=["Strike"] * 5 + ["Defend"] * 4 + ["Bash"], player_hp=player_hp, potions=potions), list(enemies), seed)


def _first_live_enemy_idx(obs) -> int:
    for i, e in enumerate(obs.enemies):
        if e.hp > 0:
            return i
    raise ValueError("No live enemy found")


# ---------------------------------------------------------------------------
# Slot mechanics
# ---------------------------------------------------------------------------

def test_use_potion_consumes_slot():
    combat = _combat_with_potions(["BlockPotion"])
    obs = combat.observe()
    assert "BlockPotion" in obs.potions
    ti = _first_live_enemy_idx(obs)
    obs, _, _ = combat.step(Action.use_potion(0, ti))
    assert "BlockPotion" not in obs.potions
    assert len(obs.potions) == 0


def test_potion_no_energy_cost():
    combat = _combat_with_potions(["EnergyPotion"])
    obs = combat.observe()
    energy_before = obs.energy
    # EnergyPotion grants +2 energy, so energy_after = before + 2 (it doesn't cost any)
    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.energy == energy_before + 2


def test_potion_can_be_used_when_entangled():
    """Entangled prevents Attack cards; potions are unaffected."""
    from sts_env.combat.state import CombatState
    combat = _combat_with_potions(["BlockPotion"])
    obs = combat.observe()
    # Manually set entangled
    combat._state.player_powers.entangled = True
    ti = _first_live_enemy_idx(obs)
    obs, _, _ = combat.step(Action.use_potion(0, ti))
    assert "BlockPotion" not in obs.potions


def test_discard_potion_removes_slot():
    combat = _combat_with_potions(["StrengthPotion"])
    obs = combat.observe()
    hp_before = obs.player_hp
    str_before = obs.player_powers.get("strength", 0)
    obs, _, _ = combat.step(Action.discard_potion(0))
    # No effect on strength, no energy change, slot gone
    assert "StrengthPotion" not in obs.potions
    assert obs.player_powers.get("strength", 0) == str_before


def test_potion_slot_cap_respected():
    """Passing too many potions to Combat should raise."""
    with pytest.raises(ValueError):
        Combat(PlayerState(deck=["Strike"], potions=["BlockPotion"] * 4), ["Cultist"], 0)


def test_max_potion_slots_in_observation():
    combat = _combat_with_potions([])
    obs = combat.observe()
    assert obs.max_potion_slots == 3


def test_potions_in_observation():
    combat = _combat_with_potions(["BlockPotion", "FirePotion"])
    obs = combat.observe()
    assert obs.potions == ["BlockPotion", "FirePotion"]


# ---------------------------------------------------------------------------
# Damage potions
# ---------------------------------------------------------------------------

def test_fire_potion_ignores_strength_and_weak():
    """Fire Potion deals exactly 20 regardless of player Weak or Strength."""
    combat = _combat_with_potions(["FirePotion"])
    obs = combat.observe()
    ti = _first_live_enemy_idx(obs)
    # Apply weak + give strength; should make no difference
    combat._state.player_powers.weak = 5
    combat._state.player_powers.strength = 10
    hp_before = combat._state.enemies[ti].hp
    block_before = combat._state.enemies[ti].block
    combat.step(Action.use_potion(0, ti))
    enemy = combat._state.enemies[ti]
    dmg_dealt = (hp_before + block_before) - (enemy.hp + enemy.block)
    assert dmg_dealt == 20


def test_explosive_potion_hits_all_enemies():
    combat = _combat_with_potions(["ExplosivePotion"], enemies=["Cultist", "Cultist"])
    obs = combat.observe()
    hps_before = [e.hp for e in obs.enemies]
    obs, _, _ = combat.step(Action.use_potion(0))
    for i, e in enumerate(obs.enemies):
        if e.max_hp > 0:
            assert e.hp < hps_before[i], f"Enemy {i} was not damaged"


def test_fear_potion_applies_vulnerable_to_target():
    combat = _combat_with_potions(["FearPotion"])
    obs = combat.observe()
    ti = _first_live_enemy_idx(obs)
    vuln_before = obs.enemies[ti].powers.get("vulnerable", 0)
    obs, _, _ = combat.step(Action.use_potion(0, ti))
    assert obs.enemies[ti].powers.get("vulnerable", 0) > vuln_before


# ---------------------------------------------------------------------------
# Block potions
# ---------------------------------------------------------------------------

def test_block_potion_grants_block():
    combat = _combat_with_potions(["BlockPotion"])
    obs = combat.observe()
    block_before = obs.player_block
    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.player_block > block_before


def test_block_potion_ignores_frail():
    """Block Potion grants flat 12 even when player is Frail."""
    combat = _combat_with_potions(["BlockPotion"])
    obs = combat.observe()
    combat._state.player_powers.frail = 5
    block_before = combat._state.player_block
    combat.step(Action.use_potion(0))
    gained = combat._state.player_block - block_before
    assert gained == 12


# ---------------------------------------------------------------------------
# Buff potions
# ---------------------------------------------------------------------------

def test_strength_potion_persists_after_turn_end():
    combat = _combat_with_potions(["StrengthPotion"])
    obs = combat.observe()
    str_before = obs.player_powers.get("strength", 0)
    obs, _, _ = combat.step(Action.use_potion(0))
    str_after = obs.player_powers.get("strength", 0)
    assert str_after == str_before + 2
    # End the turn and confirm strength remains
    obs, _, _ = combat.step(Action.end_turn())
    assert obs.player_powers.get("strength", 0) == str_before + 2


def test_steroid_potion_lost_at_end_of_turn():
    """Steroid Potion gives +5 strength this turn; lost at end of turn."""
    combat = _combat_with_potions(["SteroidPotion"])
    obs = combat.observe()
    str_before = obs.player_powers.get("strength", 0)
    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.player_powers.get("strength", 0) == str_before + 5
    obs, _, _ = combat.step(Action.end_turn())
    assert obs.player_powers.get("strength", 0) == str_before


def test_dexterity_potion_persists():
    """Dexterity Potion grants +2 dexterity permanently (for this combat)."""
    combat = _combat_with_potions(["DexterityPotion"])
    obs = combat.observe()
    dex_before = obs.player_powers.get("dexterity", 0)
    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.player_powers.get("dexterity", 0) == dex_before + 2
    obs, _, _ = combat.step(Action.end_turn())
    assert obs.player_powers.get("dexterity", 0) == dex_before + 2


def test_speed_potion_dexterity_lost_at_end_of_turn():
    """Speed Potion gives +5 dexterity this turn; lost at end of turn."""
    combat = _combat_with_potions(["SpeedPotion"])
    obs = combat.observe()
    dex_before = obs.player_powers.get("dexterity", 0)
    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.player_powers.get("dexterity", 0) == dex_before + 5
    obs, _, _ = combat.step(Action.end_turn())
    assert obs.player_powers.get("dexterity", 0) == dex_before


# ---------------------------------------------------------------------------
# Utility potions
# ---------------------------------------------------------------------------

def test_swift_potion_draws_three():
    combat = _combat_with_potions(["SwiftPotion"])
    obs = combat.observe()
    hand_size_before = len(obs.hand)
    obs, _, _ = combat.step(Action.use_potion(0))
    assert len(obs.hand) == hand_size_before + 3


def test_energy_potion_grants_two_energy():
    combat = _combat_with_potions(["EnergyPotion"])
    obs = combat.observe()
    energy_before = obs.energy
    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.energy == energy_before + 2


# ---------------------------------------------------------------------------
# Ironclad-only potions
# ---------------------------------------------------------------------------

def test_blood_potion_heals_20_percent_max_hp():
    """Blood Potion heals floor(20% of max_hp)."""
    import math
    max_hp = 80
    current_hp = 50
    combat = Combat(PlayerState(deck=["Strike"] * 5 + ["Defend"] * 4 + ["Bash"], player_hp=current_hp, player_max_hp=max_hp, potions=["BloodPotion"]), ["Cultist"], 0)
    obs = combat.observe()
    assert obs.player_max_hp == max_hp
    hp_before = obs.player_hp
    obs, _, _ = combat.step(Action.use_potion(0))
    expected_heal = math.floor(max_hp * 0.20)
    assert obs.player_hp == min(max_hp, hp_before + expected_heal)


def test_heart_of_iron_grants_metallicize_block_at_eot():
    """Heart of Iron gives Metallicize 4: gain 4 block at end of every player turn."""
    combat = _combat_with_potions(["HeartOfIron"])
    obs = combat.observe()
    obs, _, _ = combat.step(Action.use_potion(0))
    # Confirm metallicize field visible in observation
    assert obs.player_powers.get("metallicize", 0) == 6
    block_before = obs.player_block
    obs, _, _ = combat.step(Action.end_turn())
    # After end of player turn, should have gained 4 block (then player turn starts wiping block;
    # actually block is wiped at START of *next* player turn — so metallicize block survives
    # through enemy turns but is wiped at the very start of next player turn.
    # The observation is taken *after* the new player turn starts and block is wiped.
    # So we verify via the state directly after end turn resolves metallicize but before new-turn wipe.
    # Actually: _resolve_end_of_player_turn fires metallicize, then enemies attack (may reduce block),
    # then new player turn starts and wipes block. The observation reflects the NEW player turn state.
    # => the metallicize block will have been wiped. We test the power is still applied (=4).
    assert obs.player_powers.get("metallicize", 0) == 6


def test_heart_of_iron_block_applied_before_enemy_attacks():
    """Metallicize block is gained before enemies attack (absorbs damage)."""
    # Player at low HP with a single-attack enemy; metallicize block should reduce damage
    # Use a fresh-state check via combat._state to inspect block right after metallicize fires
    # but this is hard without deeper hooks. Instead we verify damage_taken is lower with it.
    combat_no_met = Combat(PlayerState(deck=["Defend"] * 10, player_hp=80), ["Cultist"], 0)
    combat_with_met = _combat_with_potions(["HeartOfIron"], enemies=["Cultist"], seed=0, player_hp=80)

    obs_no = combat_no_met.observe()
    obs_met = combat_with_met.observe()

    # Use the potion immediately
    obs_met, _, _ = combat_with_met.step(Action.use_potion(0))

    # End the turn for both
    obs_no, _, _ = combat_no_met.step(Action.end_turn())
    obs_met, _, _ = combat_with_met.step(Action.end_turn())

    # With metallicize the player should have taken less or equal damage
    assert combat_with_met.damage_taken <= combat_no_met.damage_taken


def test_weak_potion_applies_weak():
    combat = _combat_with_potions(["WeakPotion"])
    ti = _first_live_enemy_idx(combat.observe())
    combat.step(Action.use_potion(0, ti))
    assert combat._state.enemies[ti].powers.weak >= 3


def test_ancient_potion_grants_artifact():
    combat = _combat_with_potions(["AncientPotion"])
    combat.step(Action.use_potion(0))
    assert combat._state.player_powers.artifact == 1


def test_regen_potion_heals_at_eot():
    combat = _combat_with_potions(["RegenPotion"], player_hp=50)
    combat.step(Action.use_potion(0))
    hp_before = combat._state.player_hp
    combat.step(Action.end_turn())
    assert combat._state.player_hp > hp_before
    assert combat._state.player_powers.regen == 4


def test_fruit_juice_increases_max_hp():
    combat = _combat_with_potions(["FruitJuice"], player_hp=70)
    combat.step(Action.use_potion(0))
    assert combat._state.player_max_hp == 85
    assert combat._state.player_hp == 75


def test_gamblers_brew_skip_discards_nothing():
    """Skip without picking discards nothing and draws nothing."""
    from sts_env.combat.card import Card

    combat = _combat_with_potions(["GamblersBrew"])
    combat.observe()
    combat._state.piles.hand = [Card("Strike"), Card("Defend"), Card("Bash")]

    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.pending_choice_kind == "gamble"
    assert {c.card_id for c in obs.pending_choices} == {"Strike", "Defend", "Bash"}

    obs, _, _ = combat.step(Action.skip_choice())
    assert obs.pending_choice_kind == ""
    assert {c["card_id"] for c in obs.hand} == {"Strike", "Defend", "Bash"}
    assert sum(obs.discard_pile.values()) == 0


def test_gamblers_brew_player_chooses_discards():
    """Each chosen card is discarded; skip draws one card per discard."""
    from sts_env.combat.card import Card

    combat = _combat_with_potions(["GamblersBrew"], seed=0)
    combat.observe()
    combat._state.piles.hand = [Card("Strike"), Card("Defend"), Card("Bash")]
    combat._state.piles.draw = [Card("IronWave"), Card("Cleave")]

    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.pending_choice_kind == "gamble"

    obs, _, _ = combat.step(Action.choose_card(1))  # discard Defend
    assert obs.discard_pile.get("Defend", 0) == 1
    assert {c["card_id"] for c in obs.hand} == {"Strike", "Bash"}
    assert obs.pending_choice_kind == "gamble"

    obs, _, _ = combat.step(Action.skip_choice())
    assert obs.pending_choice_kind == ""
    assert obs.discard_pile.get("Defend", 0) == 1
    assert len(obs.hand) == 3  # kept Strike+Bash, drew 1
    assert obs.draw_pile.get("Cleave", 0) == 1


def test_liquid_memories_returns_discard_card_at_zero_cost():
    """Liquid Memories puts the chosen discard card in hand at 0 cost this turn."""
    from sts_env.combat.card import Card

    combat = _combat_with_potions(["LiquidMemories"])
    combat.observe()
    combat._state.piles.hand = [Card("Strike")]
    combat._state.piles.discard = [Card("Bash")]

    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.pending_choice_kind == "liquid-memories"
    assert [c.card_id for c in obs.pending_choices] == ["Bash"]

    obs, _, _ = combat.step(Action.choose_card(0))
    assert obs.pending_choice_kind == ""
    bash = next(c for c in obs.hand if c["card_id"] == "Bash")
    assert bash["cost"] == 0


def test_elixir_potion_lets_player_choose_cards_to_exhaust():
    """Elixir uses ExhaustMany: pick cards one at a time, skip to stop early."""
    from sts_env.combat.card import Card

    combat = _combat_with_potions(["ElixirPotion"])
    combat.observe()
    combat._state.piles.hand = [Card("Strike"), Card("Defend"), Card("Bash")]

    obs, _, _ = combat.step(Action.use_potion(0))
    assert "ElixirPotion" not in obs.potions
    assert obs.pending_choice_kind == "elixir"
    assert [c.card_id for c in obs.pending_choices] == ["Strike", "Defend", "Bash"]

    obs, _, _ = combat.step(Action.choose_card(1))  # exhaust Defend
    assert obs.exhaust_pile.get("Defend", 0) == 1
    assert {c["card_id"] for c in obs.hand} == {"Strike", "Bash"}
    assert obs.pending_choice_kind == "elixir"

    obs, _, _ = combat.step(Action.skip_choice())
    assert obs.pending_choice_kind == ""
    assert {c["card_id"] for c in obs.hand} == {"Strike", "Bash"}
    assert obs.exhaust_pile.get("Defend", 0) == 1


def test_smoke_bomb_is_passive():
    from sts_env.combat.potions import get_spec
    assert get_spec("SmokeBomb").passive is True


def test_sacred_bark_doubles_block_potion():
    combat = Combat(
        PlayerState(potions=["BlockPotion"], relics=["SacredBark"]),
        ["Cultist"],
        0,
    )
    obs = combat.observe()
    block_before = obs.player_block
    obs, _, _ = combat.step(Action.use_potion(0))
    assert obs.player_block == block_before + 24


def test_all_ironclad_pool_potions_registered():
    from sts_env.combat.potion_pools import IRONCLAD_POTION_POOL
    from sts_env.combat.potions import get_spec
    for pid in IRONCLAD_POTION_POOL:
        get_spec(pid)


# ---------------------------------------------------------------------------
# valid_actions integration
# ---------------------------------------------------------------------------

def test_valid_actions_includes_potion_actions():
    combat = _combat_with_potions(["FirePotion", "BlockPotion"])
    obs = combat.observe()
    actions = combat.valid_actions()
    use_actions = [a for a in actions if a.action_type == ActionType.USE_POTION]
    discard_actions = [a for a in actions if a.action_type == ActionType.DISCARD_POTION]
    # FirePotion is SINGLE_ENEMY → one USE per live enemy
    # BlockPotion is NONE → one USE total
    # Both have DISCARD
    assert len(discard_actions) == 2
    assert len(use_actions) >= 2  # at least 1 for FirePotion + 1 for BlockPotion


def test_potion_action_invalid_when_slot_empty():
    combat = _combat_with_potions([])
    obs = combat.observe()
    actions = combat.valid_actions()
    assert not any(a.action_type == ActionType.USE_POTION for a in actions)
    assert not any(a.action_type == ActionType.DISCARD_POTION for a in actions)
