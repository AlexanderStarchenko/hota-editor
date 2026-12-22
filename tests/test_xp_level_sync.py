"""Unit tests for XP/level synchronization and morale/luck clamping."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import memory_bridge as mb  # noqa: E402
from app import EditorBackend  # noqa: E402


class DummyHeroBridge(mb.HotABridge):
    def __init__(self) -> None:
        super().__init__()
        self.handle = 1
        self.world_addr = 0x200000
        self.heroes_base = 0x300000
        self.hero_count = 1
        self.hero_buf = bytearray(mb.HERO_SIZE)
        struct.pack_into("<b", self.hero_buf, mb.OFF_OWNER, 0)
        self.hero_buf[mb.OFF_NAME : mb.OFF_NAME + 5] = b"Orrin"
        struct.pack_into("<i", self.hero_buf, mb.OFF_EXPERIENCE, 16000)
        struct.pack_into("<h", self.hero_buf, mb.OFF_LEVEL, 10)
        struct.pack_into("<h", self.hero_buf, mb.OFF_SPELL_POINTS, 10)
        struct.pack_into("<i", self.hero_buf, mb.OFF_MOVEMENT, 1500)
        for s in range(7):
            struct.pack_into("<i", self.hero_buf, mb.OFF_ARMY_TYPES + s * 4, -1)

    def verify_session(self) -> bool:
        return True

    def get_active_player(self) -> int:
        return 0

    def _read_bytes(self, addr: int, size: int) -> bytes:
        off = addr - self.heroes_base
        return bytes(self.hero_buf[off : off + size])

    def _write_bytes(self, addr: int, data: bytes) -> None:
        off = addr - self.heroes_base
        self.hero_buf[off : off + len(data)] = data


class TestXpLevelSync(unittest.TestCase):
    def test_xp_table_key_points(self) -> None:
        self.assertEqual(mb.MAX_XP_LEVEL, 75)
        expected = {
            1: 0,
            2: 1000,
            10: 14700,
            12: 20600,
            13: 24320,
            14: 28784,
            15: 34140,
            20: 81961,
            74: 1508362195,
            75: 1810034207,
        }
        for lvl, xp in expected.items():
            self.assertEqual(mb.xp_for_level(lvl), xp)
        self.assertEqual(mb.xp_for_level(0), 0)
        self.assertEqual(mb.xp_for_level(999), 1810034207)

    def test_level_for_xp_boundaries(self) -> None:
        self.assertEqual(mb.level_for_xp(0), 1)
        self.assertEqual(mb.level_for_xp(999), 1)
        self.assertEqual(mb.level_for_xp(1000), 2)
        self.assertEqual(mb.level_for_xp(14699), 9)
        self.assertEqual(mb.level_for_xp(14700), 10)
        self.assertEqual(mb.level_for_xp(34139), 14)
        self.assertEqual(mb.level_for_xp(34140), 15)
        self.assertEqual(mb.level_for_xp(50000), 17)
        self.assertEqual(mb.level_for_xp(2000000000), 75)

    def test_set_hero_stats_sync_modes_and_revert(self) -> None:
        bridge = DummyHeroBridge()
        backend = EditorBackend(
            bridge=bridge,
            creatures=[],
            skills=[],
            spells=[],
            artifacts=[],
            town_buildings={},
        )

        r = backend.set_hero_stats(
            {
                "hero_index": 0,
                "experience": 16000,
                "level": 10,
                "sync_mode": "none",
                "spell_points": 50,
                "movement": 1500,
            }
        )
        self.assertEqual(r["hero"]["experience"], 16000)
        self.assertEqual(r["hero"]["level"], 10)
        self.assertEqual(r["hero"]["spell_points"], 50)

        r = backend.set_hero_stats(
            {
                "hero_index": 0,
                "experience": 16000,
                "level": 15,
                "sync_mode": "from_level",
                "spell_points": 50,
                "movement": 1500,
            }
        )
        self.assertEqual(r["hero"]["level"], 15)
        self.assertEqual(r["hero"]["experience"], 34140)

        r = backend.set_hero_stats(
            {
                "hero_index": 0,
                "experience": 50000,
                "level": 15,
                "sync_mode": "from_experience",
                "spell_points": 50,
                "movement": 1500,
            }
        )
        self.assertEqual(r["hero"]["level"], 17)
        self.assertEqual(r["hero"]["experience"], 50000)

        r = backend.set_hero_stats(
            {
                "hero_index": 0,
                "experience": 81961,
                "level": 20,
                "sync_mode": "none",
                "spell_points": 50,
                "movement": 1500,
                "morale_bonus": -3,
                "luck_bonus": 10,
            }
        )
        self.assertEqual(r["hero"]["morale_bonus"], -3)
        self.assertEqual(r["hero"]["luck_bonus"], 10)

        r = backend.set_hero_stats(
            {
                "hero_index": 0,
                "experience": 81961,
                "level": 20,
                "sync_mode": "none",
                "spell_points": 50,
                "movement": 1500,
                "morale_bonus": 999,
                "luck_bonus": -999,
            }
        )
        self.assertEqual(r["hero"]["morale_bonus"], 127)
        self.assertEqual(r["hero"]["luck_bonus"], -127)

        r = backend.revert_hero({"hero_index": 0})
        self.assertEqual(r["hero"]["level"], 10)
        self.assertEqual(r["hero"]["experience"], 16000)
        self.assertEqual(r["hero"]["morale_bonus"], 0)
        self.assertEqual(r["hero"]["luck_bonus"], 0)


if __name__ == "__main__":
    unittest.main()
