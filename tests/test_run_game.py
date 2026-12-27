"""End-to-end two-act runs through run_game (victory = beating the Act 2 boss)."""

from __future__ import annotations

import random

import pytest

from sts_env.combat import Combat
from sts_env.combat.cards import CardType
from sts_env.combat.state import Action, ActionType
from sts_env.run.encounter_queue import ACT_POOLS
from sts_env.run.orchestrator import _normalize_map_edge, run_act1, run_game
from sts_env.run.rooms import RestChoice, RestResult


class _RandomAgent:
    """Seeded random decisions everywhere; real combats played with random actions.

    ``invulnerable`` tops the player up before every fight so a random pilot
    reaches every Act 2 room type (the point is exercising the run layer and
    every Act 2 encounter to completion, not winning on merit).
    """

    def __init__(self, seed: int, *, invulnerable: bool) -> None:
        self.rng = random.Random(seed)
        self.invulnerable = invulnerable
        self.fights: list[str] = []
        self.boss_relics: list[str] = []

    def run_battle(self, combat: Combat) -> int:
        state = combat._state
        if self.invulnerable:
            # Also overpowered: a random pilot can't out-damage Mystic's heal
            # loop (faithful to C++) or Lagavulin's strength drain.
            state.player_hp = state.player_max_hp = 100_000
            state.player_powers.strength = 50
        self.fights.extend(e.name for e in state.enemies if e.name != "Empty")
        for _ in range(5_000):
            if combat.observe().done:
                break
            actions = combat.valid_actions()
            # Play cards/potions before ending the turn, never discard potions —
            # a uniformly random pilot spends thousands of turns against
            # scaling enemies (Lagavulin drain, Mystic buffs) and proves nothing.
            # Blue Candle curse plays are skipped: Curse of the Bell returns to
            # hand on exhaust (C++ triggerOnExhaust) and loops while invulnerable.
            useful = [
                a for a in actions
                if a.action_type not in (ActionType.END_TURN, ActionType.DISCARD_POTION)
                and not (
                    a.action_type == ActionType.PLAY_CARD
                    and state.piles.hand[a.hand_index].spec.card_type == CardType.CURSE
                )
            ]
            combat.step(self.rng.choice(useful) if useful else Action.end_turn())
        assert combat.observe().done, "combat did not finish within the step cap"
        return combat.damage_taken

    def pick_neow(self, options):
        return self.rng.choice(options).choice

    def pick_branch(self, sts_map, character, current, seed):
        if current is None:
            return (0, self.rng.choice([n for n in sts_map.nodes[0] if n.edges]).x)
        f, x = current
        return _normalize_map_edge(f, self.rng.choice(sts_map.get_node(f, x).edges))

    def pick_card(self, character, card_choices, upcoming_encounters, seed, **kwargs):
        return self.rng.choice([*card_choices, None])

    def pick_rest_choice(self, character, **kwargs):
        return RestResult(choice=RestChoice.REST)

    def pick_event_choice(self, event, character, **kwargs):
        return self.rng.randrange(len(event.choices))

    def pick_card_to_remove(self, character, **kwargs):
        return self.rng.choice(character.deck)

    def pick_card_to_transform(self, character, **kwargs):
        return self.rng.choice(character.deck)

    def pick_card_to_upgrade(self, character, **kwargs):
        return self.rng.choice(character.deck)

    def shop(self, inventory, character):
        return None

    def pick_boss_relic(self, character, choices):
        relic = self.rng.choice(choices)
        self.boss_relics.append(relic)
        return relic

    def pick_potion_to_discard(self, character, new_potion, **kwargs):
        return new_potion


@pytest.mark.parametrize("seed", range(40))
def test_two_act_run_reaches_and_beats_act2_boss(seed: int) -> None:
    agent = _RandomAgent(seed, invulnerable=True)
    floors: list[tuple[int, str]] = []

    class _Obs:
        from contextlib import contextmanager

        @contextmanager
        def floor_scope(self, floor, room_type, character):
            floors.append((floor, room_type, character.act))
            yield {}

    result = run_game(seed, agent, final_act=2, observer=_Obs())

    assert result.victory and result.acts_cleared == 2 and result.final_act == 2
    act2 = [(f, rt) for f, rt, act in floors if act == 2]
    assert act2[0][0] == 18 and act2[-1] == (33, "boss")
    assert max(f for f, _, act in floors if act == 1) == 16
    assert len(agent.boss_relics) == 2  # after the Act 1 boss and the Act 2 boss


def test_act2_bosses_all_reachable_and_fought() -> None:
    bosses_seen: set[str] = set()
    for seed in range(40):
        agent = _RandomAgent(seed, invulnerable=True)
        run_game(seed, agent, final_act=2)
        bosses_seen |= set(agent.fights) & {"BronzeAutomaton", "TheCollector", "Champ"}
    assert bosses_seen == {"BronzeAutomaton", "TheCollector", "Champ"}


def test_run_game_is_deterministic() -> None:
    r1 = run_game(5, _RandomAgent(5, invulnerable=True), final_act=2)
    r2 = run_game(5, _RandomAgent(5, invulnerable=True), final_act=2)
    assert r1.combat_log == r2.combat_log
    assert r1.room_log == r2.room_log


def test_final_act_1_is_run_act1() -> None:
    r1 = run_act1(3, _RandomAgent(3, invulnerable=True))
    r2 = run_game(3, _RandomAgent(3, invulnerable=True), final_act=1)
    assert r1.combat_log == r2.combat_log
    assert r1.victory and r1.acts_cleared == 1


def test_entering_act2_heals_to_full() -> None:
    from sts_env.run.character import Character
    from sts_env.run.orchestrator import _transition_to_act

    c = Character.ironclad()
    c.player_hp, c.player_max_hp, c.map_x = 13, 92, 3
    _transition_to_act(c, 2)
    assert (c.act, c.player_hp, c.map_x) == (2, 92, None)


def test_rejects_unknown_final_act() -> None:
    with pytest.raises(ValueError):
        run_game(0, _RandomAgent(0, invulnerable=True), final_act=max(ACT_POOLS) + 1)
