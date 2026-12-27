"""Character state for the strategic (run) layer.

Bundles all player state that persists between combats: deck, HP, potions,
relics, gold, and floor.  Provides factory methods, mutation helpers, and
serialisation for the LLM agent.

:class:`Character` extends :class:`~sts_env.combat.player_state.PlayerState`
with run-level fields (floor, event_bus, etc.) that are not needed by the
combat layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..combat.cards import CardColor

# Import the canonical definition from the combat engine.
# Re-exported here for convenience (``from sts_env.run.character import IRONCLAD_STARTER``).
from ..combat.engine import IRONCLAD_STARTER  # noqa: F401
from ..combat.player_state import PlayerState

# Run-layer event bus
from .bus import RunEventBus, RunEvent, wire_relics as _wire_relics
from .changelog import CharacterSnapshot, RoomRecord, finish_room, snapshot_from_character


def act_floor_offset(act: int) -> int:
    """Absolute-floor offset of *act*'s map row 0 (floor keys are 0-indexed).

    Act 1 rows 0..15 are floors 1..16.  Each later act starts after the
    previous boss row plus the boss-relic room (C++ ``enterBossTreasureRoom``
    increments ``floorNum``), so Act 2 row 0 is floor 18.
    """
    return 17 * (act - 1)


@dataclass
class Character(PlayerState):
    """Player state carried across the strategic layer of a run.

    Extends :class:`~sts_env.combat.player_state.PlayerState` with run-only
    fields that are irrelevant to the combat layer.

    Attributes:
        act: Current act (1-indexed).
        floor: Current absolute floor number (1-indexed; Act 1 = 1..16,
            Act 2 = 18..33 — floor 17 is the Act 1 boss-relic room).
        map_x: Horizontal map column at the current floor (0-indexed), or
            ``None`` before the first floor is entered.
        seen_events: Events already encountered this run.
        event_bus: Run-layer event bus (auto-wired on creation).
        card_rarity_factor: Persists across rewards — mirrors C++
            ``GameContext::cardRarityFactor``.
    """

    act: int = 1
    floor: int = 0
    map_x: int | None = None
    seen_events: list[str] = field(default_factory=list)
    event_bus: RunEventBus = field(default_factory=RunEventBus)
    # Persists across rewards — mirrors C++ GameContext::cardRarityFactor.
    # Note: a single RNG is used here (unlike C++ which has separate cardRng/merchantRng),
    # so shop pricing rolls will perturb card draws slightly vs the reference.
    card_rarity_factor: int = 0
    # Pity timer for potion drops — mirrors C++ GameContext::potionChance.
    potion_chance: float = 0.0

    def __post_init__(self) -> None:
        """Wire relic event handlers for starting relics."""
        _wire_relics(self.event_bus, self.relics)

    @property
    def map_position(self) -> tuple[int, int] | None:
        """``(row, x)`` on the current act's map, or None before the first room."""
        if self.map_x is None:
            return None
        return (self.floor - 1 - act_floor_offset(self.act), self.map_x)

    # ------------------------------------------------------------------
    # Factory methods
    # ------------------------------------------------------------------

    @classmethod
    def ironclad(cls) -> Character:
        """Return a fresh Ironclad starter character."""
        return cls()

    # ------------------------------------------------------------------
    # Mutation helpers
    # ------------------------------------------------------------------

    def add_card(self, card_id: str) -> None:
        """Add a card to the deck (from card rewards, events, shops, etc.)."""
        from .relic_hooks import apply_egg_upgrade

        final_id = apply_egg_upgrade(card_id, self.relics)
        self.deck.append(final_id)
        self.event_bus.emit(RunEvent.CARD_ADDED, character=self, card_id=final_id)

    def add_relic(self, relic_id: str, *, rng: "RNG | None" = None) -> None:
        """Add a relic and wire its event handlers into the bus.

        *rng* feeds random on-obtain effects (Pandora's Box, Calling Bell,
        Tiny House); callers in the run layer should pass
        ``run_rng.derive(...)``.  Decision-requiring pickups (Astrolabe,
        Empty Cage, Tiny House's card) are handled by the orchestrator.
        """
        from .relic_state import init_relic_on_obtain

        self.relics.append(relic_id)
        init_relic_on_obtain(relic_id, self)
        from .relic_hooks import apply_relic_on_obtain

        apply_relic_on_obtain(self, relic_id, rng=rng)
        _wire_relics(self.event_bus, [relic_id])

    def gain_gold(self, amount: int) -> None:
        """Gain gold and fire ``GOLD_GAINED`` (Bloody Idol heals on it)."""
        # Ectoplasm: "You can no longer gain Gold" (C++ obtainGold early-out,
        # before Bloody Idol).  Losing/spending gold is unaffected.
        if amount <= 0 or "Ectoplasm" in self.relics:
            return
        self.gold += amount
        self.event_bus.emit(RunEvent.GOLD_GAINED, character=self, amount=amount)

    def can_obtain_potions(self) -> bool:
        """False with Sozu ("You can no longer obtain potions")."""
        return "Sozu" not in self.relics

    def add_potion(self, potion_id: str) -> None:
        """Add a potion if a slot is available, otherwise discard it.

        Sozu blocks every potion gain (C++ obtainPotion early-out).
        """
        if not self.can_obtain_potions():
            return
        if len(self.potions) < self.max_potion_slots:
            self.potions.append(potion_id)
        # else: potion is discarded (no slot available)

    def has_relic(self, relic_name: str) -> bool:
        """Return True if the character possesses the named relic."""
        return relic_name in self.relics

    def heal(self, amount: int) -> None:
        """Heal the player, capped at max_hp."""
        self.player_hp = min(self.player_max_hp, self.player_hp + amount)

    # ------------------------------------------------------------------
    # Room change logging
    # ------------------------------------------------------------------

    def snapshot_for_log(self) -> CharacterSnapshot:
        """Capture log-relevant state at room entry."""
        return snapshot_from_character(self)

    def finish_room(
        self,
        before: CharacterSnapshot,
        *,
        floor: int,
        room_type: str,
    ) -> RoomRecord:
        """Diff against a room-entry snapshot and return a room record."""
        return finish_room(before, self, floor=floor, room_type=room_type)

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def summary(self) -> str:
        """Return a human-readable one-liner for the LLM agent."""
        return (
            f"HP={self.player_hp}/{self.player_max_hp} "
            f"Gold={self.gold} "
            f"Act={self.act} "
            f"Floor={self.floor} "
            f"Deck({len(self.deck)}) "
            f"Potions{self.potions} "
            f"Relics{self.relics}"
        )

    def snapshot(self) -> dict:
        """Return all state as a plain dict (for LLM context)."""
        return {
            "deck": list(self.deck),
            "player_hp": self.player_hp,
            "player_max_hp": self.player_max_hp,
            "potions": list(self.potions),
            "max_potion_slots": self.max_potion_slots,
            "gold": self.gold,
            "act": self.act,
            "floor": self.floor,
            "map_x": self.map_x,
            "relics": list(self.relics),
            "seen_events": list(self.seen_events),
        }