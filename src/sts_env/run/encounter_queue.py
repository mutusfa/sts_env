"""Pre-generated encounter queues matching real StS behavior.

In the real game, encounter lists are pre-generated at the start of each act
and consumed sequentially as the player enters monster/elite rooms. This avoids
repetition and creates a natural weak→strong progression.

Monster list (Act 1; Act 2 identical except 2 weak encounters):
  - 3 weak encounters (from the easy pool, no 2-back repeat)
  - 1 "first strong" encounter (with thematic constraints vs last weak)
  - 12 strong encounters (from the hard pool, no 2-back repeat)
  = 16 total

Elite list:
  - 10 entries from the act's elite pool (Act 1: {Gremlin Nob, Lagavulin, Three Sentries})
  - No consecutive repeats

Both lists regenerate when exhausted:
  - Monsters regenerate with only strong encounters (12)
  - Elites regenerate with the same rules

Reference: sts_lightspeed/src/game/GameContext.cpp
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..combat.rng import RNG
    from .rng_streams import RunRNG

# ---------------------------------------------------------------------------
# Per-act encounter pools
# ---------------------------------------------------------------------------
# Source: MonsterEncounters.h MonsterEncounterPool (weakEnemies / strongEnemies /
# strongWeights / elites) and GameContext::generateBoss.


@dataclass(frozen=True)
class ActPools:
    """Open-knowledge encounter pools for one act (ids match builder.py)."""

    weak: tuple[str, ...]
    weak_weights: tuple[float, ...]
    weak_count: int            # weak encounters generated before the strong phase
    strong: tuple[str, ...]
    strong_weights: tuple[float, ...]
    elites: tuple[str, ...]
    bosses: tuple[str, ...]


ACT_POOLS: dict[int, ActPools] = {
    1: ActPools(
        weak=("cultist", "jaw_worm", "two_louses", "small_slimes"),
        weak_weights=(0.25, 0.25, 0.25, 0.25),
        weak_count=3,
        strong=(
            "gremlin_gang", "lots_of_slimes", "red_slaver",
            "exordium_thugs", "exordium_wildlife",
            "blue_slaver", "looter", "large_slime", "three_louse", "two_fungi_beasts",
        ),
        strong_weights=(
            1 / 16, 1 / 16, 1 / 16,       # uncommon: gremlin_gang, lots_of_slimes, red_slaver
            1.5 / 16, 1.5 / 16,            # exordium_thugs, exordium_wildlife
            2 / 16, 2 / 16, 2 / 16,        # common: blue_slaver, looter, large_slime
            2 / 16, 2 / 16,                # common: three_louse, two_fungi_beasts
        ),
        elites=("Gremlin Nob", "Lagavulin", "Three Sentries"),
        bosses=("slime_boss", "guardian", "hexaghost"),
    ),
    2: ActPools(
        weak=("spheric_guardian", "chosen", "shell_parasite", "three_byrds", "two_thieves"),
        weak_weights=(0.2, 0.2, 0.2, 0.2, 0.2),
        weak_count=2,
        strong=(
            "chosen_and_byrds", "sentry_and_sphere", "cultist_and_chosen",
            "three_cultist", "shelled_parasite_and_fungi", "snecko",
            "snake_plant", "centurion_and_healer",
        ),
        strong_weights=(
            2 / 29, 2 / 29, 3 / 29, 3 / 29, 3 / 29, 4 / 29, 6 / 29, 6 / 29,
        ),
        elites=("Gremlin Leader", "Slavers", "Book of Stabbing"),
        bosses=("automaton", "collector", "champ"),
    ),
}

MAX_ACT = max(ACT_POOLS)

# Act 1 aliases (kept for existing callers / prompts).
WEAK_POOL: list[str] = list(ACT_POOLS[1].weak)
WEAK_WEIGHTS: list[float] = list(ACT_POOLS[1].weak_weights)
STRONG_POOL: list[str] = list(ACT_POOLS[1].strong)
STRONG_WEIGHTS: list[float] = list(ACT_POOLS[1].strong_weights)
ELITE_POOL: list[str] = list(ACT_POOLS[1].elites)
BOSS_POOL: list[str] = list(ACT_POOLS[1].bosses)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def weighted_pick(rng: RNG, items: list[str], weights: list[float]) -> str:
    """Pick a random item using weighted selection."""
    total = sum(weights)
    roll = rng.random() * total
    cumulative = 0.0
    for item, w in zip(items, weights):
        cumulative += w
        if roll < cumulative:
            return item
    return items[-1]


def _populate_monster_list(
    rng: RNG,
    pool: list[str],
    weights: list[float],
    count: int,
    existing: list[str] | None = None,
) -> list[str]:
    """Generate monster list entries with the 2-back no-repeat rule.

    A new entry must differ from the previous entry AND the one before that.
    This matches the C++ populateMonsterList() logic.
    """
    result = list(existing) if existing else []
    target = len(result) + count
    safety = 0
    while len(result) < target and safety < 10_000:
        pick = weighted_pick(rng, pool, weights)
        # No repeat of the last entry
        if result and pick == result[-1]:
            safety += 1
            continue
        # No repeat of 2-back entry
        if len(result) >= 2 and pick == result[-2]:
            safety += 1
            continue
        result.append(pick)
        safety = 0
    return result


def _pick_first_strong(rng: RNG, existing: list[str], pools: ActPools | None = None) -> str:
    """Generate the first strong encounter with thematic constraints.

    Matches C++ populateFirstStrongEnemy():
      - Large Slime / Lots of Slimes can't follow Small Slimes
      - Three Louse can't follow Two Louses
    (Act 2 has no first-strong constraints.)
    """
    pools = pools or ACT_POOLS[1]
    last = existing[-1] if existing else None
    while True:
        pick = weighted_pick(rng, list(pools.strong), list(pools.strong_weights))
        if pick in ("large_slime", "lots_of_slimes") and last == "small_slimes":
            continue
        if pick == "three_louse" and last == "two_louses":
            continue
        return pick


def _generate_elite_list(rng: RNG, elites: tuple[str, ...] | list[str] = tuple(ELITE_POOL)) -> list[str]:
    """Generate 10 elite encounters with no consecutive repeats."""
    result: list[str] = []
    while len(result) < 10:
        idx = rng.randint(0, len(elites) - 1)
        pick = elites[idx]
        if result and pick == result[-1]:
            continue
        result.append(pick)
    return result


# ---------------------------------------------------------------------------
# EncounterQueue
# ---------------------------------------------------------------------------

class EncounterQueue:
    """Pre-generated encounter queues for a single act.

    Created at act start with a seeded RNG. Monster and elite encounters
    are consumed sequentially via next_monster() / next_elite().

    Act 1 derives its streams from the bare domain names (unchanged from the
    single-act implementation, so Act 1 runs stay reproducible); later acts
    key every stream by the act number.
    """

    def __init__(self, run_rng: "RunRNG", act: int = 1) -> None:
        if act not in ACT_POOLS:
            raise ValueError(f"No encounter pools for act {act}")
        self.act = act
        self.pools = ACT_POOLS[act]
        keys: tuple[int, ...] = () if act == 1 else (act,)
        self._monster_rng = run_rng.derive("monster_queue", *keys)
        self._elite_rng = run_rng.derive("elite_queue", *keys)
        self._boss_rng = run_rng.derive("boss", *keys)
        self.monster_list: list[str] = []
        self.monster_offset: int = 0
        self.elite_list: list[str] = []
        self.elite_offset: int = 0
        self.boss: str = ""
        self._generate_all()

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------

    def _generate_all(self) -> None:
        """Pre-generate all encounter lists for the act."""
        self._generate_monsters()
        self._generate_elites()
        self._pick_boss()

    def _generate_monsters(self) -> None:
        """Generate: N weak + 1 first-strong + 12 strong (N = 3 in Act 1, else 2)."""
        p = self.pools
        self.monster_list = []
        self.monster_offset = 0

        weak = _populate_monster_list(
            self._monster_rng, list(p.weak), list(p.weak_weights), p.weak_count,
        )
        self.monster_list = weak

        first_strong = _pick_first_strong(self._monster_rng, self.monster_list, p)
        self.monster_list.append(first_strong)

        # 12 more strong (2-back no-repeat, continuing from the list);
        # _populate_monster_list returns the full list (existing + new)
        self.monster_list = _populate_monster_list(
            self._monster_rng, list(p.strong), list(p.strong_weights), 12,
            existing=self.monster_list,
        )

    def _generate_strong_only(self) -> None:
        """Regenerate with only strong encounters (when list exhausted)."""
        p = self.pools
        self.monster_list = _populate_monster_list(
            self._monster_rng, list(p.strong), list(p.strong_weights), 12,
        )
        self.monster_offset = 0

    def _generate_elites(self) -> None:
        """Generate 10 elite encounters (no consecutive repeats)."""
        self.elite_list = _generate_elite_list(self._elite_rng, self.pools.elites)
        self.elite_offset = 0

    def _pick_boss(self) -> None:
        """Randomly pick a boss from the pool."""
        self.boss = self._boss_rng.choice(list(self.pools.bosses))

    # ------------------------------------------------------------------
    # Consumption
    # ------------------------------------------------------------------

    def next_monster(self) -> str:
        """Pop next hallway monster from the queue.

        Regenerates with strong-only encounters when the list is exhausted.
        """
        if self.monster_offset >= len(self.monster_list):
            self._generate_strong_only()
        result = self.monster_list[self.monster_offset]
        self.monster_offset += 1
        return result

    def next_elite(self) -> str:
        """Pop next elite from the queue. Regenerates when exhausted."""
        if self.elite_offset >= len(self.elite_list):
            self._generate_elites()
        result = self.elite_list[self.elite_offset]
        self.elite_offset += 1
        return result

    def get_boss(self) -> str:
        """Return the pre-selected boss encounter_id."""
        return self.boss

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def is_weak(self, encounter_id: str) -> bool:
        """Check if an encounter is from the weak (easy) pool."""
        return encounter_id in self.pools.weak

    # ------------------------------------------------------------------
    # Open-knowledge helper (no hidden state)
    # ------------------------------------------------------------------

    def possible_encounters(
        self,
        hallway_seen: list[str],
        elites_seen: list[str],
    ) -> dict[str, list[str] | str]:
        """Return the set of encounters that could still appear, using only
        information a real player would know (pools + rules + what they've seen).

        This does **not** peek at the pre-generated queue — it derives the
        possible set from pool composition and filtering rules.

        Parameters
        ----------
        hallway_seen:
            Ordered list of hallway encounter_ids the player has already fought.
        elites_seen:
            Ordered list of elite encounter_ids the player has already fought.

        Returns
        -------
        Dict with keys:

        - ``"monster_weak"`` — weak pool entries still possible for the next
          hallway fight (filtered by 2-back no-repeat).  Empty if we're past
          the weak phase (≥ 3 weak fights seen).
        - ``"monster_strong"`` — strong pool entries still possible for the
          next hallway fight (filtered by 2-back no-repeat and thematic
          constraints on the first-strong transition).
        - ``"elite"`` — elite pool entries possible for the next elite fight
          (filtered by no-consecutive-repeat).
        - ``"boss"`` — the fixed boss encounter_id.

        Example
        -------
        >>> eq.possible_encounters(
        ...     hallway_seen=["cultist", "jaw_worm"],
        ...     elites_seen=["Gremlin Nob"],
        ... )
        {
            "monster_weak": ["two_louses", "small_slimes"],
            "monster_strong": ["gremlin_gang", "lots_of_slimes", ...],
            "elite": ["Lagavulin", "Three Sentries"],
            "boss": "hexaghost",
        }
        """
        p = self.pools
        weak_pool = list(p.weak)
        strong_pool = list(p.strong)

        # --- Hallway monsters ---
        weak_seen = [e for e in hallway_seen if e in p.weak]
        still_in_weak_phase = len(weak_seen) < p.weak_count

        if still_in_weak_phase and hallway_seen:
            # 2-back no-repeat: exclude last 2 seen
            exclude = set(hallway_seen[-2:])
            possible_weak = [e for e in weak_pool if e not in exclude]
        elif still_in_weak_phase:
            # No hallway fights yet — full weak pool is possible
            possible_weak = list(weak_pool)
        else:
            possible_weak: list[str] = []

        if hallway_seen:
            # Strong pool: 2-back no-repeat from ALL seen (weak+strong)
            exclude_strong = set(hallway_seen[-2:])

            # Act 1 first-strong thematic constraints (populateFirstStrongEnemy):
            # after small_slimes, large_slime and lots_of_slimes are excluded;
            # after two_louses, three_louse is. Later acts have none.
            strong_seen_count = len(
                [e for e in hallway_seen if e not in p.weak]
            )
            if strong_seen_count == 0 and len(weak_seen) == p.weak_count:
                last_weak = hallway_seen[-1] if hallway_seen else None
                if last_weak == "small_slimes":
                    exclude_strong.update(
                        e for e in ("large_slime", "lots_of_slimes")
                        if e in strong_pool
                    )
                if last_weak == "two_louses":
                    exclude_strong.update(
                        e for e in ("three_louse",)
                        if e in strong_pool
                    )

            possible_strong = [
                e for e in strong_pool if e not in exclude_strong
            ]
        else:
            # No hallway fights seen yet — next is from weak pool, but also
            # list full strong pool for reference
            possible_strong = list(strong_pool)

        # --- Elites: no consecutive repeat ---
        if elites_seen:
            last_elite = elites_seen[-1]
            possible_elite = [e for e in p.elites if e != last_elite]
        else:
            possible_elite = list(p.elites)

        return {
            "monster_weak": possible_weak,
            "monster_strong": possible_strong,
            "elite": possible_elite,
            "boss": self.boss,
        }