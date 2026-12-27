"""Run orchestrator — chains rooms and acts into a full run.

Defines the seam between the game engine and an external agent:

* :class:`RunAgentProtocol` — duck-typed interface an agent must satisfy.
* :class:`FloorObserver` — optional hook for per-floor observability.
* :func:`run_game` — the top-level entry point (acts 1..final_act);
  :func:`run_act1` is the Act-1-only wrapper.

All game-state mutations (relic effects, reward rolling, rest execution) live
here. The agent is only asked to *make decisions*; it never touches state
directly.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterator, Protocol, runtime_checkable

from .character import Character
from .changelog import RoomRecord
from .map import generate_map, get_encounter_for_room, RoomType
from .rooms import RestChoice, RestResult, rest_heal, rest_upgrade, _best_upgrade_target
from .events import random_event, resolve_event
from .shop import generate_shop
from .treasure import open_treasure
from .neow import roll_neow_options, apply_neow
from .rewards import (
    Room as _RewardRoom,
    roll_combat_reward_offer,
    roll_elite_relic,
    roll_boss_relic_choices,
)
from .encounter_queue import EncounterQueue
from .rng_streams import RunRNG
from . import relics as relics_mod
from . import builder
from ..combat import Combat

if TYPE_CHECKING:
    from .events import EventSpec
    from .map import StSMap
    from .neow import NeowChoice, NeowOption
    from .shop import ShopInventory

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------


@dataclass
class PotionRecord:
    """Lifecycle of one potion instance acquired during a run."""

    potion_id: str
    gained_floor: int
    spent_floor: int | None = None


@dataclass
class RunResult:
    """Result of a completed (or failed) run.

    ``victory`` means the boss of ``final_act`` was beaten.
    """

    victory: bool
    floors_cleared: int
    total_floors: int
    final_hp: int
    max_hp: int
    damage_taken_total: int
    max_hp_gained_total: int
    damage_per_floor: list[int] = field(default_factory=list)
    encounter_types: list[str] = field(default_factory=list)
    cards_added: list[str] = field(default_factory=list)
    potions_gained: list[str] = field(default_factory=list)
    potion_log: list[PotionRecord] = field(default_factory=list)
    combat_log: list[str] = field(default_factory=list)
    room_log: list[RoomRecord] = field(default_factory=list)
    final_act: int = 1
    acts_cleared: int = 0


# ---------------------------------------------------------------------------
# Agent protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class RunAgentProtocol(Protocol):
    """Duck-typed interface satisfied by any run-layer agent.

    The orchestrator calls these methods to request decisions; the agent never
    mutates game state directly.
    """

    def run_battle(self, combat: Combat) -> int:
        """Run a combat to completion and return damage taken."""
        ...

    def pick_neow(self, options: list[NeowOption]) -> NeowChoice:
        """Choose a Neow blessing from the given options."""
        ...

    def pick_branch(
        self,
        sts_map: StSMap,
        character: Character,
        current: tuple[int, int] | None,
        seed: int,
    ) -> tuple[int, int]:
        """Pick the next map step when standing at a fork.

        Pass ``current=None`` after Neow to choose the first map column.
        """
        ...

    def pick_card(
        self,
        character: Character,
        card_choices: list[str],
        upcoming_encounters: list[tuple[str, str]],
        seed: int,
        **kwargs: Any,
    ) -> str | None:
        """Choose a card from the offered list, or None to skip.

        Keyword arguments may include ``sts_map`` and ``current_position``.

        Encounter-aware agents should call ``self.get_possible_encounters()``
        to get the current possible remaining encounters (computed fresh from
        shared state).  The orchestrator calls ``self.set_encounter_tracking``
        once at run start.
        """
        ...

    def pick_rest_choice(
        self,
        character: Character,
        **kwargs: Any,
    ) -> "RestResult":
        """Choose REST or UPGRADE at a rest site.

        Returns a :class:`RestResult` indicating the choice and, if
        UPGRADE was chosen, the card to upgrade.

        Keyword arguments may include ``sts_map`` and ``current_position``.

        Encounter-aware agents should call ``self.get_possible_encounters()``
        for current possible remaining encounters, same as for
        :meth:`pick_card`.
        """
        ...

    def pick_event_choice(
        self,
        event: EventSpec,
        character: Character,
        *,
        extra_context: str = "",
        reset_budget: bool = True,
        **kwargs: object,
    ) -> int:
        """Choose an event branch by index.

        ``extra_context`` carries open-knowledge context for the decision
        (e.g. Match and Keep pool composition or grid state).
        ``reset_budget`` controls whether the agent resets its time budget;
        pass ``False`` for follow-on picks that share a single event budget.
        Keyword arguments may also include ``sts_map`` and ``current_position``.
        """
        ...

    def pick_card_to_remove(
        self,
        character: Character,
        **kwargs: object,
    ) -> str | None:
        """Choose a card to remove from the deck, or None to cancel.

        Called by card-removal events (The Cleric, Wing Statue, Living Wall,
        Purifier) and any other mechanic that lets the player purge a card.
        The agent should return the ``card_id`` string matching an entry in
        ``character.deck``, or ``None`` to skip the removal.
        """
        ...

    def pick_card_to_transform(
        self,
        character: Character,
        **kwargs: object,
    ) -> str | None:
        """Choose a card to transform, or None to cancel.

        Called by card-transform events (Living Wall, Transmorgrifier).
        The agent should return the ``card_id`` string matching an entry
        in ``character.deck``, or ``None`` to skip.
        """
        ...

    def pick_card_to_upgrade(
        self,
        character: Character,
        **kwargs: object,
    ) -> str | None:
        """Choose a card to upgrade, or None to cancel.

        Called by card-upgrade events (Living Wall, Upgrade Shrine).
        The agent should return the ``card_id`` string matching an entry
        in ``character.deck``, or ``None`` to skip.
        """
        ...

    def shop(self, inventory: ShopInventory, character: Character) -> None:
        """Interact with a shop (may mutate character.gold / deck / etc.)."""
        ...

    def pick_boss_relic(
        self,
        character: Character,
        choices: list[str],
    ) -> str | None:
        """Choose a boss relic from the offered list, or None to skip."""
        ...

    def pick_potion_to_discard(
        self,
        character: Character,
        new_potion: str,
        **kwargs: object,
    ) -> str:
        """Choose which potion to discard when the bag is full.

        Called when a potion reward is offered but all slots are taken.
        Return the ``potion_id`` of the potion to discard (either from
        ``character.potions`` or ``new_potion`` itself to decline the offer).
        """
        ...


# ---------------------------------------------------------------------------
# Observer protocol
# ---------------------------------------------------------------------------


class FloorObserver(Protocol):
    """Optional per-floor observability hook.

    ``floor_scope`` is a context manager that wraps each floor iteration.
    It receives an ``attrs`` dict (yielded empty) that the orchestrator fills
    with outcome data before exiting; observers can read it in their
    ``__exit__`` / ``finally`` block.

    Example (MLflow)::

        class MlflowObserver:
            @contextmanager
            def floor_scope(self, floor, room_type, character):
                with mlflow.start_span(name=f"floor_{floor}_{room_type}") as span:
                    span.set_attributes({"floor": floor, "hp_before": character.player_hp})
                    attrs = {}
                    yield attrs
                    span.set_attributes(attrs)
    """

    @contextmanager
    def floor_scope(
        self,
        floor: int,
        room_type: str,
        character: Character,
    ) -> Iterator[dict[str, Any]]:
        """Context manager wrapping a single floor. Yields a mutable attrs dict."""
        ...


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run_game(
    seed: int,
    agent: RunAgentProtocol,
    *,
    final_act: int = 2,
    use_map: bool = True,
    observer: FloorObserver | None = None,
) -> RunResult:
    """Run acts 1..``final_act``; victory = beating ``final_act``'s boss.

    Parameters
    ----------
    seed:
        Master seed for all RNG.
    agent:
        Object satisfying :class:`RunAgentProtocol` — provides both battle
        execution and all strategic decisions.
    final_act:
        Last act to play (1 or 2).  Between acts the boss relic is chosen
        after the boss fight and the player heals to full on entering the
        next act.
    use_map:
        If True (default), generate a branching 15-floor map per act.
        If False, use the old fixed 8-floor linear encounter list (Act 1 only).
    observer:
        Optional :class:`FloorObserver` for per-floor instrumentation
        (e.g. MLflow spans). Defaults to a no-op.
    """
    from .encounter_queue import MAX_ACT

    if not 1 <= final_act <= MAX_ACT:
        raise ValueError(f"final_act must be in 1..{MAX_ACT}, got {final_act}")
    if not use_map and final_act != 1:
        raise ValueError("use_map=False (linear scenario) only supports final_act=1")

    character = Character.ironclad()
    run_rng = RunRNG(seed)
    neow_rng = run_rng.derive("neow")

    neow_options = roll_neow_options(neow_rng)
    neow_pick = agent.pick_neow(neow_options)
    neow_before = character.snapshot_for_log()
    neow_desc = apply_neow(neow_pick, character, neow_rng)
    log.info("NEOW: %s", neow_desc)
    neow_record = character.finish_room(neow_before, floor=0, room_type="neow")

    if use_map:
        return _run_map(
            seed,
            agent,
            character,
            run_rng,
            observer=observer,
            neow_record=neow_record,
            final_act=final_act,
        )
    return _run_linear(
        seed,
        agent,
        character,
        run_rng,
        observer=observer,
        neow_record=neow_record,
    )


def run_act1(
    seed: int,
    agent: RunAgentProtocol,
    *,
    use_map: bool = True,
    observer: FloorObserver | None = None,
) -> RunResult:
    """Run Act 1 only (victory = beating the Act 1 boss); see :func:`run_game`."""
    return run_game(seed, agent, final_act=1, use_map=use_map, observer=observer)


def _normalize_map_edge(floor: int, edge: int | tuple[int, int]) -> tuple[int, int]:
    if isinstance(edge, tuple):
        return edge
    return floor + 1, edge


def _agent_remaining_path(
    agent: RunAgentProtocol,
    sts_map: StSMap,
    character: Character,
    current_position: tuple[int, int],
    path: list[tuple[int, int]],
    step_idx: int,
) -> list[tuple[int, int]]:
    if hasattr(agent, "provisional_remaining_path"):
        return agent.provisional_remaining_path(
            sts_map,
            character,
            current_position,
        )
    if step_idx + 1 < len(path):
        return path[step_idx + 1 :]
    return []


# ---------------------------------------------------------------------------
# Map-based loop
# ---------------------------------------------------------------------------


def act_floor_offset(act: int) -> int:
    """Absolute-floor offset of *act*'s map row 0 (floor keys are 0-indexed).

    Act 1 rows 0..15 are floors 1..16.  Each later act starts after the
    previous boss row plus the boss-relic room (C++ ``enterBossTreasureRoom``
    increments ``floorNum``), so Act 2 row 0 is floor 18.
    """
    return 17 * (act - 1)


def _transition_to_act(character: Character, act: int) -> None:
    """Enter *act*: heal to full (C++ transitionToAct, ascension < 5)."""
    character.act = act
    character.map_x = None
    character.player_hp = character.player_max_hp


def _run_map(
    seed: int,
    agent: RunAgentProtocol,
    character: Character,
    run_rng: RunRNG,
    *,
    observer: FloorObserver | None,
    neow_record: RoomRecord,
    final_act: int = 1,
) -> RunResult:
    result = RunResult(
        victory=False,
        floors_cleared=0,
        total_floors=0,
        final_hp=character.player_hp,
        max_hp=character.player_max_hp,
        damage_taken_total=0,
        max_hp_gained_total=0,
        final_act=final_act,
    )
    result.room_log.append(neow_record)

    for act in range(1, final_act + 1):
        if act > 1:
            _transition_to_act(character, act)
            log.info(
                "ACT %d: healed to %d/%d",
                act,
                character.player_hp,
                character.player_max_hp,
            )
        if not _run_act(
            act,
            seed,
            agent,
            character,
            run_rng,
            result,
            observer=observer,
        ):
            return result
        result.acts_cleared = act

    result.victory = True
    result.final_hp = character.player_hp
    result.max_hp = character.player_max_hp
    return result


def _run_act(
    act: int,
    seed: int,
    agent: RunAgentProtocol,
    character: Character,
    run_rng: RunRNG,
    result: RunResult,
    *,
    observer: FloorObserver | None,
) -> bool:
    """Play one act's map through its boss.  Returns False if the player died."""
    sts_map = generate_map(seed, act=act)
    encounter_queue = EncounterQueue(run_rng, act=act)
    floor_offset = act_floor_offset(act)

    # Track encounters seen by the player (open knowledge, per act)
    hallway_seen: list[str] = []
    elites_seen: list[str] = []

    path: list[tuple[int, int]] = []

    if hasattr(agent, "set_encounter_tracking"):
        agent.set_encounter_tracking(encounter_queue, hallway_seen, elites_seen)
    if hasattr(agent, "begin_map_run"):
        agent.begin_map_run(sts_map, seed)

    current = agent.pick_branch(sts_map, character, None, seed)

    step_idx = 0
    while True:
        floor_num, x_pos = current
        fkey = floor_offset + floor_num
        path.append(current)
        if hasattr(agent, "on_map_step"):
            agent.on_map_step(current)

        node = sts_map.get_node(floor_num, x_pos)
        if node is None:
            log.warning(
                "Path step %d: no node at (%d, %d), skipping",
                step_idx,
                floor_num,
                x_pos,
            )
            break

        character.floor = fkey + 1
        character.map_x = x_pos
        room_type = node.room_type

        from .relic_hooks import relics_on_enter_room

        relics_on_enter_room(character, room_type)
        room_type_str = room_type.name.lower()

        died = False
        with _floor_scope(observer, fkey + 1, room_type_str, character) as attrs:
            room_before = character.snapshot_for_log()

            if room_type == RoomType.REST:
                rest_result = _execute_rest_choice(
                    agent,
                    character,
                    sts_map=sts_map,
                    current_position=(floor_num, x_pos),
                )
                if rest_result.choice == RestChoice.REST:
                    log.info(
                        "FLOOR %d REST: healed %d HP (hp=%d/%d)",
                        fkey + 1,
                        rest_result.hp_healed,
                        character.player_hp,
                        character.player_max_hp,
                    )
                    attrs.update(
                        {"rest_choice": "rest", "hp_healed": rest_result.hp_healed}
                    )
                else:
                    log.info(
                        "FLOOR %d REST: upgraded %s (hp=%d/%d)",
                        fkey + 1,
                        rest_result.card_upgraded,
                        character.player_hp,
                        character.player_max_hp,
                    )
                    attrs.update(
                        {
                            "rest_choice": "upgrade",
                            "card_upgraded": str(rest_result.card_upgraded),
                        }
                    )
                result.encounter_types.append("rest")
                result.damage_per_floor.append(0)
                result.floors_cleared += 1
                result.final_hp = character.player_hp
                result.max_hp = character.player_max_hp

            elif room_type == RoomType.EVENT:
                event = random_event(
                    run_rng, fkey, character.seen_events, act=act
                )
                character.seen_events.append(event.event_id)
                log.info("FLOOR %d EVENT: %s", fkey + 1, event.event_id)

                # Set up multi-phase event state if needed
                if event.multi_phase and event.event_id == "Dead Adventurer":
                    from .events import _da_state, dead_adventurer_setup

                    _da_state.clear()
                    _da_state.update(dead_adventurer_setup(run_rng, fkey))
                elif event.multi_phase and event.event_id == "Scrap Ooze":
                    from .events import _ooze_state, _scrap_ooze_setup

                    _ooze_state.clear()
                    _ooze_state.update(_scrap_ooze_setup())

                # Multi-phase event loop (single iteration for normal events)
                event_done = False
                event_damage = 0
                event_enemies_str = ""
                while not event_done:
                    choice_idx = agent.pick_event_choice(
                        event,
                        character,
                        sts_map=sts_map,
                        current_position=(floor_num, x_pos),
                    )
                    choice_idx = int(choice_idx)

                    event_phase = 0
                    if event.multi_phase and event.event_id == "Dead Adventurer":
                        from .events import _da_state as _da_phase_st

                        event_phase = _da_phase_st.get("phase", 0)

                    desc = resolve_event(
                        event.event_id,
                        choice_idx,
                        character,
                        run_rng,
                        fkey,
                        phase=event_phase,
                    )
                    log.info("  Event result: %s", desc)

                    # Match and Keep: if agent chose Play, set up grid and
                    # run the matching sub-loop.  Each attempt requires two
                    # slot picks (up to 5 attempts = up to 10 pick_event_choice
                    # calls).  The budget is started once on the first call and
                    # shared across all subsequent calls via reset_budget=False.
                    if event.event_id == "Match and Keep" and choice_idx == 0:
                        from .events import (
                            EventChoice,
                            EventSpec,
                            match_and_keep_setup_for_floor,
                            match_and_keep_resolve,
                            match_and_keep_grid_view,
                            match_and_keep_grid_text,
                            match_and_keep_done,
                            match_and_keep_attempts_remaining,
                            match_and_keep_extra_context,
                        )

                        match_and_keep_setup_for_floor(character, run_rng, fkey)
                        mk_context = match_and_keep_extra_context()

                        _noop: EventChoice = EventChoice(
                            label="", effect=lambda c, r: ""
                        )

                        reset = True
                        while not match_and_keep_done():
                            grid = match_and_keep_grid_view()
                            attempts = match_and_keep_attempts_remaining()
                            available = [
                                i
                                for i, s in enumerate(grid)
                                if s.state.name != "MATCHED"
                            ]
                            first_description = (
                                f"Attempts remaining: {attempts}\nGrid:\n"
                                f"{match_and_keep_grid_text(grid)}"
                            )

                            # First slot pick
                            first_event = EventSpec(
                                event_id="Match and Keep - Pick First",
                                description=first_description,
                                choices=[
                                    EventChoice(
                                        label=f"Slot {i}: {grid[i].visible_card or '?'}",
                                        effect=_noop.effect,
                                    )
                                    for i in available
                                ],
                            )
                            c1 = agent.pick_event_choice(
                                first_event,
                                character,
                                extra_context=mk_context,
                                reset_budget=reset,
                                sts_map=sts_map,
                                current_position=(floor_num, x_pos),
                            )
                            idx1 = available[max(0, min(c1, len(available) - 1))]

                            # Second slot pick: show idx1 as CHOSEN (card revealed)
                            # so the agent knows what they're trying to match.
                            remaining = [i for i in available if i != idx1]
                            second_description = (
                                f"Attempts remaining: {attempts}\nGrid:\n"
                                f"{match_and_keep_grid_text(grid, chosen_idx=idx1)}"
                            )
                            second_event = EventSpec(
                                event_id="Match and Keep - Pick Second",
                                description=second_description,
                                choices=[
                                    EventChoice(
                                        label=f"Slot {i}: {grid[i].visible_card or '?'}",
                                        effect=_noop.effect,
                                    )
                                    for i in remaining
                                ],
                            )
                            c2 = agent.pick_event_choice(
                                second_event,
                                character,
                                extra_context=mk_context,
                                reset_budget=False,
                                sts_map=sts_map,
                                current_position=(floor_num, x_pos),
                            )
                            idx2 = remaining[max(0, min(c2, len(remaining) - 1))]

                            desc = match_and_keep_resolve(idx1, idx2, character)
                            log.info("  M&K: %s", desc)
                            reset = False  # remaining attempts share the same budget

                        log.info("  M&K complete")

                    # Card removal: if the choice requires it, ask the agent
                    choice = event.choices[choice_idx]
                    if choice.requires_card_removal:
                        card = agent.pick_card_to_remove(
                            character,
                            sts_map=sts_map,
                            current_position=(floor_num, x_pos),
                        )
                        if card and card in character.deck:
                            character.deck.remove(card)
                            log.info("  Card removed: %s", card)
                        else:
                            log.info("  Card removal skipped (agent returned %s)", card)

                    # Card transform: if the choice requires it, ask the agent
                    if choice.requires_card_transform:
                        card = agent.pick_card_to_transform(
                            character,
                            sts_map=sts_map,
                            current_position=(floor_num, x_pos),
                        )
                        if card and card in character.deck:
                            from .events import transform_card

                            new_card = transform_card(
                                character, card, run_rng, fkey
                            )
                            log.info("  Card transformed: %s -> %s", card, new_card)
                        else:
                            log.info(
                                "  Card transform skipped (agent returned %s)", card
                            )

                    # Card upgrade: if the choice requires it, ask the agent
                    if choice.requires_card_upgrade:
                        card = agent.pick_card_to_upgrade(
                            character,
                            sts_map=sts_map,
                            current_position=(floor_num, x_pos),
                        )
                        if card:
                            from ..combat.cards import apply_upgrade, find_upgrade_index

                            idx = find_upgrade_index(character.deck, card)
                            if idx is not None:
                                before = character.deck[idx]
                                character.deck[idx] = apply_upgrade(before)
                                log.info(
                                    "  Card upgraded: %s -> %s",
                                    before,
                                    character.deck[idx],
                                )
                            else:
                                log.info(
                                    "  Card upgrade skipped (agent returned %s)", card
                                )
                        else:
                            log.info("  Card upgrade skipped (agent returned %s)", card)

                    # Check if event choice triggers combat
                    if choice.triggers_combat:
                        # Determine encounter details
                        combat_enc_type = event.encounter_type or "monster"
                        combat_enc_id = event.encounter_id or ""

                        # Dead Adventurer: combat details come from phase state
                        if event.event_id == "Dead Adventurer":
                            from .events import _da_state as da_st

                            if da_st.get("combat_needed"):
                                combat_enc_type = da_st["combat_encounter_type"]
                                combat_enc_id = da_st["combat_encounter_id"]

                        if combat_enc_id:
                            combat_seed = run_rng.combat_seed(fkey)
                            combat = builder.build_combat(
                                combat_enc_type,
                                combat_enc_id,
                                combat_seed,
                                character=character,
                            )

                            damage = agent.run_battle(combat)
                            event_damage += damage
                            result.damage_taken_total += damage
                            result.max_hp_gained_total += combat.max_hp_gained

                            obs = combat.observe()
                            event_enemies_str = ", ".join(
                                e.name
                                for e in combat._state.enemies
                                if e.name != "Empty"
                            )
                            result.combat_log.append(
                                f"FLOOR {fkey + 1} (event_combat/{combat_enc_id}): "
                                f"enemies=[{event_enemies_str}] damage={damage} turns={obs.turn} "
                                f"outcome={'died' if obs.player_dead else 'won'}"
                            )
                            if obs.player_dead:
                                log.info(
                                    "FLOOR %d EVENT COMBAT (%s): DIED (damage=%d)",
                                    fkey + 1,
                                    combat_enc_id,
                                    damage,
                                )
                                character.player_hp = 0
                                result.final_hp = 0
                                died = True
                                result.damage_per_floor.append(event_damage)
                                break
                            else:
                                character.player_hp = obs.player_hp
                                character.player_max_hp = obs.player_max_hp
                                character.potions = list(combat._state.potions)
                                builder.sync_combat_counters(character, combat)
                                relics_mod.on_combat_end(character)
                                result.final_hp = character.player_hp
                                result.max_hp = character.player_max_hp

                                log.info(
                                    "FLOOR %d EVENT COMBAT (%s): WON (damage=%d, hp=%d/%d)",
                                    fkey + 1,
                                    combat_enc_id,
                                    damage,
                                    character.player_hp,
                                    character.player_max_hp,
                                )

                                # Apply Dead Adventurer bonus rewards
                                if event.event_id == "Dead Adventurer":
                                    from .events import _da_state as da_st

                                    if da_st.get("combat_needed"):
                                        gold_reward = da_st.get("combat_gold_reward", 0)
                                        character.gold += gold_reward
                                        log.info("  DA bonus gold: %d", gold_reward)
                                        if da_st.get("combat_relic_reward"):
                                            relic = roll_elite_relic(
                                                run_rng.derive(
                                                    "relic", fkey, "event_elite"
                                                ),
                                                owned=character.relics,
                                            )
                                            if relic:
                                                character.add_relic(relic)
                                                log.info("  DA bonus relic: %s", relic)
                                        da_st["combat_needed"] = False

                                # Apply Mushrooms bonus rewards (gold + Odd Mushroom relic)
                                if event.event_id == "Hypnotizing Colored Mushrooms":
                                    gold_rng = run_rng.derive("gold", fkey, "mushrooms")
                                    gold_reward = gold_rng.randint(20, 30)
                                    character.gold += gold_reward
                                    character.add_relic("Odd Mushroom")
                                    log.info(
                                        "  Mushrooms reward: %d gold + Odd Mushroom",
                                        gold_reward,
                                    )

                                # Standard combat rewards (cards, potions, gold)
                                _apply_combat_rewards(
                                    character,
                                    result,
                                    combat_enc_type,
                                    combat_seed,
                                    run_rng,
                                    agent,
                                    reward_floor=fkey + 1,
                                    sts_map=sts_map,
                                    current_position=(floor_num, x_pos),
                                    remaining_path=_agent_remaining_path(
                                        agent,
                                        sts_map,
                                        character,
                                        (floor_num, x_pos),
                                        path,
                                        step_idx,
                                    ),
                                    act=act,
                                )

                    # Check if multi-phase event should continue
                    if event.multi_phase and event.event_id == "Dead Adventurer":
                        from .events import _da_state as da_st

                        if da_st.get("phase", 0) < 3 and not da_st.get("combat_needed"):
                            event_done = False  # Can loot again
                        else:
                            event_done = True
                    elif event.multi_phase and event.event_id == "Scrap Ooze":
                        from .events import _ooze_state as ooze_st

                        event_done = ooze_st.get("done", True)
                    else:
                        event_done = True

                attrs.update(
                    {
                        "event_id": event.event_id,
                        "choice_idx": choice_idx,
                        "event_result": str(desc),
                        "enemies": event_enemies_str,
                    }
                )
                result.encounter_types.append("event")
                result.damage_per_floor.append(event_damage)
                result.floors_cleared += 1

            elif room_type == RoomType.SHOP:
                log.info("FLOOR %d SHOP", fkey + 1)
                shop_inv = generate_shop(run_rng, fkey, character)
                agent.shop(shop_inv, character)
                result.encounter_types.append("shop")
                result.damage_per_floor.append(0)
                result.floors_cleared += 1

            elif room_type == RoomType.TREASURE:
                log.info("FLOOR %d TREASURE", fkey + 1)
                tres = open_treasure(character, run_rng, fkey)
                log.info("  Found %d gold and %s", tres.gold_found, tres.relic_found)
                attrs.update(
                    {
                        "gold_found": tres.gold_found,
                        "relic_found": tres.relic_found,
                    }
                )
                result.encounter_types.append("treasure")
                result.damage_per_floor.append(0)
                result.floors_cleared += 1

            else:
                # Combat rooms: MONSTER / ELITE / BOSS
                encounter_id = get_encounter_for_room(room_type, encounter_queue)
                if encounter_id is None:
                    log.warning(
                        "FLOOR %d %s: no encounter assigned, skipping",
                        fkey + 1,
                        room_type.name,
                    )
                else:
                    encounter_type = room_type_str
                    result.encounter_types.append(encounter_type)

                    # Track encounter for open-knowledge queries (before rewards,
                    # so possible_encounters includes the just-seen fight)
                    if room_type == RoomType.MONSTER:
                        hallway_seen.append(encounter_id)
                    elif room_type == RoomType.ELITE:
                        elites_seen.append(encounter_id)

                    combat_seed = run_rng.combat_seed(fkey)
                    combat = builder.build_combat(
                        encounter_type,
                        encounter_id,
                        combat_seed,
                        character=character,
                    )

                    damage = agent.run_battle(combat)
                    result.damage_per_floor.append(damage)
                    result.damage_taken_total += damage
                    result.max_hp_gained_total += combat.max_hp_gained

                    obs = combat.observe()
                    enemies_str = ", ".join(
                        e.name for e in combat._state.enemies if e.name != "Empty"
                    )
                    attrs.update(
                        {
                            "encounter_id": encounter_id,
                            "damage_taken": damage,
                            "max_hp_gained": combat.max_hp_gained,
                            "survived": not obs.player_dead,
                            "turns": obs.turn,
                            "enemies": enemies_str,
                        }
                    )
                    result.combat_log.append(
                        f"FLOOR {fkey + 1} ({encounter_type}/{encounter_id}): "
                        f"enemies=[{enemies_str}] damage={damage} turns={obs.turn} "
                        f"outcome={'died' if obs.player_dead else 'won'}"
                    )

                    if obs.player_dead:
                        log.info(
                            "FLOOR %d (%s/%s): DIED (damage=%d)",
                            fkey + 1,
                            encounter_type,
                            encounter_id,
                            damage,
                        )
                        character.player_hp = 0
                        result.final_hp = 0
                        died = True
                    else:
                        character.player_hp = obs.player_hp
                        character.player_max_hp = obs.player_max_hp
                        character.potions = list(combat._state.potions)
                        builder.sync_combat_counters(character, combat)
                        relics_mod.on_combat_end(character)
                        result.final_hp = character.player_hp
                        result.max_hp = character.player_max_hp

                        log.info(
                            "FLOOR %d (%s/%s): WON (damage=%d, hp=%d/%d)",
                            fkey + 1,
                            encounter_type,
                            encounter_id,
                            damage,
                            character.player_hp,
                            character.player_max_hp,
                        )

                        _apply_combat_rewards(
                            character,
                            result,
                            encounter_type,
                            combat_seed,
                            run_rng,
                            agent,
                            reward_floor=fkey + 1,
                            sts_map=sts_map,
                            current_position=(floor_num, x_pos),
                            remaining_path=_agent_remaining_path(
                                agent,
                                sts_map,
                                character,
                                (floor_num, x_pos),
                                path,
                                step_idx,
                            ),
                            act=act,
                        )

                        result.floors_cleared += 1

            room_record = character.finish_room(
                room_before,
                floor=fkey + 1,
                room_type=room_type_str,
            )
            result.room_log.append(room_record)
            attrs["character_changes"] = room_record.changes

        if died:
            result.total_floors += len(path)
            return False

        step_idx += 1
        if node.room_type == RoomType.BOSS or not node.edges:
            break
        if len(node.edges) == 1:
            current = _normalize_map_edge(floor_num, node.edges[0])
        else:
            current = agent.pick_branch(sts_map, character, (floor_num, x_pos), seed)

    result.total_floors += len(path)
    result.final_hp = character.player_hp
    result.max_hp = character.player_max_hp
    return True


# ---------------------------------------------------------------------------
# Linear loop (legacy 8-floor fixed encounter list)
# ---------------------------------------------------------------------------


def _run_linear(
    seed: int,
    agent: RunAgentProtocol,
    character: Character,
    run_rng: RunRNG,
    *,
    observer: FloorObserver | None,
    neow_record: RoomRecord,
) -> RunResult:
    from .scenarios import act1_encounters

    encounter_list = act1_encounters(seed)

    result = RunResult(
        victory=False,
        floors_cleared=0,
        total_floors=len(encounter_list),
        final_hp=character.player_hp,
        max_hp=character.player_max_hp,
        damage_taken_total=0,
        max_hp_gained_total=0,
    )
    result.room_log.append(neow_record)

    for floor_idx, (encounter_type, encounter_id) in enumerate(encounter_list):
        character.floor = floor_idx + 1
        character.map_x = 0
        result.encounter_types.append(encounter_type)

        combat_seed = run_rng.combat_seed(floor_idx)

        with _floor_scope(observer, floor_idx + 1, encounter_type, character) as attrs:
            room_before = character.snapshot_for_log()

            combat = builder.build_combat(
                encounter_type,
                encounter_id,
                combat_seed,
                character=character,
            )

            damage = agent.run_battle(combat)
            result.damage_per_floor.append(damage)
            result.damage_taken_total += damage
            result.max_hp_gained_total += combat.max_hp_gained

            obs = combat.observe()
            enemies_str = ", ".join(
                e.name for e in combat._state.enemies if e.name != "Empty"
            )
            attrs.update(
                {
                    "encounter_id": encounter_id,
                    "damage_taken": damage,
                    "max_hp_gained": combat.max_hp_gained,
                    "survived": not obs.player_dead,
                    "turns": obs.turn,
                    "enemies": enemies_str,
                }
            )
            result.combat_log.append(
                f"FLOOR {floor_idx + 1} ({encounter_type}/{encounter_id}): "
                f"enemies=[{enemies_str}] damage={damage} turns={obs.turn} "
                f"outcome={'died' if obs.player_dead else 'won'}"
            )

            if obs.player_dead:
                log.info(
                    "FLOOR %d (%s/%s): DIED (damage=%d)",
                    floor_idx + 1,
                    encounter_type,
                    encounter_id,
                    damage,
                )
                character.player_hp = 0
                result.final_hp = 0
                room_record = character.finish_room(
                    room_before,
                    floor=floor_idx + 1,
                    room_type=encounter_type,
                )
                result.room_log.append(room_record)
                attrs["character_changes"] = room_record.changes
                return result

            character.player_hp = obs.player_hp
            character.player_max_hp = obs.player_max_hp
            character.potions = list(combat._state.potions)
            builder.sync_combat_counters(character, combat)
            relics_mod.on_combat_end(character)
            result.final_hp = character.player_hp
            result.max_hp = character.player_max_hp

            log.info(
                "FLOOR %d (%s/%s): WON (damage=%d, hp=%d/%d)",
                floor_idx + 1,
                encounter_type,
                encounter_id,
                damage,
                character.player_hp,
                character.player_max_hp,
            )

            _apply_combat_rewards(
                character,
                result,
                encounter_type,
                combat_seed,
                run_rng,
                agent,
                reward_floor=floor_idx + 1,
                remaining_path=[
                    (floor_idx + 1 + i, 0)
                    for i in range(len(encounter_list) - floor_idx - 1)
                ],
            )

            result.floors_cleared += 1

            room_record = character.finish_room(
                room_before,
                floor=floor_idx + 1,
                room_type=encounter_type,
            )
            result.room_log.append(room_record)
            attrs["character_changes"] = room_record.changes

    result.victory = True
    result.final_hp = character.player_hp
    result.max_hp = character.player_max_hp
    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@contextmanager
def _floor_scope(
    observer: FloorObserver | None,
    floor: int,
    room_type: str,
    character: Character,
) -> Iterator[dict[str, Any]]:
    """Wrap a floor in the observer's scope, or yield an empty dict if no observer."""
    if observer is None:
        attrs: dict[str, Any] = {}
        yield attrs
    else:
        with observer.floor_scope(floor, room_type, character) as attrs:
            yield attrs


@dataclass
class _RestExecResult:
    choice: RestChoice
    hp_healed: int = 0
    card_upgraded: str | None = None


def _execute_rest_choice(
    agent: RunAgentProtocol,
    character: Character,
    *,
    sts_map: StSMap | None = None,
    current_position: tuple[int, int] | None = None,
) -> _RestExecResult:
    """Ask the agent for a RestResult, then execute it.

    Falls back to healing if UPGRADE was chosen but no targets exist or
    the chosen card isn't upgradeable.
    """
    result = agent.pick_rest_choice(
        character,
        sts_map=sts_map,
        current_position=current_position,
    )

    if result.choice == RestChoice.UPGRADE and result.card_upgraded:
        target = result.card_upgraded
        from ..combat.cards import find_upgrade_index

        if find_upgrade_index(character.deck, target) is not None:
            rest_upgrade(character, target)
            return _RestExecResult(RestChoice.UPGRADE, card_upgraded=target)
        # Card not found or not upgradeable — fall through to heal

    healed = rest_heal(character)
    return _RestExecResult(RestChoice.REST, hp_healed=healed)


def _upcoming_from_path(
    remaining_path: list[tuple[int, int]],
    sts_map: StSMap | None,
) -> list[tuple[str, str]]:
    """Derive upcoming (type, id) hints from the remaining path nodes."""
    upcoming: list[tuple[str, str]] = []
    for floor_num, x_pos in remaining_path:
        node = sts_map.get_node(floor_num, x_pos) if sts_map is not None else None
        if node is None:
            continue
        upcoming.append((node.room_type.name.lower(), ""))
    return upcoming


def _apply_combat_rewards(
    character: Character,
    result: RunResult,
    encounter_type: str,
    combat_seed: int,
    run_rng: RunRNG,
    agent: RunAgentProtocol,
    *,
    reward_floor: int | None = None,
    sts_map: StSMap | None = None,
    current_position: tuple[int, int] | None = None,
    remaining_path: list[tuple[int, int]] | None = None,
    act: int = 1,
) -> None:
    """Roll and apply post-combat rewards, delegating card pick to the agent."""
    room = (
        _RewardRoom.ELITE
        if encounter_type == "elite"
        else _RewardRoom.BOSS
        if encounter_type == "boss"
        else _RewardRoom.MONSTER
    )
    reward_floor_idx = (reward_floor - 1) if reward_floor is not None else 0
    offer, new_factor, new_potion_chance = roll_combat_reward_offer(
        run_rng,
        reward_floor_idx,
        room,
        card_rarity_factor=character.card_rarity_factor,
        potion_chance=character.potion_chance,
        event_bus=character.event_bus,
        relics=character.relics,
        act=act,
    )
    character.card_rarity_factor = new_factor
    character.potion_chance = new_potion_chance

    upcoming = _upcoming_from_path(remaining_path or [], sts_map)

    picked = agent.pick_card(
        character,
        list(offer.card_choices),
        upcoming,
        combat_seed,
        sts_map=sts_map,
        current_position=current_position,
    )

    if picked is not None:
        character.add_card(picked)
        result.cards_added.append(picked)
        log.info("  Card reward: picked %s from %s", picked, offer.card_choices)
    else:
        log.info("  Card reward: skipped %s", offer.card_choices)

    if offer.potion is not None:
        floor_label = f"floor {reward_floor}" if reward_floor is not None else "floor ?"
        if len(character.potions) < character.max_potion_slots:
            character.add_potion(offer.potion)
            result.potions_gained.append(offer.potion)
            log.info(
                "  Potion reward: %s gained on %s (slots: %s)",
                offer.potion,
                floor_label,
                character.potions,
            )
        else:
            # Bag full — ask the agent which potion to discard
            discard = agent.pick_potion_to_discard(character, offer.potion)
            if discard == offer.potion:
                log.info(
                    "  Potion reward: %s declined on %s (bag full)",
                    offer.potion,
                    floor_label,
                )
            elif discard in character.potions:
                character.potions.remove(discard)
                character.add_potion(offer.potion)
                result.potions_gained.append(offer.potion)
                log.info(
                    "  Potion reward: %s gained on %s (discarded %s, slots: %s)",
                    offer.potion,
                    floor_label,
                    discard,
                    character.potions,
                )
            else:
                log.info(
                    "  Potion reward: %s declined on %s (invalid discard choice %s)",
                    offer.potion,
                    floor_label,
                    discard,
                )

    character.gold += offer.gold

    if room == _RewardRoom.ELITE:
        relic = roll_elite_relic(
            run_rng.derive("relic", reward_floor_idx, "elite"),
            owned=character.relics,
        )
        if relic is not None:
            character.add_relic(relic)
            log.info("  Elite relic reward: %s", relic)
    elif room == _RewardRoom.BOSS:
        available = roll_boss_relic_choices(
            run_rng.derive("relic", reward_floor_idx, "boss"),
            owned=character.relics,
        )
        if available:
            relic = agent.pick_boss_relic(character, available)
            if relic is None:
                log.info("  Boss relic reward: skipped %s", available)
            else:
                character.add_relic(relic)
                log.info("  Boss relic reward: %s", relic)