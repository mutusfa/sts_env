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

from .character import Character, act_floor_offset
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

        ``event.choices`` holds only the currently available choices (e.g.
        unaffordable gold options are hidden); the returned index refers to
        that list.  Multi-step events (Cursed Tome, Colosseum) call this again
        with follow-up page EventSpecs and ``reset_budget=False``.  "Choose 1
        of N cards" events (The Library) and event-combat card rewards use
        :meth:`pick_card`.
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
                from .event_room import run_event_room

                died, event_attrs = run_event_room(
                    agent,
                    character,
                    run_rng,
                    result,
                    act=act,
                    fkey=fkey,
                    position=(floor_num, x_pos),
                    sts_map=sts_map,
                    path=path,
                    step_idx=step_idx,
                )
                attrs.update(event_attrs)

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

    Coffee Dripper forbids Rest and Fusion Hammer forbids Smith: a forbidden
    choice falls back to the other option (Smith uses the best target); with
    neither available nothing happens (REST with 0 HP healed).
    """
    from ..combat.cards import find_upgrade_index

    can_rest = relics_mod.can_rest(character.relics)
    can_smith = relics_mod.can_upgrade(character.relics)
    result = agent.pick_rest_choice(
        character,
        sts_map=sts_map,
        current_position=current_position,
    )

    if result.choice == RestChoice.UPGRADE and result.card_upgraded and can_smith:
        target = result.card_upgraded
        if find_upgrade_index(character.deck, target) is not None:
            rest_upgrade(character, target)
            return _RestExecResult(RestChoice.UPGRADE, card_upgraded=target)
        # Card not found or not upgradeable — fall through to heal

    if can_rest:
        healed = rest_heal(character)
        return _RestExecResult(RestChoice.REST, hp_healed=healed)

    if can_smith:
        target = _best_upgrade_target(character)
        if target is not None:
            rest_upgrade(character, target)
            return _RestExecResult(RestChoice.UPGRADE, card_upgraded=target)

    log.info("  Rest site: no available option (relics=%s)", character.relics)
    return _RestExecResult(RestChoice.REST, hp_healed=0)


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


_ASTROLABE_PICKS = 3
_EMPTY_CAGE_REMOVALS = 2


def _select_deck_cards(
    pick_fn: Any,
    character: Character,
    count: int,
    *,
    rng: Any,
    purpose: str,
    **kwargs: Any,
) -> list[str]:
    """Mandatory multi-card selection from the deck (C++ card-select screen).

    Asks ``pick_fn(character, purpose=..., candidates=..., picks_remaining=...)``
    *count* times.  Each chosen card is taken out of ``character.deck`` right
    away so the agent cannot pick the same copy twice; the caller decides what
    happens to the returned cards.  Untransformable/unremovable cards (Curse of
    the Bell, Necronomicurse, Ascender's Bane) are never eligible.  A ``None``
    or ineligible pick falls back to a random eligible card, because the
    screen cannot be cancelled.
    """
    from .relic_hooks import UNTRANSFORMABLE_CARDS

    selected: list[str] = []
    for i in range(count):
        eligible = [c for c in character.deck if c.rstrip("+") not in UNTRANSFORMABLE_CARDS]
        if not eligible:
            break
        pick = pick_fn(
            character,
            purpose=purpose,
            candidates=list(eligible),
            picks_remaining=count - i,
            **kwargs,
        )
        if pick not in eligible:
            fallback = rng.choice(eligible)
            log.info("  %s: invalid pick %r, using %s", purpose, pick, fallback)
            pick = fallback
        character.deck.remove(pick)
        selected.append(pick)
    return selected


def _on_boss_relic_obtained(
    agent: RunAgentProtocol,
    character: Character,
    relic: str,
    run_rng: RunRNG,
    floor_key: int,
    *,
    result: RunResult | None = None,
    sts_map: StSMap | None = None,
    current_position: tuple[int, int] | None = None,
) -> None:
    """Obtain a boss relic and resolve its pickup effects.

    Decision-free effects (Pandora's Box, Calling Bell, Black Blood, Tiny
    House gold/HP/potion/upgrade) run in ``relic_hooks.apply_relic_on_obtain``
    via :meth:`Character.add_relic`; the ones that need the agent run here:

    * Astrolabe — choose 3 cards; each is transformed, then upgraded.
    * Empty Cage — choose 2 cards to remove.
    * Tiny House — a card reward to pick from.
    """
    from ..combat.cards import apply_upgrade, is_upgradable
    from .relic_hooks import transformed_card
    from .rewards import roll_card_rewards

    potions_before = len(character.potions)
    character.add_relic(relic, rng=run_rng.derive("relic_obtain", floor_key, relic))
    kwargs: dict[str, Any] = {"sts_map": sts_map, "current_position": current_position}

    if relic == "Astrolabe":
        rng = run_rng.derive("transform", floor_key, relic)
        picked = _select_deck_cards(
            agent.pick_card_to_transform,
            character,
            _ASTROLABE_PICKS,
            rng=rng,
            purpose="Astrolabe",
            **kwargs,
        )
        for card in picked:
            new_card = transformed_card(card, rng)
            if is_upgradable(new_card):
                new_card = apply_upgrade(new_card)
            character.add_card(new_card)
            log.info("  Astrolabe: %s -> %s", card, new_card)
    elif relic == "EmptyCage":
        removed = _select_deck_cards(
            agent.pick_card_to_remove,
            character,
            _EMPTY_CAGE_REMOVALS,
            rng=run_rng.derive("relic_obtain", floor_key, relic, "fallback"),
            purpose="EmptyCage",
            **kwargs,
        )
        log.info("  Empty Cage: removed %s", removed)
    elif relic == "TinyHouse":
        # C++ createCardReward(BOSS_TREASURE): normal (non-elite) rarities.
        cards, factor = roll_card_rewards(
            run_rng.derive("card_reward", floor_key, relic),
            room=_RewardRoom.MONSTER,
            card_rarity_factor=character.card_rarity_factor,
            event_bus=character.event_bus,
            relics=character.relics,
            act=character.act,
        )
        character.card_rarity_factor = factor
        picked_card = agent.pick_card(
            character, list(cards), [], run_rng.combat_seed(floor_key), **kwargs
        )
        if picked_card is not None and picked_card in cards:
            character.add_card(picked_card)
            if result is not None:
                result.cards_added.append(picked_card)
        log.info("  Tiny House card reward: picked %s from %s", picked_card, cards)
        if result is not None and len(character.potions) > potions_before:
            result.potions_gained.append(character.potions[-1])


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

    if offer.potion is not None and not character.can_obtain_potions():
        log.info("  Potion reward: %s lost (Sozu)", offer.potion)
    elif offer.potion is not None:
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

    character.gain_gold(offer.gold)

    if room == _RewardRoom.ELITE:
        relic = roll_elite_relic(
            run_rng.derive("relic", reward_floor_idx, "elite"),
            owned=character.relics,
        )
        if relic is not None:
            character.add_relic(relic)
            log.info("  Elite relic reward: %s", relic)
        if "BlackStar" in character.relics:
            # Black Star: a second elite relic, never a campfire relic
            # (C++ returnNonCampfireRelic).
            from .relic_hooks import CAMPFIRE_RELICS

            second = roll_elite_relic(
                run_rng.derive("relic", reward_floor_idx, "elite_black_star"),
                owned=list(character.relics) + sorted(CAMPFIRE_RELICS),
            )
            if second is not None:
                character.add_relic(second)
                log.info("  Black Star relic reward: %s", second)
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
                _on_boss_relic_obtained(
                    agent,
                    character,
                    relic,
                    run_rng,
                    reward_floor_idx,
                    result=result,
                    sts_map=sts_map,
                    current_position=current_position,
                )
                log.info("  Boss relic reward: %s", relic)