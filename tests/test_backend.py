"""Unit and integration tests for backend sync, raw-digest fast-path, HTTP/1.1, and startup."""

from __future__ import annotations

import gzip
import http.client
import io
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as editor_app  # noqa: E402
import game_assets  # noqa: E402
import game_data  # noqa: E402
import memory_bridge as mb  # noqa: E402


class FakeMemoryBridge(mb.HotABridge):
    def __init__(self) -> None:
        super().__init__()
        self.handle = 1
        self.pid = 4242
        self.world_addr = 0x10000000
        self.heroes_base = 0x20000000
        self.hero_count = 156
        self.session_tiles_ptr = 0x30000000
        self.connect_calls = 0
        self.read_calls = 0
        self.alive = True
        self._active_player = 0

        wraw = bytearray(mb.MAIN_SYNC_SLICE_SIZE)
        fn_off = mb.OFF_MAIN_MAP_FILENAME - mb.OFF_MAIN_SYNC_START
        wraw[fn_off : fn_off + 13] = b"test_map.h3m\x00"
        mi_off = mb.OFF_MAIN_MAP_ITEMS - mb.OFF_MAIN_SYNC_START
        struct.pack_into("<IIB", wraw, mi_off, self.session_tiles_ptr, 72, 0)
        p_off = mb.OFF_MAIN_PLAYERS - mb.OFF_MAIN_SYNC_START
        wraw[p_off + mb.OFF_PLAYER_OWNER] = 0
        wraw[p_off + mb.OFF_PLAYER_NUM_HEROES] = 1
        wraw[p_off + mb.OFF_PLAYER_IS_HUMAN] = 1
        struct.pack_into("<7i", wraw, p_off + mb.OFF_PLAYER_RESOURCES, 20, 10, 20, 10, 10, 10, 25000)
        tv_off = mb.OFF_MAIN_TOWNS_VEC - mb.OFF_MAIN_SYNC_START
        struct.pack_into("<III", wraw, tv_off, 0x40000000, 0x40000000 + mb.TOWN_SIZE, 0x40000000 + mb.TOWN_SIZE)
        self._wraw = wraw

        hblock = bytearray(self.hero_count * mb.HERO_SIZE)
        for i in range(self.hero_count):
            base = i * mb.HERO_SIZE
            struct.pack_into("<i", hblock, base + mb.OFF_ID, i)
            struct.pack_into("<b", hblock, base + mb.OFF_OWNER, 0 if i < 2 else -1)
            name_b = f"Hero{i}".encode("cp1251")
            hblock[base + mb.OFF_NAME : base + mb.OFF_NAME + len(name_b)] = name_b
            struct.pack_into(
                "<38i", hblock, base + mb.OFF_BODY_ARTIFACTS, *([-1] * (mb.BODY_SLOT_COUNT * 2))
            )
            if i < 2:
                struct.pack_into("<hhhb", hblock, base + mb.OFF_X, 10 + i, 12, 0, 1)
                struct.pack_into("<iih", hblock, base + mb.OFF_MOVEMENT, 1900, 15000 + i * 1000, 10 + i)
                struct.pack_into("<4b", hblock, base + mb.OFF_PRIMARY_SKILLS, 5 + i, 4, 3, 2)
                struct.pack_into("<7i", hblock, base + mb.OFF_ARMY_TYPES, 13, -1, -1, -1, -1, -1, -1)
                struct.pack_into("<7i", hblock, base + mb.OFF_ARMY_COUNTS, 5, 0, 0, 0, 0, 0, 0)
        self._hblock = hblock

        tblock = bytearray(mb.TOWN_SIZE)
        tblock[mb.OFF_TOWN_OWNER] = 0
        tblock[mb.OFF_TOWN_TYPE] = 0
        tblock[mb.OFF_TOWN_X] = 5
        tblock[mb.OFF_TOWN_Y] = 6
        struct.pack_into("<ii", tblock, mb.OFF_TOWN_GARRISON_HERO, -1, -1)
        struct.pack_into("<Ii", tblock, mb.OFF_TOWN_NAME_PTR, 0x41000000, 6)
        struct.pack_into("<7i", tblock, mb.OFF_TOWN_GUARDS_TYPES, -1, -1, -1, -1, -1, -1, -1)
        struct.pack_into("<QQQ", tblock, mb.OFF_TOWN_BUILT, (1 << 10), (1 << 10), (1 << 44) - 1)
        self._tblock = tblock
        self._town_name = b"Steadw"

    def connect(self) -> tuple[bool, str]:
        self.connect_calls += 1
        if not self.alive:
            return False, "Игра не запущена"
        return True, "Connected"

    def get_active_player(self) -> int:
        self.read_calls += 1
        return self._active_player

    def verify_session(self) -> bool:
        return self.alive

    def _read_u32(self, addr: int) -> int:
        self.read_calls += 1
        if not self.alive:
            raise RuntimeError("dead")
        if addr == mb.ADDR_GAME_MGR:
            return self.world_addr
        return 0

    def _read_bytes(self, addr: int, size: int) -> bytes:
        self.read_calls += 1
        if not self.alive:
            raise RuntimeError("dead")
        w_start = self.world_addr + mb.OFF_MAIN_SYNC_START
        if w_start <= addr and addr + size <= w_start + len(self._wraw):
            off = addr - w_start
            return bytes(self._wraw[off : off + size])
        if self.heroes_base <= addr and addr + size <= self.heroes_base + len(self._hblock):
            off = addr - self.heroes_base
            return bytes(self._hblock[off : off + size])
        if 0x40000000 <= addr and addr + size <= 0x40000000 + len(self._tblock):
            off = addr - 0x40000000
            return bytes(self._tblock[off : off + size])
        if addr == 0x41000000:
            return self._town_name[:size]
        return b"\x00" * size

    def _write_bytes(self, addr: int, data: bytes) -> None:
        if not self.alive:
            raise RuntimeError("dead")
        if self.heroes_base <= addr and addr + len(data) <= self.heroes_base + len(self._hblock):
            off = addr - self.heroes_base
            self._hblock[off : off + len(data)] = data
            return
        w_start = self.world_addr + mb.OFF_MAIN_SYNC_START
        if w_start <= addr and addr + len(data) <= w_start + len(self._wraw):
            off = addr - w_start
            self._wraw[off : off + len(data)] = data
            return
        if 0x40000000 <= addr and addr + len(data) <= 0x40000000 + len(self._tblock):
            off = addr - 0x40000000
            self._tblock[off : off + len(data)] = data
            return
        raise RuntimeError(f"Unexpected write at 0x{addr:08X}")


def _make_backend(bridge: FakeMemoryBridge) -> editor_app.EditorBackend:
    return editor_app.EditorBackend(
        bridge=bridge,
        creatures=[],
        skills=[],
        spells=[],
        artifacts=[],
        town_buildings={},
    )


class TestSyncAndProtocol(unittest.TestCase):
    def test_raw_digest_sync_fast_path_and_invalidation(self) -> None:
        bridge = FakeMemoryBridge()
        backend = _make_backend(bridge)
        backend.session_key = (
            bridge.pid,
            bridge.world_addr,
            bridge.heroes_base,
            bridge.session_tiles_ptr,
            "test_map.h3m",
        )

        r1 = backend.sync_state()
        self.assertTrue(r1["connected"])
        self.assertFalse(r1.get("unchanged"))
        rev1 = r1["rev"]

        r2 = backend.sync_state(since_rev=rev1)
        self.assertTrue(r2["unchanged"])
        self.assertEqual(r2["rev"], rev1)

        # Mutate gold in raw memory -> must detect change
        p_off = mb.OFF_MAIN_PLAYERS - mb.OFF_MAIN_SYNC_START
        struct.pack_into("<i", bridge._wraw, p_off + mb.OFF_PLAYER_RESOURCES + 6 * 4, 99999)
        r3 = backend.sync_state(since_rev=rev1)
        self.assertFalse(r3.get("unchanged"))
        self.assertNotEqual(r3["rev"], rev1)
        self.assertEqual(r3["players"][0]["resources"][6], 99999)

        # Mutate town name in-place -> must detect change
        rev3 = r3["rev"]
        bridge._town_name = b"Castle"
        r4 = backend.sync_state(since_rev=rev3)
        self.assertFalse(r4.get("unchanged"))
        self.assertEqual(r4["towns_detail"][0]["name"], "Castle")

    def test_http_keep_alive_gzip_etag_and_security(self) -> None:
        bridge = FakeMemoryBridge()
        backend = _make_backend(bridge)
        server, _ = editor_app.create_server(backend=backend, port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.connect()
            sock = conn.sock

            # Gzip honored + Keep-Alive + 304 ETag
            conn.request("GET", "/styles.css", headers={"Accept-Encoding": "gzip"})
            resp = conn.getresponse()
            raw = resp.read()
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.getheader("Content-Encoding"), "gzip")
            self.assertIn("Accept-Encoding", resp.getheader("Vary") or "")
            self.assertGreater(len(gzip.decompress(raw)), len(raw))
            self.assertIs(conn.sock, sock)
            etag = resp.getheader("ETag")

            conn.request("GET", "/styles.css", headers={"Accept-Encoding": "gzip", "If-None-Match": etag})
            r304 = conn.getresponse()
            r304.read()
            self.assertEqual(r304.status, 304)
            self.assertIs(conn.sock, sock)

            # gzip;q=0 must NOT be gzipped
            conn.request("GET", "/styles.css", headers={"Accept-Encoding": "gzip;q=0"})
            r_plain = conn.getresponse()
            r_plain.read()
            self.assertEqual(r_plain.status, 200)
            self.assertIsNone(r_plain.getheader("Content-Encoding"))

            # Unknown POST drains body and keeps connection alive
            conn.request("POST", "/api/does_not_exist", body=b'{"a":1}', headers={"Content-Length": "7"})
            r404 = conn.getresponse()
            r404.read()
            self.assertEqual(r404.status, 404)
            self.assertIs(conn.sock, sock)

            conn.request("POST", "/api/ping", body=b"", headers={"Content-Length": "0"})
            r_ping = conn.getresponse()
            self.assertTrue(json.loads(r_ping.read())["ok"])
            self.assertIs(conn.sock, sock)

            # Path traversal rejected
            for bad in ("/assets/../app.py", "/assets/heroes/0.png", "/../app.py"):
                conn.request("GET", bad)
                rb = conn.getresponse()
                rb.read()
                self.assertEqual(rb.status, 404, bad)

            # Query string on /assets/*.webp?v=... + ETag/304 + allowlist
            with tempfile.TemporaryDirectory() as tmp_assets:
                Path(os.path.join(tmp_assets, "heroes.webp")).write_bytes(b"RIFFtestwebp")
                with mock.patch("backend.ASSETS_DIR", tmp_assets):
                    conn.request("GET", f"/assets/heroes.webp?v={editor_app.EXPECTED_ASSETS_VERSION}")
                    ra = conn.getresponse()
                    ra_body = ra.read()
                    asset_sock = conn.sock
                    self.assertEqual(ra.status, 200)
                    self.assertEqual(ra_body, b"RIFFtestwebp")
                    self.assertEqual(ra.getheader("Content-Type"), "image/webp")
                    self.assertIn("immutable", ra.getheader("Cache-Control") or "")
                    a_etag = ra.getheader("ETag")
                    conn.request(
                        "GET",
                        f"/assets/heroes.webp?v={editor_app.EXPECTED_ASSETS_VERSION}",
                        headers={"If-None-Match": a_etag},
                    )
                    ra304 = conn.getresponse()
                    ra304.read()
                    self.assertEqual(ra304.status, 304)
                    self.assertIs(conn.sock, asset_sock)

                    conn.request("GET", f"/assets/unknown.webp?v={editor_app.EXPECTED_ASSETS_VERSION}")
                    ru = conn.getresponse()
                    ru.read()
                    self.assertEqual(ru.status, 404)
            conn.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_startup_prewarm_and_preferred_port(self) -> None:
        bridge = FakeMemoryBridge()
        backend = _make_backend(bridge)

        # Single-use prewarm
        thread = backend.start_startup_prewarm()
        thread.join(timeout=2.0)
        self.assertIsNotNone(backend._prewarm_result)
        before = bridge.connect_calls
        r1 = backend.refresh(consume_prewarm=True)
        self.assertTrue(r1["connected"])
        self.assertEqual(bridge.connect_calls, before)

        r2 = backend.refresh(consume_prewarm=True)
        self.assertTrue(r2["connected"])
        self.assertEqual(bridge.connect_calls, before + 1)

        # Preferred port fallback when first port is busy
        s1, _ = editor_app.create_preferred_server(backend=backend, ports=(47851, 47852))
        s2, _ = editor_app.create_preferred_server(backend=backend, ports=(47851, 47852))
        try:
            self.assertEqual(s1.server_address[1], 47851)
            self.assertEqual(s2.server_address[1], 47852)
        finally:
            s1.server_close()
            s2.server_close()

    def test_detect_game_dir_and_assets_ready_check(self) -> None:
        self.assertEqual(editor_app.EXPECTED_ASSETS_VERSION, game_assets.ASSETS_VERSION)
        self.assertEqual(game_assets.ASSETS_VERSION, 6)
        self.assertEqual(game_assets.ATLAS_SPECS["heroes"]["cols"], 16)
        self.assertEqual(game_assets.ATLAS_SPECS["heroes"]["rows"], 14)
        self.assertEqual(game_assets.ATLAS_SPECS["heroes"]["count"], 215)
        self.assertEqual(game_assets.ATLAS_SPECS["artifacts"]["cols"], 16)
        self.assertEqual(game_assets.ATLAS_SPECS["artifacts"]["rows"], 11)
        self.assertEqual(game_assets.ATLAS_SPECS["artifacts"]["count"], 166)

        with tempfile.TemporaryDirectory() as tmp:
            fake_game = os.path.join(tmp, "MyHotA")
            os.makedirs(os.path.join(fake_game, "Data"))
            Path(os.path.join(fake_game, "HotA.dat")).write_bytes(b"")
            self.assertTrue(game_data.is_valid_game_dir(fake_game))
            self.assertEqual(game_data.detect_game_dir(fake_game), os.path.normpath(fake_game))

            fake_assets = os.path.join(tmp, "assets")
            os.makedirs(fake_assets)
            self.assertFalse(editor_app._assets_cache_ready(fake_assets))
            for cat in editor_app.ASSET_CATEGORIES:
                Path(os.path.join(fake_assets, f"{cat}.webp")).write_bytes(b"RIFF")
            # Stale v5 sentinel must NOT satisfy expected v6
            Path(os.path.join(fake_assets, ".v5.ready")).write_text("v5\n", encoding="utf-8")
            self.assertFalse(editor_app._assets_cache_ready(fake_assets))
            Path(os.path.join(fake_assets, f".v{editor_app.EXPECTED_ASSETS_VERSION}.ready")).write_text(
                f"v{editor_app.EXPECTED_ASSETS_VERSION}\n", encoding="utf-8"
            )
            self.assertTrue(editor_app._assets_cache_ready(fake_assets))

    @unittest.skipIf(game_assets.Image is None, "Pillow not installed")
    def test_game_assets_animated_gif_corrupt_cache_and_cleanup(self) -> None:
        PILImage = game_assets.Image
        # Build a 2-frame animated GIF: frame 0 is pure red, frame 1 is pure blue
        f0 = PILImage.new("RGBA", (20, 20), (255, 0, 0, 255))
        f1 = PILImage.new("RGBA", (20, 20), (0, 0, 255, 255))
        gif_buf = io.BytesIO()
        f0.save(gif_buf, format="GIF", save_all=True, append_images=[f1], duration=100, loop=0)
        gif_bytes = gif_buf.getvalue()

        # _fit_rgba_cell must seek to frame 0 even if caller left image on frame 1
        with PILImage.open(io.BytesIO(gif_bytes)) as anim:
            anim.seek(1)
            fitted = game_assets._fit_rgba_cell(anim, 44, 44, exact_stretch=False)
            self.assertEqual(fitted.size, (44, 44))
            px = fitted.getpixel((22, 22))
            self.assertGreater(px[0], 200)
            self.assertLess(px[2], 50)

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "hota_artifacts"
            cache_dir.mkdir(parents=True)

            # Corrupt cache file is unlinked and recovered via download
            corrupt_path = cache_dir / "146.png"
            corrupt_path.write_bytes(b"not a valid png")

            # Valid oversized cached PNG is resized/fitted cleanly offline
            ok_buf = PILImage.new("RGBA", (88, 88), (0, 255, 0, 255))
            ok_buf.save(cache_dir / "147.png", format="PNG")

            # Offline fallback: unlinks corrupt 146.png, keeps valid 147.png fitted to 44x44
            offline_res = game_assets._load_wiki_cached_images(
                cache_dir,
                {146: "File:A.gif", 147: "File:B.gif"},
                44,
                44,
                allow_download=False,
            )
            self.assertNotIn(146, offline_res)
            self.assertFalse(corrupt_path.exists())
            self.assertIn(147, offline_res)
            self.assertEqual(offline_res[147].size, (44, 44))

            # Online download writes atomically (no leftover .tmp files) and extracts frame 0
            corrupt_path.write_bytes(b"corrupt again")
            with (
                mock.patch.object(game_assets, "_fetch_wiki_file_urls", return_value={146: "https://example.test/146.gif"}),
                mock.patch.object(game_assets, "_download_single_image", return_value=(146, gif_bytes)),
            ):
                online_res = game_assets._load_wiki_cached_images(
                    cache_dir,
                    {146: "File:A.gif", 147: "File:B.gif"},
                    44,
                    44,
                    allow_download=True,
                )
            self.assertIn(146, online_res)
            self.assertTrue(corrupt_path.is_file())
            self.assertEqual(list(cache_dir.glob("*.tmp")), [])
            px = online_res[146].getpixel((22, 22))
            self.assertGreater(px[0], 200)
            self.assertLess(px[2], 50)

            # _cleanup_legacy_asset_subdirs preserves hota_heroes/ and hota_artifacts/
            fake_root = Path(tmp) / "assets_cache"
            (fake_root / "heroes").mkdir(parents=True)
            (fake_root / "hota_heroes").mkdir(parents=True)
            (fake_root / "hota_artifacts").mkdir(parents=True)
            (fake_root / "hota_heroes" / "156.png").write_bytes(b"keep")
            (fake_root / "hota_artifacts" / "146.png").write_bytes(b"keep")
            (fake_root / "heroes.png").write_bytes(b"legacy")
            (fake_root / ".v5.ready").write_text("v5\n", encoding="utf-8")
            (fake_root / ".v6.ready").write_text("v6\n", encoding="utf-8")
            with mock.patch.object(game_assets, "ASSETS_DIR", fake_root):
                game_assets._cleanup_legacy_asset_subdirs()
            self.assertFalse((fake_root / "heroes").exists())
            self.assertFalse((fake_root / "heroes.png").exists())
            self.assertFalse((fake_root / ".v5.ready").exists())
            self.assertTrue((fake_root / ".v6.ready").is_file())
            self.assertTrue((fake_root / "hota_heroes" / "156.png").is_file())
            self.assertTrue((fake_root / "hota_artifacts" / "146.png").is_file())


class TestSpellsAndArtifactTransfer(unittest.TestCase):
    @staticmethod
    def _make_rich_backend(bridge: FakeMemoryBridge) -> editor_app.EditorBackend:
        spells = [
            game_data.Spell(id=0, name="Призыв лодки", level=1, schools=["water"], is_adventure=True),
            game_data.Spell(id=1, name="Затопить лодку", level=2, schools=["water"], is_adventure=True),
            game_data.Spell(id=6, name="Полёт", level=5, schools=["air"], is_adventure=True),
            game_data.Spell(id=9, name="Городской портал", level=4, schools=["earth"], is_adventure=True),
            game_data.Spell(id=16, name="Стрела магии", level=1, schools=["all"], is_adventure=False),
            game_data.Spell(id=21, name="Огненный шар", level=3, schools=["fire"], is_adventure=False),
            game_data.Spell(id=27, name="Ускорение", level=1, schools=["air"], is_adventure=False),
        ]
        artifacts = [
            game_data.Artifact(id=0, name="Книга заклинаний", slot_label="Книга", allowed_slots=[17], is_scroll=False),
            game_data.Artifact(id=1, name="Свиток с заклинанием", slot_label="Разное", allowed_slots=[9, 10, 11, 12, 18], is_scroll=True),
            game_data.Artifact(id=3, name="Катапульта", slot_label="Катапульта", allowed_slots=[16], is_scroll=False),
            game_data.Artifact(id=4, name="Баллиста", slot_label="Баллиста", allowed_slots=[13], is_scroll=False),
            game_data.Artifact(id=7, name="Меч кентавра", slot_label="Правая рука", allowed_slots=[3], is_scroll=False),
            game_data.Artifact(id=13, name="Шлем белого единорога", slot_label="Голова", allowed_slots=[0], is_scroll=False),
            game_data.Artifact(id=37, name="Кольцо жизни", slot_label="Кольцо", allowed_slots=[6, 7], is_scroll=False),
            game_data.Artifact(id=129, name="Доспех Проклятого", slot_label="Торс", allowed_slots=[5], is_scroll=False),
        ]
        backend = editor_app.EditorBackend(
            bridge=bridge,
            creatures=[],
            skills=[],
            spells=spells,
            artifacts=artifacts,
            town_buildings={},
        )
        backend.session_key = bridge.get_session_signature()
        return backend

    def test_spells_batch_add_and_remove(self) -> None:
        bridge = FakeMemoryBridge()
        backend = self._make_rich_backend(bridge)

        # Hero 0 already knows spell 16, and has spell 21 granted by an artifact (avail=1, learned=0)
        h0_base = 0
        bridge._hblock[h0_base + mb.OFF_LEARNED_SPELLS + 16] = 1
        bridge._hblock[h0_base + mb.OFF_AVAILABLE_SPELLS + 16] = 1
        bridge._hblock[h0_base + mb.OFF_AVAILABLE_SPELLS + 21] = 1

        # batch_add merges, deduplicates, and auto-equips spellbook
        r1 = backend.set_spells({"hero_index": 0, "action": "batch_add", "spell_ids": [6, 9, 6, 16]})
        self.assertTrue(r1["ok"])
        self.assertIn("+2", r1["message"])
        h0 = r1["hero"]
        self.assertTrue(h0["has_spellbook"])
        self.assertEqual(sorted(h0["learned_spells"]), [6, 9, 16])
        self.assertEqual(sorted(h0["available_spells"]), [6, 9, 16, 21])

        # Re-adding already learned spells with spellbook present
        r2 = backend.set_spells({"hero_index": 0, "action": "batch_add", "spell_ids": [6, 16]})
        self.assertEqual(r2["message"], "Все выбранные заклинания уже изучены.")

        # Removing spellbook, then re-adding already learned spells grants spellbook
        bridge.set_spellbook(0, False)
        r3 = backend.set_spells({"hero_index": 0, "action": "batch_add", "spell_ids": [6]})
        self.assertTrue(r3["hero"]["has_spellbook"])
        self.assertIn("Книга заклинаний выдана", r3["message"])

        # Bad spell_ids validation
        for bad_payload in (
            {"hero_index": 0, "action": "batch_add", "spell_ids": []},
            {"hero_index": 0, "action": "batch_add", "spell_ids": "6"},
            {"hero_index": 0, "action": "batch_add", "spell_ids": [-1]},
            {"hero_index": 0, "action": "batch_add", "spell_ids": [70]},
            {"hero_index": 0, "action": "batch_add", "spell_ids": [2]},
            {"hero_index": 0, "action": "batch_add", "spell_ids": [True]},
            {"hero_index": 0, "action": "batch_remove", "spell_ids": [False]},
            {"hero_index": 0, "action": "batch_remove", "spell_ids": []},
            {"hero_index": 0, "action": "batch_remove", "spell_ids": [99]},
        ):
            with self.assertRaises(ValueError):
                backend.set_spells(bad_payload)

        # batch_remove preserves other learned spells and artifact-granted available_spells (21)
        r4 = backend.set_spells({"hero_index": 0, "action": "batch_remove", "spell_ids": [6, 21, 27]})
        self.assertTrue(r4["ok"])
        self.assertIn("1", r4["message"])
        h0 = r4["hero"]
        self.assertEqual(sorted(h0["learned_spells"]), [9, 16])
        self.assertEqual(sorted(h0["available_spells"]), [9, 16, 21])

        # batch_remove with nothing learned among selected
        r5 = backend.set_spells({"hero_index": 0, "action": "batch_remove", "spell_ids": [0, 27]})
        self.assertEqual(r5["message"], "Среди выбранных нет изученных заклинаний.")

        # revert restores initial hero spell state (only learned=[16], avail=[16, 21], no book)
        rev = backend.revert_hero({"hero_index": 0})
        self.assertFalse(rev["hero"]["has_spellbook"])
        self.assertEqual(rev["hero"]["learned_spells"], [16])
        self.assertEqual(sorted(rev["hero"]["available_spells"]), [16, 21])

    def test_artifact_transfer_single_bulk_and_guards(self) -> None:
        bridge = FakeMemoryBridge()
        backend = self._make_rich_backend(bridge)

        # Equip Hero 0: sword (7) in slot 3, spellbook (0) in slot 17, catapult (3) in slot 16,
        # ballista (4) in slot 13, helmet (13) in slot 0
        bridge.set_body_artifact(0, 3, 7, -1)
        bridge.set_body_artifact(0, 17, 0, -1)
        bridge.set_body_artifact(0, 16, 3, -1)
        bridge.set_body_artifact(0, 13, 4, -1)
        bridge.set_body_artifact(0, 0, 13, -1)
        # Put scroll (1, spell 9) and ring (37) into Hero 0 backpack
        bridge.add_backpack_artifact(0, 1, 9)
        bridge.add_backpack_artifact(0, 37, -1)

        # 1. body -> body auto
        res1 = backend.transfer_artifact(
            {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 3, "target_mode": "auto"}
        )
        self.assertTrue(res1["ok"])
        self.assertEqual(res1["destination"], "body")
        self.assertEqual(res1["target_slot"], 3)
        self.assertEqual(res1["from_hero"]["body_artifacts"][3]["id"], -1)
        self.assertEqual(res1["to_hero"]["body_artifacts"][3]["id"], 7)

        # 2. body -> backpack auto fallback (occupy dst slot 0 first)
        bridge.set_body_artifact(1, 0, 13, -1)
        res2 = backend.transfer_artifact(
            {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 0, "target_mode": "auto"}
        )
        self.assertEqual(res2["destination"], "backpack")
        self.assertIsNone(res2["target_slot"])
        self.assertEqual(res2["from_hero"]["body_artifacts"][0]["id"], -1)
        self.assertEqual(res2["to_hero"]["backpack"][0]["id"], 13)

        # 3. backpack -> body with scroll subtype preserved
        res3 = backend.transfer_artifact(
            {
                "from_hero_index": 0,
                "to_hero_index": 1,
                "source_type": "backpack",
                "source_index": 0,
                "target_mode": "equip",
                "expected_artifact_id": 1,
                "expected_subtype": 9,
            }
        )
        self.assertEqual(res3["destination"], "body")
        self.assertEqual(res3["target_slot"], 9)
        self.assertEqual(res3["to_hero"]["body_artifacts"][9]["id"], 1)
        self.assertEqual(res3["to_hero"]["body_artifacts"][9]["subtype"], 9)

        # 4. body -> explicit backpack (ring from Hero 0 backpack moved to Hero 0 body, then explicit backpack)
        bridge.set_body_artifact(0, 6, 37, -1)
        res4 = backend.transfer_artifact(
            {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 6, "target_mode": "backpack"}
        )
        self.assertEqual(res4["destination"], "backpack")
        self.assertEqual(res4["from_hero"]["body_artifacts"][6]["id"], -1)
        self.assertEqual(res4["to_hero"]["backpack"][-1]["id"], 37)

        # 5. War machine guardrails: backpack forbidden, auto to free slot ok, auto to occupied fails
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 13, "target_mode": "backpack"}
            )
        res_wm = backend.transfer_artifact(
            {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 13, "target_mode": "auto"}
        )
        self.assertEqual(res_wm["destination"], "body")
        self.assertEqual(res_wm["target_slot"], 13)
        bridge.set_body_artifact(0, 13, 4, -1)
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 13, "target_mode": "auto"}
            )

        # 6. Non-transferable / empty / same-hero / stale / locked guardrails
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 0, "source_type": "body", "source_index": 3}
            )
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 1}
            )
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 17}
            )
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 16}
            )
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {
                    "from_hero_index": 0,
                    "to_hero_index": 1,
                    "source_type": "body",
                    "source_index": 13,
                    "expected_artifact_id": 999,
                }
            )

        # Locked slot on source
        bridge._hblock[0 + mb.OFF_LOCKED_SLOTS + 1] = 1  # lock slot 1
        h0_ser = backend._serialize_hero(bridge.get_hero(0), 0)
        self.assertTrue(h0_ser["has_locked_slots"])
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 1}
            )

        # Combo artifact equipped while slots are locked -> rejected
        bridge.set_body_artifact(0, 5, 129, -1)
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 5}
            )
        bridge.set_body_artifact(0, 5, -1, -1)
        bridge._hblock[0 + mb.OFF_LOCKED_SLOTS + 1] = 0

        # LOCKED_ARTIFACT_ID (145) in another slot also counts as locked for has_locked_slots & combo guard
        struct.pack_into("<ii", bridge._hblock, 0 + mb.OFF_BODY_ARTIFACTS + 1 * 8, mb.LOCKED_ARTIFACT_ID, -1)
        struct.pack_into("<ii", bridge._hblock, 0 + mb.OFF_BODY_ARTIFACTS + 5 * 8, 129, -1)
        h0_ser_145 = backend._serialize_hero(bridge.get_hero(0), 0)
        self.assertTrue(h0_ser_145["has_locked_slots"])
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "body", "source_index": 5}
            )
        struct.pack_into("<ii", bridge._hblock, 0 + mb.OFF_BODY_ARTIFACTS + 1 * 8, -1, -1)
        bridge.set_body_artifact(0, 5, -1, -1)

        # Combo artifact from backpack: equip rejected, auto -> backpack forced
        bridge.add_backpack_artifact(0, 129, -1)
        combo_bp_idx = len(bridge.get_hero(0).backpack_artifacts) - 1
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {
                    "from_hero_index": 0,
                    "to_hero_index": 1,
                    "source_type": "backpack",
                    "source_index": combo_bp_idx,
                    "target_mode": "equip",
                }
            )
        res_combo = backend.transfer_artifact(
            {
                "from_hero_index": 0,
                "to_hero_index": 1,
                "source_type": "backpack",
                "source_index": combo_bp_idx,
                "target_mode": "auto",
            }
        )
        self.assertEqual(res_combo["destination"], "backpack")
        self.assertIsNone(res_combo["target_slot"])
        self.assertEqual(res_combo["to_hero"]["backpack"][-1]["id"], 129)

        # 7. backpack_all: insufficient space leaves both unchanged
        bridge.add_backpack_artifact(0, 7, -1)
        bridge.add_backpack_artifact(0, 1, 16)
        src_bp_before = list(bridge.get_hero(0).backpack_artifacts)
        dst_bp_before = list(bridge.get_hero(1).backpack_artifacts)
        # Fill dst backpack to 63/64 so 3 items cannot fit
        while len(bridge.get_hero(1).backpack_artifacts) < mb.BACKPACK_CAPACITY - 1:
            bridge.add_backpack_artifact(1, 37, -1)
        with self.assertRaises(ValueError) as ctx:
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "backpack_all"}
            )
        self.assertIn("1", str(ctx.exception))
        self.assertIn(str(len(src_bp_before)), str(ctx.exception))
        self.assertEqual(bridge.get_hero(0).backpack_artifacts, src_bp_before)

        # Reset dst backpack to original state, then backpack_all succeeds atomically
        dst_addr = bridge.heroes_base + mb.HERO_SIZE + mb.OFF_BACKPACK_ARTIFACTS
        bridge._write_bytes(dst_addr, mb.HotABridge._pack_backpack_buffer(dst_bp_before))

        # Rollback test on source-clear failure for backpack_all
        orig_write = bridge._write_bytes
        write_counter = {"n": 0}

        def _fail_second_write(addr: int, data: bytes) -> None:
            write_counter["n"] += 1
            if write_counter["n"] == 2:
                raise RuntimeError("injected write failure")
            orig_write(addr, data)

        bridge._write_bytes = _fail_second_write  # type: ignore[method-assign]
        try:
            with self.assertRaises(RuntimeError):
                backend.transfer_artifact(
                    {"from_hero_index": 0, "to_hero_index": 1, "source_type": "backpack_all"}
                )
        finally:
            bridge._write_bytes = orig_write  # type: ignore[method-assign]
        self.assertEqual(bridge.get_hero(0).backpack_artifacts, src_bp_before)
        self.assertEqual(bridge.get_hero(1).backpack_artifacts, dst_bp_before)

        res_all = backend.transfer_artifact(
            {"from_hero_index": 0, "to_hero_index": 1, "source_type": "backpack_all"}
        )
        self.assertEqual(res_all["transferred_count"], len(src_bp_before))
        self.assertEqual(res_all["destination"], "backpack")
        self.assertEqual(res_all["from_hero"]["backpack"], [])
        self.assertEqual(
            [(it["id"], it["subtype"]) for it in res_all["to_hero"]["backpack"]],
            dst_bp_before + src_bp_before,
        )

        # Empty backpack_all rejected
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "backpack_all"}
            )

        # backpack_all rejects war machine in backpack
        bridge.add_backpack_artifact(0, 4, -1)
        with self.assertRaises(ValueError) as wm_ctx:
            backend.transfer_artifact(
                {"from_hero_index": 0, "to_hero_index": 1, "source_type": "backpack_all"}
            )
        self.assertIn("боевые машины", str(wm_ctx.exception).lower())
        bridge.remove_backpack_artifact(0, 0)

        # 8. HTTP route POST /api/artifact/transfer
        server, _ = editor_app.create_server(backend=backend, port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            payload = json.dumps(
                {
                    "from_hero_index": 1,
                    "to_hero_index": 0,
                    "source_type": "body",
                    "source_index": 3,
                    "target_mode": "auto",
                }
            ).encode("utf-8")
            conn.request(
                "POST",
                "/api/artifact/transfer",
                body=payload,
                headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
            )
            resp = conn.getresponse()
            data = json.loads(resp.read())
            self.assertEqual(resp.status, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(data["destination"], "body")
            self.assertEqual(data["target_slot"], 3)
            self.assertEqual(data["to_hero"]["body_artifacts"][3]["id"], 7)
            conn.close()
        finally:
            server.shutdown()
            server.server_close()

        # 9. revert_hero restores BOTH heroes to their pre-transfer snapshots
        rev_from = backend.revert_hero({"hero_index": 0})
        rev_to = backend.revert_hero({"hero_index": 1})
        self.assertEqual(rev_from["hero"]["body_artifacts"][3]["id"], 7)
        self.assertEqual(rev_from["hero"]["body_artifacts"][0]["id"], 13)
        self.assertEqual(
            [(it["id"], it["subtype"]) for it in rev_from["hero"]["backpack"]],
            [(1, 9), (37, -1)],
        )
        self.assertEqual(rev_to["hero"]["body_artifacts"][3]["id"], -1)
        self.assertEqual(rev_to["hero"]["body_artifacts"][0]["id"], -1)
        self.assertEqual(rev_to["hero"]["body_artifacts"][9]["id"], -1)
        self.assertEqual(rev_to["hero"]["backpack"], [])

    def test_artifact_transfer_duplicates(self) -> None:
        bridge = FakeMemoryBridge()
        backend = self._make_rich_backend(bridge)

        # Hero 0 equips sword (7) + spellbook (0), knows spell 9 (learned), has spell 21 only in available_spells,
        # holds 2 extra swords (7), 3 rings (37), 1 unique helm (13),
        # 2 identical scrolls (1, 0), 1 scroll of learned spell (1, 9), 1 scroll of unlearned spell (1, 21),
        # and 2 ballistas (4 - war machine skipped)
        bridge.set_body_artifact(0, 3, 7, -1)
        bridge.set_spellbook(0, True)
        bridge.set_spells(0, spell_ids=[9], ensure_spellbook=True)
        bridge._hblock[mb.OFF_AVAILABLE_SPELLS + 21] = 1
        for aid, sub in (
            (7, -1),
            (7, -1),
            (37, -1),
            (37, -1),
            (37, -1),
            (13, -1),
            (1, 0),
            (1, 0),
            (1, 9),
            (1, 21),
            (4, -1),
            (4, -1),
        ):
            bridge.add_backpack_artifact(0, aid, sub)

        # Hero 1 starts with 1 item in backpack
        bridge.add_backpack_artifact(1, 13, -1)

        # Transfer duplicates -> keeps equipped 7 + both 7s go; keeps 1 ring + 2 rings go;
        # keeps unique 13; keeps 1 scroll (1,0) + 1 goes; scroll (1,9) goes (already learned in book!);
        # keeps scroll (1,21) (not learned); skips war machines (4)
        res = backend.transfer_artifact(
            {
                "from_hero_index": 0,
                "to_hero_index": 1,
                "source_type": "backpack_duplicates",
                "target_mode": "backpack",
            }
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["transferred_count"], 6)
        self.assertEqual(res["destination"], "backpack")
        self.assertIn("дубликатов (6)", res["message"])
        # Equipped sword untouched
        self.assertEqual(res["from_hero"]["body_artifacts"][3]["id"], 7)
        self.assertEqual(
            [(it["id"], it["subtype"]) for it in res["from_hero"]["backpack"]],
            [(37, -1), (13, -1), (1, 0), (1, 21), (4, -1), (4, -1)],
        )
        self.assertEqual(
            [(it["id"], it["subtype"]) for it in res["to_hero"]["backpack"]],
            [(13, -1), (7, -1), (7, -1), (37, -1), (37, -1), (1, 0), (1, 9)],
        )

        # No duplicates left -> raises ValueError
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {
                    "from_hero_index": 0,
                    "to_hero_index": 1,
                    "source_type": "backpack_duplicates",
                    "target_mode": "backpack",
                }
            )

        # Without spellbook, learned byte alone does NOT mark scroll as duplicate
        bridge.set_spellbook(0, False)
        bridge.add_backpack_artifact(0, 1, 9)
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {
                    "from_hero_index": 0,
                    "to_hero_index": 1,
                    "source_type": "backpack_duplicates",
                    "target_mode": "backpack",
                }
            )
        bridge.set_spellbook(0, True)

        # Insufficient space check (scroll 1,9 is now a duplicate with spellbook restored)
        while len(bridge.get_hero(1).backpack_artifacts) < mb.BACKPACK_CAPACITY:
            bridge.add_backpack_artifact(1, 37, -1)
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {
                    "from_hero_index": 0,
                    "to_hero_index": 1,
                    "source_type": "backpack_duplicates",
                    "target_mode": "backpack",
                }
            )

        # revert_hero restores both heroes cleanly
        rev0 = backend.revert_hero({"hero_index": 0})
        rev1 = backend.revert_hero({"hero_index": 1})
        self.assertEqual(len(rev0["hero"]["backpack"]), 12)
        self.assertEqual(len(rev1["hero"]["backpack"]), 1)

    def test_scroll_subtype_zero_transfer_and_duplicates(self) -> None:
        bridge = FakeMemoryBridge()
        backend = self._make_rich_backend(bridge)

        # Scroll of Summon Boat (aid=1, subtype=0) must be preserved and matched accurately
        bridge.add_backpack_artifact(0, 1, 0)
        res = backend.transfer_artifact(
            {
                "from_hero_index": 0,
                "to_hero_index": 1,
                "source_type": "backpack",
                "source_index": 0,
                "target_mode": "equip",
                "expected_artifact_id": 1,
                "expected_subtype": 0,
            }
        )
        self.assertEqual(res["destination"], "body")
        self.assertEqual(res["target_slot"], 9)
        self.assertEqual(res["to_hero"]["body_artifacts"][9]["id"], 1)
        self.assertEqual(res["to_hero"]["body_artifacts"][9]["subtype"], 0)
        self.assertIn("Призыв лодки", res["to_hero"]["body_artifacts"][9]["name"])

        # Learned spell 0 without spellbook: scroll (1, 0) is NOT treated as duplicate
        bridge.set_spells(0, spell_ids=[0], ensure_spellbook=False)
        bridge.add_backpack_artifact(0, 1, 0)
        with self.assertRaises(ValueError):
            backend.transfer_artifact(
                {
                    "from_hero_index": 0,
                    "to_hero_index": 1,
                    "source_type": "backpack_duplicates",
                    "target_mode": "backpack",
                }
            )

        # Learned spell 0 WITH spellbook: scroll (1, 0) IS treated as duplicate and transferred
        bridge.set_spellbook(0, True)
        res_dup = backend.transfer_artifact(
            {
                "from_hero_index": 0,
                "to_hero_index": 1,
                "source_type": "backpack_duplicates",
                "target_mode": "backpack",
            }
        )
        self.assertEqual(res_dup["transferred_count"], 1)
        self.assertEqual(res_dup["to_hero"]["backpack"][0]["id"], 1)
        self.assertEqual(res_dup["to_hero"]["backpack"][0]["subtype"], 0)


if __name__ == "__main__":
    unittest.main()
