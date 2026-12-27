"""Act 2 (The City) event definitions.

Source of truth: sts_lightspeed ``EventPools::Act2::events`` (Events.h) with
outcomes from ``GameContext::chooseEventOption``, setup values from
``GameContext::setupEvent``, appearance gates from ``canAddEvent`` and choice
gates from ``search::GameAction::getValidEventSelectBits``.  Ascension 0.

Event ids are the in-game titles (Act 1 convention); the C++ / save-file names
are noted per event.  Multi-step events are modelled with follow-up *pages*:
EventSpecs registered with ``acts=()`` (never rolled) and reached through
``EventChoice.next_page``.

Deviations from sts_lightspeed (each also noted at the event):

* The Colosseum is a ``// todo`` no-op in sts_lightspeed; it follows the real
  game: fight Blue + Red Slaver (no rewards), then Cowardice (leave) or Victory
  (Taskmaster + Gremlin Nob for 100 gold, a rare and an uncommon relic and a
  card reward).
* The Mausoleum: sts_lightspeed only rolls the Writhe curse; the real game also
  always grants a random relic, which is implemented here.
"""

from __future__ import annotations

import math
import struct
from typing import TYPE_CHECKING

from ..combat.card_pools import pool
from ..combat.rng import RNG
from .events import (
    EventChoice,
    EventCombat,
    EventSpec,
    _damage_player,
    _gain_max_hp,
    _lose_max_hp,
    register_event,
)
from .rewards import Room, RelicTier, roll_card_rarity, roll_elite_relic

if TYPE_CHECKING:
    from .character import Character


ACT2: tuple[int, ...] = (2,)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _f32(x: float) -> float:
    return struct.unpack("f", struct.pack("f", x))[0]


def fraction_max_hp(character: "Character", percent: float, mode: str = "floor") -> int:
    """C++ ``GameContext::fractionMaxHp`` — float32 product, then floor/round/ceil.

    ``round`` is C++ ``std::round`` (half away from zero), not Python's
    banker's rounding.
    """
    value = _f32(_f32(float(character.player_max_hp)) * _f32(percent))
    if mode == "round":
        return int(math.floor(value + 0.5))
    if mode == "ceil":
        return int(math.ceil(value))
    return int(value)


# Cards that can never be transformed / removed by events (C++ canTransform).
_UNTRANSFORMABLE: frozenset[str] = frozenset({"AscendersBane", "Necronomicurse", "CurseOfTheBell"})


def transformable_count(character: "Character") -> int:
    return sum(1 for c in character.deck if c.rstrip("+") not in _UNTRANSFORMABLE)


_STARTER_STRIKES: frozenset[str] = frozenset({"Strike"})
_STARTER_STRIKES_AND_DEFENDS: frozenset[str] = frozenset({"Strike", "Defend"})


def _has_golden_idol(character: "Character") -> bool:
    return any(r in character.relics for r in ("Golden Idol", "GoldenIdol"))


_TIER_BY_NAME = {
    "common": RelicTier.COMMON,
    "uncommon": RelicTier.UNCOMMON,
    "rare": RelicTier.RARE,
}


def roll_relic_of_tier(rng: RNG, tier: str, owned: list[str]) -> str | None:
    """Random unowned relic of *tier*, cascading up to RARE if exhausted."""
    from .rewards import _RELIC_POOL, _tier_fallback_order

    owned_set = set(owned)
    for t in _tier_fallback_order(_TIER_BY_NAME[tier]):
        available = [r for r in _RELIC_POOL[t] if r not in owned_set]
        if available:
            return rng.choice(available)
    return None


def _obtain_random_relic(character: "Character", rng: RNG) -> str | None:
    """C++ returnRandomScreenlessRelic(returnRandomRelicTier(relicRng, act))."""
    relic = roll_elite_relic(rng, owned=character.relics)
    if relic:
        character.add_relic(relic)
    return relic


def _leave(text: str):
    def effect(character: "Character", rng: RNG) -> str:  # noqa: ARG001
        return text

    return effect


# ---------------------------------------------------------------------------
# 1. Pleading Vagrant (C++ PLEADING_VAGRANT, save id "Addict")
# ---------------------------------------------------------------------------
# 0: lose 85 gold, random relic (only shown with >= 85 gold)
# 1: random relic + Shame
# 2: leave

_VAGRANT_COST = 85


def _vagrant_pay(character: "Character", rng: RNG) -> str:
    character.gold -= _VAGRANT_COST
    relic = _obtain_random_relic(character, rng)
    return f"Paid {_VAGRANT_COST} gold.  Obtained {relic}."


def _vagrant_rob(character: "Character", rng: RNG) -> str:
    relic = _obtain_random_relic(character, rng)
    character.add_card("Shame")
    return f"Obtained {relic}.  Obtained Shame."


register_event(
    EventSpec(
        event_id="Pleading Vagrant",
        description="A ragged addict begs for gold.  You may pay him, rob him, or leave.",
        choices=[
            EventChoice(
                label=f"[Give {_VAGRANT_COST} Gold] Obtain a random relic.",
                effect=_vagrant_pay,
                available=lambda c: c.gold >= _VAGRANT_COST,
            ),
            EventChoice(
                label="[Rob] Obtain a random relic.  Become Cursed - Shame.",
                effect=_vagrant_rob,
            ),
            EventChoice(label="[Leave] Nothing happens.", effect=_leave("You walk away.")),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 2. Ancient Writing (C++ ANCIENT_WRITING, save id "Back to Basics")
# ---------------------------------------------------------------------------
# 0: remove a card;  1: upgrade all starter Strikes and Defends


def _ancient_writing_remove(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    return "ANCIENT_WRITING_REMOVE"


def _ancient_writing_simplicity(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    from ..combat.cards import apply_upgrade, is_upgradable

    upgraded = 0
    for i, cid in enumerate(character.deck):
        if cid.rstrip("+") in _STARTER_STRIKES_AND_DEFENDS and is_upgradable(cid):
            character.deck[i] = apply_upgrade(cid)
            upgraded += 1
    return f"Upgraded {upgraded} Strikes and Defends."


register_event(
    EventSpec(
        event_id="Ancient Writing",
        description="Ancient writing on the wall teaches elegance or simplicity.",
        choices=[
            EventChoice(
                label="[Elegance] Remove a card from your deck.",
                effect=_ancient_writing_remove,
                requires_card_removal=True,
            ),
            EventChoice(
                label="[Simplicity] Upgrade all Strikes and Defends.",
                effect=_ancient_writing_simplicity,
            ),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 3. Old Beggar (C++ OLD_BEGGAR, save id "Beggar")
# ---------------------------------------------------------------------------
# canAddEvent: gold >= 75.  0: lose 75 gold, remove a card;  1: leave

_BEGGAR_COST = 75


def _beggar_pay(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    character.gold -= _BEGGAR_COST
    return "OLD_BEGGAR_REMOVE"


register_event(
    EventSpec(
        event_id="Old Beggar",
        description="An old beggar asks for gold.  In return, he offers to cleanse you.",
        choices=[
            EventChoice(
                label=f"[Offer Gold] Lose {_BEGGAR_COST} Gold.  Remove a card from your deck.",
                effect=_beggar_pay,
                requires_card_removal=True,
                available=lambda c: c.gold >= _BEGGAR_COST,
            ),
            EventChoice(label="[Leave] Nothing happens.", effect=_leave("You leave the beggar.")),
        ],
        can_appear=lambda c, row: c.gold >= _BEGGAR_COST,
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 4. Colosseum (C++ COLOSSEUM — "todo" in sts_lightspeed; real-game flow)
# ---------------------------------------------------------------------------
# canAddEvent: map row > 7.
# Page 1: [Fight] Blue Slaver + Red Slaver, no rewards.
# Page 2: [Cowardice] leave  /  [Victory] Taskmaster + Gremlin Nob:
#         100 gold + rare relic + uncommon relic + card reward.

COLOSSEUM_SECOND_PAGE = "Colosseum - Victory?"

register_event(
    EventSpec(
        event_id="Colosseum",
        description=(
            "You are thrown into the Colosseum and must fight a pair of "
            "Slavers (Blue + Red) for the crowd — no rewards.  Afterwards you "
            "may escape, or fight Taskmaster + Gremlin Nob for great rewards."
        ),
        choices=[
            EventChoice(
                label="[Fight] Blue Slaver + Red Slaver (no rewards).",
                effect=_leave("The crowd roars."),
                combat=EventCombat("colosseum_slavers_event", rewards=False),
                next_page=COLOSSEUM_SECOND_PAGE,
            ),
        ],
        possible_encounters=("colosseum_slavers_event", "colosseum_nobs_event"),
        can_appear=lambda c, row: row > 7,
    ),
    acts=ACT2,
)

register_event(
    EventSpec(
        event_id=COLOSSEUM_SECOND_PAGE,
        description=(
            "The crowd wants more.  Escape now, or fight Taskmaster + Gremlin "
            "Nob for 100 gold, a rare relic, an uncommon relic and a card."
        ),
        choices=[
            EventChoice(label="[Cowardice] Escape.", effect=_leave("You escape the Colosseum.")),
            EventChoice(
                label=(
                    "[Victory] Fight Taskmaster + Gremlin Nob.  Reward: 100 gold, "
                    "rare relic, uncommon relic, card."
                ),
                effect=_leave("The champions enter the arena."),
                combat=EventCombat(
                    "colosseum_nobs_event",
                    gold=100,
                    relic_tiers=("rare", "uncommon"),
                    standard_rewards=False,
                ),
            ),
        ],
        possible_encounters=("colosseum_nobs_event",),
    ),
    acts=(),
)


# ---------------------------------------------------------------------------
# 5. Cursed Tome (C++ CURSED_TOME)
# ---------------------------------------------------------------------------
# 0 Read -> page 1;  1 Leave.
# Pages 1..3: lose 1 / 2 / 3 HP.  Final page: [Take] lose 10 HP, obtain a
# random book (Necronomicon / Enchiridion / Nilry's Codex, miscRng.random(2));
# [Stop] lose 3 HP.

_TOME_PAGES = ("Cursed Tome - Page 1", "Cursed Tome - Page 2", "Cursed Tome - Page 3")
_TOME_FINAL = "Cursed Tome - Final Page"
CURSED_TOME_BOOKS: tuple[str, ...] = ("Necronomicon", "Enchiridion", "NilrysCodex")
_TOME_TAKE_HP = 10
_TOME_STOP_HP = 3


def _tome_page_effect(hp: int):
    def effect(character: "Character", rng: RNG) -> str:  # noqa: ARG001
        _damage_player(character, hp)
        return f"You read on.  Lost {hp} HP."

    return effect


def _tome_take(character: "Character", rng: RNG) -> str:
    _damage_player(character, _TOME_TAKE_HP)
    book = CURSED_TOME_BOOKS[rng.randint(0, 2)]
    character.add_relic(book)
    return f"Lost {_TOME_TAKE_HP} HP.  Obtained {book}."


def _tome_stop(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    _damage_player(character, _TOME_STOP_HP)
    return f"You stop reading.  Lost {_TOME_STOP_HP} HP."


register_event(
    EventSpec(
        event_id="Cursed Tome",
        description=(
            "An ornate tome lies on a pedestal.  Reading it costs 1, 2 and 3 HP "
            f"for its first pages; then take the book ({_TOME_TAKE_HP} HP, a random "
            f"relic book) or stop ({_TOME_STOP_HP} HP)."
        ),
        choices=[
            EventChoice(label="[Read]", effect=_leave("You open the tome."), next_page=_TOME_PAGES[0]),
            EventChoice(label="[Leave]", effect=_leave("You leave the tome alone.")),
        ],
    ),
    acts=ACT2,
)

for _i, (_page, _next) in enumerate(zip(_TOME_PAGES, (*_TOME_PAGES[1:], _TOME_FINAL))):
    register_event(
        EventSpec(
            event_id=_page,
            description=f"The tome's page {_i + 1} drains your life as you read.",
            choices=[
                EventChoice(
                    label=f"[Continue] Lose {_i + 1} HP.",
                    effect=_tome_page_effect(_i + 1),
                    next_page=_next,
                ),
            ],
        ),
        acts=(),
    )

register_event(
    EventSpec(
        event_id=_TOME_FINAL,
        description="The final page.  Take the book, or stop reading.",
        choices=[
            EventChoice(
                label=(
                    f"[Take] Obtain the Book (Necronomicon, Enchiridion or "
                    f"Nilry's Codex).  Lose {_TOME_TAKE_HP} HP."
                ),
                effect=_tome_take,
            ),
            EventChoice(label=f"[Stop] Lose {_TOME_STOP_HP} HP.", effect=_tome_stop),
        ],
    ),
    acts=(),
)


# ---------------------------------------------------------------------------
# 6. Augmenter (C++ AUGMENTER, save id "Drug Dealer")
# ---------------------------------------------------------------------------
# 0: obtain J.A.X.;  1: transform 2 cards (needs 2 transformable);
# 2: obtain Mutagenic Strength.


def _augmenter_jax(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    character.add_card("JAX")
    return "Obtained J.A.X."


def _augmenter_transform(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    return "AUGMENTER_TRANSFORM"


def _augmenter_mutagen(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    character.add_relic("MutagenicStrength")
    return "Obtained Mutagenic Strength."


register_event(
    EventSpec(
        event_id="Augmenter",
        description="A shady augmenter offers experimental enhancements.",
        choices=[
            EventChoice(label="[Test J.A.X.] Obtain J.A.X.", effect=_augmenter_jax),
            EventChoice(
                label="[Become Test Subject] Transform 2 cards.",
                effect=_augmenter_transform,
                requires_card_transform=True,
                transform_count=2,
                available=lambda c: transformable_count(c) >= 2,
            ),
            EventChoice(
                label="[Ingest Mutagens] Obtain Mutagenic Strength.",
                effect=_augmenter_mutagen,
            ),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 7. Forgotten Altar (C++ FORGOTTEN_ALTAR)
# ---------------------------------------------------------------------------
# setup: hpAmount0 = fractionMaxHp(0.25, ROUND).
# 0: replace Golden Idol with Bloody Idol (only with Golden Idol)
# 1: +5 max HP, then lose hpAmount0 HP;  2: obtain Decay.

_ALTAR_MAX_HP = 5


def _altar_offer(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    for idol in ("Golden Idol", "GoldenIdol"):
        if idol in character.relics:
            # C++ relics.replaceRelic: same slot, no onEquip of the old relic undone.
            character.relics[character.relics.index(idol)] = "BloodyIdol"
            character.relic_data.pop(idol, None)
            from .bus import wire_relics
            from .relic_state import init_relic_on_obtain

            init_relic_on_obtain("BloodyIdol", character)
            wire_relics(character.event_bus, ["BloodyIdol"])
            return "Offered the Golden Idol.  Obtained Bloody Idol."
    return "You have no idol to offer."


def _altar_sacrifice(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    hp_loss = fraction_max_hp(character, 0.25, "round")  # setupEvent, pre-gain max HP
    _gain_max_hp(character, _ALTAR_MAX_HP)
    _damage_player(character, hp_loss)
    return f"Gained {_ALTAR_MAX_HP} Max HP.  Lost {hp_loss} HP."


def _altar_desecrate(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    character.add_card("Decay")
    return "Obtained Decay."


register_event(
    EventSpec(
        event_id="Forgotten Altar",
        description="A forgotten altar.  It hungers for gold, blood, or desecration.",
        choices=[
            EventChoice(
                label="[Offer: Golden Idol] Lose Golden Idol.  Obtain Bloody Idol.",
                effect=_altar_offer,
                available=_has_golden_idol,
            ),
            EventChoice(
                label=f"[Sacrifice] Gain {_ALTAR_MAX_HP} Max HP.  Lose 25% Max HP as HP.",
                effect=_altar_sacrifice,
            ),
            EventChoice(label="[Desecrate] Become Cursed - Decay.", effect=_altar_desecrate),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 8. Council of Ghosts (C++ GHOSTS)
# ---------------------------------------------------------------------------
# setup: hpAmount0 = min(maxHp-1, fractionMaxHp(0.5, CEIL)).
# 0: lose that much max HP, obtain 5 Apparitions;  1: leave.

_GHOSTS_APPARITIONS = 5


def _ghosts_accept(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    loss = min(character.player_max_hp - 1, fraction_max_hp(character, 0.5, "ceil"))
    _lose_max_hp(character, loss)
    for _ in range(_GHOSTS_APPARITIONS):
        character.add_card("Apparition")
    return f"Lost {loss} Max HP.  Obtained {_GHOSTS_APPARITIONS} Apparitions."


register_event(
    EventSpec(
        event_id="Council of Ghosts",
        description="Ghosts offer to share their incorporeal nature, at the cost of your vitality.",
        choices=[
            EventChoice(
                label=f"[Accept] Lose 50% Max HP.  Obtain {_GHOSTS_APPARITIONS} Apparitions.",
                effect=_ghosts_accept,
            ),
            EventChoice(label="[Refuse] Nothing happens.", effect=_leave("You refuse the ghosts.")),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 9. Masked Bandits (C++ MASKED_BANDITS)
# ---------------------------------------------------------------------------
# 0: lose all gold;  1: fight Pointy + Romeo + Bear for 25-35 gold, Red Mask
# and an event card reward (no potion / base gold — C++ reward lambda).


def _bandits_pay(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    lost = character.gold
    character.gold = 0
    return f"Paid the bandits {lost} gold."


register_event(
    EventSpec(
        event_id="Masked Bandits",
        description="Masked bandits demand all your gold.  Pay, or fight Pointy, Romeo and Bear.",
        choices=[
            EventChoice(label="[Pay] Lose all of your gold.", effect=_bandits_pay),
            EventChoice(
                label="[Fight!] Fight the bandits.  Reward: 25-35 gold, Red Mask, card.",
                effect=_leave("You draw your weapon."),
                combat=EventCombat(
                    "masked_bandits_event",
                    gold=(25, 35),
                    gold_rng_key="masked_bandits",
                    relics=("RedMask",),
                    standard_rewards=False,
                ),
            ),
        ],
        possible_encounters=("masked_bandits_event",),
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 10. The Nest (C++ THE_NEST)
# ---------------------------------------------------------------------------
# 0: gain 99 gold;  1: take 6 damage, obtain Ritual Dagger.


def _nest_gold(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    character.gain_gold(99)
    return "Gained 99 gold."


def _nest_dagger(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    _damage_player(character, 6)
    character.add_card("RitualDagger")
    return "Took 6 damage.  Obtained Ritual Dagger."


register_event(
    EventSpec(
        event_id="The Nest",
        description="A cult's nest.  Steal their donations, or join the ritual.",
        choices=[
            EventChoice(label="[Smash and Grab] Obtain 99 gold.", effect=_nest_gold),
            EventChoice(
                label="[Stay in Line] Obtain Ritual Dagger.  Take 6 damage.",
                effect=_nest_dagger,
            ),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 11. The Library (C++ THE_LIBRARY)
# ---------------------------------------------------------------------------
# setup: hpAmount0 = fractionMaxHp(0.33, ROUND).
# 0: choose 1 of 20 unique class cards (rarity rolled as Room::EVENT);
# 1: heal hpAmount0.

LIBRARY_CARD_COUNT = 20


def library_offer(character: "Character", rng: RNG) -> list[str]:
    """20 distinct class cards, each rarity rolled with rollCardRarity(EVENT).

    rollCardRarity reads but does not update the pity factor.
    """
    offer: list[str] = []
    for _ in range(LIBRARY_CARD_COUNT):
        for _attempt in range(1000):
            rarity, _ = roll_card_rarity(rng, Room.EVENT, character.card_rarity_factor)
            candidates = pool(character.character_class, rarity)
            if not candidates:
                continue
            card = rng.choice(candidates)
            if card not in offer:
                offer.append(card)
                break
    return offer


def _library_read(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    return "LIBRARY_READ"


def _library_sleep(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    heal = fraction_max_hp(character, 0.33, "round")
    before = character.player_hp
    character.heal(heal)
    return f"Healed {character.player_hp - before} HP."


register_event(
    EventSpec(
        event_id="The Library",
        description="A quiet library.  Read to find a card, or sleep to recover.",
        choices=[
            EventChoice(
                label=f"[Read] Choose 1 of {LIBRARY_CARD_COUNT} cards to add to your deck.",
                effect=_library_read,
                card_offer=library_offer,
            ),
            EventChoice(label="[Sleep] Heal 33% of Max HP.", effect=_library_sleep),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 12. The Mausoleum (C++ THE_MAUSOLEUM)
# ---------------------------------------------------------------------------
# 0: 50% (miscRng.randomBoolean) become cursed with Writhe; obtain a random
#    relic (real game — missing from sts_lightspeed);  1: leave.


def _mausoleum_open(character: "Character", rng: RNG) -> str:
    cursed = rng.random() < 0.5
    if cursed:
        character.add_card("Writhe")
    relic = _obtain_random_relic(character, rng)
    return f"Obtained {relic}." + ("  Became Cursed - Writhe." if cursed else "")


register_event(
    EventSpec(
        event_id="The Mausoleum",
        description="A sealed coffin.  It holds a relic, and maybe a curse (50%).",
        choices=[
            EventChoice(
                label="[Open Coffin] Obtain a relic.  50%: Become Cursed - Writhe.",
                effect=_mausoleum_open,
            ),
            EventChoice(label="[Leave] Nothing happens.", effect=_leave("You leave the coffin sealed.")),
        ],
    ),
    acts=ACT2,
)


# ---------------------------------------------------------------------------
# 13. Vampires (C++ VAMPIRES)
# ---------------------------------------------------------------------------
# 0: lose Blood Vial (only with it);  1: lose min(maxHp-1, ceil(30%)) max HP;
#    both: remove all starter Strikes, obtain 5 Bites.   2: refuse.

_VAMPIRE_BITES = 5


def _become_vampire(character: "Character") -> int:
    removed = [c for c in character.deck if c.rstrip("+") in _STARTER_STRIKES]
    character.deck[:] = [c for c in character.deck if c.rstrip("+") not in _STARTER_STRIKES]
    for _ in range(_VAMPIRE_BITES):
        character.add_card("Bite")
    return len(removed)


def _vampires_vial(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    if "BloodVial" in character.relics:
        character.relics.remove("BloodVial")
        character.relic_data.pop("BloodVial", None)
    n = _become_vampire(character)
    return f"Gave up Blood Vial.  Replaced {n} Strikes with {_VAMPIRE_BITES} Bites."


def _vampires_accept(character: "Character", rng: RNG) -> str:  # noqa: ARG001
    loss = min(character.player_max_hp - 1, fraction_max_hp(character, 0.3, "ceil"))
    _lose_max_hp(character, loss)
    n = _become_vampire(character)
    return f"Lost {loss} Max HP.  Replaced {n} Strikes with {_VAMPIRE_BITES} Bites."


register_event(
    EventSpec(
        event_id="Vampires",
        description="Vampires offer to make you one of them: your Strikes become Bites.",
        choices=[
            EventChoice(
                label=f"[Offer: Blood Vial] Lose Blood Vial.  Replace all Strikes with {_VAMPIRE_BITES} Bites.",
                effect=_vampires_vial,
                available=lambda c: "BloodVial" in c.relics,
            ),
            EventChoice(
                label=f"[Accept] Lose 30% Max HP.  Replace all Strikes with {_VAMPIRE_BITES} Bites.",
                effect=_vampires_accept,
            ),
            EventChoice(label="[Refuse] Nothing happens.", effect=_leave("You refuse the vampires.")),
        ],
    ),
    acts=ACT2,
)
