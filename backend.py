"""Thread-safe controller wrapping HotABridge and the HotA game catalog."""

from __future__ import annotations

import base64
import gzip
import json
import math
import os
import stat
import threading
import time
from typing import Any

from app_config import (
    ASSET_CATEGORIES,
    ASSETS_DIR,
    CACHE_PATH,
    CATALOG_CACHE_PATH,
    SETTINGS_PATH,
    STARTUP_PREWARM_TTL_SECONDS,
    logger,
)
from game_data import (
    Artifact,
    Creature,
    SecondarySkill,
    Spell,
    TOWN_NAMES,
    TownBuilding,
    detect_game_dir,
    load_full_catalog,
)
from memory_bridge import (
    BODY_SLOT_NAMES,
    COMBO_ARTIFACT_IDS,
    GrailInfo,
    HeroData,
    HotABridge,
    LOCKED_ARTIFACT_ID,
    MAX_EXPERIENCE,
    MAX_XP_LEVEL,
    MapSnapshot,
    NON_TRANSFERABLE_ARTIFACT_IDS,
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
    WAR_MACHINE_ARTIFACT_IDS,
    compute_locked_body_slots,
    is_body_slot_locked,
    level_for_xp,
    xp_for_level,
)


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
            "has_locked_slots": bool(any(locked_flags)),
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
            if action in ("set_adventure", "batch_add", "batch_remove") or hero_index not in self.snapshots:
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
            elif action in ("batch_add", "batch_remove"):
                assert current is not None
                raw_ids = payload.get("spell_ids")
                if not isinstance(raw_ids, list) or not raw_ids:
                    raise ValueError("Выберите хотя бы одно заклинание.")
                target_ids: set[int] = set()
                for raw_sid in raw_ids:
                    if isinstance(raw_sid, bool):
                        raise ValueError(f"Недопустимый ID заклинания: {raw_sid}.")
                    sid = int(raw_sid)
                    if not (0 <= sid < SPELL_SLOT_COUNT):
                        raise ValueError(f"Недопустимый ID заклинания: {sid}.")
                    if self.spells_by_id and sid not in self.spells_by_id:
                        raise ValueError(f"Неизвестное заклинание #{sid}.")
                    target_ids.add(sid)
                cur_learned = {i for i, v in enumerate(current.learned_spells) if v}
                if action == "batch_add":
                    had_spellbook = (
                        len(current.body_artifacts) > SPELLBOOK_SLOT
                        and current.body_artifacts[SPELLBOOK_SLOT][0] == SPELLBOOK_ARTIFACT_ID
                    )
                    added_count = len(target_ids - cur_learned)
                    merged = sorted(cur_learned | target_ids)
                    self.bridge.set_spells(hero_index, spell_ids=merged, ensure_spellbook=True)
                    if added_count > 0:
                        msg = f"Изучено заклинаний: +{added_count}."
                    elif not had_spellbook:
                        msg = "Книга заклинаний выдана (выбранные заклинания уже изучены)."
                    else:
                        msg = "Все выбранные заклинания уже изучены."
                else:
                    removed_count = len(cur_learned & target_ids)
                    remaining = sorted(cur_learned - target_ids)
                    self.bridge.set_spells(hero_index, spell_ids=remaining, ensure_spellbook=False)
                    if removed_count > 0:
                        msg = f"Убрано заклинаний: {removed_count}."
                    else:
                        msg = "Среди выбранных нет изученных заклинаний."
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

    def transfer_artifact(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._ensure_live_session()
            from_hero_index = int(payload["from_hero_index"])
            to_hero_index = int(payload["to_hero_index"])
            source_type = str(payload.get("source_type", "")).strip()
            source_index = int(payload.get("source_index", 0))
            target_mode = str(payload.get("target_mode", "auto")).strip() or "auto"
            expected_artifact_id = (
                int(payload["expected_artifact_id"])
                if payload.get("expected_artifact_id") is not None
                else None
            )
            expected_subtype = (
                int(payload["expected_subtype"])
                if payload.get("expected_subtype") is not None
                else None
            )

            if from_hero_index == to_hero_index:
                raise ValueError("Нельзя передать артефакт тому же самому герою.")

            self._ensure_hero_snapshot(from_hero_index)
            self._ensure_hero_snapshot(to_hero_index)

            allowed_slots: list[int] | None = None
            if source_type in ("body", "backpack"):
                src = self.bridge.get_hero(from_hero_index)
                if src is None:
                    raise RuntimeError("Герой-отправитель не найден в памяти.")
                aid = -1
                if source_type == "body" and 0 <= source_index < len(src.body_artifacts):
                    aid = src.body_artifacts[source_index][0]
                elif source_type == "backpack" and 0 <= source_index < len(src.backpack_artifacts):
                    aid = src.backpack_artifacts[source_index][0]
                if aid >= 0:
                    art = self.artifacts_by_id.get(aid)
                    if art is not None:
                        allowed_slots = list(art.allowed_slots)
                    elif source_type == "body":
                        allowed_slots = [source_index]
                    else:
                        allowed_slots = []

            res = self.bridge.transfer_artifact(
                from_hero_index,
                to_hero_index,
                source_type=source_type,
                source_index=source_index,
                target_mode=target_mode,
                allowed_slots=allowed_slots,
                expected_artifact_id=expected_artifact_id,
                expected_subtype=expected_subtype,
            )

            self.invalidate_sync_cache()
            updated_from = self.bridge.get_hero(from_hero_index)
            updated_to = self.bridge.get_hero(to_hero_index)
            if updated_from is not None:
                self._last_heroes_by_id[updated_from.hero_id] = updated_from
            if updated_to is not None:
                self._last_heroes_by_id[updated_to.hero_id] = updated_to
            active_player = self.bridge.get_active_player()

            dst_name = updated_to.name if updated_to else f"Герой #{to_hero_index}"
            if source_type == "backpack_all":
                msg = (
                    f"Передано артефактов из рюкзака ({res['transferred_count']}) "
                    f"герою {dst_name} (рюкзак)."
                )
            elif source_type == "backpack_duplicates":
                msg = (
                    f"Передано дубликатов ({res['transferred_count']}) "
                    f"герою {dst_name} (рюкзак)."
                )
            else:
                art_name = self._format_artifact_name(res["artifact_id"], res["subtype"])
                if res["destination"] == "body" and res["target_slot"] is not None:
                    slot_idx = res["target_slot"]
                    slot_name = (
                        BODY_SLOT_NAMES[slot_idx]
                        if 0 <= slot_idx < len(BODY_SLOT_NAMES)
                        else f"Слот {slot_idx + 1}"
                    )
                    dest_label = f"слот «{slot_name}»"
                else:
                    dest_label = "рюкзак"
                msg = f"«{art_name}» передан герою {dst_name} ({dest_label})."

            return {
                "ok": True,
                "message": msg,
                "from_hero": self._serialize_hero(updated_from, active_player) if updated_from else None,
                "to_hero": self._serialize_hero(updated_to, active_player) if updated_to else None,
                "destination": res["destination"],
                "target_slot": res["target_slot"],
                "transferred_count": res["transferred_count"],
            }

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


