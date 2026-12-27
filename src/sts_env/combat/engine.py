"""Turn loop, action dispatch, and termination logic.

Turn structure (player turn):
  1. Start of turn: wipe player block, tick player power durations,
     give energy (3), draw 5 cards.
  2. Player acts: play cards or end turn.
  3. End of player turn: discard hand.
  4. Enemy turns: each living enemy resolves its intent then picks next intent.

Enemy turn structure:
  1. Wipe enemy block (from previous round).
  2. Tick enemy power durations.
  3. Resolve current intent (apply damage/block/buffs to player and enemy).
  4. Pick next intent for the upcoming player turn display.
"""
from __future__ import annotations

import copy
import random as _random
from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import fields as _dc_fields
from enum import Enum, auto

from .cards import play_card as _play_card, can_use_clash, CardType, TargetType
from .player_state import PlayerState
from .enemies import (
    Intent,
    IntentType,
    pick_intent_with_state,
    roll_hp,
    run_pre_battle,
    _LAG_SLEEP,
)
from .events import Event, subscribe, emit
from .listeners_enemies import ENEMY_SUBSCRIPTIONS, ENEMY_CONDITION_SUBSCRIPTIONS
from .listeners_powers import POWER_SUBSCRIPTIONS
from .listeners_relics import RELIC_SUBSCRIPTIONS
from .listeners_potions import POTION_SUBSCRIPTIONS
from .potions import get_spec as _get_potion_spec, use_potion as _use_potion
from .powers import Powers, apply_damage, calc_damage
from .rng import RNG
from .state import (
    Action,
    ActionType,
    CombatState,
    EnemyObs,
    EnemyState,
    Observation,
)
from .deck import Piles
from .card import Card
from .pending import ChoiceFrame, ThunkFrame
from .relic_state import (
    BASE_ENERGY_PER_TURN,
    card_play_limit_reached,
    energy_per_turn,
    energy_per_turn_for,
)

_PLAYER_START_HP = 80
# Base energy only — the per-turn value is computed from relics by
# relic_state.energy_per_turn (Busted Crown, Sozu, Slaver's Collar, ...).
_ENERGY_PER_TURN = BASE_ENERGY_PER_TURN
_CARDS_PER_DRAW = 5

# Set by run.builder while constructing a boss combat so that relic effects
# evaluated during construction (Slaver's Collar energy, Pantograph) see
# is_boss=True even though encounter factories take no is_boss argument.
_BOSS_CONSTRUCTION: ContextVar[bool] = ContextVar("_BOSS_CONSTRUCTION", default=False)


@contextmanager
def boss_combat_construction():
    """Context in which every constructed :class:`Combat` is a boss fight."""
    token = _BOSS_CONSTRUCTION.set(True)
    try:
        yield
    finally:
        _BOSS_CONSTRUCTION.reset(token)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _drain_stack(state: CombatState) -> None:
    """Pop and run ThunkFrames until the stack is empty or a ChoiceFrame is on top."""
    while state.pending_stack and isinstance(state.pending_stack[-1], ThunkFrame):
        frame = state.pending_stack.pop()
        frame.run(state)


def _tick_player_start(state: CombatState) -> None:
    """Decrement player duration-based statuses before enemies act."""
    if state.player_powers.vulnerable > 0:
        state.player_powers.vulnerable -= 1
    if state.player_powers.weak > 0:
        state.player_powers.weak -= 1
    if state.player_powers.frail > 0:
        state.player_powers.frail -= 1
    state.player_powers.entangled = False


def damage_player(state: CombatState, raw_dmg: int, *, self_damage: bool = False) -> None:
    """Apply damage to the player, updating block/hp and emitting HP_LOSS.

    *self_damage* mirrors C++ ``Player::damage(..., selfDamage)`` (Burn):
    blockable, and Rupture triggers on the resulting HP loss.

    After emit returns, callers should re-check ``state.player_hp`` to
    support Fairy-in-a-Bottle resurrection.
    """
    hp_before = state.player_hp
    if state.player_powers.intangible > 0 and raw_dmg > 1:
        raw_dmg = 1  # Intangible: damage reduced to 1 (before block)
    nb, nhp = apply_damage(raw_dmg, state.player_block, state.player_hp)
    state.player_block = nb
    state.player_hp = nhp
    if nhp < hp_before:
        if self_damage:
            emit(state, Event.HP_LOSS, "player", hp_before=hp_before, self_damage=True)
        else:
            emit(state, Event.HP_LOSS, "player", hp_before=hp_before)


def lose_hp(state: CombatState, amount: int, *, self_damage: bool = False) -> None:
    """Reduce player HP directly, bypassing block (Decay, Regret, Pain, Blue Candle).

    *self_damage* mirrors C++ ``Player::loseHp(..., selfDamage)``: True for HP
    lost to the player's own cards (Hemokinesis, Bloodletting, Offering,
    Combust, Decay, Regret, Blue Candle); Rupture only triggers on it.
    """
    if amount <= 0:
        return
    if state.player_powers.intangible > 0:
        amount = 1  # Intangible: HP loss reduced to 1
    hp_before = state.player_hp
    state.player_hp = max(0, state.player_hp - amount)
    if state.player_hp < hp_before:
        # hp_loss_type: HP_LOSS damage type (not attack damage) — Plated Armor
        # ignores it; Runic Cube / Centennial Puzzle / Red Skull still trigger.
        emit(
            state, Event.HP_LOSS, "player",
            hp_before=hp_before, hp_loss_type=True, self_damage=self_damage,
        )


def _prepare_draw_pile(cards: list[Card], rng: RNG) -> list[Card]:
    """Partition innate vs normal cards; innate at front (drawn first via pop(0))."""
    from .cards import get_spec

    innate: list[Card] = []
    normal: list[Card] = []
    for card in cards:
        if get_spec(card.base_id).innate:
            innate.append(card)
        else:
            normal.append(card)
    rng.shuffle(innate)
    rng.shuffle(normal)
    return innate + normal


def gain_player_block(state: CombatState, amount: int, *, source: str = "card") -> None:
    """Add block to the player and emit BLOCK_GAINED.

    *source* is "card", "power", or "potion". When source=="card" and
    ``no_card_block_turns > 0``, block is denied.
    """
    if amount <= 0:
        return
    if source == "card" and state.player_powers.no_card_block_turns > 0:
        return
    state.player_block += amount
    emit(state, Event.BLOCK_GAINED, "player", amount=amount)


# Large slime → medium slime spawned on split
# Value is either a single name (both slots get the same) or a tuple of two
# names (slot i gets the first, slot i+1 gets the second).
_SPLIT_INTO: dict[str, str | tuple[str, str]] = {
    "AcidSlimeL":  "AcidSlimeM",
    "SpikeSlimeL": "SpikeSlimeM",
    "SlimeBoss":   ("AcidSlimeM", "SpikeSlimeM"),
}

# ---------------------------------------------------------------------------
# Enemy move hooks (summons and other effects Intent fields cannot express)
# ---------------------------------------------------------------------------
# Keyed by (enemy_name, move_name) where move_name is ``enemy.move_history[-1]``
# at resolution time.  A hook is ``fn(combat, enemy, intent, enemy_index) ->
# bool``; returning True means the move is fully handled, False lets the generic
# Intent resolution run afterwards (damage/block/strength/debuffs).  Hooks are
# module-level functions looked up by name at resolution time — nothing
# callable is stored on CombatState, so clone()/deepcopy stay safe.
ENEMY_MOVE_HOOKS: dict[tuple[str, str], object] = {}


def register_move_hook(enemy_name: str, move_name: str, fn) -> None:
    ENEMY_MOVE_HOOKS[(enemy_name, move_name)] = fn


_MAX_HAND_SIZE = 10


def return_stasis_card(state: CombatState, enemy: EnemyState) -> None:
    """Return a Bronze Orb's Stasis card to hand (discard if hand is full).

    Source: MonsterSpecific.cpp Monster::returnStasisCard (moveToHandHelper).
    """
    card = enemy.stasis_card
    if card is None:
        return
    enemy.stasis_card = None
    if len(state.piles.hand) < _MAX_HAND_SIZE:
        state.piles.hand.append(card)
    else:
        state.piles.discard.append(card)

# Ironclad starter deck: 5×Strike, 4×Defend, 1×Bash
IRONCLAD_STARTER: list[str] = (
    ["Strike"] * 5
    + ["Defend"] * 4
    + ["Bash"] * 1
)


# ---------------------------------------------------------------------------
# Fast clone helpers (replace copy.deepcopy)
# ---------------------------------------------------------------------------

_POWERS_FIELDS = tuple(f.name for f in _dc_fields(Powers))


def _clone_card(c: Card) -> Card:
    """Create an independent copy of a Card, sharing the immutable _spec."""
    nc = object.__new__(Card)
    nc.card_id = c.card_id
    nc.cost_override = c.cost_override
    nc.cost_override_duration = c.cost_override_duration
    nc.exhausts_override = c.exhausts_override
    nc.corrupted = c.corrupted
    nc._spec = c._spec  # immutable CacheSpec, safe to share
    return nc


def _clone_powers(p: Powers) -> Powers:
    """Shallow-copy every scalar field; deep-copy the bomb_fuses list."""
    new = object.__new__(Powers)
    for name in _POWERS_FIELDS:
        setattr(new, name, getattr(p, name))
    if p.bomb_fuses:
        new.bomb_fuses = list(p.bomb_fuses)
    return new


def _clone_enemy(e: EnemyState) -> EnemyState:
    """Independent copy of one EnemyState."""
    new = object.__new__(EnemyState)
    new.name = e.name
    new.hp = e.hp
    new.max_hp = e.max_hp
    new.block = e.block
    new.powers = _clone_powers(e.powers)
    new.move_history = list(e.move_history)
    new.misc = e.misc
    new.pending_split = e.pending_split
    new.pending_mode_shift = e.pending_mode_shift
    new.is_escaping = e.is_escaping
    new.skill_played_str = e.skill_played_str
    new.gold_stolen = e.gold_stolen
    new.forced_move = e.forced_move
    new.stasis_card = _clone_card(e.stasis_card) if e.stasis_card is not None else None
    return new


class Combat:
    """One combat encounter.

    Construction runs full setup (draw pile, enemy intents, opening hand,
    ``COMBAT_START``).  For an independent copy at the current state (e.g. a
    second branch in search, or a replay from a saved snapshot), use
    ``clone()``.

    Usage::

        combat = Combat.ironclad_starter(enemy="JawWorm", seed=42)
        obs = combat.observe()
        while not obs.done:
            action = my_policy(obs)
            obs, info = combat.step(action)
        print(combat.damage_taken)
    """

    def __init__(
        self,
        character: PlayerState,
        enemies: list[str],
        seed: int,
        is_elite: bool = False,
        is_boss: bool = False,
    ) -> None:
        potions = list(character.potions)
        if len(potions) > character.max_potion_slots:
            raise ValueError(
                f"Too many potions ({len(potions)}) for max_potion_slots={character.max_potion_slots}."
            )
        player_start_hp = character.player_hp
        player_max_hp = character.player_max_hp
        deck = [Card(c) if isinstance(c, str) else c for c in character.deck]
        starting_relics = frozenset(character.relics)
        relic_state: dict[str, int] = dict(character.relic_state)
        from .relic_state import default_relic_data

        relic_data = dict(character.relic_data)
        for rid in character.relics:
            relic_data.setdefault(rid, default_relic_data(rid))

        rng = RNG(seed)
        is_boss = is_boss or _BOSS_CONSTRUCTION.get()

        # Build draw pile: innate cards at front (drawn first)
        piles = Piles(draw=_prepare_draw_pile(list(deck), rng))

        # Roll enemy HP; "Empty" slots are inert pre-allocated slots for splits
        enemy_list = []
        for name in enemies:
            if name == "Empty":
                enemy_list.append(EnemyState(name="Empty", hp=0, max_hp=0))
            else:
                hp = roll_hp(name, rng)
                enemy_list.append(EnemyState(name=name, hp=hp, max_hp=hp))

        self._state: CombatState = CombatState(
            player_hp=player_start_hp,
            player_max_hp=player_max_hp,
            player_block=0,
            player_powers=Powers(),
            energy=energy_per_turn_for(
                starting_relics, is_elite=is_elite, is_boss=is_boss
            ),
            piles=piles,
            enemies=enemy_list,
            rng=rng,
            turn=0,
            potions=potions,
            max_potion_slots=character.max_potion_slots,
            relics=starting_relics,
            gold=character.gold,
            is_elite=is_elite,
            is_boss=is_boss,
            relic_state=relic_state,
            relic_data=relic_data,
        )
        self._damage_taken: int = 0
        self._max_hp_gained: int = 0
        self._player_start_hp = player_start_hp
        self._player_max_hp = player_max_hp

        # Wire potions before relics so Fairy triggers before Lizard Tail on HP_LOSS.
        for potion_id in self._state.potions:
            for event, handler_name in POTION_SUBSCRIPTIONS.get(potion_id, []):
                self._state.subscribers[event]["player"].append(handler_name)

        for relic_name in self._state.relics:
            for event, handler_name in RELIC_SUBSCRIPTIONS.get(relic_name, []):
                subscribe(self._state, event, handler_name, "player")

        # Wire subscriptions for player powers.
        # Duration-tick listeners for the player are NOT subscribed here because
        # the player tick is handled by _tick_player_start in the engine.
        # Enemy ticks are wired per-enemy via TURN_START events.
        # Triggered-effect and turn-boundary listeners are subscribed when active.
        # Powers gained mid-combat by playing a card must already be wired
        # here (nothing subscribes later); every handler guards on its stack.
        always_subscribe_player = (
            "metallicize", "plated_armor", "regen", "demon_form", "brutality", "berserk_energy",
            "strength_loss_eot", "dexterity_loss_eot",
            "no_card_block_turns", "magnetism", "mayhem",
            "dark_embrace", "feel_no_pain", "sentinel", "juggernaut", "rage_block",
            "combust", "rupture",
        )
        for attr, subs in POWER_SUBSCRIPTIONS.items():
            if attr in always_subscribe_player:
                for event, handler_name in subs:
                    subscribe(self._state, event, handler_name, "player")
            elif attr not in ("vulnerable", "weak", "frail", "entangled", "ritual",
                              "strength_loss_this_turn", "sadistic_nature",
                              "panache_damage", "bomb_fuses"):
                val = getattr(self._state.player_powers, attr, 0)
                if val:
                    for event, handler_name in subs:
                        subscribe(self._state, event, handler_name, "player")

        # Run pre-battle hooks (skip Empty slots)
        for i, enemy in enumerate(self._state.enemies):
            if enemy.name != "Empty":
                run_pre_battle(enemy, self._state)
                # Wire name-based enemy subscriptions
                for event, handler_name in ENEMY_SUBSCRIPTIONS.get(enemy.name, []):
                    owner = "player" if event == Event.CARD_PLAYED else i
                    subscribe(self._state, event, handler_name, owner)
        # Wire condition-based enemy subscriptions (curl_up, spore_cloud, ritual)
        # and always subscribe tick handlers (they guard with > 0 internally)
        for i, enemy in enumerate(self._state.enemies):
            if enemy.name == "Empty":
                continue
            for power_attr, event, handler_name, owner_override in ENEMY_CONDITION_SUBSCRIPTIONS:
                owner = owner_override if owner_override is not None else i
                subscribe(self._state, event, handler_name, owner)

        from .listeners_curses import (
            CURSE_CARD_PLAYED_LISTENERS,
            CURSE_EXHAUST_LISTENERS,
            CURSE_TURN_END_LISTENERS,
        )

        for name in (
            *CURSE_TURN_END_LISTENERS,
            *CURSE_CARD_PLAYED_LISTENERS,
            *CURSE_EXHAUST_LISTENERS,
        ):
            event = Event.TURN_END if name in CURSE_TURN_END_LISTENERS else (
                Event.CARD_PLAYED if name in CURSE_CARD_PLAYED_LISTENERS else Event.CARD_EXHAUSTED
            )
            subscribe(self._state, event, name, "player")

        subscribe(self._state, Event.TURN_START, "reset_turn_counters", "player")
        subscribe(self._state, Event.HP_LOSS, "blood_for_blood", "player")

        # Pick initial intents for all enemies (None sentinel for Empty slots)
        self._intents: list[Intent] = []
        for i, enemy in enumerate(self._state.enemies):
            if enemy.name == "Empty":
                self._intents.append(Intent(IntentType.BUFF))  # inert placeholder
            else:
                intent = pick_intent_with_state(enemy, rng, turn=0, state=self._state, enemy_index=i)
                self._intents.append(intent)

        from .relic_state import clear_combat_disabled

        clear_combat_disabled(self._state)
        emit(self._state, Event.COMBAT_START_PRE_DRAW, "player")

        # Draw opening hand (extra draws if many innate cards)
        from .cards import get_spec

        innate_count = sum(
            1 for c in self._state.piles.draw if get_spec(c.base_id).innate
        )
        draw_n = _CARDS_PER_DRAW
        if innate_count > _CARDS_PER_DRAW:
            draw_n += innate_count - _CARDS_PER_DRAW
        # Snecko Eye: +2 cards per draw including the opening hand
        draw_n += self._state.player_powers.draw_per_turn_bonus
        self._state.piles.draw_cards(draw_n, rng, state=self._state)

        # Fire COMBAT_START event (post-draw relics like Bag of Marbles)
        emit(self._state, Event.COMBAT_START, "player")
        self._apply_forced_moves()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def _step_quiet(self, action: Action) -> float:
        """Apply one action without building Observation. Returns reward.

        Skips the ``_is_done()`` guard — callers (MCTS, rollouts) must check
        ``_is_done()`` before calling.
        """
        state = self._state
        hp_before = state.player_hp

        at = action.action_type
        if at == ActionType.PLAY_CARD:
            _play_card(state, action.hand_index, action.target_index)
            _drain_stack(state)
        elif at == ActionType.END_TURN:
            self._resolve_end_of_player_turn()
        elif at == ActionType.USE_POTION:
            _use_potion(state, action.potion_index, action.target_index)
            _drain_stack(state)
        elif at == ActionType.DISCARD_POTION:
            state.potions.pop(action.potion_index)
        elif at == ActionType.CHOOSE_CARD:
            frame = state.pending_stack.pop()
            card = frame.choices[action.choice_index]
            frame.on_choose(state, card)
            _drain_stack(state)
        elif at == ActionType.SKIP_CHOICE:
            frame = state.pending_stack.pop()
            frame.on_skip(state)
            _drain_stack(state)

        self._damage_taken = self._player_start_hp - state.player_hp
        self._max_hp_gained = state.player_max_hp - self._player_max_hp
        self._reap_dead()
        self._apply_forced_moves()
        return float(state.player_hp - hp_before)

    def _apply_forced_moves(self) -> None:
        """Re-pick intents of enemies whose move was forced mid-turn.

        Models C++ ``setMove`` called from on-hit triggers (Byrd grounded,
        Shelled Parasite plated armor broken — Monster.cpp attackedUnblockedHelper):
        the listener sets ``enemy.forced_move`` and the enemy's picker consumes
        it (appending to move_history, no RNG), so the new intent is visible
        immediately.
        """
        state = self._state
        for i, enemy in enumerate(state.enemies):
            if enemy.forced_move:
                if not enemy.alive or enemy.is_escaping:
                    enemy.forced_move = ""
                    continue
                self._intents[i] = pick_intent_with_state(
                    enemy, state.rng, state.turn, state=state, enemy_index=i
                )

    def step(self, action: Action) -> tuple[Observation, float, dict]:
        """Apply one player action. Returns (observation, reward, info).

        reward = hp_after - hp_before (negative when damage is taken, 0 otherwise).
        """
        if self._is_done():
            raise RuntimeError("Combat is already done.")
        reward = self._step_quiet(action)
        return self._observe(), reward, {}

    @property
    def damage_taken(self) -> int:
        return self._damage_taken

    @property
    def max_hp_gained(self) -> int:
        """Max HP gained during this combat (e.g. from Feed killing an enemy)."""
        return self._max_hp_gained

    @property
    def gold(self) -> int:
        """Gold remaining after this combat. Read after combat ends to reconcile with Character."""
        return self._state.gold

    def valid_actions(self) -> list[Action]:
        """Return all legal actions for the current state.

        Returns an empty list when combat is done.  Card actions are returned
        for every (hand_index, target_index) combination — caller is responsible
        for deduplication if needed.  END_TURN is always included when not done.
        """
        if self._is_done():
            return []

        state = self._state

        # If a ChoiceFrame is on top of the stack, ONLY CHOOSE_CARD / SKIP_CHOICE are valid
        if state.pending_stack and isinstance(state.pending_stack[-1], ChoiceFrame):
            frame = state.pending_stack[-1]
            actions: list[Action] = []
            for i in range(len(frame.choices)):
                actions.append(Action.choose_card(i))
            actions.append(Action.skip_choice())
            return actions

        live_enemy_indices = [
            i for i, e in enumerate(state.enemies)
            if e.alive and not e.is_escaping
        ]
        entangled = state.player_powers.entangled
        normality_blocked = (
            state.player_powers.cards_played_this_turn >= 3
            and any(c.base_id == "Normality" for c in state.piles.hand)
        )
        has_blue_candle = "BlueCandle" in state.relics
        actions: list[Action] = []
        # Velvet Choker: no card plays after 6 this turn (C++ isCardPlayAllowed)
        card_plays_blocked = normality_blocked or card_play_limit_reached(state)

        if not card_plays_blocked:
            clash_ok = can_use_clash(state)
            for hi, card in enumerate(state.piles.hand):
                spec = card.spec
                playable = spec.playable or (
                    spec.card_type == CardType.CURSE and has_blue_candle
                )
                if not playable:
                    continue
                effective_cost = card.effective_cost(state.energy)
                if effective_cost > state.energy:
                    continue
                # Entangled blocks Attacks (C++ CardInstance::canUseOnAnyTarget)
                if entangled and spec.card_type == CardType.ATTACK:
                    continue
                if card.base_id == "Clash" and not clash_ok:
                    continue
                if spec.target == TargetType.SINGLE_ENEMY:
                    for ti in live_enemy_indices:
                        actions.append(Action.play_card(hi, ti))
                else:
                    actions.append(Action.play_card(hi, 0))

        for pi, potion_id in enumerate(state.potions):
            spec = _get_potion_spec(potion_id)
            if spec.passive:
                # Passive potions cannot be actively used, only discarded
                actions.append(Action.discard_potion(pi))
            else:
                if spec.target == TargetType.SINGLE_ENEMY:
                    for ti in live_enemy_indices:
                        actions.append(Action.use_potion(pi, ti))
                else:
                    actions.append(Action.use_potion(pi))
                actions.append(Action.discard_potion(pi))

        actions.append(Action.end_turn())
        return actions

    def clone(self) -> "Combat":
        """Return a deep copy of this combat, including RNG state.

        The clone is fully independent: stepping one does not affect the other.
        """
        src = self._state

        # --- Piles: clone every Card in all four lists ---
        old_p = src.piles
        new_piles = object.__new__(Piles)
        new_piles.draw = [_clone_card(c) for c in old_p.draw]
        new_piles.hand = [_clone_card(c) for c in old_p.hand]
        new_piles.discard = [_clone_card(c) for c in old_p.discard]
        new_piles.exhaust = [_clone_card(c) for c in old_p.exhaust]

        # --- Enemies ---
        new_enemies = [_clone_enemy(e) for e in src.enemies]

        # --- RNG (copy internal random.Random state) ---
        new_rng = RNG.__new__(RNG)
        new_rng._rng = _random.Random()
        new_rng._rng.setstate(src.rng._rng.getstate())

        # --- Subscribers: nested defaultdict copy ---
        new_subs = defaultdict(lambda: defaultdict(list))
        for ev, owners in src.subscribers.items():
            for owner, handlers in owners.items():
                new_subs[ev][owner] = list(handlers)

        # --- Pending stack: clone ChoiceFrame cards, share callbacks ---
        new_pending = []
        for frame in src.pending_stack:
            if hasattr(frame, 'choices'):
                new_pending.append(ChoiceFrame(
                    choices=[_clone_card(c) for c in frame.choices],
                    kind=frame.kind,
                    on_choose=frame.on_choose,
                    on_skip=frame.on_skip,
                ))
            else:
                new_pending.append(ThunkFrame(run=frame.run, label=frame.label))

        # --- Assemble new CombatState ---
        ns = object.__new__(CombatState)
        ns.player_hp = src.player_hp
        ns.player_max_hp = src.player_max_hp
        ns.player_block = src.player_block
        ns.player_powers = _clone_powers(src.player_powers)
        ns.energy = src.energy
        ns.piles = new_piles
        ns.enemies = new_enemies
        ns.rng = new_rng
        ns.turn = src.turn
        ns.potions = list(src.potions)
        ns.max_potion_slots = src.max_potion_slots
        ns.energy_loss_next_turn = src.energy_loss_next_turn
        ns.pending_stack = new_pending
        ns.rampage_extra = src.rampage_extra
        ns.gold = src.gold
        ns.subscribers = new_subs
        ns.relics = src.relics  # frozenset — immutable
        ns.is_elite = src.is_elite
        ns.relic_state = dict(src.relic_state)
        ns.relic_data = dict(src.relic_data)
        ns.relic_combat_disabled = set(src.relic_combat_disabled)
        ns.is_boss = src.is_boss

        # --- Assemble new Combat wrapper ---
        new_cbt = object.__new__(Combat)
        new_cbt._state = ns
        new_cbt._damage_taken = self._damage_taken
        new_cbt._max_hp_gained = self._max_hp_gained
        new_cbt._player_start_hp = self._player_start_hp
        new_cbt._player_max_hp = self._player_max_hp
        new_cbt._intents = list(self._intents)  # Intent is frozen, share objects
        return new_cbt

    def observe(self) -> Observation:
        """Return current observation without advancing state."""
        return self._observe()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _is_done(self) -> bool:
        state = self._state
        all_enemies_done = all(
            not e.alive or e.is_escaping
            for e in state.enemies if e.name != "Empty"
        )
        # Minion leader (Gremlin Leader / Automaton / Collector) dead → victory
        # even with minions alive.  Source: Monster.cpp Monster::die.
        leader_dead = any(
            e.powers.minion_leader and not e.alive for e in state.enemies
        )
        return state.player_hp <= 0 or all_enemies_done or leader_dead

    def _observe(self) -> Observation:
        state = self._state

        enemy_obs = []
        # Runic Dome hides enemy intents from the player.  Only the
        # Observation is masked: planners that clone Combat (or read
        # Combat._intents / CombatState directly) still see the real intents.
        intents_hidden = "RunicDome" in state.relics
        for i, enemy in enumerate(state.enemies):
            intent = self._intents[i] if i < len(self._intents) else None
            if intents_hidden:
                intent = None
            enemy_obs.append(
                EnemyObs(
                    name=enemy.name,
                    hp=enemy.hp,
                    max_hp=enemy.max_hp,
                    block=enemy.block,
                    powers={
                        "strength": enemy.powers.strength,
                        "vulnerable": enemy.powers.vulnerable,
                        "weak": enemy.powers.weak,
                        "curl_up": enemy.powers.curl_up,
                        "angry": enemy.powers.angry,
                        "asleep": enemy.powers.asleep,
                        "enemy_metallicize": enemy.powers.enemy_metallicize,
                        "spore_cloud": enemy.powers.spore_cloud,
                        "entangled": enemy.powers.entangled,
                        "artifact": enemy.powers.artifact,
                        "mode_shift": enemy.powers.mode_shift,
                        "sharp_hide": enemy.powers.sharp_hide,
                        "flight": enemy.powers.flight,
                        "plated_armor": enemy.powers.plated_armor,
                        "malleable": enemy.powers.malleable,
                        "barricade": enemy.powers.barricade,
                        "painful_stabs": enemy.powers.painful_stabs,
                        "stab_count": enemy.misc if enemy.name == "BookOfStabbing" else 0,
                        "minion": enemy.powers.minion,
                        "minion_leader": enemy.powers.minion_leader,
                        "stasis_card": enemy.stasis_card.card_id if enemy.stasis_card is not None else None,
                    },
                    intent_type=(
                        intent.intent_type.name if intent
                        else ("HIDDEN" if intents_hidden else "NONE")
                    ),
                    intent_damage=intent.damage if intent else 0,
                    intent_damage_effective=(
                        calc_damage(intent.damage, enemy.powers, state.player_powers)
                        if intent and intent.intent_type in (IntentType.ATTACK, IntentType.ATTACK_DEFEND, IntentType.ATTACK_DEBUFF)
                        else 0
                    ),
                    intent_hits=intent.hits if intent else 0,
                    intent_block_gain=intent.block_gain if intent else 0,
                )
            )

        # Precompute hand observation with effective values
        hand_obs = []
        for card in state.piles.hand:
            hand_obs.append({
                "card_id": card.card_id,
                "cost": card.effective_cost(state.energy),
                "exhausts": card.effective_exhausts(),
                "corrupted": card.corrupted,
                "upgraded": card.upgraded,
            })

        return Observation(
            player_hp=state.player_hp,
            player_max_hp=state.player_max_hp,
            player_block=state.player_block,
            player_powers={
                "strength": state.player_powers.strength,
                "vulnerable": state.player_powers.vulnerable,
                "weak": state.player_powers.weak,
                "frail": state.player_powers.frail,
                "dexterity": state.player_powers.dexterity,
                "metallicize": state.player_powers.metallicize,
                "strength_loss_eot": state.player_powers.strength_loss_eot,
                "dexterity_loss_eot": state.player_powers.dexterity_loss_eot,
                "corruption": state.player_powers.corruption,
                "intangible": state.player_powers.intangible,
                "hex": state.player_powers.hex,
                "confused": state.player_powers.confused,
                "rupture": state.player_powers.rupture,
                "fire_breathing": state.player_powers.fire_breathing,
                "evolve": state.player_powers.evolve,
                "barricade": state.player_powers.barricade,
            },
            energy=state.energy,
            hand=hand_obs,
            draw_pile=dict(Counter(c.card_id for c in state.piles.draw)),
            discard_pile=dict(Counter(c.card_id for c in state.piles.discard)),
            exhaust_pile=dict(Counter(c.card_id for c in state.piles.exhaust)),
            enemies=enemy_obs,
            done=self._is_done(),
            player_dead=state.player_hp <= 0,
            turn=state.turn,
            potions=list(state.potions),
            max_potion_slots=state.max_potion_slots,
            max_hp_gained=self._max_hp_gained,
            pending_choices=(
                list(state.pending_stack[-1].choices)
                if state.pending_stack and isinstance(state.pending_stack[-1], ChoiceFrame)
                else []
            ),
            pending_choice_kind=(
                state.pending_stack[-1].kind
                if state.pending_stack and isinstance(state.pending_stack[-1], ChoiceFrame)
                else ""
            ),
        )

    def _resolve_end_of_player_turn(self) -> None:
        state = self._state

        # Reset per-turn triggered power counters
        state.player_powers.rage_block = 0
        state.player_powers.double_tap = 0

        # Clear ephemeral cost overrides before discarding
        for card in state.piles.hand:
            card.clear_cost_override()

        # Ethereal: collect before TURN_END so Regret counts ethereal cards
        from .cards import is_ethereal

        ethereal_in_hand = [card for card in state.piles.hand if is_ethereal(card)]

        # Tick existing statuses before TURN_END curse listeners apply new ones
        _tick_player_start(state)

        # Powers (Metallicize, Combust) + curse EOT listeners — hand still intact
        emit(state, Event.TURN_END, "player")

        for card in ethereal_in_hand:
            state.piles.hand.remove(card)
            state.piles.move_to_exhaust(card)
            emit(state, Event.CARD_EXHAUSTED, "player", card=card)

        # Discard hand — Runic Pyramid keeps it (C++ endTurn skips
        # DiscardAtEndOfTurnHelper); ethereal cards were exhausted above.
        if "RunicPyramid" not in state.relics:
            state.piles.discard_hand(state.rng)

        # Each living enemy resolves its stored intent, then picks next intent
        new_intents: list[Intent] = []
        # Slots filled by _summon_enemy during this enemy phase: they got their
        # first intent at spawn and must not act until next round (C++
        # spawnBronzeOrbs / SummonGremlins / SpawnTorchHeads).
        self._spawned_this_round = set()
        # Monster start-of-turn block removal happens for every monster before
        # any of them acts (MonsterGroup::applyPreTurnLogic →
        # Monster::applyStartOfTurnPowers), so block given to an ally earlier in
        # the phase (Centurion Defend, Shield Gremlin) survives.  Barricade
        # (Spheric Guardian) keeps block.
        for enemy in state.enemies:
            if (
                enemy.name != "Empty" and enemy.alive and not enemy.is_escaping
                and not enemy.powers.barricade
            ):
                enemy.block = 0
        for i, enemy in enumerate(state.enemies):
            if i in self._spawned_this_round:
                new_intents.append(self._intents[i])
                continue
            if enemy.name == "Empty" or not enemy.alive or enemy.is_escaping:
                new_intents.append(self._intents[i])
                continue
            if any(e.powers.minion_leader and not e.alive for e in state.enemies):
                # Minion leader died mid enemy phase (e.g. Thorns): combat over.
                new_intents.append(self._intents[i])
                continue

            # Override stored intent with SPLIT if pending
            if enemy.pending_split:
                enemy.pending_split = False
                self._intents[i] = Intent(IntentType.SPLIT)

            # (Enemy block was wiped for all enemies before this loop.)

            # Emit enemy TURN_START (vulnerable/weak/frail tick, etc.)
            emit(state, Event.TURN_START, i)

            # Sleeping enemies (Lagavulin): gain block from enemy_metallicize,
            # drain player strength, decrement sleep counter
            if enemy.powers.asleep:
                enemy.block += enemy.powers.enemy_metallicize
                if enemy.misc > 0:
                    enemy.misc -= 1
                if enemy.misc <= 0:
                    # Wake up after sleep timer expires — fall through to
                    # resolve an awake intent immediately (don't skip turn)
                    enemy.powers.asleep = False
                    enemy.powers.enemy_metallicize = 0
                    # Pick first awake intent and override the stored sleep intent
                    next_intent = pick_intent_with_state(
                        enemy, state.rng, state.turn + 1, state=state, enemy_index=i
                    )
                    self._intents[i] = next_intent
                else:
                    # Still sleeping — metallicize applies block, but NO player strength drain.
                    # (Lagavulin only drains str via Siphon Soul when awake.)
                    # Emit enemy TURN_END (Ritual, etc.)
                    emit(state, Event.TURN_END, i)
                    if not enemy.alive or enemy.is_escaping:
                        new_intents.append(self._intents[i])
                        continue
                    # Pick next intent (still sleeping)
                    next_intent = pick_intent_with_state(
                        enemy, state.rng, state.turn + 1, state=state, enemy_index=i
                    )
                    new_intents.append(next_intent)
                    continue

            # If enemy was woken up by player attack this turn (e.g. Lagavulin),
            # the stored intent is still the sleep intent — re-pick an awake one
            if enemy.name == "Lagavulin" and not enemy.powers.asleep and self._intents[i] is _LAG_SLEEP:
                next_intent = pick_intent_with_state(
                    enemy, state.rng, state.turn, state=state, enemy_index=i
                )
                self._intents[i] = next_intent

            # A move forced by an earlier enemy's turn (e.g. Thorns grounding a Byrd)
            if enemy.forced_move:
                self._intents[i] = pick_intent_with_state(
                    enemy, state.rng, state.turn, state=state, enemy_index=i
                )

            # Resolve the intent chosen at start of last player turn
            intent = self._intents[i]
            self._resolve_enemy_intent(enemy, intent, i)

            # Emit enemy TURN_END (Ritual, etc.)
            emit(state, Event.TURN_END, i)

            if not enemy.alive or enemy.is_escaping:
                new_intents.append(intent)
                continue

            # Newly spawned mediums (from split) need their initial intent picked
            # The _resolve_split call already set their name; they are alive.
            # Check if this slot was replaced (name changed to a medium).
            if intent.intent_type == IntentType.SPLIT:
                # Slot i was replaced with a medium; also handle slot i+1 if it was too
                # Both slots now hold fresh mediums — pick turn=0 intents for them.
                for split_idx in (i, i + 1):
                    if split_idx < len(state.enemies) and state.enemies[split_idx].name != "Empty":
                        medium = state.enemies[split_idx]
                        if medium.alive:
                            ni = pick_intent_with_state(
                                medium, state.rng, turn=0, state=state, enemy_index=split_idx
                            )
                            # Ensure new_intents is long enough
                            while len(new_intents) <= split_idx:
                                new_intents.append(Intent(IntentType.BUFF))
                            new_intents[split_idx] = ni
                continue

            # Pick next intent for next turn display
            next_intent = pick_intent_with_state(
                enemy, state.rng, state.turn + 1, state=state, enemy_index=i
            )
            new_intents.append(next_intent)

        # Summoned slots: install the intent picked at spawn time (covers slots
        # before the summoner, whose stale entries were already appended).
        for slot in self._spawned_this_round:
            while len(new_intents) <= slot:
                new_intents.append(Intent(IntentType.BUFF))
            new_intents[slot] = self._intents[slot]
        self._spawned_this_round = set()
        self._reap_dead()

        # Advance the round counter once, after all enemies have acted.
        state.turn += 1
        self._intents = new_intents

        # Intangible wears off at end of round (IntangiblePlayerPower.atEndOfRound).
        if state.player_powers.intangible > 0:
            state.player_powers.intangible -= 1

        # Start next player turn — Barricade keeps block
        # (BattleContext.cpp: player.hasStatus<PS::BARRICADE>() skips the wipe).
        if not state.player_powers.barricade:
            state.player_block = 0
        state.energy = energy_per_turn(state)
        # Apply accumulated energy loss at start of player's next turn (if any)
        if state.energy_loss_next_turn > 0:
            state.energy -= state.energy_loss_next_turn
            state.energy = max(0, state.energy)
            state.energy_loss_next_turn = 0

        # Emit player TURN_START (Demon Form, Brutality, Berserk, vulnerable/weak/frail tick)
        emit(state, Event.TURN_START, "player")

        state.piles.draw_cards(
            _CARDS_PER_DRAW + state.player_powers.draw_per_turn_bonus, state.rng, state=state
        )

    def _summon_enemy(self, name: str, slot: int, *, minion: bool = True) -> EnemyState:
        """Spawn a fresh enemy into *slot* (an Empty or dead slot).

        Mirrors Combat.__init__ per-enemy setup: rolls HP, runs the pre-battle
        hook, wires name-based and condition-based subscriptions, and picks the
        first intent (turn=0).  Stale subscriptions owned by the slot index
        (left by a dead previous occupant) are dropped first.  The slot is
        recorded in ``_spawned_this_round`` so it does not act during the
        enemy phase it was spawned in.

        Source: Actions.cpp SummonGremlins / SpawnTorchHeads,
        MonsterSpecific.cpp Monster::spawnBronzeOrbs.  Unlike sts_lightspeed's
        ``construct`` (which skips preBattleAction), the pre-battle hook runs,
        as the real game's SpawnMonsterAction calls usePreBattleAction (e.g.
        summoned Mad Gremlins get Angry).
        """
        state = self._state
        old = state.enemies[slot]
        if old.name != "Empty" and old.alive and not old.is_escaping:
            raise ValueError(f"slot {slot} is occupied by live {old.name}")

        # Drop subscriptions keyed by this slot index (previous occupant).
        for owners in state.subscribers.values():
            if slot in owners:
                owners[slot] = []

        hp = roll_hp(name, state.rng)
        enemy = EnemyState(name=name, hp=hp, max_hp=hp)
        enemy.powers.minion = minion
        state.enemies[slot] = enemy
        run_pre_battle(enemy, state)
        for event, handler_name in ENEMY_SUBSCRIPTIONS.get(name, []):
            owner = "player" if event == Event.CARD_PLAYED else slot
            subscribe(state, event, handler_name, owner)
        for _attr, event, handler_name, owner_override in ENEMY_CONDITION_SUBSCRIPTIONS:
            owner = owner_override if owner_override is not None else slot
            subscribe(state, event, handler_name, owner)

        intent = pick_intent_with_state(enemy, state.rng, turn=0, state=state, enemy_index=slot)
        while len(self._intents) <= slot:
            self._intents.append(Intent(IntentType.BUFF))
        self._intents[slot] = intent
        spawned = getattr(self, "_spawned_this_round", None)
        if spawned is None:
            spawned = self._spawned_this_round = set()
        spawned.add(slot)
        return enemy

    def _reap_dead(self) -> None:
        """Post-death bookkeeping that must not depend on the damage path.

        - Dead enemies holding a Stasis card return it to hand
          (Monster.cpp Monster::die → returnStasisCard).
        - A dead minion leader ends combat; its living minions flee
          (is_escaping) so the observation is consistent with victory.
        """
        state = self._state
        leader_dead = False
        for enemy in state.enemies:
            if not enemy.alive:
                if enemy.stasis_card is not None:
                    return_stasis_card(state, enemy)
                if enemy.powers.minion_leader and enemy.name != "Empty":
                    leader_dead = True
        if leader_dead:
            for enemy in state.enemies:
                if enemy.alive and enemy.powers.minion:
                    enemy.is_escaping = True

    def _resolve_split(self, enemy: EnemyState, idx: int) -> None:
        """Replace enemy at idx and idx+1 with two fresh medium slimes."""
        state = self._state

        split_target = _SPLIT_INTO[enemy.name]
        split_hp = enemy.hp

        if isinstance(split_target, tuple):
            # Heterogeneous split (e.g. SlimeBoss → AcidSlimeM + SpikeSlimeM)
            names = (split_target[0], split_target[1])
        else:
            # Homogeneous split (e.g. AcidSlimeL → 2× AcidSlimeM)
            names = (split_target, split_target)

        from .relic_state import apply_spawn_relics

        for slot, name in zip((idx, idx + 1), names):
            state.enemies[slot] = EnemyState(
                name=name,
                hp=split_hp,
                max_hp=split_hp,
            )
            apply_spawn_relics(state, state.enemies[slot])

    def _resolve_enemy_intent(
        self, enemy: EnemyState, intent: Intent, enemy_index: int
    ) -> None:
        state = self._state

        if intent.intent_type == IntentType.SPLIT:
            self._resolve_split(enemy, enemy_index)
            return

        if intent.intent_type == IntentType.ESCAPE:
            enemy.is_escaping = True
            return

        if enemy.move_history:
            hook = ENEMY_MOVE_HOOKS.get((enemy.name, enemy.move_history[-1]))
            if hook is not None and hook(self, enemy, intent, enemy_index):
                return

        # Lagavulin Siphon Soul: -1 str, -1 dex to player (can push negative)
        if enemy.name == "Lagavulin" and intent.intent_type == IntentType.DEBUFF:
            state.player_powers.strength -= 1
            state.player_powers.dexterity -= 1
            return

        # Guardian DefensiveMode: gain Sharp Hide 3 (block already gained by listener)
        if enemy.name == "Guardian" and enemy.move_history and enemy.move_history[-1] == "DefensiveMode":
            enemy.powers.sharp_hide = 3

        if intent.intent_type in (IntentType.ATTACK, IntentType.ATTACK_DEFEND, IntentType.ATTACK_DEBUFF):
            for _ in range(intent.hits):
                raw = calc_damage(intent.damage, enemy.powers, state.player_powers)
                hp_before_hit = state.player_hp
                damage_player(state, raw)
                unblocked = hp_before_hit - state.player_hp
                emit(state, Event.ATTACK_DAMAGED, "player", damage=raw)
                if unblocked > 0:
                    # Painful Stabs (Book of Stabbing): Wound to discard per
                    # unblocked hit (Player.cpp Player::attacked).
                    if enemy.powers.painful_stabs:
                        state.piles.spawn_to_discard(Card("Wound"), state)
                    # Suck (Shelled Parasite): heal by unblocked damage
                    # (Actions.cpp VampireAttack).
                    if intent.vampire and enemy.alive:
                        enemy.hp = min(enemy.max_hp, enemy.hp + min(raw, unblocked))
                if (
                    state.player_powers.thorns > 0
                    and hp_before_hit > state.player_hp
                ):
                    from .powers import attack_enemy

                    attack_enemy(
                        state,
                        enemy,
                        state.player_powers.thorns,
                        enemy_index,
                    )
                if state.player_hp <= 0:
                    return

        # Guardian TwinSlam: remove Sharp Hide, escalate Mode Shift, re-apply
        if enemy.name == "Guardian" and enemy.move_history and enemy.move_history[-1] == "TwinSlam":
            enemy.powers.sharp_hide = 0
            enemy.misc += 10
            enemy.powers.mode_shift = enemy.misc

        # Gold steal (Looter/Mugger Mug)
        if intent.gold_steal > 0:
            steal = min(intent.gold_steal, state.gold)
            state.gold -= steal
            enemy.gold_stolen += steal

        if intent.intent_type in (IntentType.DEFEND, IntentType.ATTACK_DEFEND):
            enemy.block += intent.block_gain

        if intent.strength_gain:
            enemy.powers.strength += intent.strength_gain

        # Post-resolution debuffs applied to the player
        if intent.applies_weak:
            state.player_powers.weak += intent.applies_weak
        if intent.applies_frail:
            state.player_powers.frail += intent.applies_frail
        if intent.applies_vulnerable:
            state.player_powers.vulnerable += intent.applies_vulnerable
        if intent.applies_entangle:
            state.player_powers.entangled = True

        # Ally-targeting block (Shield Gremlin pattern)
        if intent.ally_block_gain:
            live_allies = [e for i, e in enumerate(state.enemies)
                           if e.alive and i != enemy_index]
            if live_allies:
                target = live_allies[state.rng.randint(0, len(live_allies) - 1)]
                target.block += intent.ally_block_gain

        # Status cards added to the player's discard or draw pile
        if intent.status_card_count:
            for _ in range(intent.status_card_count):
                if intent.status_to_draw:
                    state.piles.spawn_shuffled_into_draw(Card(intent.status_card_id), state, state.rng)
                else:
                    state.piles.spawn_to_discard(Card(intent.status_card_id), state)

        # Energy loss applied at start of player's next turn (if any intent sets it)
        if intent.energy_loss > 0:
            state.energy_loss_next_turn += intent.energy_loss
