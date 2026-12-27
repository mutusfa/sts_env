"""Tests for the card pool query helpers."""

from __future__ import annotations

from sts_env.combat.card_pools import (
    colorless_pool,
    curse_pool,
    pool,
    status_pool,
)
from sts_env.combat.cards import CardColor, Rarity


# sts_lightspeed include/constants/CardPools.h RarityCardPool::cardBlob, the
# first 72 entries (Ironclad): groupOffset[0] = {0, 20, 56}, groupSize[0] =
# {20, 36, 16}.  Each entry is (C++ CardId, our card id), in C++ order.
_CPP_IRONCLAD_CARD_BLOB: tuple[tuple[str, str], ...] = (
    # commons [0:20]
    ("ANGER", "Anger"), ("CLEAVE", "Cleave"), ("WARCRY", "WarCry"),
    ("FLEX", "Flex"), ("IRON_WAVE", "IronWave"), ("BODY_SLAM", "BodySlam"),
    ("TRUE_GRIT", "TrueGrit"), ("SHRUG_IT_OFF", "ShrugItOff"),
    ("CLASH", "Clash"), ("THUNDERCLAP", "ThunderClap"),
    ("POMMEL_STRIKE", "PommelStrike"), ("TWIN_STRIKE", "TwinStrike"),
    ("CLOTHESLINE", "Clothesline"), ("ARMAMENTS", "Armaments"),
    ("HAVOC", "Havoc"), ("HEADBUTT", "Headbutt"),
    ("WILD_STRIKE", "WildStrike"), ("HEAVY_BLADE", "HeavyBlade"),
    ("PERFECTED_STRIKE", "PerfectedStrike"),
    ("SWORD_BOOMERANG", "SwordBoomerang"),
    # uncommons [20:56]
    ("SPOT_WEAKNESS", "SpotWeakness"), ("INFLAME", "Inflame"),
    ("POWER_THROUGH", "PowerThrough"), ("DUAL_WIELD", "DualWield"),
    ("INFERNAL_BLADE", "InfernalBlade"),
    ("RECKLESS_CHARGE", "RecklessCharge"), ("HEMOKINESIS", "Hemokinesis"),
    ("INTIMIDATE", "Intimidate"), ("BLOOD_FOR_BLOOD", "BloodForBlood"),
    ("FLAME_BARRIER", "FlameBarrier"), ("PUMMEL", "Pummel"),
    ("BURNING_PACT", "BurningPact"), ("METALLICIZE", "Metallicize"),
    ("SHOCKWAVE", "ShockWave"), ("RAMPAGE", "Rampage"),
    ("SEVER_SOUL", "SeverSoul"), ("WHIRLWIND", "Whirlwind"),
    ("COMBUST", "Combust"), ("DARK_EMBRACE", "DarkEmbrace"),
    ("SEEING_RED", "SeeingRed"), ("DISARM", "Disarm"),
    ("FEEL_NO_PAIN", "FeelNoPain"), ("RAGE", "Rage"),
    ("ENTRENCH", "Entrench"), ("SENTINEL", "Sentinel"),
    ("BATTLE_TRANCE", "BattleTrance"), ("SEARING_BLOW", "SearingBlow"),
    ("SECOND_WIND", "SecondWind"), ("RUPTURE", "Rupture"),
    ("BLOODLETTING", "Bloodletting"), ("CARNAGE", "Carnage"),
    ("DROPKICK", "Dropkick"), ("FIRE_BREATHING", "FireBreathing"),
    ("GHOSTLY_ARMOR", "GhostArmor"), ("UPPERCUT", "Uppercut"),
    ("EVOLVE", "Evolve"),
    # rares [56:72]
    ("IMMOLATE", "Immolate"), ("OFFERING", "Offering"), ("EXHUME", "Exhume"),
    ("REAPER", "Reaper"), ("BRUTALITY", "Brutality"),
    ("JUGGERNAUT", "Juggernaut"), ("IMPERVIOUS", "Impervious"),
    ("BERSERK", "Berserk"), ("FIEND_FIRE", "FiendFire"),
    ("BARRICADE", "Barricade"), ("CORRUPTION", "Corruption"),
    ("LIMIT_BREAK", "LimitBreak"), ("FEED", "Feed"),
    ("BLUDGEON", "Bludgeon"), ("DEMON_FORM", "DemonForm"),
    ("DOUBLE_TAP", "DoubleTap"),
)
_CPP_IRONCLAD_IDS = [ours for _cpp, ours in _CPP_IRONCLAD_CARD_BLOB]
CPP_IRONCLAD_COMMON = frozenset(_CPP_IRONCLAD_IDS[0:20])
CPP_IRONCLAD_UNCOMMON = frozenset(_CPP_IRONCLAD_IDS[20:56])
CPP_IRONCLAD_RARE = frozenset(_CPP_IRONCLAD_IDS[56:72])


class TestPool:
    """Tests for the per-character, per-rarity pool query."""

    def test_cpp_blob_has_72_distinct_cards(self) -> None:
        assert len(_CPP_IRONCLAD_CARD_BLOB) == 72
        assert len(set(_CPP_IRONCLAD_IDS)) == 72

    def test_ironclad_common_members(self) -> None:
        cards = pool(CardColor.RED, Rarity.COMMON)
        assert len(cards) == 20
        assert set(cards) == CPP_IRONCLAD_COMMON

    def test_ironclad_uncommon_members(self) -> None:
        cards = pool(CardColor.RED, Rarity.UNCOMMON)
        assert len(cards) == 36
        assert set(cards) == CPP_IRONCLAD_UNCOMMON

    def test_ironclad_rare_members(self) -> None:
        cards = pool(CardColor.RED, Rarity.RARE)
        assert len(cards) == 16
        assert set(cards) == CPP_IRONCLAD_RARE

    def test_true_strike_is_not_a_card(self) -> None:
        """True Strike is not in the game; it must not be registered at all."""
        from sts_env.combat.cards import all_specs

        assert "TrueStrike" not in all_specs()

    def test_ironclad_basic(self) -> None:
        cards = pool(CardColor.RED, Rarity.BASIC)
        assert set(cards) == {"Strike", "Defend", "Bash"}

    def test_ironclad_basic_not_in_common(self) -> None:
        commons = pool(CardColor.RED, Rarity.COMMON)
        assert "Strike" not in commons
        assert "Defend" not in commons
        assert "Bash" not in commons

    def test_no_statuses_in_character_pool(self) -> None:
        for rarity in (Rarity.BASIC, Rarity.COMMON, Rarity.UNCOMMON, Rarity.RARE):
            cards = pool(CardColor.RED, rarity)
            assert "Slimed" not in cards
            assert "Wound" not in cards
            assert "Dazed" not in cards
            assert "Burn" not in cards

    def test_no_curses_in_character_pool(self) -> None:
        for rarity in (Rarity.BASIC, Rarity.COMMON, Rarity.UNCOMMON, Rarity.RARE):
            cards = pool(CardColor.RED, rarity)
            assert "AscendersBane" not in cards

    def test_empty_pool_for_nonexistent_color_rarity(self) -> None:
        assert pool(CardColor.GREEN, Rarity.COMMON) == []


class TestStatusPool:
    def test_status_members(self) -> None:
        cards = status_pool()
        assert set(cards) == {"Slimed", "Dazed", "Wound", "Burn"}

    def test_status_count(self) -> None:
        assert len(status_pool()) == 4


class TestCursePool:
    def test_curse_members(self) -> None:
        cards = curse_pool()
        assert cards == sorted(cards)
        assert "Doubt" in cards
        assert "Writhe" in cards
        assert "AscendersBane" not in cards

    def test_curse_count(self) -> None:
        assert len(curse_pool()) == 8


class TestColorlessPool:
    # --- Uncommon (15 cards) ---

    COLORLESS_UNCOMMON = {
        "BandageUp",
        "Blind",
        "DarkShackles",
        "DeepBreath",
        "Discovery",
        "Enlightenment",
        "Finesse",
        "FlashOfSteel",
        "Forethought",
        "GoodInstincts",
        "Impatience",
        "JackOfAllTrades",
        "Madness",
        "Panacea",
        "PanicButton",
        "Purity",
        "SwiftStrike",
        "Trip",
    }

    # --- Rare (15 cards) ---

    COLORLESS_RARE = {
        "Apotheosis",
        "Chrysalis",
        "DramaticEntrance",
        "HandOfGreed",
        "Magnetism",
        "MasterOfStrategy",
        "Mayhem",
        "Metamorphosis",
        "MindBlast",
        "Panache",
        "SadisticNature",
        "SecretTechnique",
        "SecretWeapon",
        "TheBomb",
        "ThinkingAhead",
        "Transmutation",
        "Violence",
    }

    def test_colorless_uncommon_count(self) -> None:
        cards = colorless_pool(Rarity.UNCOMMON)
        assert len(cards) == len(self.COLORLESS_UNCOMMON)

    def test_colorless_uncommon_members(self) -> None:
        cards = colorless_pool(Rarity.UNCOMMON)
        assert set(cards) == self.COLORLESS_UNCOMMON

    def test_colorless_rare_count(self) -> None:
        cards = colorless_pool(Rarity.RARE)
        assert len(cards) == len(self.COLORLESS_RARE)

    def test_colorless_rare_members(self) -> None:
        cards = colorless_pool(Rarity.RARE)
        assert set(cards) == self.COLORLESS_RARE

    def test_colorless_no_common(self) -> None:
        assert colorless_pool(Rarity.COMMON) == []

    def test_colorless_excludes_statuses(self) -> None:
        all_cl = colorless_pool()
        assert "Slimed" not in all_cl
        assert "Wound" not in all_cl
        assert "Dazed" not in all_cl
        assert "Burn" not in all_cl

    def test_colorless_excludes_curses(self) -> None:
        all_cl = colorless_pool()
        assert "AscendersBane" not in all_cl
