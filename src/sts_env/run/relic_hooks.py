"""Run-layer relic hooks (room enter, mystery rooms, shop gold spend)."""

from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING

from ..combat.rng import RNG
from .map import RoomType
from ..combat.relic_state import relic_active
from .relic_state import disable_relic_run

if TYPE_CHECKING:
    from .character import Character


class MysteryOutcome(Enum):
    MONSTER = auto()
    SHOP = auto()
    TREASURE = auto()
    EVENT = auto()


# C++ room outcome chances (getEventRoomOutcomeHelper).
_MONSTER_CHANCE = 0.10
_SHOP_CHANCE = 0.03
_TREASURE_CHANCE = 0.03


def apply_egg_upgrade(card_id: str, relics: list[str] | set[str]) -> str:
    """Return card_id with '+' suffix when an egg relic would auto-upgrade it.

    Used at offer time (rewards, shop) so agents see the upgraded card ID
    they will receive, without tracking egg state themselves.
    """
    if not card_id or card_id.endswith("+"):
        return card_id
    from ..combat.cards import CardType, get_spec

    try:
        spec = get_spec(card_id)
    except KeyError:
        return card_id
    if spec.card_type == CardType.ATTACK and "MoltenEgg" in relics:
        return card_id + "+"
    if spec.card_type == CardType.SKILL and "FrozenEgg" in relics:
        return card_id + "+"
    if spec.card_type == CardType.POWER and "ToxicEgg" in relics:
        return card_id + "+"
    return card_id


def _upgrade_random_card(character: Character, card_type: str) -> None:
    from ..combat.cards import CardType, apply_upgrade, get_spec, is_upgradable

    type_map = {
        "attack": CardType.ATTACK,
        "skill": CardType.SKILL,
    }
    want = type_map[card_type]
    candidates = [
        i for i, cid in enumerate(character.deck)
        if is_upgradable(cid) and get_spec(cid.rstrip("+")).card_type == want
    ]
    if not candidates:
        return
    idx = candidates[0]
    character.deck[idx] = apply_upgrade(character.deck[idx])


# ---------------------------------------------------------------------------
# Boss-relic pickup helpers (C++ GameContext::obtainRelic)
# ---------------------------------------------------------------------------

# C++ Card::canTransform — also the REMOVE select-screen filter (Empty Cage).
UNTRANSFORMABLE_CARDS: frozenset[str] = frozenset(
    {"AscendersBane", "Necronomicurse", "CurseOfTheBell"}
)
# C++ isCampfireRelic (Black Star's second relic skips these).
CAMPFIRE_RELICS: frozenset[str] = frozenset({"Girya", "PeacePipe", "Shovel"})
# C++ returnRandomScreenlessRelic rerolls these (Calling Bell).
_SCREEN_RELICS: frozenset[str] = frozenset(
    {"BottledFlame", "BottledLightning", "BottledTornado", "Whetstone"}
)
_STARTER_STRIKE_DEFEND: frozenset[str] = frozenset({"Strike", "Defend"})


def _fallback_obtain_rng(character: Character, relic_id: str) -> RNG:
    """Deterministic RNG when a caller adds a random-effect relic without one."""
    from .rng_streams import mix_keys

    return RNG(mix_keys(0, "relic_obtain", relic_id, character.floor, len(character.deck)))


def transformed_card(card_id: str, rng: RNG) -> str:
    """Random transform target for *card_id* (C++ getTransformedCard).

    Class cards become a random Ironclad common/uncommon/rare card ("truly
    random" pool — any rarity) other than itself; colorless → colorless;
    curses → another curse.
    """
    from ..combat.card_pools import colorless_pool, curse_pool, pool
    from ..combat.cards import CardColor, Rarity, get_spec

    base = card_id.rstrip("+")
    try:
        color = get_spec(base).color
    except (KeyError, ValueError):
        color = CardColor.RED
    if color == CardColor.CURSE:
        candidates = curse_pool()
    elif color == CardColor.COLORLESS:
        candidates = colorless_pool()
    else:
        candidates = (
            pool(CardColor.RED, Rarity.COMMON)
            + pool(CardColor.RED, Rarity.UNCOMMON)
            + pool(CardColor.RED, Rarity.RARE)
        )
    candidates = [c for c in candidates if c != base] or candidates
    return rng.choice(candidates)


def upgrade_random_card(character: Character, rng: RNG) -> str | None:
    """Upgrade one random upgradable deck card; return the new id (or None)."""
    from ..combat.cards import apply_upgrade, is_upgradable

    idxs = [i for i, cid in enumerate(character.deck) if is_upgradable(cid)]
    if not idxs:
        return None
    idx = rng.choice(idxs)
    character.deck[idx] = apply_upgrade(character.deck[idx])
    return character.deck[idx]


def random_relic_of_tier(
    rng: RNG,
    tier: str,
    owned: list[str] | set[str],
    *,
    exclude: frozenset[str] = frozenset(),
) -> str | None:
    """Unowned relic of *tier* ("common"/"uncommon"/"rare"), cascading upward."""
    from .rewards import COMMON_RELICS, RARE_RELICS, UNCOMMON_RELICS

    order = [("common", COMMON_RELICS), ("uncommon", UNCOMMON_RELICS), ("rare", RARE_RELICS)]
    start = [name for name, _ in order].index(tier)
    owned_set = set(owned)
    for _, relic_pool in order[start:]:
        available = [r for r in relic_pool if r not in owned_set and r not in exclude]
        if available:
            return rng.choice(available)
    return None


def apply_relic_on_obtain(
    character: Character,
    relic_id: str,
    *,
    rng: RNG | None = None,
) -> None:
    """Immediate, decision-free effects when a relic is acquired (C++ obtainRelic).

    Effects that need an agent decision (Astrolabe, Empty Cage, Tiny House's
    card reward) are applied by ``orchestrator._on_boss_relic_obtained``.
    """
    if relic_id == "Necronomicon":
        # C++ Necronomicon::onEquip: obtain a Necronomicurse.
        character.add_card("Necronomicurse")
    elif relic_id == "Whetstone":
        _upgrade_random_card(character, "attack")
    elif relic_id == "WarPaint":
        _upgrade_random_card(character, "skill")
    elif relic_id == "Strawberry":
        character.player_max_hp += 7
        character.heal(7)
    elif relic_id == "TinyHouse":
        # C++: upgrade a random upgradable card, +5 max HP, then a reward
        # screen with 50 gold, a random potion and a card reward.
        rng = rng or _fallback_obtain_rng(character, relic_id)
        upgrade_random_card(character, rng)
        character.player_max_hp += 5
        character.heal(5)
        character.gain_gold(50)
        from ..combat.potion_pools import roll_random_potion

        character.add_potion(roll_random_potion(rng))
    elif relic_id == "OldCoin":
        character.gain_gold(300)
    elif relic_id == "BlackBlood":
        # Replaces Burning Blood in place (C++ relics.remove(BURNING_BLOOD)).
        if "BurningBlood" in character.relics:
            character.relics.remove(relic_id)
            idx = character.relics.index("BurningBlood")
            character.relics[idx] = relic_id
    elif relic_id == "PandorasBox":
        # Every starter Strike/Defend (upgraded too) → truly random class card.
        rng = rng or _fallback_obtain_rng(character, relic_id)
        removed = [c for c in character.deck if c.rstrip("+") in _STARTER_STRIKE_DEFEND]
        character.deck[:] = [
            c for c in character.deck if c.rstrip("+") not in _STARTER_STRIKE_DEFEND
        ]
        new_cards = [transformed_card(c, rng) for c in removed]
        for card in reversed(new_cards):
            character.add_card(card)
    elif relic_id == "CallingBell":
        # Curse of the Bell + one screenless common, uncommon and rare relic
        # (all taken; the reward screen has nothing to trade off).
        rng = rng or _fallback_obtain_rng(character, relic_id)
        character.add_card("CurseOfTheBell")
        for tier in ("common", "uncommon", "rare"):
            relic = random_relic_of_tier(
                rng, tier, character.relics, exclude=_SCREEN_RELICS
            )
            if relic is not None:
                character.add_relic(relic, rng=rng)


def spend_gold_at_shop(character: Character, amount: int) -> None:
    """Deduct gold from a shop purchase and apply shop-specific relic effects."""
    if amount <= 0:
        return
    character.gold = max(0, character.gold - amount)
    if "MawBank" in character.relics:
        disable_relic_run("MawBank", character)


def relics_on_enter_room(character: Character, room_type: RoomType) -> None:
    """Apply relic effects when entering a new map room (C++ relicsOnEnterRoom)."""
    if relic_active(
        "MawBank",
        owned=character.relics,
        relic_data=character.relic_data,
    ):
        character.gain_gold(12)

    if room_type == RoomType.SHOP and "MealTicket" in character.relics:
        character.heal(15)


def resolve_mystery_room(
    rng: RNG,
    character: Character,
    *,
    last_room_was_shop: bool = False,
) -> MysteryOutcome:
    """Roll a ?-room outcome (C++ getEventRoomOutcomeHelper).

    Used for mystery-room mechanics; fixed-map EVENT nodes bypass this.
    """
    if "TinyChest" in character.relics:
        visits = character.relic_data.get("TinyChest", 0)
        if visits == 3:
            character.relic_data["TinyChest"] = 0
            return MysteryOutcome.TREASURE
        character.relic_data["TinyChest"] = visits + 1

    roll = rng.random()
    shop_cutoff = _MONSTER_CHANCE + (0.0 if last_room_was_shop else _SHOP_CHANCE)
    treasure_cutoff = shop_cutoff + _TREASURE_CHANCE

    if roll < _MONSTER_CHANCE:
        outcome = MysteryOutcome.MONSTER
    elif roll < shop_cutoff:
        outcome = MysteryOutcome.SHOP
    elif roll < treasure_cutoff:
        outcome = MysteryOutcome.TREASURE
    else:
        outcome = MysteryOutcome.EVENT

    if outcome == MysteryOutcome.MONSTER and "JuzuBracelet" in character.relics:
        outcome = MysteryOutcome.EVENT

    return outcome
