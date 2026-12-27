"""Resolve scenario encounter definitions into Combat objects.

Maps encounter_type + encounter_id strings to Combat instances configured
with the player's current PlayerState (deck, HP, relics, potions, gold).
"""

from __future__ import annotations

from ..combat import Combat
from ..combat import encounters as enc
from ..combat import encounters_act2 as enc2
from ..combat import encounters_bosses_act2 as enc2b
from ..combat import encounters_events_act2 as enc2e
from ..combat.player_state import PlayerState
from .character import Character


def build_combat(
    encounter_type: str,
    encounter_id: str,
    seed: int,
    *,
    character: Character | PlayerState | None = None,
) -> Combat:
    """Create a Combat for the given encounter.

    Parameters
    ----------
    encounter_type:
        "easy", "hard", "monster", "boss", "elite", or "event".
        "monster" is treated identically to "easy"/"hard" (hallway fight).
        "event" tries the factory map first, then falls back to the elite
        factories with ``is_elite=False`` (event elites don't give elite relics).
    encounter_id:
        String identifier (e.g. ``"cultist"``, ``"Lagavulin"``).
    seed:
        Combat seed.
    character:
        A :class:`Character` (or bare :class:`PlayerState`) whose deck/HP/
        relics/potions/gold are forwarded directly to the factory.  When
        ``None`` a fresh Ironclad starter state is used.

    Returns
    -------
    A fully initialized :class:`Combat` (subscriptions, pre-battle hooks, opening
    hand) ready to ``observe()`` / ``step()``.  No second-phase setup.  For
    multiple independent runs from the same built instance, use
    :meth:`Combat.clone`.
    """
    ps: PlayerState = character if character is not None else PlayerState.ironclad_starter()

    is_elite = encounter_type == "elite"

    factory = _ENCOUNTER_FACTORY_MAP.get(encounter_id)

    if encounter_type == "event":
        if factory is not None:
            return factory(seed, ps, is_elite=False)
        raise ValueError(f"Unknown event encounter: {encounter_id}")

    if factory is None:
        raise ValueError(f"Unknown encounter: {encounter_type}/{encounter_id}")

    if encounter_type == "boss":
        # Construct inside the boss context so construction-time relic effects
        # (Slaver's Collar energy, Pantograph) already see is_boss=True.
        from ..combat.engine import boss_combat_construction

        with boss_combat_construction():
            combat = factory(seed, ps, is_elite=is_elite)
        if combat._state is not None:
            combat._state.is_boss = True
        return combat
    return factory(seed, ps, is_elite=is_elite)


def sync_combat_counters(character: Character, combat: Combat) -> None:
    """Sync relic_state and relic_data from CombatState back to Character.

    Call after combat ends to persist per-run relic counters across fights.
    """
    if combat._state is not None:
        from .relic_state import sync_relic_data_to_character

        sync_relic_data_to_character(character, combat._state)


# Map encounter_id strings to encounter factory functions.
# Factories have signature: (seed: int, character: PlayerState, *, is_elite: bool) -> Combat
_ENCOUNTER_FACTORY_MAP: dict[str, object] = {
    # Easy (weak) pool
    "cultist": enc.cultist,
    "jaw_worm": enc.jaw_worm,
    "two_louses": enc.two_louses,
    "small_slimes": enc.small_slimes,
    # Hard (strong) pool
    "gremlin_gang": enc.gremlin_gang,
    "lots_of_slimes": enc.lots_of_slimes,
    "red_slaver": enc.red_slaver,
    "exordium_thugs": enc.exordium_thugs,
    "exordium_wildlife": enc.exordium_wildlife,
    "blue_slaver": enc.blue_slaver,
    "looter": enc.looter,
    "large_slime": enc.large_slime,
    "three_louse": enc.three_louse,
    "two_fungi_beasts": enc.two_fungi_beasts,
    # Extra singles (used in events / direct construction)
    "acid_slime_m": enc.acid_slime_m,
    "spike_slime_m": enc.spike_slime_m,
    "acid_slime_l": enc.acid_slime_l,
    "spike_slime_l": enc.spike_slime_l,
    # Elites — keyed by display label (same as ELITE_POOL entries)
    "Gremlin Nob": enc.gremlin_nob,
    "Lagavulin": enc.lagavulin,
    "Three Sentries": enc.three_sentries,
    # Bosses
    "slime_boss": enc.slime_boss,
    "guardian": enc.guardian,
    "hexaghost": enc.hexaghost,
    # Event encounters
    "three_fungi_beasts_event": enc.three_fungi_beasts_event,
    "lagavulin_event": enc.lagavulin_event,
    # ----- Act 2 (The City) -----
    # Weak pool
    "spheric_guardian": enc2.spheric_guardian,
    "chosen": enc2.chosen,
    "shell_parasite": enc2.shell_parasite,
    "three_byrds": enc2.three_byrds,
    "two_thieves": enc2.two_thieves,
    # Strong pool
    "chosen_and_byrds": enc2.chosen_and_byrds,
    "sentry_and_sphere": enc2.sentry_and_sphere,
    "cultist_and_chosen": enc2.cultist_and_chosen,
    "three_cultist": enc2.three_cultist,
    "shelled_parasite_and_fungi": enc2.shelled_parasite_and_fungi,
    "snecko": enc2.snecko,
    "snake_plant": enc2.snake_plant,
    "centurion_and_healer": enc2.centurion_and_healer,
    # Elites
    "Gremlin Leader": enc2b.gremlin_leader,
    "Slavers": enc2.slavers,
    "Book of Stabbing": enc2.book_of_stabbing,
    # Bosses
    "automaton": enc2b.automaton,
    "collector": enc2b.collector,
    "champ": enc2b.champ,
    # Event encounters
    "masked_bandits_event": enc2e.masked_bandits_event,
    "colosseum_slavers_event": enc2e.colosseum_slavers_event,
    "colosseum_nobs_event": enc2e.colosseum_nobs_event,
}