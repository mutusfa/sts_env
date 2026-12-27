"""Tests for room-scoped character change logging."""

from __future__ import annotations

import pytest

from sts_env.run.changelog import (
    CharacterChange,
    CharacterSnapshot,
    RoomRecord,
    diff_snapshots,
    finish_room,
    snapshot_from_character,
)
from sts_env.run.character import Character


def _snap(**kwargs) -> CharacterSnapshot:
    defaults = dict(
        player_hp=80,
        player_max_hp=80,
        gold=99,
        deck=("Strike", "Strike", "Defend"),
        potions=(),
        relics=("BurningBlood",),
    )
    defaults.update(kwargs)
    return CharacterSnapshot(**defaults)


class TestDiffSnapshotsScalars:
    def test_hp_delta(self):
        before = _snap(player_hp=80)
        after = _snap(player_hp=70)
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("hp", delta=-10),)

    def test_gold_delta(self):
        before = _snap(gold=99)
        after = _snap(gold=119)
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("gold", delta=20),)

    def test_max_hp_delta(self):
        before = _snap(player_max_hp=80, player_hp=80)
        after = _snap(player_max_hp=87, player_hp=87)
        changes = diff_snapshots(before, after)
        assert changes == (
            CharacterChange("max_hp", delta=7),
            CharacterChange("hp", delta=7),
        )

    def test_no_changes_returns_empty(self):
        snap = _snap()
        assert diff_snapshots(snap, snap) == ()


class TestDiffSnapshotsDeck:
    def test_card_added(self):
        before = _snap(deck=("Strike",))
        after = _snap(deck=("Strike", "Iron Wave"))
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("card_added", value="Iron Wave"),)

    def test_card_removed_with_duplicates(self):
        before = _snap(deck=("Strike", "Strike", "Defend"))
        after = _snap(deck=("Strike", "Defend"))
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("card_removed", value="Strike"),)

    def test_card_upgraded_collapsed(self):
        before = _snap(deck=("Strike", "Defend"))
        after = _snap(deck=("Strike+", "Defend"))
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("card_upgraded", value="Strike"),)


class TestDiffSnapshotsPotionsAndRelics:
    def test_potion_added(self):
        before = _snap(potions=())
        after = _snap(potions=("Fire Potion",))
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("potion_added", value="Fire Potion"),)

    def test_multiple_potions_added(self):
        before = _snap(potions=())
        after = _snap(potions=("Fire Potion", "Block Potion"))
        changes = diff_snapshots(before, after)
        assert set(changes) == {
            CharacterChange("potion_added", value="Fire Potion"),
            CharacterChange("potion_added", value="Block Potion"),
        }

    def test_potion_removed(self):
        before = _snap(potions=("Fire Potion", "Block Potion"))
        after = _snap(potions=("Block Potion",))
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("potion_removed", value="Fire Potion"),)

    def test_relic_added(self):
        before = _snap(relics=("BurningBlood",))
        after = _snap(relics=("BurningBlood", "Vajra"))
        changes = diff_snapshots(before, after)
        assert changes == (CharacterChange("relic_added", value="Vajra"),)


class TestCharacterSnapshotHelpers:
    def test_snapshot_from_character(self):
        ch = Character.ironclad()
        snap = snapshot_from_character(ch)
        assert snap.player_hp == ch.player_hp
        assert snap.gold == ch.gold
        assert snap.deck == tuple(ch.deck)

    def test_finish_room(self):
        ch = Character.ironclad()
        before = snapshot_from_character(ch)
        ch.gold += 20
        ch.add_card("Iron Wave")
        record = finish_room(before, ch, floor=5, room_type="monster")
        assert isinstance(record, RoomRecord)
        assert record.floor == 5
        assert record.room_type == "monster"
        assert CharacterChange("gold", delta=20) in record.changes
        assert CharacterChange("card_added", value="Iron Wave") in record.changes
