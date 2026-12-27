"""Card definitions: the full Ironclad pool, colorless, curses and statuses.

Each card has a CardSpec that carries both static metadata and declarative
effect data.  Simple cards are pure data; complex cards use the custom=
callable for effects that don't fit the declarative shape.

The Ironclad (RED) card pool matches sts_lightspeed exactly (A0):
include/constants/CardPools.h ``RarityCardPool::cardBlob`` with
groupOffset/groupSize — commons [0:20], uncommons [20:56], rares [56:72].

Cards registered:
  Starter:  Strike x5, Defend x4, Bash x1
  Curse:    AscendersBane (unplayable)
  Status:   Slimed, Dazed, Wound, Burn
  Common (20):   Anger, Armaments, BodySlam, Clash, Cleave, Clothesline, Flex,
            Havoc, Headbutt, HeavyBlade, IronWave, PerfectedStrike,
            PommelStrike, ShrugItOff, SwordBoomerang, ThunderClap, TrueGrit,
            TwinStrike, WarCry, WildStrike
  Uncommon (36): BattleTrance, BloodForBlood, Bloodletting, BurningPact,
            Carnage, Combust, DarkEmbrace, Disarm, Dropkick, DualWield,
            Entrench, Evolve, FeelNoPain, FireBreathing, FlameBarrier,
            GhostArmor (Ghostly Armor), Hemokinesis, InfernalBlade, Inflame,
            Intimidate, Metallicize, PowerThrough, Pummel, Rage, Rampage,
            RecklessCharge, Rupture, SearingBlow, SecondWind, SeeingRed,
            Sentinel, SeverSoul, ShockWave, SpotWeakness, Uppercut, Whirlwind
  Rare (16):     Barricade, Berserk, Bludgeon, Brutality, Corruption,
            DemonForm, DoubleTap, Exhume, Feed, FiendFire, Immolate,
            Impervious, Juggernaut, LimitBreak, Offering, Reaper
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import TYPE_CHECKING, Callable

from .card import Card
from .pending import ChoiceFrame, ThunkFrame
from .powers import attack_enemy, gain_block

if TYPE_CHECKING:
    from .state import CombatState


class CardType(Enum):
    ATTACK = auto()
    SKILL = auto()
    POWER = auto()
    CURSE = auto()
    STATUS = auto()


class CardColor(Enum):
    RED = auto()        # Ironclad
    GREEN = auto()      # Silent
    BLUE = auto()       # Defect
    PURPLE = auto()     # Watcher
    COLORLESS = auto()
    CURSE = auto()


class Rarity(Enum):
    BASIC = auto()      # Strike, Defend, Bash, AscendersBane
    COMMON = auto()
    UNCOMMON = auto()
    RARE = auto()
    SPECIAL = auto()    # status cards, event-only cards


class TargetType(Enum):
    SINGLE_ENEMY = auto()
    ALL_ENEMIES = auto()
    NONE = auto()       # self-targeting skills, powers


# Custom handler signature: (state, hand_index, target_index, upgraded) -> None
CardHandler = Callable[["CombatState", int, int, int], None]


@dataclass(frozen=True)
class CardSpec:
    card_id: str
    cost: int
    card_type: CardType
    target: TargetType
    color: CardColor = CardColor.RED
    rarity: Rarity = Rarity.COMMON
    exhausts: bool = False
    playable: bool = True       # False for curses/statuses (AscendersBane, Dazed)
    ethereal: bool = False      # auto-exhaust at end of turn if still in hand
    x_cost: bool = False        # spends all remaining energy (Whirlwind)

    # Declarative effects — all default to 0 / no-op
    attack: int = 0             # damage per hit (single target or all if ALL_ENEMIES)
    hits: int = 1               # number of attack hits
    block: int = 0              # block gained by player
    vulnerable: int = 0         # stacks applied to target(s)
    weak: int = 0               # stacks applied to target(s)
    enemy_strength: int = 0     # added to enemy strength; negative = Disarm
    self_strength: int = 0      # player strength gained
    self_strength_eot_loss: int = 0  # player strength lost at end of turn (Flex)
    self_dexterity: int = 0     # player dexterity gained
    self_vulnerable: int = 0    # player vulnerable stacks (Berserk)
    metallicize: int = 0        # player metallicize stacks
    energy: int = 0             # energy gained
    draw: int = 0               # cards drawn
    heal: int = 0               # player HP healed (clamped to max)
    hp_loss: int = 0            # player HP lost
    innate: bool = False        # always drawn in opening hand

    # Per-field upgrade deltas (keys must match field names above, plus "cost")
    upgrade: dict[str, int] = field(default_factory=dict, hash=False, compare=False)

    # Escape hatch for effects that don't fit the declarative model.
    # Runs AFTER declarative effects.
    custom: CardHandler | None = field(default=None, hash=False, compare=False)


_SPECS: dict[str, CardSpec] = {}


def register(
    card_id: str,
    *,
    cost: int,
    card_type: CardType,
    target: TargetType,
    color: CardColor = CardColor.RED,
    rarity: Rarity = Rarity.COMMON,
    exhausts: bool = False,
    playable: bool = True,
    ethereal: bool = False,
    x_cost: bool = False,
    attack: int = 0,
    hits: int = 1,
    block: int = 0,
    vulnerable: int = 0,
    weak: int = 0,
    enemy_strength: int = 0,
    self_strength: int = 0,
    self_strength_eot_loss: int = 0,
    self_dexterity: int = 0,
    self_vulnerable: int = 0,
    metallicize: int = 0,
    energy: int = 0,
    draw: int = 0,
    heal: int = 0,
    hp_loss: int = 0,
    innate: bool = False,
    upgrade: dict[str, int] | None = None,
    custom: CardHandler | None = None,
) -> None:
    _SPECS[card_id] = CardSpec(
        card_id=card_id,
        cost=cost,
        card_type=card_type,
        target=target,
        color=color,
        rarity=rarity,
        exhausts=exhausts,
        playable=playable,
        ethereal=ethereal,
        x_cost=x_cost,
        attack=attack,
        hits=hits,
        block=block,
        vulnerable=vulnerable,
        weak=weak,
        enemy_strength=enemy_strength,
        self_strength=self_strength,
        self_strength_eot_loss=self_strength_eot_loss,
        self_dexterity=self_dexterity,
        self_vulnerable=self_vulnerable,
        metallicize=metallicize,
        energy=energy,
        draw=draw,
        heal=heal,
        hp_loss=hp_loss,
        innate=innate,
        upgrade=upgrade or {},
        custom=custom,
    )


def get_spec(card_id: str) -> CardSpec:
    base = card_id.rstrip("+")
    return _SPECS[base]


def is_upgradable(card_id: str) -> bool:
    """Return whether a card can receive another smith/upgrade.

    Matches sts_lightspeed Card::canUpgrade(): attacks are re-smithable
    when base id is SearingBlow; curses/statuses never upgrade.
    """
    base = card_id.rstrip("+")
    try:
        spec = get_spec(base)
    except KeyError:
        return False
    if spec.card_type in (CardType.CURSE, CardType.STATUS):
        return False
    if base == "SearingBlow":
        return True
    return not card_id.endswith("+")


def apply_upgrade(card_id: str) -> str:
    """Return card_id with one additional upgrade level (+ suffix)."""
    return card_id + "+"


def find_upgrade_index(deck: list[str], target: str) -> int | None:
    """Find deck index of an upgradable copy matching target (base or exact id)."""
    base = target.rstrip("+")
    for i, cid in enumerate(deck):
        if cid.rstrip("+") == base and is_upgradable(cid):
            return i
    return None


def all_specs() -> dict[str, CardSpec]:
    """Return a shallow copy of the full spec registry."""
    return dict(_SPECS)


def _apply_spec(
    state: "CombatState",
    spec: CardSpec,
    target_index: int,
    upgraded: int,
    *,
    x_energy: int = 0,
    upgrade_count: int = 0,
) -> None:
    """Execute declarative effects in a fixed, deterministic order.

    Order: hp_loss → heal → energy → attack → debuffs → block → self-buffs → draw
    """
    u = spec.upgrade if upgraded else {}

    # 1. Player HP loss
    if spec.hp_loss:
        loss = spec.hp_loss + u.get("hp_loss", 0)
        from .engine import lose_hp

        # C++ PlayerLoseHp(n, true): card self-damage (Rupture triggers).
        lose_hp(state, loss, self_damage=True)  # emits HP_LOSS (Runic Cube, ...)

    # 1b. Player heal (clamped to max HP)
    if spec.heal:
        heal_amt = spec.heal + u.get("heal", 0)
        from .healing import heal_player

        heal_player(state, heal_amt)

    # 2. Energy gain
    if spec.energy:
        state.energy += spec.energy + u.get("energy", 0)

    # 3. Attack
    if spec.attack:
        from .events import Event, emit as _emit
        dmg = spec.attack + u.get("attack", 0)
        hits = spec.hits + u.get("hits", 0)
        # X-cost cards: hits = energy spent (Whirlwind)
        if spec.x_cost:
            hits = x_energy
        # Snapshot HP for ATTACK_DAMAGED emission after all hits
        if spec.target == TargetType.ALL_ENEMIES:
            hp_before = {ei: state.enemies[ei].hp for ei, e in enumerate(state.enemies)
                         if e.hp > 0 and e.name != "Empty"}
            for ei, enemy in enumerate(state.enemies):
                if enemy.hp > 0 and enemy.name != "Empty":
                    for _ in range(hits):
                        attack_enemy(state, enemy, dmg, enemy_index=ei)
        else:
            enemy = state.enemies[target_index]
            hp_before = {target_index: enemy.hp}
            for _ in range(hits):
                attack_enemy(state, enemy, dmg, enemy_index=target_index)
        # Emit ATTACK_DAMAGED for each enemy that took HP loss but is still alive
        for ei, hpb in hp_before.items():
            e = state.enemies[ei]
            if 0 < e.hp < hpb:
                _emit(state, Event.ATTACK_DAMAGED, ei, hp_before=hpb)

    # 4. Debuffs applied to target(s)
    vuln = spec.vulnerable + u.get("vulnerable", 0)
    weak = spec.weak + u.get("weak", 0)
    estr = spec.enemy_strength + u.get("enemy_strength", 0)
    if vuln or weak or estr:
        from .powers import DebuffKind, apply_debuff
        if spec.target == TargetType.ALL_ENEMIES:
            for ei, enemy in enumerate(state.enemies):
                if enemy.hp > 0 and enemy.name != "Empty":
                    if vuln:
                        apply_debuff(state, enemy.powers, DebuffKind.VULNERABLE, vuln, target_index=ei)
                    if weak:
                        apply_debuff(state, enemy.powers, DebuffKind.WEAK, weak, target_index=ei)
                    if estr:
                        apply_debuff(state, enemy.powers, DebuffKind.STRENGTH_DOWN, estr, target_index=ei)
        else:
            enemy = state.enemies[target_index]
            if vuln:
                apply_debuff(state, enemy.powers, DebuffKind.VULNERABLE, vuln, target_index=target_index)
            if weak:
                apply_debuff(state, enemy.powers, DebuffKind.WEAK, weak, target_index=target_index)
            if estr:
                apply_debuff(state, enemy.powers, DebuffKind.STRENGTH_DOWN, estr, target_index=target_index)

    # 5. Player block
    if spec.block:
        from .engine import gain_player_block
        gain_player_block(
            state, gain_block(
                state.player_powers, spec.block + u.get("block", 0)
            )
        )

    # 6. Player self-buffs
    if spec.self_strength or spec.self_strength_eot_loss:
        state.player_powers.strength += spec.self_strength + u.get("self_strength", 0)
        from .powers import DebuffKind, apply_debuff
        eot_loss = spec.self_strength_eot_loss + u.get("self_strength_eot_loss", 0)
        if eot_loss > 0:
            apply_debuff(state, state.player_powers, DebuffKind.STRENGTH_DOWN_EOT, eot_loss)

    if spec.self_dexterity:
        state.player_powers.dexterity += spec.self_dexterity + u.get("self_dexterity", 0)

    if spec.self_vulnerable:
        from .powers import DebuffKind, apply_debuff
        apply_debuff(state, state.player_powers, DebuffKind.SELF_VULNERABLE,
                     spec.self_vulnerable + u.get("self_vulnerable", 0))

    if spec.metallicize:
        state.player_powers.metallicize += spec.metallicize + u.get("metallicize", 0)

    # 7. Draw (last so it doesn't interact with the current card's effects)
    if spec.draw:
        state.piles.draw_cards(spec.draw + u.get("draw", 0), state.rng, state=state)


def _resolve_card_effects(
    state: "CombatState",
    spec: CardSpec,
    hand_index: int,
    target_index: int,
    upgraded: int,
    *,
    x_energy: int = 0,
    upgrade_count: int = 0,
) -> None:
    """Apply declarative spec effects and optional custom handler."""
    _apply_spec(state, spec, target_index, upgraded, x_energy=x_energy, upgrade_count=upgrade_count)
    if spec.custom is not None:
        if spec.x_cost:
            spec.custom(state, hand_index, target_index, upgrade_count, x_energy)
        else:
            spec.custom(state, hand_index, target_index, upgrade_count)


# Cards that have left their pile and are resolving right now ("limbo").
# Transient: only non-empty during a synchronous play_card/Havoc/Mayhem
# resolution, never across a step, so it needs no cloning.  Perfected Strike
# counts these (C++ CardManager::strikeCount counts every Strike card in
# combat, including the one being played).
_CARDS_IN_PLAY: list[Card] = []


def can_use_clash(state: "CombatState") -> bool:
    """Clash is playable only if every card in hand is an Attack.

    Source: CardInstance.cpp canUseClash (iterates the whole hand, Clash
    itself included).
    """
    return all(c.spec.card_type == CardType.ATTACK for c in state.piles.hand)


def play_card(state: "CombatState", hand_index: int, target_index: int) -> None:
    """Validate and execute a card play, updating state in place."""
    card = state.piles.hand[hand_index]
    raw_id = card.card_id

    upgrade_count = len(raw_id) - len(raw_id.rstrip("+"))
    card_id = raw_id.rstrip("+")

    spec = _SPECS[card_id]

    blue_candle_curse = (
        spec.card_type == CardType.CURSE and "BlueCandle" in state.relics
    )
    if not spec.playable and not blue_candle_curse:
        raise ValueError(f"Card {card_id!r} is unplayable.")
    if card_id == "Clash" and not can_use_clash(state):
        raise ValueError("Clash can only be played if every card in hand is an Attack.")
    if spec.card_type == CardType.ATTACK and state.player_powers.entangled:
        raise ValueError("Entangled: Attacks cannot be played this turn.")

    # Cost calculation
    effective_cost = card.effective_cost(state.energy)

    if effective_cost > state.energy:
        raise ValueError(
            f"Not enough energy to play {card_id!r}: "
            f"need {effective_cost}, have {state.energy}."
        )
    if spec.target == TargetType.SINGLE_ENEMY and not (
        0 <= target_index < len(state.enemies)
    ):
        raise ValueError(f"Invalid target_index {target_index}.")

    state.energy -= effective_cost
    played_card = state.piles.play_card(hand_index)

    state.player_powers.cards_played_this_turn += 1

    upgraded = 1 if upgrade_count > 0 else 0
    x_energy = effective_cost if spec.x_cost else 0
    _CARDS_IN_PLAY.append(played_card)
    try:
        _resolve_card_effects(
            state, spec, hand_index, target_index, upgraded,
            x_energy=x_energy, upgrade_count=upgrade_count,
        )
    finally:
        _CARDS_IN_PLAY.pop()

    if blue_candle_curse:
        from .engine import lose_hp

        lose_hp(state, 1, self_damage=True)  # C++ PlayerLoseHp(1, true)
        state.piles.move_to_exhaust(played_card)
    elif played_card.effective_exhausts():
        state.piles.move_to_exhaust(played_card)
    else:
        state.piles.move_to_discard(played_card)

    # Emit CARD_PLAYED for subscribed listeners (Rage, Gremlin Nob)
    from .events import emit, Event
    emit(state, Event.CARD_PLAYED, "player", card=played_card)

    if state.player_powers.duplication > 0:
        state.player_powers.duplication -= 1
        _resolve_card_effects(
            state, spec, hand_index, target_index, upgraded,
            x_energy=x_energy, upgrade_count=upgrade_count,
        )

    # Necronomicon: the first Attack costing 2+ each turn is played twice.
    if (
        spec.card_type == CardType.ATTACK
        and "Necronomicon" in state.relics
        and effective_cost >= 2
        and not state.relic_state.get("necronomicon_used", 0)
    ):
        state.relic_state["necronomicon_used"] = 1
        _resolve_card_effects(
            state, spec, hand_index, target_index, upgraded,
            x_energy=x_energy, upgrade_count=upgrade_count,
        )

    # Emit CARD_EXHAUSTED for triggered effects (Dark Embrace, Feel No Pain, Sentinel)
    if played_card.effective_exhausts() or blue_candle_curse:
        emit(state, Event.CARD_EXHAUSTED, "player", card=played_card)


# ---------------------------------------------------------------------------
# Custom handlers (for cards whose effects can't be expressed declaratively)
# ---------------------------------------------------------------------------

def _anger_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.piles.spawn_to_discard(Card("Anger"), state)


def _havoc_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    # Reshuffle if draw is empty
    if not state.piles.draw:
        if not state.piles.discard:
            return  # nothing to play
        state.piles.shuffle_draw_from_discard(state.rng, state=state)
    if not state.piles.draw:
        return

    top_card = state.piles.draw.pop(0)
    top_spec = _SPECS.get(top_card.card_id.rstrip("+"))

    if not top_spec or not top_spec.playable:
        # Unplayable card: still exhaust it
        state.piles.move_to_exhaust(top_card)
        return

    # Pick target for the played card
    if top_spec.target == TargetType.SINGLE_ENEMY:
        alive = [e for e in state.enemies if e.hp > 0 and e.name != "Empty"]
        if alive:
            ti = state.enemies.index(alive[state.rng.randint(0, len(alive) - 1)])
        else:
            ti = 0
    else:
        ti = 0

    up = 1 if top_card.upgraded else 0

    # Push thunk FIRST (LIFO): exhaust the played card after its effects resolve.
    # This thunk will run after any frames the played card pushes (e.g. BurningPact's choice).
    from .events import Event, emit as _emit

    def _havoc_exhaust_played(s: "CombatState") -> None:
        s.piles.move_to_exhaust(top_card)
        _emit(s, Event.CARD_EXHAUSTED, "player", card=top_card)

    state.pending_stack.append(
        ThunkFrame(run=_havoc_exhaust_played, label="havoc-exhaust-played")
    )

    # Now resolve the top card's effects — any frames it pushes land on top of our thunk
    _CARDS_IN_PLAY.append(top_card)
    try:
        _resolve_card_effects(state, top_spec, -1, ti, up, upgrade_count=up)
    finally:
        _CARDS_IN_PLAY.pop()


def _sword_boomerang_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    from .events import Event, emit as _emit
    dmg = 3 + (1 if upgraded else 0)
    # Snapshot HP for all alive enemies before the random hits
    hp_before = {i: e.hp for i, e in enumerate(state.enemies)
                 if e.hp > 0 and e.name != "Empty"}
    for _ in range(3):
        alive_indices = [i for i, e in enumerate(state.enemies) if e.hp > 0 and e.name != "Empty"]
        if alive_indices:
            idx = alive_indices[state.rng.randint(0, len(alive_indices) - 1)]
            target = state.enemies[idx]
            attack_enemy(state, target, dmg, enemy_index=idx)
    for ei, hpb in hp_before.items():
        e = state.enemies[ei]
        if 0 < e.hp < hpb:
            _emit(state, Event.ATTACK_DAMAGED, ei, hp_before=hpb)


def _wild_strike_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.piles.spawn_shuffled_into_draw(Card("Wound"), state, state.rng)


def _power_through_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.piles.spawn_to_hand(Card("Wound"), state)
    state.piles.spawn_to_hand(Card("Wound"), state)


def _dropkick_custom(state: "CombatState", _hi: int, ti: int, _upgraded: int) -> None:
    if state.enemies[ti].powers.vulnerable > 0:
        state.energy += 1
        state.piles.draw_cards(1, state.rng, state=state)


def _feed_custom(state: "CombatState", _hi: int, ti: int, upgraded: int) -> None:
    enemy = state.enemies[ti]
    if enemy.hp <= 0:
        gain = 3 + (1 if upgraded else 0)
        state.player_max_hp += gain
        state.player_hp = min(state.player_hp + gain, state.player_max_hp)


def _reckless_charge_custom(
    state: "CombatState", _hi: int, _ti: int, _upgraded: int
) -> None:
    state.piles.spawn_on_top_of_draw(Card("Dazed"), state)


def _entrench_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.player_block *= 2


def _limit_break_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.player_powers.strength *= 2


def _rampage_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    # Rampage: 8 dmg + accumulated bonus. Bonus grows each time it's played.
    bonus = 5 + (3 if upgraded else 0)
    enemy = state.enemies[_ti]
    from .powers import calc_damage, apply_damage
    raw = calc_damage(state.rampage_extra, state.player_powers, enemy.powers)
    nb, nhp = apply_damage(raw, enemy.block, enemy.hp)
    enemy.block = nb
    enemy.hp = nhp
    state.rampage_extra += bonus


def _second_wind_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    block_per = 5 + (2 if upgraded else 0)
    # Exhaust all non-Attack cards in hand
    to_exhaust = []
    for card in state.piles.hand:
        spec = _SPECS.get(card.card_id.rstrip("+"))
        if spec and spec.card_type != CardType.ATTACK:
            to_exhaust.append(card)
    count = len(to_exhaust)
    for card in to_exhaust:
        state.piles.hand.remove(card)
        state.piles.move_to_exhaust(card)
    from .engine import gain_player_block
    gain_player_block(state, block_per * count)


def _searing_blow_custom(state: "CombatState", _hi: int, _ti: int, upgrade_count: int) -> None:
    # Base damage 12 is handled declaratively. Custom adds the scaling bonus.
    # Total damage = 12 + n*(n+1)/2 where n = upgrade level.
    if upgrade_count > 0:
        bonus = upgrade_count * (upgrade_count + 1) // 2
        enemy = state.enemies[_ti]
        from .powers import calc_damage, apply_damage
        raw = calc_damage(bonus, state.player_powers, enemy.powers)
        nb, nhp = apply_damage(raw, enemy.block, enemy.hp)
        enemy.block = nb
        enemy.hp = nhp


def _body_slam_custom(state: "CombatState", _hi: int, ti: int, _upgraded: int) -> None:
    from .powers import calc_damage, apply_damage
    dmg = state.player_block
    enemy = state.enemies[ti]
    raw = calc_damage(dmg, state.player_powers, enemy.powers)
    nb, nhp = apply_damage(raw, enemy.block, enemy.hp)
    enemy.block = nb
    enemy.hp = nhp


def _heavy_blade_custom(state: "CombatState", _hi: int, ti: int, upgraded: int) -> None:
    from .powers import calc_damage, apply_damage
    base_dmg = 14 + (4 if upgraded else 0)
    multiplier = 4 if upgraded else 3
    total_str_bonus = multiplier * state.player_powers.strength
    dmg = base_dmg + total_str_bonus
    enemy = state.enemies[ti]
    # Apply weak/vulnerable but NOT strength again (already included)
    raw = dmg
    if state.player_powers.weak > 0:
        import math
        raw = math.floor(raw * 0.75)
    if enemy.powers.vulnerable > 0:
        import math
        raw = math.floor(raw * 1.5)
    raw = max(0, raw)
    nb, nhp = apply_damage(raw, enemy.block, enemy.hp)
    enemy.block = nb
    enemy.hp = nhp


def _reaper_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    from .powers import calc_damage, apply_damage
    from .events import Event, emit as _emit
    base_dmg = 5 if upgraded else 4
    heal_amount = 0
    # Snapshot HP for ATTACK_DAMAGED emission
    hp_before = {ei: state.enemies[ei].hp for ei, e in enumerate(state.enemies)
                 if e.hp > 0 and e.name != "Empty"}
    for ei, enemy in enumerate(state.enemies):
        if enemy.hp > 0 and enemy.name != "Empty":
            pre_hp = enemy.hp
            raw = calc_damage(base_dmg, state.player_powers, enemy.powers)
            nb, nhp = apply_damage(raw, enemy.block, enemy.hp)
            enemy.block = nb
            enemy.hp = nhp
            heal_amount += pre_hp - enemy.hp
    if heal_amount > 0:
        from .healing import heal_player

        heal_player(state, heal_amount)
    for ei, hpb in hp_before.items():
        e = state.enemies[ei]
        if 0 < e.hp < hpb:
            _emit(state, Event.ATTACK_DAMAGED, ei, hp_before=hpb)


def _immolate_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.piles.spawn_to_discard(Card("Burn"), state)


def _fiend_fire_custom(state: "CombatState", hi: int, ti: int, upgraded: int) -> None:
    from .events import Event, emit as _emit
    from .powers import calc_damage, apply_damage
    dmg_per = 10 if upgraded else 7
    # Exhaust entire hand except this card
    to_exhaust = [c for c in state.piles.hand]
    count = len(to_exhaust)
    for card in to_exhaust:
        state.piles.hand.remove(card)
        state.piles.move_to_exhaust(card)
        _emit(state, Event.CARD_EXHAUSTED, "player", card=card)
    # Deal damage for each exhausted card
    enemy = state.enemies[ti]
    for _ in range(count):
        raw = calc_damage(dmg_per, state.player_powers, enemy.powers)
        nb, nhp = apply_damage(raw, enemy.block, enemy.hp)
        enemy.block = nb
        enemy.hp = nhp


def _exhume_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    if not state.piles.exhaust:
        return
    choices = list(state.piles.exhaust)

    def on_choose(s: "CombatState", card: Card) -> None:
        if card in s.piles.exhaust:
            s.piles.exhaust.remove(card)
        s.piles.hand.append(card)

    state.pending_stack.append(
        ChoiceFrame(choices=choices, kind="exhume", on_choose=on_choose)
    )


def _burning_pact_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    draw_n = 2 + (1 if upgraded else 0)
    if state.piles.hand:
        choices = list(state.piles.hand)

        def on_choose(s: "CombatState", card: Card) -> None:
            from .events import Event, emit as _emit
            if card in s.piles.hand:
                s.piles.hand.remove(card)
            s.piles.move_to_exhaust(card)
            _emit(s, Event.CARD_EXHAUSTED, "player", card=card)
            s.piles.draw_cards(draw_n, s.rng, state=s)

        def on_skip(s: "CombatState") -> None:
            s.piles.draw_cards(draw_n, s.rng, state=s)

        state.pending_stack.append(
            ChoiceFrame(choices=choices, kind="burningpact",
                        on_choose=on_choose, on_skip=on_skip)
        )
    else:
        # Empty hand: draw immediately
        state.piles.draw_cards(draw_n, state.rng, state=state)


def _headbutt_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    if state.piles.discard:
        choices = list(state.piles.discard)

        def on_choose(s: "CombatState", card: Card) -> None:
            if card in s.piles.discard:
                s.piles.discard.remove(card)
            s.piles.place_on_top(card)

        state.pending_stack.append(
            ChoiceFrame(choices=choices, kind="headbutt", on_choose=on_choose)
        )


def _armaments_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    if upgraded:
        # Upgraded Armaments: upgrade all upgradable cards in hand automatically
        for card in state.piles.hand:
            spec = _SPECS.get(card.card_id.rstrip("+"))
            if spec and spec.card_type not in (CardType.STATUS, CardType.CURSE):
                if is_upgradable(card.card_id):
                    card.card_id = apply_upgrade(card.card_id)
    else:
        # Base Armaments: present upgradable cards as choices
        choices = []
        for card in state.piles.hand:
            spec = _SPECS.get(card.card_id.rstrip("+"))
            if spec and spec.card_type not in (CardType.STATUS, CardType.CURSE):
                if is_upgradable(card.card_id):
                    choices.append(card)
        if choices:

            def on_choose(s: "CombatState", card: Card) -> None:
                card.card_id = apply_upgrade(card.card_id)

            state.pending_stack.append(
                ChoiceFrame(choices=choices, kind="armaments", on_choose=on_choose)
            )


def _dual_wield_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    choices = []
    for card in state.piles.hand:
        spec = _SPECS.get(card.card_id.rstrip("+"))
        if spec and spec.card_type in (CardType.ATTACK, CardType.POWER):
            choices.append(card)
    if choices:
        extra = 1 + (1 if upgraded else 0)

        def on_choose(s: "CombatState", card: Card) -> None:
            for _ in range(extra):
                s.piles.spawn_to_hand(Card(card.card_id), s)

        state.pending_stack.append(
            ChoiceFrame(choices=choices, kind="dualwield", on_choose=on_choose)
        )


def _attack_single(state: "CombatState", ti: int, base_dmg: int) -> None:
    """One single-target attack hit with ATTACK_DAMAGED emission (as _apply_spec)."""
    from .events import Event, emit as _emit

    enemy = state.enemies[ti]
    hp_before = enemy.hp
    attack_enemy(state, enemy, base_dmg, enemy_index=ti)
    if 0 < enemy.hp < hp_before:
        _emit(state, Event.ATTACK_DAMAGED, ti, hp_before=hp_before)


def _exhaust_card_from_hand(state: "CombatState", card: Card) -> None:
    """Move *card* from hand to the exhaust pile and fire exhaust triggers."""
    from .events import Event, emit as _emit

    if card in state.piles.hand:
        state.piles.hand.remove(card)
    state.piles.move_to_exhaust(card)
    _emit(state, Event.CARD_EXHAUSTED, "player", card=card)


def _true_grit_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    """True Grit: block is declarative; then exhaust a card from hand.

    Source: BattleContext.cpp TRUE_GRIT — base: ExhaustRandomCardInHand(1);
    upgraded: ChooseExhaustOne (auto-picks when only one card is in hand).
    """
    hand = state.piles.hand
    if not hand:
        return
    if upgraded:
        if len(hand) == 1:
            _exhaust_card_from_hand(state, hand[0])
            return
        state.pending_stack.append(
            ChoiceFrame(choices=list(hand), kind="truegrit",
                        on_choose=_exhaust_card_from_hand)
        )
    else:
        _exhaust_card_from_hand(state, hand[state.rng.randint(0, len(hand) - 1)])


def is_strike_card(card_id: str) -> bool:
    """C++ Cards.h isCardStrikeCard, restricted to the cards we register.

    Every registered id containing "Strike" (Strike, PerfectedStrike,
    PommelStrike, TwinStrike, WildStrike, SwiftStrike) is in the C++ list.
    """
    return "Strike" in card_id.rstrip("+")


def _perfected_strike_custom(state: "CombatState", _hi: int, ti: int, upgraded: int) -> None:
    """Perfected Strike: 6 + 2 (3) per Strike card in combat.

    Source: BattleContext.cpp PERFECTED_STRIKE — ``cards.strikeCount`` counts
    every Strike card in combat (draw, hand, discard, exhaust and the card
    being played).
    """
    p = state.piles
    n = sum(
        1 for pile in (p.draw, p.hand, p.discard, p.exhaust, _CARDS_IN_PLAY)
        for c in pile if is_strike_card(c.card_id)
    )
    _attack_single(state, ti, 6 + n * (3 if upgraded else 2))


# C++ CardPools.h CombatTypeCardPool::cardBlob — the 28 Ironclad Attacks that
# getTrulyRandomCardInCombat(ATTACK) draws from (no Basic cards; Feed and
# Reaper are excluded as healing cards).  Order kept from C++.
INFERNAL_BLADE_ATTACKS: tuple[str, ...] = (
    "SwordBoomerang", "PerfectedStrike", "HeavyBlade", "WildStrike", "Headbutt",
    "Clothesline", "TwinStrike", "PommelStrike", "ThunderClap", "Clash",
    "BodySlam", "IronWave", "Cleave", "Anger", "Uppercut", "Dropkick",
    "Carnage", "SearingBlow", "Whirlwind", "SeverSoul", "Rampage", "Pummel",
    "BloodForBlood", "Hemokinesis", "RecklessCharge", "Bludgeon", "FiendFire",
    "Immolate",
)


def _infernal_blade_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    """Infernal Blade: add a random Ironclad Attack to hand; it costs 0 this turn.

    Source: Actions.cpp InfernalBladeAction (setCostForTurn(0) +
    MakeTempCardInHand, which goes to discard when the hand is full).
    """
    from .deck import MAX_HAND_SIZE

    cid = state.rng.choice(INFERNAL_BLADE_ATTACKS)
    if len(state.piles.hand) < MAX_HAND_SIZE:
        state.piles.spawn_to_hand(
            Card(cid, cost_override=0, cost_override_duration="turn"), state
        )
    else:
        # The 0-for-turn cost would be reset at end of turn anyway.
        state.piles.spawn_to_discard(Card(cid), state)


def _barricade_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.player_powers.barricade = True


def _rupture_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    state.player_powers.rupture += 2 if upgraded else 1


def _fire_breathing_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    state.player_powers.fire_breathing += 10 if upgraded else 6


def _evolve_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    state.player_powers.evolve += 2 if upgraded else 1


# ---------------------------------------------------------------------------
# Card registry
# ---------------------------------------------------------------------------

A = CardType.ATTACK
S = CardType.SKILL
P = CardType.POWER
C = CardType.CURSE
ST = CardType.STATUS
SE = TargetType.SINGLE_ENEMY
AE = TargetType.ALL_ENEMIES
NO = TargetType.NONE
R = CardColor.RED
CL = CardColor.COLORLESS
CU = CardColor.CURSE
B = Rarity.BASIC
CO = Rarity.COMMON
U = Rarity.UNCOMMON
RA = Rarity.RARE
SP = Rarity.SPECIAL

# --- Starter ---
register("Strike", cost=1, card_type=A, target=SE, color=R, rarity=B, attack=6, upgrade={"attack": 3})
register("Defend", cost=1, card_type=S, target=NO, color=R, rarity=B, block=5, upgrade={"block": 3})
register("Bash",   cost=2, card_type=A, target=SE, color=R, rarity=B, attack=8, vulnerable=2,
         upgrade={"attack": 2, "vulnerable": 1})

# --- Curse ---
register("AscendersBane", cost=0, card_type=C, target=NO, color=CU, rarity=SP, playable=False)

register("Doubt", cost=0, card_type=C, target=NO, color=CU, rarity=B, playable=False)
register("Injury", cost=0, card_type=C, target=NO, color=CU, rarity=B, playable=False)
register("Normality", cost=0, card_type=C, target=NO, color=CU, rarity=B, playable=False)
register("Decay", cost=0, card_type=C, target=NO, color=CU, rarity=B, playable=False)
register("Regret", cost=0, card_type=C, target=NO, color=CU, rarity=B, playable=False)
register("Pain", cost=0, card_type=C, target=NO, color=CU, rarity=B, playable=False)
register("Parasite", cost=0, card_type=C, target=NO, color=CU, rarity=SP, playable=False)
register("Shame", cost=0, card_type=C, target=NO, color=CU, rarity=B, playable=False)
register("Writhe", cost=0, card_type=C, target=NO, color=CU, rarity=B, innate=True, playable=False)
register("Necronomicurse", cost=0, card_type=C, target=NO, color=CU, rarity=SP, playable=False)
register("CurseOfTheBell", cost=0, card_type=C, target=NO, color=CU, rarity=SP, playable=False)

# --- Status ---
register("Slimed", cost=1, card_type=ST, target=NO, color=CL, rarity=SP, exhausts=True)
register("Dazed",  cost=0, card_type=ST, target=NO, color=CL, rarity=SP, ethereal=True, playable=False)
register("Wound",  cost=1, card_type=ST, target=NO, color=CL, rarity=SP, playable=False)
register("Burn",   cost=1, card_type=ST, target=NO, color=CL, rarity=SP, playable=False, exhausts=True)

# --- Common Attacks ---
register("Anger",         cost=0, card_type=A, target=SE, color=R, rarity=CO, attack=6,
         upgrade={"attack": 2}, custom=_anger_custom)
register("Cleave",        cost=1, card_type=A, target=AE, color=R, rarity=CO, attack=8,
         upgrade={"attack": 3})
register("Clothesline",   cost=2, card_type=A, target=SE, color=R, rarity=CO, attack=12, vulnerable=2,
         upgrade={"attack": 2, "vulnerable": 1})
register("Headbutt",      cost=1, card_type=A, target=SE, color=R, rarity=CO, attack=9,
         upgrade={"attack": 3}, custom=_headbutt_custom)
register("IronWave",      cost=1, card_type=A, target=SE, color=R, rarity=CO, attack=5, block=5,
         upgrade={"attack": 2, "block": 2})
register("PommelStrike",  cost=1, card_type=A, target=SE, color=R, rarity=CO, attack=9, draw=1,
         upgrade={"attack": 1, "draw": 1})
register("ThunderClap",   cost=1, card_type=A, target=AE, color=R, rarity=CO, attack=7, vulnerable=1,
         upgrade={"attack": 2})
register("TwinStrike",    cost=1, card_type=A, target=SE, color=R, rarity=CO, attack=5, hits=2,
         upgrade={"attack": 2})
register("WildStrike",    cost=1, card_type=A, target=SE, color=R, rarity=CO, attack=12,
         upgrade={"attack": 5}, custom=_wild_strike_custom)
register("SwordBoomerang", cost=1, card_type=A, target=AE, color=R, rarity=CO,
         custom=_sword_boomerang_custom)
register("BodySlam",       cost=1, card_type=A, target=SE, color=R, rarity=CO,
         upgrade={"cost": -1}, custom=_body_slam_custom)
register("HeavyBlade",     cost=2, card_type=A, target=SE, color=R, rarity=CO,
         custom=_heavy_blade_custom)
# Clash: playable only when every card in hand is an Attack (can_use_clash).
register("Clash",          cost=0, card_type=A, target=SE, color=R, rarity=CO, attack=14,
         upgrade={"attack": 4})
register("PerfectedStrike", cost=2, card_type=A, target=SE, color=R, rarity=CO,
         custom=_perfected_strike_custom)

# --- Common Skills ---
register("Armaments",  cost=1, card_type=S, target=NO, color=R, rarity=CO, block=5,
         upgrade={"block": 3}, custom=_armaments_custom)
register("Flex",       cost=0, card_type=S, target=NO, color=R, rarity=CO,
         self_strength=2, self_strength_eot_loss=2,
         upgrade={"self_strength": 2, "self_strength_eot_loss": 2})
register("Havoc",      cost=1, card_type=S, target=NO, color=R, rarity=CO, exhausts=True,
         custom=_havoc_custom)
register("ShrugItOff", cost=1, card_type=S, target=NO, color=R, rarity=CO, block=8, draw=1,
         upgrade={"block": 3, "draw": 1})
register("WarCry",     cost=0, card_type=S, target=NO, color=R, rarity=CO, exhausts=True, draw=1,
         upgrade={"draw": 1})
register("TrueGrit",   cost=1, card_type=S, target=NO, color=R, rarity=CO, block=7,
         upgrade={"block": 2}, custom=_true_grit_custom)

# --- Uncommon Attacks ---
register("Carnage",        cost=2, card_type=A, target=SE, color=R, rarity=U, ethereal=True, attack=20,
         upgrade={"attack": 8})
register("Dropkick",       cost=1, card_type=A, target=SE, color=R, rarity=U, attack=5,
         upgrade={"attack": 3}, custom=_dropkick_custom)
register("Pummel",         cost=1, card_type=A, target=SE, color=R, rarity=U, exhausts=True,
         attack=2, hits=4, upgrade={"hits": 1})
register("Rampage",        cost=2, card_type=A, target=SE, color=R, rarity=U, attack=8,
         upgrade={}, custom=_rampage_custom)
register("RecklessCharge", cost=1, card_type=A, target=SE, color=R, rarity=U, attack=7,
         upgrade={"attack": 4}, custom=_reckless_charge_custom)
register("SearingBlow",    cost=2, card_type=A, target=SE, color=R, rarity=U, attack=12,
         custom=_searing_blow_custom)
register("SeverSoul",      cost=2, card_type=A, target=SE, color=R, rarity=U, exhausts=True, attack=16,
         upgrade={"attack": 6})
register("Uppercut",       cost=2, card_type=A, target=SE, color=R, rarity=U, attack=13, vulnerable=1, weak=1,
         upgrade={"attack": 3, "vulnerable": 1, "weak": 1})
register("Whirlwind",      cost=-1, card_type=A, target=AE, color=R, rarity=U, attack=5, x_cost=True,
         upgrade={"attack": 3})
# Blood for Blood: costs 1 less for each time you lose HP this combat
# (listeners_powers._blood_for_blood, C++ CardManager::onTookDamage).
register("BloodForBlood",  cost=4, card_type=A, target=SE, color=R, rarity=U, attack=18,
         upgrade={"attack": 4, "cost": -1})
register("Hemokinesis",    cost=1, card_type=A, target=SE, color=R, rarity=U, hp_loss=3,
         attack=15, upgrade={"attack": 6})

# --- Uncommon Skills ---
register("Bloodletting", cost=0, card_type=S, target=NO, color=R, rarity=U, hp_loss=3, energy=2,
         upgrade={"energy": 1})
register("BurningPact",  cost=1, card_type=S, target=NO, color=R, rarity=U,
         custom=_burning_pact_custom)
register("Disarm",       cost=1, card_type=S, target=SE, color=R, rarity=U, exhausts=True,
         enemy_strength=-2, upgrade={"enemy_strength": -1})
register("DualWield",    cost=1, card_type=S, target=NO, color=R, rarity=U, custom=_dual_wield_custom)
register("Entrench",     cost=2, card_type=S, target=NO, color=R, rarity=U, upgrade={"cost": -1},
         custom=_entrench_custom)
register("FlameBarrier", cost=2, card_type=S, target=NO, color=R, rarity=U, block=12,
         upgrade={"block": 4})
register("GhostArmor",   cost=1, card_type=S, target=NO, color=R, rarity=U, ethereal=True, block=10,
         upgrade={"block": 3})
register("PowerThrough", cost=1, card_type=S, target=NO, color=R, rarity=U, block=15,
         upgrade={"block": 5}, custom=_power_through_custom)
register("Rage",         cost=0, card_type=S, target=NO, color=R, rarity=U,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'rage_block', 3 + (2 if u else 0)))
register("SecondWind",   cost=1, card_type=S, target=NO, color=R, rarity=U,
         custom=_second_wind_custom)
register("SeeingRed",    cost=1, card_type=S, target=NO, color=R, rarity=U, exhausts=True, energy=2,
         upgrade={"energy": 1})
register("Sentinel",     cost=1, card_type=S, target=NO, color=R, rarity=U, ethereal=True, block=5,
         upgrade={"block": 3})
register("ShockWave",    cost=2, card_type=S, target=AE, color=R, rarity=U, exhausts=True,
         vulnerable=3, weak=3, upgrade={"vulnerable": 1, "weak": 1})
register("SpotWeakness", cost=1, card_type=S, target=SE, color=R, rarity=U, self_strength=3,
         upgrade={"self_strength": 1})
register("BattleTrance", cost=0, card_type=S, target=NO, color=R, rarity=U, draw=3,
         upgrade={"draw": 1})
register("InfernalBlade", cost=1, card_type=S, target=NO, color=R, rarity=U, exhausts=True,
         upgrade={"cost": -1}, custom=_infernal_blade_custom)
# Intimidate: Weak 1(2) to ALL enemies (C++ DebuffAllEnemy<WEAK>), Artifact respected.
register("Intimidate",   cost=0, card_type=S, target=AE, color=R, rarity=U, exhausts=True,
         weak=1, upgrade={"weak": 1})

# --- Uncommon Powers ---
register("Combust",     cost=1, card_type=P, target=NO, color=R, rarity=U,
         custom=lambda s, _h, _t, u: (
             setattr(s.player_powers, 'combust', s.player_powers.combust + 1),
             setattr(s.player_powers, 'combust_dmg', s.player_powers.combust_dmg + (7 if u else 5)),
         ))
register("FeelNoPain",  cost=1, card_type=P, target=NO, color=R, rarity=U,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'feel_no_pain', s.player_powers.feel_no_pain + 3 + (1 if u else 0)))
register("Inflame",     cost=1, card_type=P, target=NO, color=R, rarity=U, self_strength=2,
         upgrade={"self_strength": 1})
register("Metallicize", cost=1, card_type=P, target=NO, color=R, rarity=U, metallicize=3,
         upgrade={"metallicize": 1})
register("DarkEmbrace", cost=2, card_type=P, target=NO, color=R, rarity=U, upgrade={"cost": -1},
         custom=lambda s, _h, _t, _u: setattr(s.player_powers, 'dark_embrace', s.player_powers.dark_embrace + 1))
register("Rupture",       cost=1, card_type=P, target=NO, color=R, rarity=U, custom=_rupture_custom)
register("FireBreathing", cost=1, card_type=P, target=NO, color=R, rarity=U, custom=_fire_breathing_custom)
register("Evolve",        cost=1, card_type=P, target=NO, color=R, rarity=U, custom=_evolve_custom)

# --- Rare Attacks ---
register("Bludgeon", cost=3, card_type=A, target=SE, color=R, rarity=RA, attack=32,
         upgrade={"attack": 10})
register("Feed",     cost=1, card_type=A, target=SE, color=R, rarity=RA, attack=10,
         upgrade={"attack": 5}, custom=_feed_custom)
register("Reaper",   cost=2, card_type=A, target=AE, color=R, rarity=RA, exhausts=True,
         custom=_reaper_custom)
register("Immolate", cost=2, card_type=A, target=AE, color=R, rarity=RA, attack=21,
         upgrade={"attack": 7}, custom=_immolate_custom)
register("FiendFire",cost=2, card_type=A, target=SE, color=R, rarity=RA, exhausts=True,
         custom=_fiend_fire_custom)

# --- Rare Skills ---
register("Exhume",      cost=1, card_type=S, target=NO, color=R, rarity=RA, exhausts=True,
         upgrade={"cost": -1}, custom=_exhume_custom)
register("Impervious", cost=2, card_type=S, target=NO, color=R, rarity=RA, exhausts=True, block=30,
         upgrade={"block": 10})
register("Offering",   cost=0, card_type=S, target=NO, color=R, rarity=RA, exhausts=True,
         hp_loss=6, energy=2, draw=3,
         upgrade={"hp_loss": -4, "energy": 1, "draw": 2})
register("Berserk",    cost=0, card_type=S, target=NO, color=R, rarity=RA, self_vulnerable=2,
         upgrade={},
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'berserk_energy', s.player_powers.berserk_energy + 1 + (1 if u else 0)))

# --- Rare Powers ---
register("Brutality",   cost=0, card_type=P, target=NO, color=R, rarity=RA,
         custom=lambda s, _h, _t, _u: setattr(s.player_powers, 'brutality', 1))
def _corruption_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    """Apply Corruption: all skills cost 0 and are exhausted when played."""
    state.player_powers.corruption = True
    # Stamp all existing skills across all piles
    from .events import subscribe, Event
    all_cards = list(state.piles.draw) + list(state.piles.hand) + list(state.piles.discard) + list(state.piles.exhaust)
    for card in all_cards:
        if card.spec.card_type == CardType.SKILL:
            if not card.spec.x_cost:
                card.cost_override = 0
                card.cost_override_duration = "combat"
            card.exhausts_override = True
            card.corrupted = True
    # Subscribe to stamp future skill spawns
    subscribe(state, Event.CARD_CREATED, "corruption_stamp_skill", "player")

register("Corruption",  cost=3, card_type=P, target=NO, color=R, rarity=RA, upgrade={"cost": -1},
         custom=_corruption_custom)
register("Barricade",   cost=3, card_type=P, target=NO, color=R, rarity=RA, upgrade={"cost": -1},
         custom=_barricade_custom)
register("DemonForm",   cost=3, card_type=P, target=NO, color=R, rarity=RA,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'demon_form', 2 + (1 if u else 0)))
register("DoubleTap",   cost=1, card_type=P, target=NO, color=R, rarity=RA,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'double_tap', 1 + (1 if u else 0)))
register("Juggernaut",  cost=2, card_type=P, target=NO, color=R, rarity=RA,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'juggernaut', 5 + (2 if u else 0)))
register("LimitBreak",  cost=1, card_type=P, target=NO, color=R, rarity=RA, exhausts=True,
         custom=_limit_break_custom)


# ---------------------------------------------------------------------------
# Colorless card custom handlers
# ---------------------------------------------------------------------------

def _blind_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    from .powers import DebuffKind, apply_debuff
    weak_amt = 2 + (1 if upgraded else 0)
    for ei, enemy in enumerate(state.enemies):
        if enemy.hp > 0 and enemy.name != "Empty":
            apply_debuff(state, enemy.powers, DebuffKind.WEAK, weak_amt, target_index=ei)


def _deep_breath_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    if state.piles.discard:
        state.piles.shuffle_draw_from_discard(state.rng, state=state)
    draw_n = 1 + (1 if upgraded else 0)
    state.piles.draw_cards(draw_n, state.rng, state=state)


def _impatience_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    has_attack = any(c.spec.card_type == CardType.ATTACK for c in state.piles.hand)
    if not has_attack:
        draw_n = 2 + (1 if upgraded else 0)
        state.piles.draw_cards(draw_n, state.rng, state=state)


def _jack_of_all_trades_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    from .card_pools import colorless_pool
    pool_cards = colorless_pool()
    if not pool_cards:
        return
    n = 1 + (1 if upgraded else 0)
    for _ in range(n):
        card_id = state.rng.choice(pool_cards)
        c = Card(card_id)
        state.piles.spawn_to_hand(c, state)
        from .events import emit as _emit, Event
        _emit(state, Event.CARD_CREATED, "player", card=c)


def _madness_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    playable = [c for c in state.piles.hand if c.spec.playable]
    if playable:
        card = state.rng.choice(playable)
        card.cost_override = 0
        card.cost_override_duration = "combat"


def _hand_of_greed_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    enemy = state.enemies[_ti]
    if enemy.hp <= 0:
        from .relic_state import gain_combat_gold

        gain_combat_gold(state, 20 + (4 if upgraded else 0))  # Ectoplasm blocks


def _violence_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    n = 2 + (1 if upgraded else 0)
    attacks_in_draw = [c for c in state.piles.draw if c.spec.card_type == CardType.ATTACK]
    for _ in range(min(n, len(attacks_in_draw))):
        if not attacks_in_draw:
            break
        card = state.rng.choice(attacks_in_draw)
        state.piles.draw.remove(card)
        state.piles.hand.append(card)
        attacks_in_draw.remove(card)


def _apotheosis_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    all_cards = (
        list(state.piles.draw) + list(state.piles.hand) +
        list(state.piles.discard) + list(state.piles.exhaust)
    )
    for card in all_cards:
        spec = card.spec
        if spec.card_type not in (CardType.STATUS, CardType.CURSE):
            if not card.upgraded:
                card.card_id = card.card_id.rstrip("+") + "+"


def _discovery_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    from .card_pools import colorless_pool
    pool_cards = colorless_pool()
    if not pool_cards:
        return
    n = 3 + (1 if upgraded else 0)
    choices = []
    for _ in range(n):
        card_id = state.rng.choice(pool_cards)
        c = Card(card_id, cost_override=0, cost_override_duration="turn")
        choices.append(c)

    def on_choose(s: "CombatState", card: Card) -> None:
        s.piles.spawn_to_hand(card, s)
        from .events import emit as _emit, Event
        _emit(s, Event.CARD_CREATED, "player", card=card)

    state.pending_stack.append(
        ChoiceFrame(choices=choices, kind="discovery", on_choose=on_choose)
    )


def _forethought_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    upgradable = [c for c in state.piles.hand if c.spec.card_type not in (CardType.STATUS, CardType.CURSE)]
    if not upgradable:
        return

    def on_choose(s: "CombatState", card: Card) -> None:
        if card in s.piles.hand:
            s.piles.hand.remove(card)
        card.cost_override = 0
        card.cost_override_duration = "turn"
        s.piles.place_on_top(card)

    state.pending_stack.append(
        ChoiceFrame(choices=upgradable, kind="forethought", on_choose=on_choose)
    )


def _purity_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    max_exhaust = 3 + (3 if upgraded else 0)
    exhaustable = [c for c in state.piles.hand]
    if not exhaustable:
        return

    def on_choose(s: "CombatState", card: Card) -> None:
        if card in s.piles.hand:
            s.piles.hand.remove(card)
        s.piles.move_to_exhaust(card)
        from .events import Event, emit as _emit
        _emit(s, Event.CARD_EXHAUSTED, "player", card=card)
        # Allow choosing more if limit not reached
        remaining = [c for c in s.piles.hand if c in exhaustable]
        if remaining and max_exhaust > 1:
            pass  # simplified: one-shot for now

    state.pending_stack.append(
        ChoiceFrame(choices=exhaustable, kind="purity", on_choose=on_choose)
    )


def _secret_technique_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    skills_in_draw = [c for c in state.piles.draw if c.spec.card_type == CardType.SKILL]
    if not skills_in_draw:
        return

    def on_choose(s: "CombatState", card: Card) -> None:
        if card in s.piles.draw:
            s.piles.draw.remove(card)
        s.piles.hand.append(card)

    state.pending_stack.append(
        ChoiceFrame(choices=skills_in_draw, kind="secrettechnique", on_choose=on_choose)
    )


def _secret_weapon_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    attacks_in_draw = [c for c in state.piles.draw if c.spec.card_type == CardType.ATTACK]
    if not attacks_in_draw:
        return

    def on_choose(s: "CombatState", card: Card) -> None:
        if card in s.piles.draw:
            s.piles.draw.remove(card)
        s.piles.hand.append(card)

    state.pending_stack.append(
        ChoiceFrame(choices=attacks_in_draw, kind="secretweapon", on_choose=on_choose)
    )


def _thinking_ahead_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    draw_n = 2 + (1 if upgraded else 0)
    state.piles.draw_cards(draw_n, state.rng, state=state)
    hand_cards = list(state.piles.hand)
    if not hand_cards:
        return

    def on_choose(s: "CombatState", card: Card) -> None:
        if card in s.piles.hand:
            s.piles.hand.remove(card)
        s.piles.place_on_top(card)

    state.pending_stack.append(
        ChoiceFrame(choices=hand_cards, kind="thinkingahead", on_choose=on_choose)
    )


def _dark_shackles_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    from .powers import DebuffKind, apply_debuff
    strength_loss = 9 + (3 if upgraded else 0)
    enemy = state.enemies[_ti]
    apply_debuff(state, enemy.powers, DebuffKind.STRENGTH_DOWN_THIS_TURN, strength_loss, target_index=_ti)


def _enlightenment_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    for card in state.piles.hand:
        if card.spec.cost > 0 and card.cost_override is None:
            card.cost_override = 0
            card.cost_override_duration = "turn"


def _panacea_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    state.player_powers.artifact += 1 + (1 if upgraded else 0)


def _panic_button_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    state.player_powers.no_card_block_turns += 2 + (1 if upgraded else 0)
    state.energy += 2


def _mind_blast_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    from .powers import calc_damage, apply_damage
    dmg = len(state.piles.draw)
    enemy = state.enemies[_ti]
    raw = calc_damage(dmg, state.player_powers, enemy.powers)
    nb, nhp = apply_damage(raw, enemy.block, enemy.hp)
    enemy.block = nb
    enemy.hp = nhp


def _chrysalis_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    from .card_pools import pool, colorless_pool
    from .cards import CardColor
    all_skills = pool(CardColor.RED, Rarity.UNCOMMON) + pool(CardColor.RED, Rarity.RARE)
    if not all_skills:
        return
    n = 3 + (1 if upgraded else 0)
    for _ in range(n):
        card_id = state.rng.choice(all_skills)
        c = Card(card_id, cost_override=0, cost_override_duration="combat")
        state.piles.spawn_shuffled_into_draw(c, state, state.rng)
        from .events import emit as _emit, Event
        _emit(state, Event.CARD_CREATED, "player", card=c)


def _metamorphosis_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    """Shuffle 3(5) random Ironclad Attacks costing 0 this combat into the draw pile.

    Source: BattleContext.cpp METAMORPHOSIS -> PutRandomCardsInDrawPile(ATTACK,
    up ? 5 : 3), drawing from CombatTypeCardPool attacks (no Feed/Reaper).
    """
    n = 5 if upgraded else 3
    for _ in range(n):
        card_id = state.rng.choice(INFERNAL_BLADE_ATTACKS)
        c = Card(card_id, cost_override=0, cost_override_duration="combat")
        state.piles.spawn_shuffled_into_draw(c, state, state.rng)
        from .events import emit as _emit, Event
        _emit(state, Event.CARD_CREATED, "player", card=c)


def _transmutation_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int, x_energy: int = 0) -> None:
    from .card_pools import colorless_pool
    pool_cards = colorless_pool()
    if not pool_cards:
        return
    n = x_energy
    for _ in range(n):
        card_id = state.rng.choice(pool_cards)
        c = Card(card_id, cost_override=0, cost_override_duration="turn")
        state.piles.spawn_to_hand(c, state)
        from .events import emit as _emit, Event
        _emit(state, Event.CARD_CREATED, "player", card=c)


# ---------------------------------------------------------------------------
# Colorless card registrations
# ---------------------------------------------------------------------------

# --- Colorless Uncommon ---

# Bandage Up: Heal 4(6) HP, Exhaust
register("BandageUp", cost=0, card_type=S, target=NO, color=CL, rarity=U, exhausts=True,
         heal=4, upgrade={"heal": 2})

# Blind: Apply 2(3) Weak to ALL enemies
register("Blind", cost=0, card_type=S, target=AE, color=CL, rarity=U,
         custom=_blind_custom)

# Dark Shackles: Enemy loses 9(12) Strength this turn
register("DarkShackles", cost=0, card_type=S, target=SE, color=CL, rarity=U, exhausts=True,
         custom=_dark_shackles_custom)

# Deep Breath: Shuffle your discard pile into your draw pile. Draw 1(2)
register("DeepBreath", cost=0, card_type=S, target=NO, color=CL, rarity=U,
         custom=_deep_breath_custom)

# Discovery: Choose 1 of 3(4) random colorless cards. Costs 0 this turn. Exhaust.
register("Discovery", cost=1, card_type=S, target=NO, color=CL, rarity=U, exhausts=True,
         custom=_discovery_custom, upgrade={"cost": -1})

# Enlightenment: Reduce the cost of cards in your hand to 0 this turn
register("Enlightenment", cost=1, card_type=S, target=NO, color=CL, rarity=U,
         custom=_enlightenment_custom, upgrade={"cost": -1})

# Finesse: Gain 2(4) Block. Draw 1 card
register("Finesse", cost=0, card_type=S, target=NO, color=CL, rarity=U,
         block=2, draw=1, upgrade={"block": 2})

# Flash of Steel: Deal 3(6) damage. Draw 1 card
register("FlashOfSteel", cost=0, card_type=A, target=SE, color=CL, rarity=U,
         attack=3, draw=1, upgrade={"attack": 3})

# Forethought: Place a card from your hand on top of your draw pile. It costs 0 this turn
register("Forethought", cost=0, card_type=S, target=NO, color=CL, rarity=U,
         custom=_forethought_custom)

# Good Instincts: Gain 6(9) Block
register("GoodInstincts", cost=0, card_type=S, target=NO, color=CL, rarity=U,
         block=6, upgrade={"block": 3})

# Impatience: If you have no Attacks in your hand, draw 2(3) cards
register("Impatience", cost=0, card_type=S, target=NO, color=CL, rarity=U,
         custom=_impatience_custom)

# Jack of All Trades: Add 1(2) random colorless cards to your hand. Exhaust
register("JackOfAllTrades", cost=0, card_type=S, target=NO, color=CL, rarity=U, exhausts=True,
         custom=_jack_of_all_trades_custom)

# Madness: A random card in your hand costs 0 for the rest of this combat
register("Madness", cost=0, card_type=S, target=NO, color=CL, rarity=U, exhausts=True,
         custom=_madness_custom)

# Panacea: Gain 1(2) Artifact. Exhaust
register("Panacea", cost=0, card_type=S, target=NO, color=CL, rarity=U, exhausts=True,
         custom=_panacea_custom)

# Panic Button: Gain 2(3) Energy. You cannot gain Block from cards this turn or next turn. Exhaust
register("PanicButton", cost=0, card_type=S, target=NO, color=CL, rarity=U, exhausts=True,
         custom=_panic_button_custom)

# Purity: Exhaust up to 3(6) cards from your hand
register("Purity", cost=0, card_type=S, target=NO, color=CL, rarity=U, exhausts=True,
         custom=_purity_custom)

# Swift Strike: Deal 7(10) damage
register("SwiftStrike", cost=0, card_type=A, target=SE, color=CL, rarity=U,
         attack=7, upgrade={"attack": 3})

# Trip: Apply 2(3) Vulnerable
register("Trip", cost=0, card_type=S, target=SE, color=CL, rarity=U,
         vulnerable=2, upgrade={"vulnerable": 1})


# --- Colorless Rare ---

# Apotheosis: Upgrade ALL of your cards for the rest of the combat. Exhaust.
register("Apotheosis", cost=1, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         custom=_apotheosis_custom, upgrade={"cost": -1})

# Chrysalis: Shuffle 3(4) random Skills into your draw pile. They cost 0 this combat. Exhaust.
register("Chrysalis", cost=1, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         custom=_chrysalis_custom, upgrade={"cost": -1})

# Dramatic Entrance: Innate. Deal 8(12) damage to ALL enemies. Exhaust.
register("DramaticEntrance", cost=0, card_type=A, target=AE, color=CL, rarity=RA, exhausts=True,
         innate=True, attack=8, upgrade={"attack": 4})

# Hand of Greed: Deal 20(25) damage. If Fatal, gain 20(24) Gold
register("HandOfGreed", cost=2, card_type=A, target=SE, color=CL, rarity=RA,
         attack=20, upgrade={"attack": 5}, custom=_hand_of_greed_custom)

# Magnetism: At the start of each turn, add a random colorless card to your hand
register("Magnetism", cost=1, card_type=P, target=NO, color=CL, rarity=RA,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'magnetism', 1))

# Master of Strategy: Draw 3(4) cards. Exhaust.
register("MasterOfStrategy", cost=0, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         draw=3, upgrade={"draw": 1})

# Mayhem: At the start of each turn, play the top card of your draw pile
register("Mayhem", cost=1, card_type=P, target=NO, color=CL, rarity=RA,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'mayhem', 1))

# Metamorphosis: Shuffle 3(5) random Attacks into your draw pile. They cost 0 this combat. Exhaust.
# Cost 2 both ways (Cards.h getEnergyCost).
register("Metamorphosis", cost=2, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         custom=_metamorphosis_custom)

# Mind Blast: Innate. Deal damage equal to the number of cards in your draw pile
register("MindBlast", cost=2, card_type=A, target=SE, color=CL, rarity=RA, innate=True,
         custom=_mind_blast_custom, upgrade={"cost": -1})

# Panache: Every 5th card you play each turn deals 10(14) damage to ALL enemies
def _panache_custom(state: "CombatState", _hi: int, _ti: int, upgraded: int) -> None:
    state.player_powers.panache_damage = 10 + (4 if upgraded else 0)
    state.player_powers.panache_counter = 5
    from .events import Event, subscribe

    for event, name in (
        (Event.CARD_PLAYED, "panache"),
        (Event.TURN_START, "reset_turn_counters"),
    ):
        subscribe(state, event, name, "player")


register("Panache", cost=0, card_type=P, target=NO, color=CL, rarity=RA,
         custom=_panache_custom)

# Sadistic Nature: Whenever an enemy receives a debuff, deal 5(7) damage to it
register("SadisticNature", cost=0, card_type=P, target=NO, color=CL, rarity=RA,
         custom=lambda s, _h, _t, u: setattr(s.player_powers, 'sadistic_nature', 5 + (2 if u else 0)))

# Secret Technique: Choose a Skill from your draw pile and place it into your hand. Exhaust.
register("SecretTechnique", cost=0, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         custom=_secret_technique_custom)

# Secret Weapon: Choose an Attack from your draw pile and place it into your hand. Exhaust.
register("SecretWeapon", cost=0, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         custom=_secret_weapon_custom)

# The Bomb: At the end of 3 turns, deal 40(50) damage to ALL enemies
register("TheBomb", cost=2, card_type=S, target=NO, color=CL, rarity=RA,
         custom=lambda s, _h, _t, u: s.player_powers.bomb_fuses.append((3, 40 + (10 if u else 0))))

# Thinking Ahead: Draw 2(3) cards. Place a card from your hand on top of your draw pile. Exhaust.
register("ThinkingAhead", cost=1, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         custom=_thinking_ahead_custom, upgrade={"cost": -1})

# Transmutation: Add X random colorless cards to your hand that cost 0 this turn. Exhaust.
register("Transmutation", cost=-1, card_type=S, target=NO, color=CL, rarity=RA, x_cost=True, exhausts=True,
         custom=_transmutation_custom)

# Violence: Put 2(3) random Attacks from your draw pile into your hand. Exhaust.
register("Violence", cost=0, card_type=S, target=NO, color=CL, rarity=RA, exhausts=True,
         custom=_violence_custom)


# ---------------------------------------------------------------------------
# Event-only colorless cards (Act 2 events).  Rarity.SPECIAL: never rolled
# from random pools (colorless_pool() excludes SPECIAL).
# ---------------------------------------------------------------------------

def is_ethereal(card: Card) -> bool:
    """Ethereal check honouring upgrades that drop Ethereal.

    An upgrade delta ``{"ethereal": -1}`` (Apparition+) removes the keyword.
    """
    spec = card.spec
    if not spec.ethereal:
        return False
    return not (card.upgraded and spec.upgrade.get("ethereal", 0) < 0)


def _apparition_custom(state: "CombatState", _hi: int, _ti: int, _upgraded: int) -> None:
    state.player_powers.intangible += 1


# Apparition (Council of Ghosts): Ethereal. Gain 1 Intangible. Exhaust.
# Upgrade removes Ethereal.
register("Apparition", cost=1, card_type=S, target=NO, color=CL, rarity=SP,
         ethereal=True, exhausts=True, upgrade={"ethereal": -1},
         custom=_apparition_custom)

# Bite (Vampires): Deal 7(8) damage. Heal 2(3) HP.
register("Bite", cost=1, card_type=A, target=SE, color=CL, rarity=SP,
         attack=7, heal=2, upgrade={"attack": 1, "heal": 1})

# J.A.X. (Augmenter): Lose 3 HP. Gain 2(3) Strength.
register("JAX", cost=0, card_type=S, target=NO, color=CL, rarity=SP,
         hp_loss=3, self_strength=2, upgrade={"self_strength": 1})

# Ritual Dagger (The Nest): Deal 15 damage.  If Fatal, permanently increase
# this card's damage by 3(5).  Exhaust.
#
# The permanent bonus is run-level state: it lives in ``relic_data`` under
# RITUAL_DAGGER_BONUS_KEY, so it rides the existing Character <-> CombatState
# relic_data copy / sync-back path and is cloned with the combat.  All Ritual
# Daggers in a deck share one bonus (deck entries are plain strings).
RITUAL_DAGGER_BONUS_KEY = "card_bonus:RitualDagger"
_RITUAL_DAGGER_BASE = 15


def _ritual_dagger_custom(state: "CombatState", _hi: int, ti: int, upgraded: int) -> None:
    from .events import Event, emit as _emit

    if not (0 <= ti < len(state.enemies)):
        return
    enemy = state.enemies[ti]
    if enemy.name == "Empty" or enemy.hp <= 0:
        return
    dmg = _RITUAL_DAGGER_BASE + state.relic_data.get(RITUAL_DAGGER_BONUS_KEY, 0)
    hp_before = enemy.hp
    attack_enemy(state, enemy, dmg, enemy_index=ti)
    if enemy.hp <= 0:
        if not getattr(enemy.powers, "minion", False):
            gain = 5 if upgraded else 3
            state.relic_data[RITUAL_DAGGER_BONUS_KEY] = (
                state.relic_data.get(RITUAL_DAGGER_BONUS_KEY, 0) + gain
            )
    elif enemy.hp < hp_before:
        _emit(state, Event.ATTACK_DAMAGED, ti, hp_before=hp_before)


register("RitualDagger", cost=1, card_type=A, target=SE, color=CL, rarity=SP,
         exhausts=True, custom=_ritual_dagger_custom)
