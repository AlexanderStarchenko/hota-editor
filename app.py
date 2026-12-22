"""Локальный сервер и современное окно приложения для редактора героев HotA."""

from __future__ import annotations

import base64
import gzip
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from game_data import (  # noqa: E402
    Artifact,
    Creature,
    SecondarySkill,
    Spell,
    TOWN_NAMES,
    TownBuilding,
    detect_game_dir,
    load_full_catalog,
)
from memory_bridge import (  # noqa: E402
    BODY_SLOT_NAMES,
    GrailInfo,
    HeroData,
    HotABridge,
    LOCKED_ARTIFACT_ID,
    MAX_EXPERIENCE,
    MAX_XP_LEVEL,
    MapSnapshot,
    PLAYER_COLORS,
    PlayerData,
    RESOURCE_NAMES,
    SCROLL_ARTIFACT_ID,
    SPELLBOOK_ARTIFACT_ID,
    SPELLBOOK_SLOT,
    SPELL_SLOT_COUNT,
    TERRAIN_NAMES,
    TownData,
    TownMapMarker,
    compute_locked_body_slots,
    is_body_slot_locked,
    level_for_xp,
    xp_for_level,
)

UI_DIR = os.path.join(APP_DIR, "ui")
_UI_DIR_REAL = os.path.realpath(UI_DIR)
ASSETS_DIR = os.path.join(APP_DIR, "assets_cache")
ASSET_CATEGORIES = frozenset({"heroes", "creatures", "artifacts", "spells", "skills", "resources", "towns"})
EXPECTED_ASSETS_VERSION = 4  # Must match game_assets.ASSETS_VERSION
PREFERRED_PORTS = tuple(range(47831, 47841))
STARTUP_PREWARM_TTL_SECONDS = 3.0
CACHE_PATH = os.path.join(APP_DIR, "creatures_cache.json")
CATALOG_CACHE_PATH = os.path.join(APP_DIR, "catalog_cache.json")
SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
LOG_PATH = os.path.join(APP_DIR, "app.log")


def _setup_logger() -> logging.Logger:
    log = logging.getLogger("hota_editor")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    log.propagate = False
    try:
        handler = RotatingFileHandler(
            LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s.%(msecs)03d [%(levelname)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        log.addHandler(handler)
    except OSError:
        log.addHandler(logging.NullHandler())
    return log


logger = _setup_logger()


def _compact_log_data(data: Any, max_len: int = 360) -> str:
    try:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        text = repr(data)
    if len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text

BROWSER_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}

MAX_JSON_BODY_BYTES = 2 * 1024 * 1024


class EditorBackend:
    """Thread-safe controller wrapping HotABridge and full HotA catalog."""

    def __init__(
        self,
        bridge: HotABridge | None = None,
        creatures: list[Creature] | None = None,
        skills: list[SecondarySkill] | None = None,
        spells: list[Spell] | None = None,
        artifacts: list[Artifact] | None = None,
        town_buildings: dict[int, list[TownBuilding]] | None = None,
    ) -> None:
        self.lock = threading.Lock()
        self.bridge = bridge or HotABridge()
        self.game_dir: str = detect_game_dir(self._load_saved_game_dir())

        if creatures is None or skills is None or spells is None or artifacts is None or town_buildings is None:
            catalog = load_full_catalog(
                self.game_dir,
                cache_path=CATALOG_CACHE_PATH,
                creatures_cache_path=CACHE_PATH,
            )
        else:
            catalog = {}

        self.creatures: list[Creature] = creatures if creatures is not None else catalog.get("creatures", [])
        self.skills: list[SecondarySkill] = skills if skills is not None else catalog.get("skills", [])
        self.spells: list[Spell] = spells if spells is not None else catalog.get("spells", [])
        self.artifacts: list[Artifact] = artifacts if artifacts is not None else catalog.get("artifacts", [])
        self.town_buildings: dict[int, list[TownBuilding]] = (
            town_buildings if town_buildings is not None else catalog.get("town_buildings", {})
        )

        self.creatures_by_id: dict[int, Creature] = {c.id: c for c in self.creatures}
        self.skills_by_id: dict[int, SecondarySkill] = {s.id: s for s in self.skills}
        self.spells_by_id: dict[int, Spell] = {sp.id: sp for sp in self.spells}
        self.artifacts_by_id: dict[int, Artifact] = {a.id: a for a in self.artifacts}
        self._valid_creature_ids: set[int] | None = set(self.creatures_by_id) if self.creatures_by_id else None
        self._valid_artifact_ids: set[int] | None = set(self.artifacts_by_id) if self.artifacts_by_id else None
        self._town_buildings_by_type_id: dict[int, dict[int, TownBuilding]] = {
            ttype: {b.id: b for b in items} for ttype, items in self.town_buildings.items()
        }
        self._town_tier_labels: dict[tuple[int, int, bool], str] = {}
        self._cove_seadog_label: str | None = None
        self._build_town_tier_label_cache()
        self._catalog_payload: dict[str, Any] = {
            "town_buildings": self._serialize_town_buildings(),
            "creatures": self._serialize_creatures(),
            "secondary_skills": self._serialize_skills(),
            "spells": self._serialize_spells(),
            "artifacts": self._serialize_artifacts(),
            "body_slot_names": list(BODY_SLOT_NAMES),
            "resource_names": list(RESOURCE_NAMES),
        }

        self.snapshots: dict[int, HeroData] = {}
        self.player_snapshots: dict[int, PlayerData] = {}
        self.town_snapshots: dict[int, TownData] = {}
        self._last_heroes_by_id: dict[int, HeroData] = {}
        self.session_key: tuple[Any, ...] = ()
        self.last_seen: float = time.monotonic()
        self.closing_since: float | None = None
        self.active_clients: int = 0
        self._client_lock = threading.Lock()
        self._static_cache: dict[str, tuple[int, int, bytes, bytes | None, str]] = {}
        self._static_cache_lock = threading.Lock()
        self._atlas_cache: dict[str, tuple[bytes, str]] = {}
        self._last_sync_raw_digest: bytes | None = None
        self._last_sync_rev: str | None = None
        self._prewarm_result: dict[str, Any] | None = None
        self._prewarm_timestamp: float = 0.0
        self._prewarm_generation: int = 0
        self.stop_event = threading.Event()
        self.theme: str | None = self._load_saved_theme()
        self._last_sync_summary: tuple[int, int] | None = None

    def _build_town_tier_label_cache(self) -> None:
        """Pre-index (town_type, tier 0..6, is_upg) -> localized creature plural/name."""
        by_town_level: dict[tuple[int, int], list[Creature]] = {}
        for c in self.creatures:
            if not c.is_war_machine and c.town >= 0 and 1 <= c.level <= 7:
                by_town_level.setdefault((c.town, c.level), []).append(c)

        for (town_type, target_lvl), candidates in by_town_level.items():
            candidates.sort(key=lambda c: c.id)
            tier = target_lvl - 1
            base_cr = candidates[0]
            upg_cr = candidates[1] if len(candidates) > 1 else candidates[0]
            self._town_tier_labels[(town_type, tier, False)] = base_cr.plural or base_cr.name
            self._town_tier_labels[(town_type, tier, True)] = upg_cr.plural or upg_cr.name

        # Cove tier 3 has 3 variants: 157 Pirate (base), 158 Corsair (upg), 151 Sea Dog (upg + bit 21)
        if 157 in self.creatures_by_id:
            c157 = self.creatures_by_id[157]
            self._town_tier_labels[(9, 2, False)] = c157.plural or c157.name
        if 158 in self.creatures_by_id:
            c158 = self.creatures_by_id[158]
            self._town_tier_labels[(9, 2, True)] = c158.plural or c158.name
        if 151 in self.creatures_by_id:
            c151 = self.creatures_by_id[151]
            self._cove_seadog_label = c151.plural or c151.name

    def get_static_asset(self, file_path: str) -> tuple[bytes, bytes | None, str] | None:
        """Return (raw_bytes, gzip_bytes_or_none, etag) using mtime_ns+size RAM cache."""
        try:
            st = os.stat(file_path)
        except OSError:
            with self._static_cache_lock:
                self._static_cache.pop(file_path, None)
            return None
        if not stat.S_ISREG(st.st_mode):
            with self._static_cache_lock:
                self._static_cache.pop(file_path, None)
            return None
        mtime_ns = st.st_mtime_ns
        size = st.st_size
        with self._static_cache_lock:
            cached = self._static_cache.get(file_path)
            if cached is not None and cached[0] == mtime_ns and cached[1] == size:
                return cached[2], cached[3], cached[4]
        try:
            with open(file_path, "rb") as f:
                raw = f.read()
        except OSError:
            return None
        ext = os.path.splitext(file_path)[1].lower()
        gz: bytes | None = None
        if ext in (".css", ".js", ".svg") and len(raw) >= 1024:
            gz = gzip.compress(raw, compresslevel=1)
        etag = f'W/"{mtime_ns:x}-{size:x}"'
        with self._static_cache_lock:
            self._static_cache[file_path] = (mtime_ns, size, raw, gz, etag)
        return raw, gz, etag

    def get_atlas_asset(self, category: str) -> tuple[bytes, str] | None:
        """Return immutable (webp_bytes, etag) for a sprite atlas with zero repeat stat() calls."""
        if category not in ASSET_CATEGORIES:
            return None
        with self._static_cache_lock:
            cached = self._atlas_cache.get(category)
            if cached is not None:
                return cached
        file_path = os.path.join(ASSETS_DIR, f"{category}.webp")
        try:
            st = os.stat(file_path)
            if not stat.S_ISREG(st.st_mode):
                return None
            with open(file_path, "rb") as f:
                raw = f.read()
        except OSError:
            return None
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        with self._static_cache_lock:
            self._atlas_cache[category] = (raw, etag)
        return raw, etag

    def _clear_prewarm_locked(self) -> None:
        self._prewarm_result = None
        self._prewarm_timestamp = 0.0
        self._prewarm_generation += 1

    def invalidate_sync_cache(self) -> None:
        self._last_sync_raw_digest = None
        self._last_sync_rev = None
        self._clear_prewarm_locked()

    @staticmethod
    def _load_saved_game_dir() -> str | None:
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            game_dir = data.get("game_dir")
            return game_dir.strip() if isinstance(game_dir, str) and game_dir.strip() else None
        except (OSError, ValueError, TypeError, AttributeError):
            return None

    @staticmethod
    def _load_saved_theme() -> str | None:
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            theme = data.get("theme")
            return theme if theme in ("light", "dark") else None
        except (OSError, ValueError, TypeError, AttributeError):
            return None

    def set_theme(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw = payload.get("theme")
        if raw not in ("light", "dark", None):
            raise ValueError("Некорректная тема оформления.")
        with self.lock:
            self.theme = raw
            data: dict[str, Any] = {}
            try:
                with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError):
                pass
            if raw is None:
                data.pop("theme", None)
            else:
                data["theme"] = raw
            tmp_path = f"{SETTINGS_PATH}.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp_path, SETTINGS_PATH)
            except OSError as exc:
                try:
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                except OSError:
                    pass
                raise RuntimeError(f"Не удалось сохранить настройки: {exc}") from exc
            return {"ok": True, "theme": self.theme}

    def touch(self) -> None:
        with self._client_lock:
            self.last_seen = time.monotonic()
            self.closing_since = None

    def heartbeat(self) -> None:
        with self._client_lock:
            self.last_seen = time.monotonic()

    def mark_closing(self) -> None:
        with self._client_lock:
            self.closing_since = time.monotonic()

    def client_connected(self) -> None:
        with self._client_lock:
            self.active_clients += 1
            self.last_seen = time.monotonic()
            self.closing_since = None

    def client_disconnected(self) -> None:
        with self._client_lock:
            self.active_clients = max(0, self.active_clients - 1)

    def client_count(self) -> int:
        with self._client_lock:
            return self.active_clients

    def get_lifecycle_snapshot(self) -> tuple[int, float, float | None]:
        with self._client_lock:
            return self.active_clients, self.last_seen, self.closing_since

    def should_log_sync(self, summary: tuple[int, int], full_refresh: bool) -> bool:
        with self._client_lock:
            if full_refresh or summary != self._last_sync_summary:
                self._last_sync_summary = summary
                return True
            return False

    def _clear_snapshots(self) -> None:
        self.snapshots.clear()
        self.player_snapshots.clear()
        self.town_snapshots.clear()
        self._last_heroes_by_id.clear()
        self.session_key = ()
        self._last_sync_raw_digest = None
        self._last_sync_rev = None

    def _serialize_creatures(self) -> list[dict[str, Any]]:
        return [
            {
                "id": c.id,
                "name": c.name,
                "plural": c.plural,
                "town_name": c.town_name,
                "is_war_machine": c.is_war_machine,
            }
            for c in self.creatures
        ]

    def _serialize_skills(self) -> list[dict[str, Any]]:
        return [{"id": s.id, "name": s.name} for s in self.skills]

    def _serialize_spells(self) -> list[dict[str, Any]]:
        return [
            {
                "id": sp.id,
                "name": sp.name,
                "level": sp.level,
                "schools": list(sp.schools),
                "is_adventure": sp.is_adventure,
            }
            for sp in self.spells
        ]

    def _serialize_artifacts(self) -> list[dict[str, Any]]:
        return [
            {
                "id": a.id,
                "name": a.name,
                "slot_label": a.slot_label,
                "allowed_slots": list(a.allowed_slots),
                "is_scroll": a.is_scroll,
            }
            for a in self.artifacts
        ]

    def _format_artifact_name(self, aid: int, subtype: int) -> str:
        if aid < 0:
            return ""
        if aid == 1 and subtype >= 0:
            sp = self.spells_by_id.get(subtype)
            if sp:
                return f"Свиток: {sp.name}"
        art = self.artifacts_by_id.get(aid)
        return art.name if art else f"Артефакт #{aid}"

    def _compute_hero_power(self, hero: HeroData) -> int:
        army_ai = 0
        creatures_get = self.creatures_by_id.get
        for cid, cnt in zip(hero.army_types, hero.army_counts):
            if cid >= 0 and cnt > 0:
                creature = creatures_get(cid)
                ai_val = creature.ai_value if creature and creature.ai_value > 0 else 100
                army_ai += cnt * ai_val

        atk = hero.attack if hero.attack > 0 else 0
        dfn = hero.defense if hero.defense > 0 else 0
        combat_mult = math.sqrt((1.0 + 0.05 * atk) * (1.0 + 0.05 * dfn))
        army_power = army_ai * combat_mult

        pwr = hero.spell_power if hero.spell_power > 0 else 0
        knw = hero.knowledge if hero.knowledge > 0 else 0
        primary_sum = atk + dfn + pwr + knw
        sec_skill_points = sum(lvl for lvl in hero.sec_skill_levels if lvl > 0)
        # Note: slots with aid >= 0 and aid != LOCKED_ARTIFACT_ID are never locked (matches is_body_slot_locked).
        equipped_arts = 0
        for slot_idx, (aid, _sub) in enumerate(hero.body_artifacts):
            if aid >= 0 and aid != 144 and aid != LOCKED_ARTIFACT_ID and slot_idx != SPELLBOOK_SLOT:
                equipped_arts += 1

        hero_intrinsic = (
            (hero.level if hero.level > 1 else 1) * 150.0
            + primary_sum * 120.0
            + sec_skill_points * 80.0
            + equipped_arts * 150.0
        )
        return int(round(army_power + hero_intrinsic))

    def _sort_heroes_with_power(
        self, heroes: list[HeroData], active_player: int
    ) -> tuple[list[HeroData], dict[int, int]]:
        powers = {h.index: self._compute_hero_power(h) for h in heroes}
        sorted_heroes = sorted(
            heroes,
            key=lambda h: (
                0 if h.owner == active_player else 1,
                h.owner,
                -powers[h.index],
                -h.level,
                -h.experience,
                h.name,
                h.index,
            ),
        )
        return sorted_heroes, powers

    def _sort_heroes(self, heroes: list[HeroData], active_player: int) -> list[HeroData]:
        sorted_heroes, _powers = self._sort_heroes_with_power(heroes, active_player)
        return sorted_heroes

    def _serialize_hero(
        self, hero: HeroData, active_player: int, *, power: int | None = None
    ) -> dict[str, Any]:
        owner_name, owner_color = PLAYER_COLORS.get(hero.owner, ("Нейтрал", "#8e98ad"))
        creatures_get = self.creatures_by_id.get
        army: list[dict[str, Any]] = []
        for cid, cnt in zip(hero.army_types, hero.army_counts):
            if cid >= 0 and cnt > 0:
                creature = creatures_get(cid)
                cname = creature.name if creature else f"Существо #{cid}"
                army.append({"id": cid, "name": cname, "count": cnt})
            else:
                army.append({"id": -1, "name": "", "count": 0})

        sec_skills: list[dict[str, Any]] = []
        skills_get = self.skills_by_id.get
        levels = hero.sec_skill_levels
        orders = hero.sec_skill_orders
        max_len = min(len(levels), len(orders))
        for sid in range(max_len):
            lvl = levels[sid]
            if lvl > 0:
                sk = skills_get(sid)
                sec_skills.append(
                    {
                        "id": sid,
                        "name": sk.name if sk else f"Навык #{sid}",
                        "level": lvl,
                        "display_slot": orders[sid] or 99,
                    }
                )
        if len(sec_skills) > 1:
            sec_skills.sort(key=lambda item: (item["display_slot"], item["id"]))

        locked_flags = compute_locked_body_slots(hero.body_artifacts, hero.locked_slots)
        body_arts = hero.body_artifacts
        body_len = len(body_arts)
        fmt_art = self._format_artifact_name
        body_artifacts: list[dict[str, Any]] = []
        for slot_idx, slot_name in enumerate(BODY_SLOT_NAMES):
            aid, sub = body_arts[slot_idx] if slot_idx < body_len else (-1, -1)
            body_artifacts.append(
                {
                    "slot": slot_idx,
                    "slot_name": slot_name,
                    "id": aid,
                    "subtype": sub,
                    "name": fmt_art(aid, sub),
                    "locked": locked_flags[slot_idx],
                }
            )

        backpack = [
            {
                "bp_index": bp_idx,
                "id": aid,
                "subtype": sub,
                "name": fmt_art(aid, sub),
            }
            for bp_idx, (aid, sub) in enumerate(hero.backpack_artifacts)
        ]

        has_spellbook = body_len > SPELLBOOK_SLOT and body_arts[SPELLBOOK_SLOT][0] == SPELLBOOK_ARTIFACT_ID
        learned_spells = [i for i, v in enumerate(hero.learned_spells) if v]
        available_spells = [i for i, v in enumerate(hero.available_spells) if v]

        return {
            "index": hero.index,
            "id": hero.hero_id,
            "name": hero.name,
            "owner": hero.owner,
            "owner_name": owner_name,
            "owner_color": owner_color,
            "is_active_player": hero.owner == active_player,
            "power": self._compute_hero_power(hero) if power is None else power,
            "level": hero.level,
            "x": hero.x,
            "y": hero.y,
            "z": hero.z,
            "experience": hero.experience,
            "spell_points": hero.spell_points,
            "movement": hero.movement,
            "max_movement": hero.max_movement,
            "morale_bonus": hero.morale_bonus,
            "luck_bonus": hero.luck_bonus,
            "attack": hero.attack,
            "defense": hero.defense,
            "spell_power": hero.spell_power,
            "knowledge": hero.knowledge,
            "army": army,
            "sec_skills": sec_skills,
            "has_spellbook": has_spellbook,
            "learned_spells": learned_spells,
            "available_spells": available_spells,
            "body_artifacts": body_artifacts,
            "backpack": backpack,
        }

    def _serialize_player(self, p: PlayerData, active_player: int) -> dict[str, Any]:
        owner_name, owner_color = PLAYER_COLORS.get(p.owner, (f"Игрок {p.owner + 1}", "#8e98ad"))
        return {
            "owner": p.owner,
            "owner_name": owner_name,
            "owner_color": owner_color,
            "is_human": p.is_human,
            "is_active_player": p.owner == active_player,
            "resources": list(p.resources),
        }

    def _serialize_town_buildings(self) -> dict[str, list[dict[str, Any]]]:
        return {
            str(ttype): [
                {
                    "id": b.id,
                    "name": b.name,
                    "category": b.category,
                    "tier": b.tier,
                    "prereqs": list(b.prereqs),
                }
                for b in items
            ]
            for ttype, items in self.town_buildings.items()
        }

    def _town_tier_creature_label(
        self, town_type: int, tier: int, is_upg: bool, built_mask: int = 0
    ) -> str:
        # tier is 0..6 (level 1..7)
        if town_type == 9 and tier == 2 and is_upg and (built_mask & (1 << 21)) and self._cove_seadog_label:
            return self._cove_seadog_label
        label = self._town_tier_labels.get((town_type, tier, is_upg))
        if label is not None:
            return label
        return f"Уровень {tier + 1}"

    def _serialize_town_detail(
        self, town: TownData, active_player: int, heroes_by_id: dict[int, HeroData]
    ) -> dict[str, Any]:
        owner_name, owner_color = PLAYER_COLORS.get(town.owner, ("Нейтрал", "#8e98ad"))
        type_name = TOWN_NAMES.get(town.town_type, "Город")
        display_name = town.name or type_name

        army: list[dict[str, Any]] = []
        for cid, cnt in zip(town.army_types, town.army_counts):
            if cid >= 0 and cnt > 0:
                cr = self.creatures_by_id.get(cid)
                army.append({"id": cid, "name": cr.name if cr else f"Существо #{cid}", "count": cnt})
            else:
                army.append({"id": -1, "name": "", "count": 0})

        recruits: list[dict[str, Any]] = []
        for tier in range(7):
            is_upg = bool(town.built2 & (1 << (37 + tier)))
            is_base = bool(town.built2 & (1 << (30 + tier)))
            count = town.recruits_upg[tier] if is_upg else town.recruits_base[tier]
            if not is_upg and not is_base and town.recruits_upg[tier] > 0:
                count = town.recruits_upg[tier]
            recruits.append(
                {
                    "tier": tier,
                    "label": self._town_tier_creature_label(town.town_type, tier, is_upg, town.built2),
                    "count": max(0, int(count)),
                    "built": is_base or is_upg,
                    "upgraded": is_upg,
                }
            )

        built_ids = [b for b in range(44) if (town.built2 & (1 << b))]
        buildable_ids = [b for b in range(44) if (town.buildable_mask & (1 << b))]

        def _brief_hero(hid: int) -> dict[str, Any] | None:
            if hid < 0:
                return None
            h = heroes_by_id.get(hid)
            if not h:
                return {"id": hid, "index": None, "name": f"Герой #{hid}", "level": 0, "owner": -1}
            return {
                "id": h.hero_id,
                "index": h.index,
                "name": h.name,
                "level": h.level,
                "owner": h.owner,
                "army_count": sum(1 for cid, cnt in zip(h.army_types, h.army_counts) if cid >= 0 and cnt > 0),
            }

        return {
            "index": town.index,
            "number": town.number,
            "owner": town.owner,
            "owner_name": owner_name,
            "owner_color": owner_color,
            "is_active_player": town.owner == active_player,
            "type": town.town_type,
            "type_name": type_name,
            "name": display_name,
            "x": town.x,
            "y": town.y,
            "z": town.z,
            "built_this_turn": town.built_this_turn,
            "mana_vortex_available": town.mana_vortex_available,
            "mage_level": town.mage_level,
            "garrison_hero": _brief_hero(town.garrison_hero_id),
            "visiting_hero": _brief_hero(town.visiting_hero_id),
            "army": army,
            "recruits": recruits,
            "built_ids": built_ids,
            "buildable_ids": buildable_ids,
        }

    def _sort_towns(self, towns: list[TownData], active_player: int) -> list[TownData]:
        return sorted(
            towns,
            key=lambda t: (
                0 if t.owner == active_player else (2 if t.owner < 0 else 1),
                t.owner if t.owner >= 0 else 99,
                t.name or TOWN_NAMES.get(t.town_type, ""),
                t.index,
            ),
        )

    def _capture_town_snapshot(self, town: TownData) -> None:
        if town.index not in self.town_snapshots:
            self.town_snapshots[town.index] = town.clone()

    def _serialize_towns_detail(
        self, towns: list[TownData], active_player: int, heroes_by_id: dict[int, HeroData]
    ) -> list[dict[str, Any]]:
        sorted_towns = self._sort_towns(towns, active_player)
        for t in sorted_towns:
            self._capture_town_snapshot(t)
        return [self._serialize_town_detail(t, active_player, heroes_by_id) for t in sorted_towns]

    def _load_towns_detail(self, active_player: int, heroes: list[HeroData]) -> list[dict[str, Any]]:
        if not hasattr(self.bridge, "get_towns"):
            return []
        try:
            towns = self.bridge.get_towns()
        except RuntimeError:
            return []
        heroes_by_id = {h.hero_id: h for h in heroes}
        return self._serialize_towns_detail(towns, active_player, heroes_by_id)

    def _get_active_heroes_unsorted(self, active_player: int) -> list[HeroData]:
        if isinstance(self.bridge, HotABridge) and type(self.bridge).get_active_heroes is HotABridge.get_active_heroes:
            return self.bridge.get_active_heroes(active_player=active_player, sort_heroes=False)
        return self.bridge.get_active_heroes()

    def _resolve_town_heroes(self, town: TownData) -> dict[int, HeroData]:
        heroes_by_id = self._last_heroes_by_id
        for hid in (town.garrison_hero_id, town.visiting_hero_id):
            if hid >= 0 and hid not in heroes_by_id:
                try:
                    h = self.bridge.get_hero(hid)
                except RuntimeError:
                    h = None
                if h is not None and h.hero_id == hid:
                    heroes_by_id[hid] = h
        return heroes_by_id

    def _town_response(
        self, town_index: int, message: str = "", *, include_all: bool = False
    ) -> dict[str, Any]:
        self.invalidate_sync_cache()
        active_player = self.bridge.get_active_player()
        if not include_all:
            updated = self.bridge.get_town(town_index)
            town_dict: dict[str, Any] | None = None
            if updated is not None:
                self._capture_town_snapshot(updated)
                heroes_by_id = self._resolve_town_heroes(updated)
                town_dict = self._serialize_town_detail(updated, active_player, heroes_by_id)
            res: dict[str, Any] = {
                "ok": True,
                "town": town_dict,
            }
            if message:
                res["message"] = message
            return res

        heroes, powers = self._sort_heroes_with_power(
            self._get_active_heroes_unsorted(active_player), active_player
        )
        heroes_by_id = {h.hero_id: h for h in heroes}
        self._last_heroes_by_id = heroes_by_id

        towns_raw = self.bridge.get_towns() if hasattr(self.bridge, "get_towns") else []
        towns_detail = self._serialize_towns_detail(towns_raw, active_player, heroes_by_id)
        updated_dict = next((t for t in towns_detail if t["index"] == town_index), None)
        if updated_dict is None:
            updated = self.bridge.get_town(town_index)
            if updated is not None:
                updated_dict = self._serialize_town_detail(updated, active_player, heroes_by_id)

        res = {
            "ok": True,
            "town": updated_dict,
            "towns_detail": towns_detail,
            "heroes": [self._serialize_hero(h, active_player, power=powers[h.index]) for h in heroes],
        }
        if message:
            res["message"] = message
        return res

    def _serialize_towns(self, towns_list: list[TownMapMarker]) -> list[dict[str, Any]]:
        towns: list[dict[str, Any]] = []
        for t in towns_list:
            owner_name, owner_color = PLAYER_COLORS.get(t.owner, ("Нейтрал", "#8e98ad"))
            towns.append(
                {
                    "owner": t.owner,
                    "owner_name": owner_name,
                    "owner_color": owner_color,
                    "type": t.town_type,
                    "type_name": TOWN_NAMES.get(t.town_type, "Город"),
                    "x": t.x,
                    "y": t.y,
                    "z": t.z,
                }
            )
        return towns

    def _serialize_grail(self, grail: GrailInfo) -> dict[str, Any]:
        return {
            "has_grail": grail.has_grail,
            "x": grail.x,
            "y": grail.y,
            "z": grail.z,
            "land": grail.land,
            "land_name": grail.land_name,
        }

    def _serialize_map(self, snap: MapSnapshot) -> dict[str, Any]:
        return {
            "map_size": snap.map_size,
            "has_underground": snap.has_underground,
            "grail": self._serialize_grail(snap.grail),
            "layers": [base64.b64encode(layer).decode("ascii") for layer in snap.layers],
            "towns": self._serialize_towns(snap.towns),
            "terrain_names": {str(k): v for k, v in TERRAIN_NAMES.items()},
        }

    def _capture_snapshot(self, hero: HeroData) -> None:
        if hero.index not in self.snapshots:
            self.snapshots[hero.index] = hero.clone()

    def _capture_player_snapshot(self, player: PlayerData) -> None:
        if player.owner not in self.player_snapshots:
            self.player_snapshots[player.owner] = player.clone()

    def _ensure_live_session(self) -> None:
        cls = type(self.bridge)
        if (
            isinstance(self.bridge, HotABridge)
            and cls.verify_session is HotABridge.verify_session
            and cls.get_session_signature is HotABridge.get_session_signature
        ):
            if not self.bridge.verify_session_and_signature(self.session_key):
                self._clear_snapshots()
                raise RuntimeError("Партия изменилась или игра закрыта. Нажмите «Обновить».")
            return

        if not self.bridge.verify_session():
            self._clear_snapshots()
            raise RuntimeError("Партия изменилась или игра закрыта. Нажмите «Обновить».")
        if self.session_key and self.bridge.get_session_signature() != self.session_key:
            self._clear_snapshots()
            raise RuntimeError("Партия изменилась или игра закрыта. Нажмите «Обновить».")

    def _hero_response(self, hero_index: int, message: str = "") -> dict[str, Any]:
        self.invalidate_sync_cache()
        updated = self.bridge.get_hero(hero_index)
        if updated is not None:
            self._last_heroes_by_id[updated.hero_id] = updated
        active_player = self.bridge.get_active_player()
        res: dict[str, Any] = {
            "ok": True,
            "hero": self._serialize_hero(updated, active_player) if updated else None,
        }
        if message:
            res["message"] = message
        return res

    def _refresh_locked(self) -> dict[str, Any]:
        self._last_sync_raw_digest = None
        self._last_sync_rev = None
        ok, msg = self.bridge.connect()
        if not ok:
            self._clear_snapshots()
            level = "warn" if "партия" in msg.lower() or "не запущена" in msg.lower() else "err"
            return {
                "ok": True,
                "connected": False,
                "level": level,
                "message": msg,
                "active_player": -1,
                "heroes": [],
                "players": [],
                "map": None,
                "towns_detail": [],
                **self._catalog_payload,
            }

        new_key = self.bridge.get_session_signature()
        if new_key != self.session_key:
            self.snapshots.clear()
            self.player_snapshots.clear()
            self.town_snapshots.clear()
            self._last_heroes_by_id.clear()
            self.session_key = new_key

        active_player = self.bridge.get_active_player()
        heroes, powers = self._sort_heroes_with_power(
            self._get_active_heroes_unsorted(active_player), active_player
        )
        heroes_by_id: dict[int, HeroData] = {}
        for h in heroes:
            self._capture_snapshot(h)
            heroes_by_id[h.hero_id] = h
        self._last_heroes_by_id = heroes_by_id

        active_owners = {h.owner for h in heroes}
        players = self.bridge.get_players(active_hero_owners=active_owners)
        for p in players:
            self._capture_player_snapshot(p)

        # Read towns ONCE and reuse both for MapSnapshot markers and towns_detail
        towns_raw: list[TownData] = []
        if hasattr(self.bridge, "get_towns"):
            try:
                towns_raw = self.bridge.get_towns()
            except RuntimeError:
                towns_raw = []

        map_data: dict[str, Any] | None = None
        try:
            cls = type(self.bridge)
            if isinstance(self.bridge, HotABridge) and cls.get_map_snapshot is HotABridge.get_map_snapshot:
                markers = HotABridge.town_markers_from_towns(towns_raw)
                map_data = self._serialize_map(self.bridge.get_map_snapshot(towns=markers))
            else:
                map_data = self._serialize_map(self.bridge.get_map_snapshot())
        except RuntimeError:
            map_data = None

        towns_detail = self._serialize_towns_detail(towns_raw, active_player, heroes_by_id)

        return {
            "ok": True,
            "connected": True,
            "level": "ok",
            "message": msg,
            "active_player": active_player,
            "heroes": [self._serialize_hero(h, active_player, power=powers[h.index]) for h in heroes],
            "players": [self._serialize_player(p, active_player) for p in players],
            "map": map_data,
            "towns_detail": towns_detail,
            **self._catalog_payload,
        }

    def start_startup_prewarm(self) -> threading.Thread:
        """Warm initial refresh snapshot in a background thread while the browser opens."""
        with self.lock:
            gen = self._prewarm_generation

        def _worker() -> None:
            try:
                with self.lock:
                    if self.stop_event.is_set() or self._prewarm_generation != gen:
                        return
                    res = self._refresh_locked()
                    if not self.stop_event.is_set() and self._prewarm_generation == gen:
                        self._prewarm_result = res
                        self._prewarm_timestamp = time.monotonic()
            except Exception:
                logger.exception("[PREWARM] Background startup refresh failed")

        thread = threading.Thread(target=_worker, name="startup-prewarm", daemon=True)
        thread.start()
        return thread

    def refresh(self, *, consume_prewarm: bool = False) -> dict[str, Any]:
        with self.lock:
            prewarmed = self._prewarm_result
            prewarm_ts = self._prewarm_timestamp
            self._clear_prewarm_locked()
            if (
                consume_prewarm
                and prewarmed is not None
                and (time.monotonic() - prewarm_ts) <= STARTUP_PREWARM_TTL_SECONDS
            ):
                return prewarmed
            return self._refresh_locked()

    def sync_state(self, *, since_rev: str | None = None) -> dict[str, Any]:
        with self.lock:
            if not self.session_key:
                res = self._refresh_locked()
                res["full_refresh"] = True
                return res

            cls = type(self.bridge)
            custom_verify = not (
                isinstance(self.bridge, HotABridge) and cls.verify_session is HotABridge.verify_session
            )
            if custom_verify and not self.bridge.verify_session():
                res = self._refresh_locked()
                res["full_refresh"] = True
                return res

            can_fast_sync = (
                isinstance(self.bridge, HotABridge)
                and cls.get_session_signature is HotABridge.get_session_signature
                and cls.get_active_heroes is HotABridge.get_active_heroes
                and cls.get_players is HotABridge.get_players
                and cls.get_map_dynamic_state is HotABridge.get_map_dynamic_state
                and cls.get_towns is HotABridge.get_towns
            )

            if can_fast_sync:
                prev_digest = (
                    self._last_sync_raw_digest
                    if (since_rev and self._last_sync_rev and since_rev == self._last_sync_rev)
                    else None
                )
                try:
                    snap = self.bridge.read_sync_snapshot(
                        self.session_key,
                        verify_world_and_heroes=not custom_verify,
                        prev_raw_digest=prev_digest,
                    )
                except RuntimeError:
                    snap = None
                if snap is None:
                    res = self._refresh_locked()
                    res["full_refresh"] = True
                    return res

                if snap.get("unchanged"):
                    return {
                        "ok": True,
                        "connected": True,
                        "full_refresh": False,
                        "unchanged": True,
                        "rev": self._last_sync_rev,
                    }

                raw_digest = snap.get("raw_digest")
                rev: str | None = None
                if isinstance(raw_digest, bytes):
                    self._last_sync_raw_digest = raw_digest
                    rev = raw_digest.hex()
                    self._last_sync_rev = rev

                active_player = int(snap["active_player"])
                heroes, powers = self._sort_heroes_with_power(snap["heroes"], active_player)
                heroes_by_id: dict[int, HeroData] = {}
                for h in heroes:
                    self._capture_snapshot(h)
                    heroes_by_id[h.hero_id] = h
                self._last_heroes_by_id = heroes_by_id

                players = snap["players"]
                for p in players:
                    self._capture_player_snapshot(p)

                towns_raw: list[TownData] = snap["towns"]
                grail_data = self._serialize_grail(snap["grail"])
                towns_data = self._serialize_towns(HotABridge.town_markers_from_towns(towns_raw))
                towns_detail = self._serialize_towns_detail(towns_raw, active_player, heroes_by_id)

                out: dict[str, Any] = {
                    "ok": True,
                    "connected": True,
                    "full_refresh": False,
                    "active_player": active_player,
                    "heroes": [self._serialize_hero(h, active_player, power=powers[h.index]) for h in heroes],
                    "players": [self._serialize_player(p, active_player) for p in players],
                    "grail": grail_data,
                    "towns": towns_data,
                    "towns_detail": towns_detail,
                }
                if rev is not None:
                    out["rev"] = rev
                return out

            # Fallback path for custom/duck-typed mocks (still reads towns ONCE when possible)
            if not custom_verify and not self.bridge.verify_session():
                res = self._refresh_locked()
                res["full_refresh"] = True
                return res

            new_key = self.bridge.get_session_signature()
            if new_key != self.session_key:
                res = self._refresh_locked()
                res["full_refresh"] = True
                return res

            try:
                active_player = self.bridge.get_active_player()
                heroes, powers = self._sort_heroes_with_power(
                    self._get_active_heroes_unsorted(active_player), active_player
                )
                heroes_by_id = {}
                for h in heroes:
                    self._capture_snapshot(h)
                    heroes_by_id[h.hero_id] = h
                self._last_heroes_by_id = heroes_by_id

                active_owners = {h.owner for h in heroes}
                players = self.bridge.get_players(active_hero_owners=active_owners)
                for p in players:
                    self._capture_player_snapshot(p)

                grail_data = None
                towns_data = None
                towns_detail: list[dict[str, Any]] = []
                use_unified_towns = (
                    isinstance(self.bridge, HotABridge)
                    and cls.get_map_dynamic_state is HotABridge.get_map_dynamic_state
                )
                if use_unified_towns:
                    towns_raw = []
                    try:
                        towns_raw = self.bridge.get_towns()
                    except RuntimeError:
                        towns_raw = []
                    try:
                        grail = self.bridge.get_grail_info()
                        grail_data = self._serialize_grail(grail)
                        towns_data = self._serialize_towns(HotABridge.town_markers_from_towns(towns_raw))
                    except RuntimeError:
                        grail_data = None
                        towns_data = None
                    towns_detail = self._serialize_towns_detail(towns_raw, active_player, heroes_by_id)
                else:
                    try:
                        grail, town_markers = self.bridge.get_map_dynamic_state()
                        grail_data = self._serialize_grail(grail)
                        towns_data = self._serialize_towns(town_markers)
                    except RuntimeError:
                        grail_data = None
                        towns_data = None
                    towns_detail = self._load_towns_detail(active_player, heroes)
            except RuntimeError:
                res = self._refresh_locked()
                res["full_refresh"] = True
                return res

            return {
                "ok": True,
                "connected": True,
                "full_refresh": False,
                "active_player": active_player,
                "heroes": [self._serialize_hero(h, active_player, power=powers[h.index]) for h in heroes],
                "players": [self._serialize_player(p, active_player) for p in players],
                "grail": grail_data,
                "towns": towns_data,
                "towns_detail": towns_detail,
            }

    def _ensure_hero_snapshot(self, hero_index: int) -> None:
        if hero_index not in self.snapshots:
            current = self.bridge.get_hero(hero_index)
            if current is None:
                raise RuntimeError("Герой не найден в памяти.")
            self._capture_snapshot(current)

    def _ensure_player_snapshot(self, owner: int) -> None:
        if owner not in self.player_snapshots:
            current = self.bridge.get_player(owner)
            if current is None:
                raise RuntimeError("Игрок не найден в памяти.")
            self._capture_player_snapshot(current)

    def _ensure_town_snapshot(self, town_index: int) -> None:
        if town_index not in self.town_snapshots:
            town = self.bridge.get_town(town_index)
            if town is None:
                raise RuntimeError("Город не найден в памяти.")
            self._capture_town_snapshot(town)

    def set_skills(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            atk = max(0, min(127, int(payload["attack"])))
            dfn = max(0, min(127, int(payload["defense"])))
            pwr = max(0, min(127, int(payload["spell_power"])))
            knw = max(0, min(127, int(payload["knowledge"])))

            self._ensure_hero_snapshot(hero_index)
            self.bridge.set_primary_skills(hero_index, atk, dfn, pwr, knw)
            return self._hero_response(hero_index)

    def set_hero_stats(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            current = self.bridge.get_hero(hero_index)
            if current is None:
                raise RuntimeError("Герой не найден в памяти.")
            self._capture_snapshot(current)

            sync_mode = str(payload.get("sync_mode", "")).strip()
            experience = int(payload.get("experience", current.experience))
            level = int(payload.get("level", current.level))

            if sync_mode == "from_level":
                level = max(1, min(MAX_XP_LEVEL, level))
                experience = xp_for_level(level)
            elif sync_mode == "from_experience":
                experience = max(0, min(MAX_EXPERIENCE, experience))
                level = level_for_xp(experience)
            elif sync_mode == "none":
                experience = current.experience
                level = current.level
            else:
                if level != current.level and experience == current.experience:
                    level = max(1, min(MAX_XP_LEVEL, level))
                    experience = xp_for_level(level)
                elif experience != current.experience:
                    experience = max(0, min(MAX_EXPERIENCE, experience))
                    level = level_for_xp(experience)

            spell_points = int(payload.get("spell_points", current.spell_points))
            movement = int(payload.get("movement", current.movement))
            max_movement = payload.get("max_movement")
            if max_movement is not None:
                max_movement = int(max_movement)
            morale_bonus = payload.get("morale_bonus")
            if morale_bonus is not None:
                morale_bonus = int(morale_bonus)
            luck_bonus = payload.get("luck_bonus")
            if luck_bonus is not None:
                luck_bonus = int(luck_bonus)

            self.bridge.set_hero_stats(
                hero_index,
                experience=experience,
                level=level,
                spell_points=spell_points,
                movement=movement,
                max_movement=max_movement,
                morale_bonus=morale_bonus,
                luck_bonus=luck_bonus,
            )
            return self._hero_response(hero_index, "Параметры героя обновлены.")

    def set_slot(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            slot = int(payload["slot"])
            creature_id = int(payload["creature_id"])
            count = int(payload["count"])

            self._ensure_hero_snapshot(hero_index)

            self.bridge.set_army_slot(
                hero_index,
                slot,
                creature_id,
                count,
                valid_ids=self._valid_creature_ids,
                prevent_empty_army=True,
            )
            if creature_id < 0 or count <= 0:
                msg = f"Слот {slot + 1} очищен."
            else:
                effective_count = min(count, 2_000_000_000)
                creature = self.creatures_by_id.get(creature_id)
                cname = creature.name if creature else f"Существо #{creature_id}"
                msg = f"Слот {slot + 1}: {cname} — {effective_count} шт."

            return self._hero_response(hero_index, msg)

    def set_sec_skill(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            skill_id = int(payload["skill_id"])
            level = int(payload["level"])
            if self.skills_by_id and skill_id not in self.skills_by_id:
                raise ValueError(f"Неизвестный вторичный навык #{skill_id}.")

            self._ensure_hero_snapshot(hero_index)

            self.bridge.set_secondary_skill(hero_index, skill_id, level)
            sk = self.skills_by_id.get(skill_id)
            sname = sk.name if sk else f"Навык #{skill_id}"
            lvl_names = {0: "удалён", 1: "Базовый", 2: "Продвинутый", 3: "Экспертный"}
            msg = f"{sname}: {lvl_names.get(level, level)}"
            return self._hero_response(hero_index, msg)

    def set_spells(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            action = str(payload.get("action", "toggle"))

            current: HeroData | None = None
            if action == "set_adventure" or hero_index not in self.snapshots:
                current = self.bridge.get_hero(hero_index)
                if current is None:
                    raise RuntimeError("Герой не найден в памяти.")
                self._capture_snapshot(current)

            if action == "spellbook":
                enabled = bool(payload.get("enabled", True))
                self.bridge.set_spellbook(hero_index, enabled)
                msg = "Книга заклинаний выдана." if enabled else "Книга заклинаний снята."
            elif action == "toggle":
                sid = int(payload["spell_id"])
                enabled = bool(payload["enabled"])
                self.bridge.set_spells(hero_index, toggle=(sid, enabled), ensure_spellbook=True)
                sp = self.spells_by_id.get(sid)
                sname = sp.name if sp else f"Заклинание #{sid}"
                msg = f"{sname}: {'добавлено' if enabled else 'убрано'}"
            elif action == "set_all":
                all_ids = [sp.id for sp in self.spells] if self.spells else list(range(70))
                self.bridge.set_spells(hero_index, spell_ids=all_ids, ensure_spellbook=True)
                msg = f"Изучены все заклинания ({len(all_ids)})."
            elif action == "set_adventure":
                assert current is not None
                adv_ids = [sp.id for sp in self.spells if sp.is_adventure] if self.spells else list(range(10))
                merged = sorted(set(adv_ids) | {i for i, v in enumerate(current.learned_spells) if v})
                self.bridge.set_spells(hero_index, spell_ids=merged, ensure_spellbook=True)
                msg = "Добавлены все походные заклинания."
            elif action == "clear":
                self.bridge.set_spells(hero_index, spell_ids=[], ensure_spellbook=False)
                msg = "Книга заклинаний очищена."
            else:
                raise ValueError(f"Неизвестное действие со заклинаниями: {action}")

            return self._hero_response(hero_index, msg)

    def equip_artifact(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            slot = int(payload["slot"])
            artifact_id = int(payload["artifact_id"])
            subtype = int(payload.get("subtype", -1))

            self._ensure_hero_snapshot(hero_index)

            allowed_slots: list[int] | None = None
            is_scroll = artifact_id == SCROLL_ARTIFACT_ID
            if artifact_id >= 0 and artifact_id in self.artifacts_by_id:
                art = self.artifacts_by_id[artifact_id]
                is_scroll = is_scroll or art.is_scroll
                allowed_slots = list(art.allowed_slots)
            if artifact_id >= 0 and is_scroll and not (0 <= subtype < SPELL_SLOT_COUNT):
                raise ValueError("Свиток без выбранного заклинания нельзя надеть из общего списка.")

            self.bridge.set_body_artifact(
                hero_index,
                slot,
                artifact_id,
                subtype,
                valid_ids=self._valid_artifact_ids,
                allowed_slots=allowed_slots,
            )
            slot_name = BODY_SLOT_NAMES[slot] if 0 <= slot < len(BODY_SLOT_NAMES) else f"Слот {slot + 1}"
            if artifact_id < 0:
                msg = f"{slot_name}: слот освобождён."
            else:
                msg = f"{slot_name}: {self._format_artifact_name(artifact_id, subtype)}"
            return self._hero_response(hero_index, msg)

    def add_backpack_artifact(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            artifact_id = int(payload["artifact_id"])
            subtype = int(payload.get("subtype", -1))

            is_scroll = artifact_id == SCROLL_ARTIFACT_ID or (
                artifact_id in self.artifacts_by_id and self.artifacts_by_id[artifact_id].is_scroll
            )
            if is_scroll and not (0 <= subtype < SPELL_SLOT_COUNT):
                raise ValueError("Свиток без выбранного заклинания нельзя добавить из общего списка.")

            self._ensure_hero_snapshot(hero_index)

            self.bridge.add_backpack_artifact(
                hero_index, artifact_id, subtype, valid_ids=self._valid_artifact_ids
            )
            return self._hero_response(
                hero_index, f"В рюкзак добавлен: {self._format_artifact_name(artifact_id, subtype)}"
            )

    def remove_backpack_artifact(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            bp_index = int(payload["bp_index"])

            self._ensure_hero_snapshot(hero_index)

            self.bridge.remove_backpack_artifact(hero_index, bp_index)
            return self._hero_response(hero_index, "Артефакт убран из рюкзака.")

    def set_resources(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            owner = int(payload["owner"])
            raw_resources = payload["resources"]
            if not isinstance(raw_resources, list):
                raise ValueError("Ожидается список из 7 значений ресурсов.")
            resources = [int(v) for v in raw_resources]

            self._ensure_player_snapshot(owner)

            self.bridge.set_player_resources(owner, resources)
            self.invalidate_sync_cache()
            updated = self.bridge.get_player(owner)
            active_player = self.bridge.get_active_player()
            return {
                "ok": True,
                "message": "Ресурсы игрока обновлены.",
                "player": self._serialize_player(updated, active_player) if updated else None,
            }

    def _read_town_for_edit(self, town_index: int) -> TownData:
        need_name = town_index not in self.town_snapshots
        if (
            not need_name
            and isinstance(self.bridge, HotABridge)
            and type(self.bridge).get_town is HotABridge.get_town
        ):
            town = self.bridge.get_town(town_index, read_name=False)
        else:
            town = self.bridge.get_town(town_index)
        if town is None:
            raise RuntimeError("Город не найден в памяти.")
        if need_name:
            self._capture_town_snapshot(town)
        return town

    def set_town_building(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            town_index = int(payload["town_index"])
            town = self._read_town_for_edit(town_index)

            mode = str(payload.get("mode", "")).strip()
            bldg_list = self.town_buildings.get(town.town_type, [])
            bldg_by_id = self._town_buildings_by_type_id.get(town.town_type, {})
            mask = town.built2

            if mode in ("all", "all_with_grail"):
                allowed = town.buildable_mask
                shipyard_allowed = bool(allowed & (1 << 6))
                for b in bldg_list:
                    if b.category == "grail" and mode != "all_with_grail":
                        continue
                    # Only build Shipyard (bit 6) if map allows it for this town
                    if b.id == 6 and not shipyard_allowed:
                        continue
                    # Bit 20 is Shipyard w/ boat for non-Factory towns (Factory bit 20 is Mana Generator)
                    if b.id == 20 and town.town_type != 10 and not (allowed & (1 << 20)):
                        continue
                    # Skip buildings that depend on a disallowed Shipyard (e.g. Castle Lighthouse)
                    if 6 in b.prereqs and not shipyard_allowed:
                        continue
                    if allowed == 0 or (allowed & (1 << b.id)) or b.category == "grail":
                        mask |= 1 << b.id
                self.bridge.set_town_buildings_mask(town_index, mask, clear_built_this_turn=True)
                msg = (
                    "Все постройки и Грааль возведены."
                    if mode == "all_with_grail"
                    else "Все доступные постройки возведены."
                )
                return self._town_response(town_index, msg)

            if mode:
                raise ValueError(f"Неизвестный режим постройки: {mode}.")

            building_id = int(payload["building_id"])
            if not (0 <= building_id < 44):
                raise ValueError("Некорректный ID постройки.")
            built = bool(payload["built"])

            if built:
                mask |= 1 << building_id
                # Enable prerequisites recursively
                stack = list(bldg_by_id[building_id].prereqs) if building_id in bldg_by_id else []
                visited: set[int] = set()
                while stack:
                    pid = stack.pop()
                    if pid in visited:
                        continue
                    visited.add(pid)
                    mask |= 1 << pid
                    if pid in bldg_by_id:
                        stack.extend(bldg_by_id[pid].prereqs)
                msg = "Постройка возведена."
            else:
                mask &= ~(1 << building_id)
                # Also remove buildings that depend on this building
                changed = True
                while changed:
                    changed = False
                    for b in bldg_list:
                        if (mask & (1 << b.id)) and any(not (mask & (1 << pid)) for pid in b.prereqs):
                            mask &= ~(1 << b.id)
                            changed = True
                msg = "Постройка удалена."

            self.bridge.set_town_buildings_mask(town_index, mask)
            return self._town_response(town_index, msg)

    def set_town_flags(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            town_index = int(payload["town_index"])
            self._ensure_town_snapshot(town_index)

            btt = payload.get("built_this_turn")
            mv = payload.get("mana_vortex_available")
            self.bridge.set_town_flags(
                town_index,
                built_this_turn=bool(btt) if btt is not None else None,
                mana_vortex_available=bool(mv) if mv is not None else None,
            )
            return self._town_response(town_index, "Параметры замка обновлены.")

    def set_town_slot(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            town_index = int(payload["town_index"])
            slot = int(payload["slot"])
            creature_id = int(payload["creature_id"])
            count = int(payload["count"])

            self._ensure_town_snapshot(town_index)

            self.bridge.set_town_army_slot(
                town_index, slot, creature_id, count, valid_ids=self._valid_creature_ids
            )
            return self._town_response(
                town_index,
                "Слот гарнизона очищен." if creature_id < 0 or count <= 0 else f"Слот {slot + 1} гарнизона обновлён.",
            )

    def set_town_recruits(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            town_index = int(payload["town_index"])

            if "bulk_add" in payload:
                town = self._read_town_for_edit(town_index)
                delta = int(payload["bulk_add"])
                updates: dict[int, int] = {}
                for tier in range(7):
                    is_upg = bool(town.built2 & (1 << (37 + tier)))
                    is_base = bool(town.built2 & (1 << (30 + tier)))
                    if not (is_base or is_upg):
                        continue
                    cur = town.recruits_upg[tier] if is_upg else town.recruits_base[tier]
                    updates[tier] = max(0, min(32767, cur + delta))
                if updates:
                    if hasattr(self.bridge, "set_town_recruits_batch"):
                        self.bridge.set_town_recruits_batch(town_index, updates)
                    else:
                        for tier, val in updates.items():
                            self.bridge.set_town_recruits(town_index, tier, val)
                sign = f"+{delta}" if delta >= 0 else str(delta)
                return self._town_response(town_index, f"Изменение {sign} применено ко всем построенным жилищам.")

            if "bulk_mult" in payload:
                town = self._read_town_for_edit(town_index)
                mult = float(payload["bulk_mult"])
                if not math.isfinite(mult) or mult < 0:
                    raise ValueError("Некорректный множитель прироста существ.")
                updates = {}
                for tier in range(7):
                    is_upg = bool(town.built2 & (1 << (37 + tier)))
                    is_base = bool(town.built2 & (1 << (30 + tier)))
                    if not (is_base or is_upg):
                        continue
                    cur = town.recruits_upg[tier] if is_upg else town.recruits_base[tier]
                    updates[tier] = max(0, min(32767, int(round(cur * mult))))
                if updates:
                    if hasattr(self.bridge, "set_town_recruits_batch"):
                        self.bridge.set_town_recruits_batch(town_index, updates)
                    else:
                        for tier, val in updates.items():
                            self.bridge.set_town_recruits(town_index, tier, val)
                return self._town_response(town_index, "Прирост существ в замке обновлён.")

            self._ensure_town_snapshot(town_index)
            tier = int(payload["tier"])
            count = max(0, min(32767, int(payload["count"])))
            self.bridge.set_town_recruits(town_index, tier, count)
            return self._town_response(town_index, f"Доступный найм (ур. {tier + 1}) обновлён.")

    def move_hero_to_town(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            town_index = int(payload["town_index"])
            hero_index = int(payload["hero_index"])
            mode = str(payload.get("mode", "visiting")).strip()
            hero = self.bridge.get_hero(hero_index)
            if hero is None:
                raise RuntimeError("Герой не найден в памяти.")
            self.bridge.move_hero_to_town(hero_index, town_index, mode=mode)
            label = "в гарнизон" if mode == "garrison" else "к воротам"
            return self._town_response(
                town_index, f"Герой {hero.name} перемещён {label} замка.", include_all=True
            )

    def swap_town_heroes(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            town_index = int(payload["town_index"])
            self.bridge.swap_town_heroes(town_index)
            return self._town_response(
                town_index, "Герои в замке поменялись местами.", include_all=True
            )

    def revert_town(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            town_index = int(payload["town_index"])
            snap = self.town_snapshots.get(town_index)
            if snap is None:
                raise RuntimeError("Исходный снимок этого замка не найден.")
            self.bridge.restore_town_snapshot(snap)
            return self._town_response(town_index, "Замок откачен к исходному состоянию сессии.")

    def revert_resources(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            owner = int(payload["owner"])
            snap = self.player_snapshots.get(owner)
            if snap is None:
                raise RuntimeError("Исходный снимок ресурсов для этого игрока не найден.")
            self.bridge.restore_player_snapshot(snap)
            self.invalidate_sync_cache()
            updated = self.bridge.get_player(owner)
            active_player = self.bridge.get_active_player()
            return {
                "ok": True,
                "message": "Ресурсы игрока откачены к исходному состоянию.",
                "player": self._serialize_player(updated, active_player) if updated else None,
            }

    def revert_hero(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            hero_index = int(payload["hero_index"])
            snap = self.snapshots.get(hero_index)
            if snap is None:
                raise RuntimeError("Исходный снимок для этого героя ещё не сохранён.")
            self.bridge.restore_hero_snapshot(snap)
            return self._hero_response(hero_index)


class EditorRequestHandler(BaseHTTPRequestHandler):
    """Serves static UI files and JSON API endpoints over HTTP/1.1 Keep-Alive."""

    protocol_version = "HTTP/1.1"

    def __init__(self, *args, backend: EditorBackend, **kwargs) -> None:
        self.backend = backend
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _accepts_gzip(self) -> bool:
        ae = self.headers.get("Accept-Encoding")
        if not ae:
            return False
        explicit_q: float | None = None
        wildcard_q: float | None = None
        for part in ae.split(","):
            item = part.strip()
            if not item:
                continue
            pieces = [p.strip() for p in item.split(";")]
            coding = pieces[0].lower()
            if coding not in ("gzip", "x-gzip", "*"):
                continue
            q = 1.0
            for param in pieces[1:]:
                if param.lower().startswith("q="):
                    try:
                        q = float(param[2:].strip())
                    except ValueError:
                        q = 0.0
                    break
            if coding in ("gzip", "x-gzip"):
                explicit_q = q if explicit_q is None else max(explicit_q, q)
            else:
                wildcard_q = q if wildcard_q is None else max(wildcard_q, q)
        if explicit_q is not None:
            return explicit_q > 0.0
        return wildcard_q is not None and wildcard_q > 0.0

    @staticmethod
    def _etag_matches(if_none_match: str | None, etag: str) -> bool:
        if not if_none_match:
            return False
        target = etag.strip()
        target_opaque = target[2:] if target.startswith("W/") else target
        for raw_tag in if_none_match.split(","):
            tag = raw_tag.strip()
            if not tag:
                continue
            if tag == "*":
                return True
            tag_opaque = tag[2:] if tag.startswith("W/") else tag
            if tag_opaque == target_opaque:
                return True
        return False

    def _drain_request_body(self) -> None:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return
        raw_len = self.headers.get("Content-Length")
        if raw_len is None or not raw_len.strip():
            return
        try:
            length = int(raw_len.strip())
        except ValueError:
            self.close_connection = True
            return
        if length < 0 or length > MAX_JSON_BODY_BYTES:
            self.close_connection = True
            return
        if length > 0:
            try:
                data = self.rfile.read(length)
                if len(data) < length:
                    self.close_connection = True
            except OSError:
                self.close_connection = True

    def _send_json(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        use_gzip = len(body) >= 1024 and self._accepts_gzip()
        if use_gzip:
            body = gzip.compress(body, compresslevel=1)
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if use_gzip:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _read_json_body(self) -> dict[str, Any]:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise ValueError("Transfer-Encoding не поддерживается.")
        raw_len = self.headers.get("Content-Length", "0").strip() or "0"
        try:
            length = int(raw_len)
        except ValueError as exc:
            self.close_connection = True
            raise ValueError("Некорректный заголовок Content-Length.") from exc
        if length < 0:
            self.close_connection = True
            raise ValueError("Некорректный заголовок Content-Length.")
        if length > MAX_JSON_BODY_BYTES:
            self.close_connection = True
            raise ValueError("Слишком большой размер запроса.")
        if length > 0:
            raw = self.rfile.read(length)
            if len(raw) < length:
                self.close_connection = True
                raise ValueError("Неполное тело запроса.")
        else:
            raw = b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Ожидается JSON-объект.")
        return data

    def _safe_send_error(self, code: int) -> None:
        self.close_connection = True
        try:
            self.send_error(code)
        except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self) -> None:  # noqa: N802
        rel = self.path.split("?", 1)[0]
        if rel == "/api/events":
            self._serve_events()
            return

        self.backend.touch()
        if rel.startswith("/assets/"):
            fname = rel[8:]
            if not fname.endswith(".webp") or "/" in fname or "\\" in fname or ".." in fname or ":" in fname or "\x00" in fname:
                self._safe_send_error(HTTPStatus.NOT_FOUND)
                return
            category = fname[:-5]
            atlas = self.backend.get_atlas_asset(category)
            if atlas is None:
                self._safe_send_error(HTTPStatus.NOT_FOUND)
                return
            payload, etag = atlas
            if self._etag_matches(self.headers.get("If-None-Match"), etag):
                try:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                    self.end_headers()
                except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError, OSError):
                    pass
                return
            try:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/webp")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                self.end_headers()
                self.wfile.write(payload)
            except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError, OSError):
                pass
            return

        if rel == "/":
            rel = "/index.html"
        rel = rel.lstrip("/")
        if not rel or ".." in rel or "/" in rel or "\\" in rel or ":" in rel or "\x00" in rel:
            self._safe_send_error(HTTPStatus.NOT_FOUND)
            return

        file_path = os.path.join(UI_DIR, rel)
        try:
            if os.path.commonpath([_UI_DIR_REAL, os.path.realpath(file_path)]) != _UI_DIR_REAL:
                self._safe_send_error(HTTPStatus.NOT_FOUND)
                return
        except ValueError:
            self._safe_send_error(HTTPStatus.NOT_FOUND)
            return

        asset = self.backend.get_static_asset(file_path)
        if asset is None:
            self._safe_send_error(HTTPStatus.NOT_FOUND)
            return
        payload, gz_payload, etag = asset

        ext = os.path.splitext(file_path)[1].lower()
        mime = MIME_TYPES.get(ext, "application/octet-stream")
        compressible = ext in (".html", ".css", ".js", ".svg")

        if rel == "index.html":
            theme_val = self.backend.theme
            etag = f'{etag[:-1]}-{theme_val or "sys"}"'
            theme_js = json.dumps(theme_val)
            payload = payload.replace(
                b"window.__INITIAL_THEME__ = null;",
                f"window.__INITIAL_THEME__ = {theme_js};".encode("utf-8"),
                1,
            )
            gz_payload = None

        if self._etag_matches(self.headers.get("If-None-Match"), etag):
            try:
                self.send_response(HTTPStatus.NOT_MODIFIED)
                if compressible:
                    self.send_header("Vary", "Accept-Encoding")
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
            except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError, OSError):
                pass
            return

        use_gzip = False
        body = payload
        if self._accepts_gzip():
            if gz_payload is not None:
                body = gz_payload
                use_gzip = True
            elif compressible and len(payload) >= 1024:
                body = gzip.compress(payload, compresslevel=1)
                use_gzip = True

        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            if use_gzip:
                self.send_header("Content-Encoding", "gzip")
            if compressible:
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _serve_events(self) -> None:
        self.close_connection = True
        self.backend.client_connected()
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while not self.backend.stop_event.wait(1.0):
                self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
                self.backend.heartbeat()
        except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.backend.client_disconnected()

    def do_POST(self) -> None:  # noqa: N802
        route = self.path.split("?", 1)[0]
        if route == "/api/closing":
            self._drain_request_body()
            self.backend.mark_closing()
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        self.backend.touch()
        body: dict[str, Any] | None = None
        try:
            if route == "/api/ping":
                self._drain_request_body()
                self._send_json(HTTPStatus.OK, {"ok": True})
            elif route == "/api/client_log":
                body = self._read_json_body()
                lvl = str(body.get("level", "INFO")).upper()
                event = str(body.get("event", "ui_event"))[:120]
                details = body.get("details")
                msg = f"[UI] {event}"
                if details is not None:
                    msg += f" | {_compact_log_data(details, 500)}"
                if lvl == "ERROR":
                    logger.error(msg)
                elif lvl in ("WARN", "WARNING"):
                    logger.warning(msg)
                else:
                    logger.info(msg)
                self._send_json(HTTPStatus.OK, {"ok": True})
            elif route == "/api/theme":
                body = self._read_json_body()
                res = self.backend.set_theme(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/refresh":
                consume_prewarm = False
                if self.headers.get("Transfer-Encoding"):
                    body = self._read_json_body()
                else:
                    raw_len = self.headers.get("Content-Length", "0").strip() or "0"
                    try:
                        length = int(raw_len)
                    except ValueError as exc:
                        self.close_connection = True
                        raise ValueError("Некорректный заголовок Content-Length.") from exc
                    if length < 0 or length > MAX_JSON_BODY_BYTES:
                        body = self._read_json_body()
                    elif length > 0:
                        body = self._read_json_body()
                        consume_prewarm = body.get("startup") is True
                res = self.backend.refresh(consume_prewarm=consume_prewarm)
                logger.info(
                    "[REFRESH] startup=%s connected=%s active_player=%s heroes=%s players=%s msg=%s",
                    consume_prewarm,
                    res.get("connected"),
                    res.get("active_player"),
                    len(res.get("heroes") or []),
                    len(res.get("players") or []),
                    res.get("message", ""),
                )
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/sync":
                since_rev: str | None = None
                if self.headers.get("Transfer-Encoding"):
                    body = self._read_json_body()
                else:
                    raw_len = self.headers.get("Content-Length", "0").strip() or "0"
                    try:
                        length = int(raw_len)
                    except ValueError as exc:
                        self.close_connection = True
                        raise ValueError("Некорректный заголовок Content-Length.") from exc
                    if length < 0 or length > MAX_JSON_BODY_BYTES:
                        body = self._read_json_body()
                    elif length > 0:
                        body = self._read_json_body()
                        raw_rev = body.get("since_rev")
                        if isinstance(raw_rev, str) and raw_rev:
                            since_rev = raw_rev
                res = self.backend.sync_state(since_rev=since_rev)
                if not res.get("unchanged"):
                    summary = (int(res.get("active_player", -1)), len(res.get("heroes") or []))
                    if self.backend.should_log_sync(summary, bool(res.get("full_refresh"))):
                        logger.info(
                            "[SYNC] full_refresh=%s connected=%s active_player=%s heroes=%s",
                            bool(res.get("full_refresh")),
                            res.get("connected"),
                            summary[0],
                            summary[1],
                        )
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/skills":
                body = self._read_json_body()
                res = self.backend.set_skills(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/hero_stats":
                body = self._read_json_body()
                res = self.backend.set_hero_stats(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/slot":
                body = self._read_json_body()
                res = self.backend.set_slot(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/sec_skill":
                body = self._read_json_body()
                res = self.backend.set_sec_skill(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/spells":
                body = self._read_json_body()
                res = self.backend.set_spells(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/artifact/equip":
                body = self._read_json_body()
                res = self.backend.equip_artifact(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/artifact/backpack/add":
                body = self._read_json_body()
                res = self.backend.add_backpack_artifact(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/artifact/backpack/remove":
                body = self._read_json_body()
                res = self.backend.remove_backpack_artifact(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/resources":
                body = self._read_json_body()
                res = self.backend.set_resources(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/resources/revert":
                body = self._read_json_body()
                res = self.backend.revert_resources(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/town/building":
                body = self._read_json_body()
                res = self.backend.set_town_building(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/town/flags":
                body = self._read_json_body()
                res = self.backend.set_town_flags(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/town/slot":
                body = self._read_json_body()
                res = self.backend.set_town_slot(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/town/recruits":
                body = self._read_json_body()
                res = self.backend.set_town_recruits(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/town/hero/move":
                body = self._read_json_body()
                res = self.backend.move_hero_to_town(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/town/hero/swap":
                body = self._read_json_body()
                res = self.backend.swap_town_heroes(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/town/revert":
                body = self._read_json_body()
                res = self.backend.revert_town(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            elif route == "/api/revert":
                body = self._read_json_body()
                res = self.backend.revert_hero(body)
                logger.info("[ACTION] POST %s payload=%s -> ok", route, _compact_log_data(body))
                self._send_json(HTTPStatus.OK, res)
            else:
                self._drain_request_body()
                logger.warning("[HTTP] Unknown POST route: %s", route)
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown route"})
        except Exception as exc:
            logger.error(
                "[ERROR] POST %s payload=%s -> %s",
                route,
                _compact_log_data(body),
                exc,
                exc_info=True,
            )
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})


class EditorHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with TCP_NODELAY and structured error logging."""

    daemon_threads = True
    # On Windows SO_REUSEADDR allows double-binding an actively listening port; disable it so fallback works.
    allow_reuse_address = os.name != "nt"

    def get_request(self):
        sock, addr = super().get_request()
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        return sock, addr

    def handle_error(self, request, client_address) -> None:
        exc_type, exc_value, _exc_tb = sys.exc_info()
        if exc_type is not None and issubclass(
            exc_type, (ConnectionAbortedError, BrokenPipeError, ConnectionResetError)
        ):
            return
        logger.error(
            "[HTTP] Unhandled error for client %s: %s",
            client_address,
            exc_value,
            exc_info=True,
        )


def create_server(
    backend: EditorBackend | None = None, port: int = 0
) -> tuple[ThreadingHTTPServer, EditorBackend]:
    active_backend = backend or EditorBackend()
    handler = partial(EditorRequestHandler, backend=active_backend)
    server = EditorHTTPServer(("127.0.0.1", port), handler)
    return server, active_backend


def create_preferred_server(
    backend: EditorBackend | None = None,
    ports: tuple[int, ...] = PREFERRED_PORTS,
) -> tuple[ThreadingHTTPServer, EditorBackend]:
    """Bind the first free preferred localhost port (preserving browser cache), falling back to ephemeral."""
    active_backend = backend or EditorBackend()
    handler = partial(EditorRequestHandler, backend=active_backend)
    for port in ports:
        try:
            server = EditorHTTPServer(("127.0.0.1", port), handler)
            return server, active_backend
        except OSError:
            continue
    return create_server(backend=active_backend, port=0)


def _assets_cache_ready(
    assets_dir: str = ASSETS_DIR,
    version: int = EXPECTED_ASSETS_VERSION,
) -> bool:
    sentinel = os.path.join(assets_dir, f".v{version}.ready")
    if not os.path.isfile(sentinel):
        return False
    return all(os.path.isfile(os.path.join(assets_dir, f"{cat}.webp")) for cat in ASSET_CATEGORIES)


def _find_app_browser() -> str | None:
    for path in BROWSER_CANDIDATES:
        if os.path.isfile(path):
            return path
    return None


def _launch_app_window(url: str) -> subprocess.Popen | None:
    browser = _find_app_browser()
    if not browser:
        import webbrowser

        webbrowser.open(url)
        return None

    profile_dir = os.path.join(tempfile.gettempdir(), "hota_editor_app_profile")
    os.makedirs(profile_dir, exist_ok=True)
    cmd = [
        browser,
        f"--app={url}",
        "--window-size=1080,760",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--disable-extensions",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-default-apps",
        "--no-proxy-server",
    ]
    try:
        return subprocess.Popen(cmd)
    except OSError as exc:
        logger.warning("[BROWSER] Failed to launch %s: %s; falling back to default browser", browser, exc)
        import webbrowser

        webbrowser.open(url)
        return None


def _install_exception_hooks() -> None:
    def _sys_hook(exc_type, exc_value, exc_tb):
        logger.critical(
            "[CRASH] Unhandled exception:\n%s",
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),
        )
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    def _thread_hook(args):
        logger.critical(
            "[CRASH] Unhandled thread exception in %s:\n%s",
            getattr(args.thread, "name", "unknown"),
            "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)),
        )

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def main() -> None:
    _install_exception_hooks()
    server, backend = create_preferred_server()
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    logger.info(
        "[START] HotA Editor started pid=%s url=%s theme=%s catalog=(creatures=%d skills=%d spells=%d artifacts=%d)",
        os.getpid(),
        url,
        backend.theme or "system",
        len(backend.creatures),
        len(backend.skills),
        len(backend.spells),
        len(backend.artifacts),
    )

    if not _assets_cache_ready():
        try:
            from game_assets import ensure_assets_extracted
            res = ensure_assets_extracted(game_dir=backend.game_dir)
            status = res.get("status")
            if status == "extracted":
                logger.info("[ASSETS] Extracted game sprites: %s", res.get("counts"))
            elif status != "cached":
                logger.warning("[ASSETS] Sprite atlas status=%s counts=%s", status, res.get("counts"))
        except Exception:
            logger.exception("[ASSETS] Failed to extract game sprites (continuing without icons)")

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    browser_proc = _launch_app_window(url)
    backend.start_startup_prewarm()
    start_time = time.monotonic()
    exit_reason = "unknown"

    try:
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            clients, last_seen, closing_since = backend.get_lifecycle_snapshot()
            idle = now - last_seen
            if clients > 0:
                continue
            if closing_since is not None and (now - closing_since) > 2.5:
                exit_reason = "window_closed"
                break
            browser_exited = browser_proc is not None and browser_proc.poll() is not None
            if browser_exited and (now - start_time) > 5.0 and idle > 5.0:
                exit_reason = "browser_closed"
                break
            if (now - start_time) > 20.0 and idle > 20.0:
                exit_reason = "idle_timeout"
                break
    except KeyboardInterrupt:
        exit_reason = "keyboard_interrupt"
    finally:
        logger.info("[STOP] HotA Editor shutting down reason=%s", exit_reason)
        backend.stop_event.set()
        server.shutdown()
        server.server_close()
        backend.bridge.close()
        for handler in logger.handlers:
            try:
                handler.flush()
            except OSError:
                pass


if __name__ == "__main__":
    main()
