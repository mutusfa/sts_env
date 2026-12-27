"""EVENT ('?') room resolution — the event half of ``orchestrator._run_act``.

One loop drives every event, data-driven by :class:`~.events.EventSpec` /
:class:`~.events.EventChoice` fields instead of per-event branches:

* ``EventChoice.available``  — hidden choices: the agent sees a filtered
  EventSpec; its index is mapped back to the full choice list.
* ``requires_card_removal / _transform (× transform_count) / _upgrade`` — deck
  picks via ``agent.pick_card_to_remove / _transform / _upgrade``.
* ``card_offer``             — "choose 1 of N" (The Library) via ``agent.pick_card``.
* ``combat`` (EventCombat)   — fight + declarative bonus rewards.
* ``next_page``              — follow-up EventSpec page presented through another
  ``pick_event_choice(..., reset_budget=False)`` (Cursed Tome, Colosseum).

Remaining Act 1 special cases kept as-is: Dead Adventurer and Scrap Ooze
(multi-phase module state), Match and Keep (grid sub-game).  Act 1 agent calls,
RNG keys and outcomes are unchanged.
"""

from __future__ import annotations

import dataclasses
import logging
from typing import TYPE_CHECKING, Any

from . import builder
from . import relics as relics_mod
from .events import EventChoice, EventSpec, get_event, random_event, resolve_event
from .rewards import Room, roll_card_rewards, roll_elite_relic

if TYPE_CHECKING:
    from .character import Character
    from .events import EventCombat
    from .map import StSMap
    from .orchestrator import RunAgentProtocol, RunResult
    from .rng_streams import RunRNG

# Same logger as the orchestrator so event log lines are unchanged.
log = logging.getLogger("sts_env.run.orchestrator")

# Seed offset between successive fights of one event (Colosseum's second fight);
# combat seeds are ``seed * 1000 + floor`` so +500 never collides with a floor.
_EXTRA_FIGHT_SEED_STRIDE = 500


@dataclasses.dataclass
class _RoomCtx:
    agent: "RunAgentProtocol"
    character: "Character"
    run_rng: "RunRNG"
    result: "RunResult"
    act: int
    fkey: int
    position: tuple[int, int]
    sts_map: "StSMap"
    path: list[tuple[int, int]]
    step_idx: int
    damage: int = 0
    enemies_str: str = ""
    fights: int = 0

    @property
    def where(self) -> dict[str, Any]:
        return {"sts_map": self.sts_map, "current_position": self.position}

    def remaining_path(self) -> list[tuple[int, int]]:
        from .orchestrator import _agent_remaining_path

        return _agent_remaining_path(
            self.agent, self.sts_map, self.character, self.position, self.path, self.step_idx
        )


def available_view(spec: EventSpec, character: "Character") -> tuple[EventSpec, list[int]]:
    """EventSpec restricted to currently available choices + index map.

    Returns *spec* itself (identity map) when every choice is available.
    """
    idx = [
        i for i, c in enumerate(spec.choices)
        if c.available is None or c.available(character)
    ]
    if len(idx) == len(spec.choices):
        return spec, idx
    view = dataclasses.replace(spec, choices=[spec.choices[i] for i in idx])
    return view, idx


def run_event_room(
    agent: "RunAgentProtocol",
    character: "Character",
    run_rng: "RunRNG",
    result: "RunResult",
    *,
    act: int,
    fkey: int,
    position: tuple[int, int],
    sts_map: "StSMap",
    path: list[tuple[int, int]],
    step_idx: int,
) -> tuple[bool, dict[str, Any]]:
    """Roll and play one event room.  Returns ``(died, observer_attrs)``.

    Appends this floor's ``encounter_types`` / ``damage_per_floor`` /
    ``floors_cleared`` bookkeeping to *result* exactly as the inline loop did.
    """
    ctx = _RoomCtx(agent, character, run_rng, result, act, fkey, position, sts_map, path, step_idx)
    event = random_event(
        run_rng, fkey, character.seen_events, act=act,
        character=character, map_row=position[0],
    )
    character.seen_events.append(event.event_id)
    log.info("FLOOR %d EVENT: %s", fkey + 1, event.event_id)
    _setup_multi_phase(event, run_rng, fkey)

    died = False
    desc: object = ""
    choice_idx = 0
    page: EventSpec | None = event
    while page is not None and not died:
        event_done = False
        choice: EventChoice | None = None
        while not event_done:
            view, idx_map = available_view(page, character)
            pick_kwargs: dict[str, Any] = dict(ctx.where)
            if page is not event:
                pick_kwargs["reset_budget"] = False  # pages share the event's budget
            picked = int(agent.pick_event_choice(view, character, **pick_kwargs))
            choice_idx = idx_map[picked]

            event_phase = 0
            if page.multi_phase and page.event_id == "Dead Adventurer":
                from .events import _da_state

                event_phase = _da_state.get("phase", 0)

            desc = resolve_event(
                page.event_id, choice_idx, character, run_rng, fkey, phase=event_phase,
            )
            log.info("  Event result: %s", desc)

            if page.event_id == "Match and Keep" and choice_idx == 0:
                desc = _run_match_and_keep(ctx) or desc

            choice = page.choices[choice_idx]
            _apply_deck_picks(ctx, choice)
            if choice.card_offer is not None:
                _offer_cards(ctx, page, choice, choice_idx)

            fight = _combat_for(page, choice)
            if fight is not None:
                died = _fight(ctx, page, *fight)
                if died:
                    break

            if character.player_hp <= 0:
                # Event HP loss (Cursed Tome, The Nest, ...) can kill.
                log.info("FLOOR %d EVENT: DIED (hp reached 0)", fkey + 1)
                character.player_hp = 0
                result.final_hp = 0
                died = True
                break

            event_done = _phase_done(page)
        page = get_event(choice.next_page) if (choice is not None and choice.next_page and not died) else None

    attrs = {
        "event_id": event.event_id,
        "choice_idx": choice_idx,
        "event_result": str(desc),
        "enemies": ctx.enemies_str,
    }
    result.encounter_types.append("event")
    result.damage_per_floor.append(ctx.damage)
    result.floors_cleared += 1
    return died, attrs


# ---------------------------------------------------------------------------
# Multi-phase Act 1 events (module-level state in events.py)
# ---------------------------------------------------------------------------


def _setup_multi_phase(event: EventSpec, run_rng: "RunRNG", fkey: int) -> None:
    if event.multi_phase and event.event_id == "Dead Adventurer":
        from .events import _da_state, dead_adventurer_setup

        _da_state.clear()
        _da_state.update(dead_adventurer_setup(run_rng, fkey))
    elif event.multi_phase and event.event_id == "Scrap Ooze":
        from .events import _ooze_state, _scrap_ooze_setup

        _ooze_state.clear()
        _ooze_state.update(_scrap_ooze_setup())


def _phase_done(page: EventSpec) -> bool:
    if page.multi_phase and page.event_id == "Dead Adventurer":
        from .events import _da_state

        return not (_da_state.get("phase", 0) < 3 and not _da_state.get("combat_needed"))
    if page.multi_phase and page.event_id == "Scrap Ooze":
        from .events import _ooze_state

        return _ooze_state.get("done", True)
    return True


# ---------------------------------------------------------------------------
# Deck picks / card offers
# ---------------------------------------------------------------------------


def _apply_deck_picks(ctx: _RoomCtx, choice: EventChoice) -> None:
    agent, character = ctx.agent, ctx.character
    if choice.requires_card_removal:
        card = agent.pick_card_to_remove(character, **ctx.where)
        if card and card in character.deck:
            character.deck.remove(card)
            log.info("  Card removed: %s", card)
        else:
            log.info("  Card removal skipped (agent returned %s)", card)

    if choice.requires_card_transform:
        from .events import transform_card

        for i in range(choice.transform_count):
            card = agent.pick_card_to_transform(character, **ctx.where)
            if card and card in character.deck:
                new_card = transform_card(character, card, ctx.run_rng, ctx.fkey, index=i)
                log.info("  Card transformed: %s -> %s", card, new_card)
            else:
                log.info("  Card transform skipped (agent returned %s)", card)

    if choice.requires_card_upgrade:
        card = agent.pick_card_to_upgrade(character, **ctx.where)
        if card:
            from ..combat.cards import apply_upgrade, find_upgrade_index

            idx = find_upgrade_index(character.deck, card)
            if idx is not None:
                before = character.deck[idx]
                character.deck[idx] = apply_upgrade(before)
                log.info("  Card upgraded: %s -> %s", before, character.deck[idx])
            else:
                log.info("  Card upgrade skipped (agent returned %s)", card)
        else:
            log.info("  Card upgrade skipped (agent returned %s)", card)


def _offer_cards(ctx: _RoomCtx, page: EventSpec, choice: EventChoice, choice_idx: int) -> None:
    """'Choose 1 of N' (The Library): delegated to ``agent.pick_card``."""
    from .orchestrator import _upcoming_from_path

    rng = ctx.run_rng.derive("event_resolve", ctx.fkey, page.event_id, choice_idx, "offer")
    offer = choice.card_offer(ctx.character, rng)
    picked = ctx.agent.pick_card(
        ctx.character,
        list(offer),
        _upcoming_from_path(ctx.remaining_path(), ctx.sts_map),
        ctx.run_rng.combat_seed(ctx.fkey),
        **ctx.where,
    )
    if picked is not None and picked in offer:
        ctx.character.add_card(picked)
        log.info("  Event card: picked %s from %s", picked, offer)
    else:
        log.info("  Event card: skipped %s", offer)


# ---------------------------------------------------------------------------
# Event combat
# ---------------------------------------------------------------------------


def _combat_for(page: EventSpec, choice: EventChoice) -> tuple[str, str, "EventCombat | None"] | None:
    """(encounter_type, encounter_id, declarative spec) for a fighting choice."""
    if choice.combat is not None:
        return choice.combat.encounter_type, choice.combat.encounter_id, choice.combat
    if not choice.triggers_combat:
        return None
    enc_type = page.encounter_type or "monster"
    enc_id = page.encounter_id or ""
    if page.event_id == "Dead Adventurer":
        from .events import _da_state

        if _da_state.get("combat_needed"):
            enc_type = _da_state["combat_encounter_type"]
            enc_id = _da_state["combat_encounter_id"]
    if not enc_id:
        return None
    return enc_type, enc_id, None


def _fight(
    ctx: _RoomCtx,
    page: EventSpec,
    enc_type: str,
    enc_id: str,
    spec: "EventCombat | None",
) -> bool:
    """Run one event fight and its rewards.  Returns True if the player died."""
    from .orchestrator import _apply_combat_rewards

    character, result, fkey = ctx.character, ctx.result, ctx.fkey
    combat_seed = ctx.run_rng.combat_seed(fkey) + _EXTRA_FIGHT_SEED_STRIDE * ctx.fights
    ctx.fights += 1
    combat = builder.build_combat(enc_type, enc_id, combat_seed, character=character)

    damage = ctx.agent.run_battle(combat)
    ctx.damage += damage
    result.damage_taken_total += damage
    result.max_hp_gained_total += combat.max_hp_gained

    obs = combat.observe()
    ctx.enemies_str = ", ".join(e.name for e in combat._state.enemies if e.name != "Empty")
    result.combat_log.append(
        f"FLOOR {fkey + 1} (event_combat/{enc_id}): "
        f"enemies=[{ctx.enemies_str}] damage={damage} turns={obs.turn} "
        f"outcome={'died' if obs.player_dead else 'won'}"
    )
    if obs.player_dead:
        log.info("FLOOR %d EVENT COMBAT (%s): DIED (damage=%d)", fkey + 1, enc_id, damage)
        character.player_hp = 0
        result.final_hp = 0
        result.damage_per_floor.append(ctx.damage)
        return True

    character.player_hp = obs.player_hp
    character.player_max_hp = obs.player_max_hp
    character.potions = list(combat._state.potions)
    builder.sync_combat_counters(character, combat)
    relics_mod.on_combat_end(character)
    result.final_hp = character.player_hp
    result.max_hp = character.player_max_hp
    log.info(
        "FLOOR %d EVENT COMBAT (%s): WON (damage=%d, hp=%d/%d)",
        fkey + 1, enc_id, damage, character.player_hp, character.player_max_hp,
    )

    if page.event_id == "Dead Adventurer":
        _dead_adventurer_bonus(ctx)

    standard = True
    if spec is not None:
        if not spec.rewards:
            return False
        _event_bonus_rewards(ctx, page, spec)
        standard = spec.standard_rewards

    if standard:
        _apply_combat_rewards(
            character,
            result,
            enc_type,
            combat_seed,
            ctx.run_rng,
            ctx.agent,
            reward_floor=fkey + 1,
            remaining_path=ctx.remaining_path(),
            act=ctx.act,
            **ctx.where,
        )
    else:
        _event_card_reward(ctx, combat_seed)
    return False


def _dead_adventurer_bonus(ctx: _RoomCtx) -> None:
    from .events import _da_state as da_st

    if not da_st.get("combat_needed"):
        return
    character = ctx.character
    gold_reward = da_st.get("combat_gold_reward", 0)
    character.gain_gold(gold_reward)
    log.info("  DA bonus gold: %d", gold_reward)
    if da_st.get("combat_relic_reward"):
        relic = roll_elite_relic(
            ctx.run_rng.derive("relic", ctx.fkey, "event_elite"),
            owned=character.relics,
        )
        if relic:
            character.add_relic(relic)
            log.info("  DA bonus relic: %s", relic)
    da_st["combat_needed"] = False


def _event_bonus_rewards(ctx: _RoomCtx, page: EventSpec, spec: "EventCombat") -> None:
    """Bonus gold / relics declared on an EventCombat (before card rewards)."""
    character = ctx.character
    gold = spec.gold
    if isinstance(gold, tuple):
        key = spec.gold_rng_key or page.event_id
        gold = ctx.run_rng.derive("gold", ctx.fkey, key).randint(gold[0], gold[1])
    if gold:
        character.gain_gold(gold)
    gained: list[str] = []
    for relic in spec.relics:
        if relic not in character.relics:
            character.add_relic(relic)
            gained.append(relic)
    if spec.relic_tiers:
        from .events_act2 import roll_relic_of_tier

        rng = ctx.run_rng.derive("relic", ctx.fkey, "event", page.event_id)
        for tier in spec.relic_tiers:
            relic = roll_relic_of_tier(rng, tier, character.relics)
            if relic is not None:
                character.add_relic(relic)
                gained.append(relic)
    log.info("  %s reward: %d gold + %s", page.event_id, gold, gained)


def _event_card_reward(ctx: _RoomCtx, combat_seed: int) -> None:
    """Single card reward rolled as C++ createCardReward(Room::EVENT)."""
    from .orchestrator import _upcoming_from_path

    character = ctx.character
    cards, factor = roll_card_rewards(
        ctx.run_rng.derive("card_reward", ctx.fkey),
        color=character.character_class,
        room=Room.EVENT,
        card_rarity_factor=character.card_rarity_factor,
        event_bus=character.event_bus,
        relics=character.relics,
        act=ctx.act,
    )
    character.card_rarity_factor = factor
    picked = ctx.agent.pick_card(
        character,
        list(cards),
        _upcoming_from_path(ctx.remaining_path(), ctx.sts_map),
        combat_seed,
        **ctx.where,
    )
    if picked is not None:
        character.add_card(picked)
        ctx.result.cards_added.append(picked)
        log.info("  Card reward: picked %s from %s", picked, cards)
    else:
        log.info("  Card reward: skipped %s", cards)


# ---------------------------------------------------------------------------
# Match and Keep (Act 1 shrine) grid sub-game
# ---------------------------------------------------------------------------


def _run_match_and_keep(ctx: _RoomCtx) -> str:
    """Up to 5 attempts × 2 slot picks; budget shared via reset_budget=False.

    Returns the last attempt's result description.
    """
    from .events import (
        match_and_keep_attempts_remaining,
        match_and_keep_done,
        match_and_keep_extra_context,
        match_and_keep_grid_text,
        match_and_keep_grid_view,
        match_and_keep_resolve,
        match_and_keep_setup_for_floor,
    )

    agent, character = ctx.agent, ctx.character
    match_and_keep_setup_for_floor(character, ctx.run_rng, ctx.fkey)
    mk_context = match_and_keep_extra_context()

    def _noop(c: object, r: object) -> str:
        return ""

    desc = ""
    reset = True
    while not match_and_keep_done():
        grid = match_and_keep_grid_view()
        attempts = match_and_keep_attempts_remaining()
        available = [i for i, s in enumerate(grid) if s.state.name != "MATCHED"]

        first_event = EventSpec(
            event_id="Match and Keep - Pick First",
            description=f"Attempts remaining: {attempts}\nGrid:\n{match_and_keep_grid_text(grid)}",
            choices=[
                EventChoice(label=f"Slot {i}: {grid[i].visible_card or '?'}", effect=_noop)
                for i in available
            ],
        )
        c1 = agent.pick_event_choice(
            first_event, character, extra_context=mk_context, reset_budget=reset, **ctx.where,
        )
        idx1 = available[max(0, min(c1, len(available) - 1))]

        # Second slot pick: idx1 shown as CHOSEN (card revealed).
        remaining = [i for i in available if i != idx1]
        second_event = EventSpec(
            event_id="Match and Keep - Pick Second",
            description=(
                f"Attempts remaining: {attempts}\nGrid:\n"
                f"{match_and_keep_grid_text(grid, chosen_idx=idx1)}"
            ),
            choices=[
                EventChoice(label=f"Slot {i}: {grid[i].visible_card or '?'}", effect=_noop)
                for i in remaining
            ],
        )
        c2 = agent.pick_event_choice(
            second_event, character, extra_context=mk_context, reset_budget=False, **ctx.where,
        )
        idx2 = remaining[max(0, min(c2, len(remaining) - 1))]

        desc = match_and_keep_resolve(idx1, idx2, character)
        log.info("  M&K: %s", desc)
        reset = False

    log.info("  M&K complete")
    return desc
