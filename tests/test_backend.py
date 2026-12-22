"""Unit and integration tests for backend sync, raw-digest fast-path, HTTP/1.1, and startup."""

from __future__ import annotations

import gzip
import http.client
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as editor_app  # noqa: E402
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
        if addr == self.world_addr + mb.OFF_MAIN_SYNC_START:
            return bytes(self._wraw[:size])
        if addr == self.heroes_base:
            return bytes(self._hblock[:size])
        if addr == 0x40000000:
            return bytes(self._tblock[:size])
        if addr == 0x41000000:
            return self._town_name[:size]
        return b"\x00" * size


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
        with tempfile.TemporaryDirectory() as tmp:
            fake_game = os.path.join(tmp, "MyHotA")
            os.makedirs(os.path.join(fake_game, "Data"))
            Path(os.path.join(fake_game, "HotA.dat")).write_bytes(b"")
            self.assertTrue(game_data.is_valid_game_dir(fake_game))
            self.assertEqual(game_data.detect_game_dir(fake_game), os.path.normpath(fake_game))

            fake_assets = os.path.join(tmp, "assets")
            os.makedirs(fake_assets)
            self.assertFalse(editor_app._assets_cache_ready(fake_assets, version=4))
            Path(os.path.join(fake_assets, ".v4.ready")).write_text("v4\n", encoding="utf-8")
            for cat in editor_app.ASSET_CATEGORIES:
                Path(os.path.join(fake_assets, f"{cat}.webp")).write_bytes(b"RIFF")
            self.assertTrue(editor_app._assets_cache_ready(fake_assets, version=4))


if __name__ == "__main__":
    unittest.main()
