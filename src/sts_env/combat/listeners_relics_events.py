"""Combat listeners for relics obtained from Act 2 events.

Registered into the shared ``RELIC_SUBSCRIPTIONS`` table (so ``Combat``
subscribes them like any other relic):

* RedMask (Masked Bandits): at combat start apply 1 Weak to all enemies.
* MutagenicStrength (Augmenter): at combat start gain 3 Strength, lost at the
  end of the first turn.
* Necronomicon (Cursed Tome): the first Attack costing 2+ each turn is played
  twice — the replay itself lives in ``cards.play_card``; this module only
  resets its once-per-turn flag (``relic_state["necronomicon_used"]``).
* Enchiridion (Cursed Tome): at combat start add a random Power card of your
  colour to hand; it costs 0 this turn.

NilrysCodex (the third Cursed Tome book) is registered as a run-level relic but
has no combat effect yet: its end-of-turn "choose 1 of 3 cards" needs a choice
point inside end-of-turn resolution, which the engine does not support.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .events import Event, listener
from .listeners_relics import RELIC_SUBSCRIPTIONS, _active

if TYPE_CHECKING:
    from .events import Owner
    from .state import CombatState


@listener(Event.COMBAT_START, "red_mask", subscriptions=[(RELIC_SUBSCRIPTIONS, "RedMask")])
def _red_mask(state: CombatState, owner: Owner, payload: dict) -> None:
    if not _active(state, "RedMask"):
        return
    from .powers import DebuffKind, apply_debuff

    for i, enemy in enumerate(state.enemies):
        if enemy.name != "Empty" and enemy.hp > 0:
            apply_debuff(state, enemy.powers, DebuffKind.WEAK, 1, target_index=i)


@listener(
    Event.COMBAT_START_PRE_DRAW,
    "mutagenic_strength",
    subscriptions=[(RELIC_SUBSCRIPTIONS, "MutagenicStrength")],
)
def _mutagenic_strength(state: CombatState, owner: Owner, payload: dict) -> None:
    if not _active(state, "MutagenicStrength"):
        return
    from .powers import DebuffKind, apply_debuff

    state.player_powers.strength += 3
    apply_debuff(state, state.player_powers, DebuffKind.STRENGTH_DOWN_EOT, 3)


@listener(
    Event.COMBAT_START_PRE_DRAW,
    "necronomicon_reset_combat",
    subscriptions=[(RELIC_SUBSCRIPTIONS, "Necronomicon")],
)
def _necronomicon_reset_combat(state: CombatState, owner: Owner, payload: dict) -> None:
    # relic_state persists across combats (synced back to Character).
    state.relic_state["necronomicon_used"] = 0


@listener(
    Event.TURN_START,
    "necronomicon_reset_turn",
    subscriptions=[(RELIC_SUBSCRIPTIONS, "Necronomicon")],
)
def _necronomicon_reset_turn(state: CombatState, owner: Owner, payload: dict) -> None:
    if owner == "player":
        state.relic_state["necronomicon_used"] = 0


@listener(Event.COMBAT_START, "enchiridion", subscriptions=[(RELIC_SUBSCRIPTIONS, "Enchiridion")])
def _enchiridion(state: CombatState, owner: Owner, payload: dict) -> None:
    if not _active(state, "Enchiridion"):
        return
    from .card import Card
    from .card_pools import typed_pool
    from .cards import CardColor, CardType, Rarity

    powers = [
        cid
        for rarity in (Rarity.COMMON, Rarity.UNCOMMON, Rarity.RARE)
        for cid in typed_pool(CardColor.RED, CardType.POWER, rarity)
    ]
    if not powers:
        return
    card = Card(state.rng.choice(powers), cost_override=0, cost_override_duration="turn")
    state.piles.spawn_to_hand(card, state)
