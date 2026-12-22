"""Extracts creatures, secondary skills, spells, and artifacts from HotA files."""

from __future__ import annotations

import csv
import io
import json
import os
import struct
import threading
import zlib
from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_GAME_DIR = r"C:\Games\Heroes3 HoTA"
_COMMON_GAME_RELPATHS: tuple[str, ...] = (
    os.path.join("Games", "Heroes3 HoTA"),
    os.path.join("Games", "Heroes 3 HotA"),
    os.path.join("Games", "HoMM 3 HotA"),
    os.path.join("Games", "HoMM3_HotA"),
    "Heroes3 HoTA",
    "Heroes 3 HotA",
    os.path.join("Program Files (x86)", "GOG Galaxy", "Games", "HoMM 3 Complete"),
    os.path.join("Program Files", "GOG Galaxy", "Games", "HoMM 3 Complete"),
    os.path.join("GOG Games", "HoMM 3 Complete"),
)


def is_valid_game_dir(path: str | None) -> bool:
    """Return True if path looks like a Heroes III / HotA installation directory."""
    if not path or not os.path.isdir(path):
        return False
    return (
        os.path.isfile(os.path.join(path, "HotA.dat"))
        or os.path.isfile(os.path.join(path, "Data", "H3bitmap.lod"))
        or os.path.isfile(os.path.join(path, "Data", "HotA_lng.lod"))
    )


def _registry_game_dir_candidates() -> list[str]:
    """Query Windows registry for Heroes III / HotA install paths (best-effort)."""
    if os.name != "nt":
        return []
    found: list[str] = []
    try:
        import winreg
    except ImportError:
        return found

    keys = (
        (winreg.HKEY_CURRENT_USER, r"Software\New World Computing\Heroes of Might and Magic III\1.0", "AppPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\New World Computing\Heroes of Might and Magic III\1.0", "AppPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\New World Computing\Heroes of Might and Magic III\1.0", "AppPath"),
    )
    for hive, subkey, val_name in keys:
        try:
            with winreg.OpenKey(hive, subkey) as k:
                val, _ = winreg.QueryValueEx(k, val_name)
                if isinstance(val, str) and val.strip():
                    found.append(val.strip())
        except OSError:
            continue

    uninstall_roots = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, root_path in uninstall_roots:
        try:
            with winreg.OpenKey(hive, root_path) as root:
                count = winreg.QueryInfoKey(root)[0]
                for i in range(count):
                    try:
                        name = winreg.EnumKey(root, i)
                        with winreg.OpenKey(root, name) as entry:
                            disp = ""
                            try:
                                disp, _ = winreg.QueryValueEx(entry, "DisplayName")
                            except OSError:
                                pass
                            disp_low = str(disp).lower()
                            if "horn of the abyss" not in disp_low and "hota" not in disp_low and "heroes of might and magic" not in disp_low:
                                continue
                            loc, _ = winreg.QueryValueEx(entry, "InstallLocation")
                            if isinstance(loc, str) and loc.strip():
                                found.append(loc.strip().strip('"'))
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def detect_game_dir(configured_dir: str | None = None) -> str:
    """Resolve the Heroes III: HotA directory without relying on a hardcoded path.

    Priority: explicit `configured_dir` -> `HOTA_GAME_DIR` env var -> default path ->
    common drive paths -> Windows registry -> `DEFAULT_GAME_DIR` fallback.
    """
    candidates: list[str] = []
    if configured_dir:
        candidates.append(configured_dir.strip())
    env_dir = os.environ.get("HOTA_GAME_DIR", "").strip()
    if env_dir:
        candidates.append(env_dir)
    candidates.append(DEFAULT_GAME_DIR)

    for cand in candidates:
        if is_valid_game_dir(cand):
            return os.path.normpath(cand)

    if os.name == "nt":
        for drive in ("C:", "D:", "E:", "F:", "G:"):
            root = drive + "\\"
            if not os.path.isdir(root):
                continue
            for rel in _COMMON_GAME_RELPATHS:
                cand = os.path.join(root, rel)
                if is_valid_game_dir(cand):
                    return os.path.normpath(cand)

    for cand in _registry_game_dir_candidates():
        if is_valid_game_dir(cand):
            return os.path.normpath(cand)

    return configured_dir.strip() if configured_dir and configured_dir.strip() else DEFAULT_GAME_DIR
CATALOG_CACHE_VERSION = 1
_CATALOG_SOURCE_RELPATHS: tuple[str, ...] = (
    os.path.join("Data", "HotA_lng.lod"),
    os.path.join("Data", "H3bitmap.lod"),
    "HotA.dat",
)
_STRUCT_U32 = struct.Struct("<I")
_STRUCT_2U32 = struct.Struct("<II")
_STRUCT_4U32 = struct.Struct("<IIII")
_STRUCT_2I32 = struct.Struct("<ii")
_STRUCT_I32 = struct.Struct("<i")
WAR_MACHINE_IDS = {145, 146, 147, 148, 149, 150, 152}
CONFLUX_CREATURE_LEVELS = {
    118: 1,
    119: 1,
    112: 2,
    127: 2,
    115: 3,
    123: 3,
    114: 4,
    129: 4,
    113: 5,
    125: 5,
    120: 6,
    121: 6,
    130: 7,
    131: 7,
}
# Per-town Horde 1 (bits 18/19) and Horde 2 (bits 24/25) dwelling tier (0-based, bit 30+tier / 37+tier)
TOWN_HORDE1_TIER: dict[int, int] = {
    0: 2,   # Castle: Griffins (tier 3)
    1: 1,   # Rampart: Dwarves (tier 2)
    2: 1,   # Tower: Gargoyles (tier 2)
    3: 0,   # Inferno: Imps (tier 1)
    4: 0,   # Necropolis: Skeletons (tier 1)
    5: 0,   # Dungeon: Troglodytes (tier 1)
    6: 0,   # Stronghold: Goblins (tier 1)
    7: 0,   # Fortress: Gnolls (tier 1)
    8: 0,   # Conflux: Pixies (tier 1)
    9: 1,   # Cove: Crew Mates (tier 2)
    10: 2,  # Factory: Armadillos (tier 3)
    11: 5,  # Bulwark: Mammoths (tier 6)
}
TOWN_HORDE2_TIER: dict[int, int] = {
    1: 4,   # Rampart: Dendroids (tier 5)
    3: 2,   # Inferno: Hell Hounds (tier 3)
    9: 3,   # Cove: Oceanids / Ayssids (tier 4)
}
TOWN_NAMES = {
    0: "Замок",
    1: "Оплот",
    2: "Башня",
    3: "Инферно",
    4: "Некрополис",
    5: "Темница",
    6: "Цитадель",
    7: "Крепость",
    8: "Сопряжение",
    9: "Причал",
    10: "Фабрика",
    11: "Кронверк",
    -1: "Нейтралы",
}

# Column index (2..20) in artraits.txt -> bodyArtifact[19] slot index
ARTRAITS_COL_TO_SLOT = {
    2: 17,   # Spell Book
    3: 16,   # War Machine 4 (Catapult)
    4: 15,   # War Machine 3 (First Aid Tent)
    5: 14,   # War Machine 2 (Ammo Cart)
    6: 13,   # War Machine 1 (Ballista)
    7: 18,   # Misc 5
    8: 12,   # Misc 4
    9: 11,   # Misc 3
    10: 10,  # Misc 2
    11: 9,   # Misc 1
    12: 8,   # Feet
    13: 7,   # Left Ring
    14: 6,   # Right Ring
    15: 5,   # Torso
    16: 4,   # Left Hand
    17: 3,   # Right Hand
    18: 2,   # Neck
    19: 1,   # Shoulders
    20: 0,   # Head
}

# HotA.dat slot type enum -> list of bodyArtifact[19] slot indices
HOTA_SLOT_TYPE_MAP = {
    0: [],
    1: [0],
    2: [1],
    3: [2],
    4: [3],
    5: [4],
    6: [5],
    7: [6, 7],
    8: [8],
    9: [9, 10, 11, 12, 18],
    10: [13],
    11: [14],
    12: [15],
    13: [16],
    14: [17],
}


@dataclass(frozen=True)
class Creature:
    id: int
    name: str
    plural: str
    town: int
    level: int
    is_war_machine: bool
    ai_value: int = 100

    @property
    def town_name(self) -> str:
        if self.is_war_machine:
            return "Боевые машины"
        return TOWN_NAMES.get(self.town, "Другое")


@dataclass(frozen=True)
class SecondarySkill:
    id: int
    name: str


@dataclass(frozen=True)
class Spell:
    id: int
    name: str
    level: int
    schools: list[str]
    is_adventure: bool


@dataclass(frozen=True)
class Artifact:
    id: int
    name: str
    slot_label: str
    allowed_slots: list[int]
    is_scroll: bool


@dataclass(frozen=True)
class TownBuilding:
    id: int
    name: str
    category: str  # "hall" | "fort" | "mage" | "common" | "special" | "grail" | "dwelling" | "dwelling_upg"
    tier: int = 0
    prereqs: tuple[int, ...] = ()


def _compute_source_fingerprint(game_dir: str) -> dict[str, list[int] | None]:
    """Return size + mtime_ns fingerprint for HotA catalog source files."""
    fp: dict[str, list[int] | None] = {}
    for rel in _CATALOG_SOURCE_RELPATHS:
        key = rel.replace("\\", "/")
        full = os.path.join(game_dir, rel)
        try:
            st = os.stat(full)
            fp[key] = [int(st.st_size), int(st.st_mtime_ns)]
        except OSError:
            fp[key] = None
    return fp


def _read_lod_entries(lod_path: str, target_names: set[str] | list[str] | tuple[str, ...]) -> dict[str, bytes]:
    """Read multiple named entries from a single LOD archive in one pass."""
    wanted = {name.lower(): name for name in target_names}
    found: dict[str, bytes] = {}
    if not wanted or not os.path.isfile(lod_path):
        return found
    try:
        with open(lod_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_size = f.tell()
            if file_size < 92:
                return found
            f.seek(0)
            header = f.read(12)
            if len(header) < 12 or header[:4] != b"LOD\x00":
                return found
            count = _STRUCT_U32.unpack_from(header, 8)[0]
            max_entries = max(0, (file_size - 92) // 32)
            count = min(count, max_entries)
            if count == 0:
                return found
            f.seek(92)
            table = f.read(count * 32)
            actual_count = len(table) // 32
            seen_names: set[str] = set()
            matches: list[tuple[str, int, int, int]] = []
            for idx in range(actual_count):
                off = idx * 32
                nul = table.find(b"\x00", off, off + 16)
                name_end = nul if nul != -1 else off + 16
                name_lower = table[off:name_end].decode("cp1251", errors="replace").lower()
                orig_name = wanted.get(name_lower)
                if orig_name is not None and orig_name not in seen_names:
                    seen_names.add(orig_name)
                    offset, size, _ftype, csize = _STRUCT_4U32.unpack_from(table, off + 16)
                    matches.append((orig_name, offset, size, csize))
                    if len(matches) == len(wanted):
                        break
            matches.sort(key=lambda item: item[1])
            for orig_name, offset, size, csize in matches:
                read_len = csize if csize > 0 else size
                if offset >= file_size or read_len <= 0 or offset + read_len > file_size:
                    continue
                f.seek(offset)
                payload = f.read(read_len)
                if len(payload) != read_len:
                    continue
                if csize > 0:
                    try:
                        found[orig_name] = zlib.decompress(payload)
                    except zlib.error:
                        continue
                else:
                    found[orig_name] = payload
    except (OSError, struct.error):
        return found
    return found


def _read_lod_entry(lod_path: str, target_name: str) -> bytes | None:
    return _read_lod_entries(lod_path, (target_name,)).get(target_name)


def _read_first_lod_batch(game_dir: str, entry_names: tuple[str, ...]) -> dict[str, bytes]:
    """Read multiple entries across HotA_lng.lod then H3bitmap.lod, opening each LOD at most once."""
    result: dict[str, bytes] = {}
    remaining = list(entry_names)
    for lod_name in ("HotA_lng.lod", "H3bitmap.lod"):
        if not remaining:
            break
        lod_path = os.path.join(game_dir, "Data", lod_name)
        hits = _read_lod_entries(lod_path, remaining)
        if hits:
            result.update(hits)
            remaining = [name for name in remaining if name not in result]
    return result


def _read_first_lod(game_dir: str, entry_name: str) -> bytes | None:
    return _read_first_lod_batch(game_dir, (entry_name,)).get(entry_name)


def _parse_hota_dat_entries(dat_path: str) -> list[tuple[str, list[str], bytes]]:
    if not os.path.isfile(dat_path):
        return []
    try:
        with open(dat_path, "rb") as f:
            data = f.read()
    except OSError:
        return []
    data_len = len(data)
    if data_len < 12 or data[:4] != b"HDAT":
        return []
    _ver, count = _STRUCT_2U32.unpack_from(data, 4)
    unpack_u32 = _STRUCT_U32.unpack_from
    pos = 12
    entries: list[tuple[str, list[str], bytes]] = []

    for _ in range(count):
        if pos + 4 > data_len:
            break
        klen = unpack_u32(data, pos)[0]
        pos += 4
        if pos + klen + 4 > data_len:
            break
        key = data[pos : pos + klen].decode("cp1251", errors="replace")
        pos += klen

        plen = unpack_u32(data, pos)[0]
        pos += 4 + plen
        if pos + 4 > data_len:
            break

        str_count = unpack_u32(data, pos)[0]
        pos += 4
        strs: list[str] = []
        truncated = False
        for _ in range(str_count):
            if pos + 4 > data_len:
                truncated = True
                break
            slen = unpack_u32(data, pos)[0]
            pos += 4
            if pos + slen > data_len:
                truncated = True
                break
            strs.append(data[pos : pos + slen].decode("cp1251", errors="replace"))
            pos += slen
        if truncated or pos >= data_len:
            break

        has_blob = data[pos]
        pos += 1
        blob = b""
        if has_blob:
            if pos + 4 > data_len:
                break
            blen = unpack_u32(data, pos)[0]
            pos += 4
            if pos + blen > data_len:
                break
            blob = data[pos : pos + blen]
            pos += blen

        if pos + 4 > data_len:
            break
        int_count = unpack_u32(data, pos)[0]
        pos += 4 + int_count * 4
        if pos > data_len:
            break
        entries.append((key, strs, blob))

    return entries


def _parse_crtraits(raw_bytes: bytes) -> dict[int, tuple[str, str, int]]:
    text = raw_bytes.decode("cp1251", errors="replace")
    reader = csv.reader(io.StringIO(text), delimiter="\t", quotechar='"')
    creatures: dict[int, tuple[str, str, int]] = {}
    data_rows = 0
    cid = 0
    for row in reader:
        if not row or not any(cell.strip() for cell in row):
            continue
        if row[0].lstrip().startswith("#"):
            continue
        data_rows += 1
        if data_rows <= 2:
            continue
        singular = row[0].strip()
        plural = row[1].strip() if len(row) > 1 and row[1].strip() else singular
        ai_val = 100
        if len(row) > 10:
            try:
                parsed = int(row[10].strip())
                if parsed > 0:
                    ai_val = parsed
            except ValueError:
                pass
        creatures[cid] = (singular, plural, ai_val)
        cid += 1
    return creatures


def load_creatures(
    game_dir: str = DEFAULT_GAME_DIR,
    cache_path: str | None = None,
    *,
    _lod_cache: dict[str, bytes] | None = None,
    _hota_entries: list[tuple[str, list[str], bytes]] | None = None,
) -> list[Creature]:
    """Load creatures 0..199 from HotA_lng.lod / H3bitmap.lod and HotA.dat."""
    creatures: list[Creature] = []
    raw_cr = _lod_cache.get("CRTRAITS.TXT") if _lod_cache is not None else _read_first_lod(game_dir, "CRTRAITS.TXT")
    base_map = _parse_crtraits(raw_cr) if raw_cr else {}
    hota_entries = (
        _hota_entries
        if _hota_entries is not None
        else _parse_hota_dat_entries(os.path.join(game_dir, "HotA.dat"))
    )

    hota_map: dict[int, tuple[str, str, int, int, int]] = {}
    for key, strs, blob in hota_entries:
        if key.startswith("monst") and key[5:].isdigit():
            cid = int(key[5:])
            singular = strs[3].strip() if len(strs) > 3 else f"Creature #{cid}"
            plural = strs[4].strip() if len(strs) > 4 and strs[4].strip() else singular
            town, level, ai_val = (-1, 0, 100)
            if len(blob) >= 8:
                town, level = _STRUCT_2I32.unpack_from(blob, 0)
            if len(blob) >= 68:
                parsed_ai = _STRUCT_I32.unpack_from(blob, 64)[0]
                if parsed_ai > 0:
                    ai_val = parsed_ai
            hota_map[cid] = (singular, plural, town, level, ai_val)

    if base_map or hota_map:
        by_id: dict[int, Creature] = {}
        for cid, (singular, plural, ai_val) in sorted(base_map.items()):
            if "NOT USED" in singular.upper():
                continue
            if cid < 112:
                town = cid // 14
                level = (cid % 14) // 2 + 1
            elif cid in (116, 117):
                # Gold Golem & Diamond Golem are neutral creatures
                town = -1
                level = 0
            elif cid in CONFLUX_CREATURE_LEVELS:
                town = 8
                level = CONFLUX_CREATURE_LEVELS[cid]
            elif 112 <= cid <= 131:
                town = 8
                level = 0
            elif cid == 138:
                # Halfling belongs to Factory level 1 in HotA
                town = 10
                level = 1
            else:
                town = -1
                level = 0

            by_id[cid] = Creature(
                id=cid,
                name=singular,
                plural=plural,
                town=town,
                level=level,
                is_war_machine=cid in WAR_MACHINE_IDS,
                ai_value=ai_val,
            )
        for cid, (singular, plural, town, level, ai_val) in sorted(hota_map.items()):
            by_id[cid] = Creature(
                id=cid,
                name=singular,
                plural=plural,
                town=town,
                level=level + 1 if town >= 0 else 0,
                is_war_machine=cid in WAR_MACHINE_IDS,
                ai_value=ai_val,
            )
        creatures = [by_id[cid] for cid in sorted(by_id)]
        if cache_path:
            _write_json_atomic(cache_path, [asdict(c) for c in creatures])
        return creatures

    if cache_path and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as cf:
                rows = json.load(cf)
            if isinstance(rows, list):
                return [
                    Creature(
                        id=int(row["id"]),
                        name=str(row["name"]),
                        plural=str(row.get("plural") or row["name"]),
                        town=int(row.get("town", -1)),
                        level=int(row.get("level", 0)),
                        is_war_machine=bool(row.get("is_war_machine", False)),
                        ai_value=int(row.get("ai_value", 100)),
                    )
                    for row in rows
                    if isinstance(row, dict) and "id" in row and "name" in row
                ]
        except (OSError, ValueError, TypeError, KeyError):
            pass

    return []


def load_secondary_skills(
    game_dir: str = DEFAULT_GAME_DIR,
    *,
    _lod_cache: dict[str, bytes] | None = None,
    _hota_entries: list[tuple[str, list[str], bytes]] | None = None,
) -> list[SecondarySkill]:
    """Load secondary skills 0..29 (28 SoD + 2 HotA)."""
    skills: dict[int, str] = {}
    raw = _lod_cache.get("SSTRAITS.TXT") if _lod_cache is not None else _read_first_lod(game_dir, "SSTRAITS.TXT")
    if raw:
        text = raw.decode("cp1251", errors="replace")
        reader = csv.reader(io.StringIO(text), delimiter="\t", quotechar='"')
        data_rows = 0
        sid = 0
        for row in reader:
            if not row or not any(cell.strip() for cell in row):
                continue
            if row[0].lstrip().startswith("#"):
                continue
            data_rows += 1
            if data_rows <= 2:
                continue
            skills[sid] = row[0].strip()
            sid += 1

    hota_entries = (
        _hota_entries
        if _hota_entries is not None
        else _parse_hota_dat_entries(os.path.join(game_dir, "HotA.dat"))
    )
    for key, strs, _blob in hota_entries:
        if key.startswith("secskill") and key[8:].isdigit():
            sid = int(key[8:])
            name = strs[1].strip() if len(strs) > 1 else ""
            if name:
                skills[sid] = name

    return [SecondarySkill(id=sid, name=name) for sid, name in sorted(skills.items())]


def load_spells(
    game_dir: str = DEFAULT_GAME_DIR,
    *,
    _lod_cache: dict[str, bytes] | None = None,
) -> list[Spell]:
    """Load hero-learnable spells 0..69 (0..9 adventure, 10..69 combat)."""
    raw = _lod_cache.get("SPTRAITS.TXT") if _lod_cache is not None else _read_first_lod(game_dir, "SPTRAITS.TXT")
    if not raw:
        return []
    text = raw.decode("cp1251", errors="replace")
    reader = csv.reader(io.StringIO(text), delimiter="\t", quotechar='"')

    spells: list[Spell] = []
    is_adventure = True
    school_names = ("earth", "water", "fire", "air")

    for row in reader:
        if not row or not row[0].strip():
            continue
        first = row[0].strip()
        if first.startswith("#"):
            continue
        if first == "Adventure Spells":
            is_adventure = True
            continue
        if first == "Combat Spells":
            is_adventure = False
            continue
        if first == "Creature Abilities":
            break
        if len(row) >= 7 and row[2].strip().isdigit():
            sid = len(spells)
            if sid >= 70:
                break
            level = int(row[2].strip())
            schools = [
                school_names[i]
                for i in range(4)
                if (3 + i) < len(row) and row[3 + i].strip().lower() == "x"
            ]
            spells.append(
                Spell(
                    id=sid,
                    name=first,
                    level=level,
                    schools=schools,
                    is_adventure=is_adventure,
                )
            )
    return spells


def _derive_slot_label(allowed_slots: list[int]) -> str:
    if not allowed_slots:
        return "Особый"
    s = set(allowed_slots)
    if s == {0}:
        return "Голова"
    if s == {1}:
        return "Плечи"
    if s == {2}:
        return "Шея"
    if s == {3}:
        return "Правая рука"
    if s == {4}:
        return "Левая рука"
    if s == {5}:
        return "Торс"
    if s <= {6, 7}:
        return "Кольцо"
    if s == {8}:
        return "Ноги"
    if s <= {9, 10, 11, 12, 18}:
        return "Разное"
    if s == {17}:
        return "Книга заклинаний"
    if s & {13, 14, 15, 16}:
        return "Боевая машина"
    return "Другое"


def load_artifacts(
    game_dir: str = DEFAULT_GAME_DIR,
    *,
    _lod_cache: dict[str, bytes] | None = None,
    _hota_entries: list[tuple[str, list[str], bytes]] | None = None,
) -> list[Artifact]:
    """Load artifacts from artraits.txt + HotA.dat (excluding unused placeholders)."""
    art_map: dict[int, tuple[str, list[int]]] = {}
    raw = _lod_cache.get("artraits.txt") if _lod_cache is not None else _read_first_lod(game_dir, "artraits.txt")
    if raw:
        text = raw.decode("cp1251", errors="replace")
        reader = csv.reader(io.StringIO(text), delimiter="\t", quotechar='"')
        data_rows = 0
        aid = 0
        for row in reader:
            if not row or not any(cell.strip() for cell in row):
                continue
            if row[0].lstrip().startswith("#"):
                continue
            data_rows += 1
            if data_rows <= 2:
                continue
            name = row[0].strip()
            allowed = sorted(
                slot_idx
                for col_idx, slot_idx in ARTRAITS_COL_TO_SLOT.items()
                if col_idx < len(row) and row[col_idx].strip().lower() == "x"
            )
            if name:
                art_map[aid] = (name, allowed)
            aid += 1

    hota_entries = (
        _hota_entries
        if _hota_entries is not None
        else _parse_hota_dat_entries(os.path.join(game_dir, "HotA.dat"))
    )
    for key, strs, _blob in hota_entries:
        if not (key.startswith("art") and key[3:].isdigit()):
            continue
        aid = int(key[3:])
        name = strs[1].strip() if len(strs) > 1 else ""
        if not name:
            continue
        allowed: list[int] = []
        if len(strs) > 8:
            for line in strs[8].splitlines():
                if "# slot type" in line:
                    token = line.strip().split()[0]
                    if token.isdigit():
                        allowed = list(HOTA_SLOT_TYPE_MAP.get(int(token), []))
                    break
        art_map[aid] = (name, sorted(allowed))

    artifacts: list[Artifact] = []
    for aid, (name, allowed) in sorted(art_map.items()):
        if aid in (144, 145) or not name or "NOT USED" in name.upper():
            continue
        artifacts.append(
            Artifact(
                id=aid,
                name=name,
                slot_label=_derive_slot_label(allowed),
                allowed_slots=allowed,
                is_scroll=(aid == 1),
            )
        )
    return artifacts


def _building_prereqs(bid: int, town_type: int = -1) -> tuple[int, ...]:
    if bid == 1:
        return (0,)
    if bid == 2:
        return (0, 1)
    if bid == 3:
        return (0, 1, 2)
    if bid == 4:
        return (0, 1, 2, 3)
    if bid == 8:
        return (7,)
    if bid == 9:
        return (7, 8)
    if bid == 11:
        return (10,)
    if bid == 12:
        return (10, 11)
    if bid == 13:
        return (10, 11, 12)
    if bid == 15:
        return (14,)
    if bid == 17 and town_type == 0:
        # Castle Lighthouse requires Shipyard
        return (6,)
    if bid == 18:
        tier = TOWN_HORDE1_TIER.get(town_type, 0)
        return (30 + tier,)
    if bid == 19:
        tier = TOWN_HORDE1_TIER.get(town_type, 0)
        return (30 + tier, 37 + tier, 18)
    if bid == 20 and town_type != 10:
        # Shipyard with boat requires Shipyard (Factory bit 20 is Mana Generator)
        return (6,)
    if bid == 21 and town_type == 9:
        # Cove Gunpowder Warehouse requires Upgraded Frigate
        return (32, 39)
    if bid == 23 and town_type == 10:
        # Factory Upgraded Slipway requires Slipway
        return (22,)
    if bid == 24:
        tier = TOWN_HORDE2_TIER.get(town_type, 4)
        return (30 + tier,)
    if bid == 25:
        tier = TOWN_HORDE2_TIER.get(town_type, 4)
        return (30 + tier, 37 + tier, 24)
    if 37 <= bid <= 43:
        return (bid - 7,)
    return ()


def _clean_bldg_name(raw_name: str) -> str:
    name = raw_name.strip()
    if not name or name.lower().startswith("не используется") or name.lower().startswith("not used"):
        return ""
    return name


def load_town_buildings(
    game_dir: str = DEFAULT_GAME_DIR,
    *,
    _lod_cache: dict[str, bytes] | None = None,
    _hota_entries: list[tuple[str, list[str], bytes]] | None = None,
) -> dict[int, list[TownBuilding]]:
    """Load localized building definitions (bit 0..43) for all 12 HotA town types."""
    neut_names: list[str] = []
    raw_neut = _lod_cache.get("BLDGNEUT.TXT") if _lod_cache is not None else _read_first_lod(game_dir, "BLDGNEUT.TXT")
    if raw_neut:
        for line in raw_neut.decode("cp1251", errors="replace").splitlines():
            neut_names.append(line.split("\t", 1)[0].strip())

    spec_blocks: dict[int, list[str]] = {}
    raw_spec = _lod_cache.get("BLDGSPEC.TXT") if _lod_cache is not None else _read_first_lod(game_dir, "BLDGSPEC.TXT")
    if raw_spec:
        lines = raw_spec.decode("cp1251", errors="replace").splitlines()
        for t in range(min(9, len(lines) // 11)):
            spec_blocks[t] = [lines[t * 11 + i].split("\t", 1)[0].strip() for i in range(11)]

    dw_blocks: dict[int, list[str]] = {}
    raw_dw = _lod_cache.get("DWELLING.TXT") if _lod_cache is not None else _read_first_lod(game_dir, "DWELLING.TXT")
    if raw_dw:
        lines = raw_dw.decode("cp1251", errors="replace").splitlines()
        for t in range(min(9, len(lines) // 14)):
            dw_blocks[t] = [lines[t * 14 + i].split("\t", 1)[0].strip() for i in range(14)]

    # HotA towns: Cove=9 (key suffix 10), Factory=10 (11), Bulwark=11 (12)
    hota_entries = (
        _hota_entries
        if _hota_entries is not None
        else _parse_hota_dat_entries(os.path.join(game_dir, "HotA.dat"))
    )
    for key, strs, _blob in hota_entries:
        if len(strs) <= 7:
            continue
        if key in ("casspcost10", "casspcost11", "casspcost12"):
            t = int(key[9:]) - 1
            spec_blocks[t] = [ln.strip() for ln in strs[7].splitlines()[:11]]
        elif key in ("casdwcost10", "casdwcost11", "casdwcost12"):
            t = int(key[9:]) - 1
            dw_blocks[t] = [ln.strip() for ln in strs[7].splitlines()[:14]]

    fallback_neut = {
        0: "Гильдия магов 1",
        1: "Гильдия магов 2",
        2: "Гильдия магов 3",
        3: "Гильдия магов 4",
        4: "Гильдия магов 5",
        5: "Таверна",
        6: "Верфь",
        7: "Форт",
        8: "Цитадель",
        9: "Замок",
        10: "Управа",
        11: "Префектура",
        12: "Муниципалитет",
        13: "Капитолий",
        14: "Рынок",
        15: "Хранилище ресурсов",
        16: "Кузница",
    }

    result: dict[int, list[TownBuilding]] = {}
    spec_bit_map = [
        (17, 0, "special"),
        (18, 1, "special"),
        (19, 2, "special"),
        (20, 3, "special"),
        (21, 4, "special"),
        (22, 5, "special"),
        (23, 6, "special"),
        (24, 7, "special"),
        (25, 8, "special"),
        (26, 9, "grail"),
    ]

    for town_type in range(12):
        items: list[TownBuilding] = []
        spec = spec_blocks.get(town_type, [])
        dw = dw_blocks.get(town_type, [])

        # Halls (10..13)
        for bid in (10, 11, 12, 13):
            nm = _clean_bldg_name(neut_names[bid] if bid < len(neut_names) else "") or fallback_neut[bid]
            items.append(TownBuilding(id=bid, name=nm, category="hall", tier=bid - 9, prereqs=_building_prereqs(bid)))

        # Fortifications (7..9)
        for bid in (7, 8, 9):
            nm = _clean_bldg_name(neut_names[bid] if bid < len(neut_names) else "") or fallback_neut[bid]
            items.append(TownBuilding(id=bid, name=nm, category="fort", tier=bid - 6, prereqs=_building_prereqs(bid)))

        # Mage Guild (0..4)
        for bid in range(5):
            nm = _clean_bldg_name(neut_names[bid] if bid < len(neut_names) else "") or fallback_neut[bid]
            items.append(TownBuilding(id=bid, name=nm, category="mage", tier=bid + 1, prereqs=_building_prereqs(bid)))

        # Common (5 Tavern, 16 Blacksmith, 14 Market, 15 Resource Silo, 6 Shipyard)
        for bid in (5, 16, 14, 15, 6):
            if bid == 15:
                nm = _clean_bldg_name(spec[10] if len(spec) > 10 else "") or fallback_neut[15]
            else:
                nm = _clean_bldg_name(neut_names[bid] if bid < len(neut_names) else "") or fallback_neut[bid]
            items.append(TownBuilding(id=bid, name=nm, category="common", prereqs=_building_prereqs(bid)))

        # Special buildings & Grail
        seen_spec_names: dict[int, str] = {}
        for bid, spec_idx, cat in spec_bit_map:
            raw_nm = spec[spec_idx] if spec_idx < len(spec) else ""
            nm = _clean_bldg_name(raw_nm)
            if not nm:
                if cat == "grail":
                    nm = "Грааль"
                else:
                    continue
            # Avoid duplicate name for Shipyard w/ boat (bit 20) except when it's a unique building like Mana Generator
            if bid == 20 and nm.lower() == "верфь":
                nm = "Верфь с кораблём"
            # Distinguish upgraded Horde bits (19, 25) from base Horde bits (18, 24) when they share a name
            if bid == 19 and seen_spec_names.get(18, "").lower() == nm.lower():
                nm = f"{nm} (ул.)"
            elif bid == 25 and seen_spec_names.get(24, "").lower() == nm.lower():
                nm = f"{nm} (ул.)"
            seen_spec_names[bid] = nm
            prereqs = _building_prereqs(bid, town_type)
            items.append(TownBuilding(id=bid, name=nm, category=cat, prereqs=prereqs))

        # Dwellings 1..7 (30..36) & Upgraded (37..43)
        for tier in range(7):
            base_nm = _clean_bldg_name(dw[tier] if tier < len(dw) else "") or f"Жилище ур. {tier + 1}"
            upg_nm = _clean_bldg_name(dw[tier + 7] if tier + 7 < len(dw) else "") or f"Ул. жилище ур. {tier + 1}"
            items.append(
                TownBuilding(id=30 + tier, name=base_nm, category="dwelling", tier=tier + 1, prereqs=())
            )
            items.append(
                TownBuilding(
                    id=37 + tier,
                    name=upg_nm,
                    category="dwelling_upg",
                    tier=tier + 1,
                    prereqs=(30 + tier,),
                )
            )

        result[town_type] = items
    return result


def _deserialize_catalog_cache(cached: dict[str, Any]) -> dict[str, Any]:
    """Parse catalog dataclasses from a decoded catalog_cache.json dict."""
    parsed_tb: dict[int, list[TownBuilding]] = {}
    cached_tb = cached.get("town_buildings", {})
    if isinstance(cached_tb, dict):
        for k, rows in cached_tb.items():
            try:
                tkey = int(k)
            except (ValueError, TypeError):
                continue
            if not isinstance(rows, list):
                continue
            parsed_tb[tkey] = [
                TownBuilding(
                    id=int(r["id"]),
                    name=str(r["name"]),
                    category=str(r["category"]),
                    tier=int(r.get("tier", 0)),
                    prereqs=tuple(int(p) for p in r.get("prereqs", ())),
                )
                for r in rows
                if isinstance(r, dict) and "id" in r and "name" in r and "category" in r
            ]

    cached_creatures: list[Creature] = []
    if isinstance(cached.get("creatures"), list):
        for r in cached["creatures"]:
            if isinstance(r, dict) and "id" in r and "name" in r:
                cached_creatures.append(
                    Creature(
                        id=int(r["id"]),
                        name=str(r["name"]),
                        plural=str(r.get("plural") or r["name"]),
                        town=int(r.get("town", -1)),
                        level=int(r.get("level", 0)),
                        is_war_machine=bool(r.get("is_war_machine", False)),
                        ai_value=int(r.get("ai_value", 100)),
                    )
                )

    cached_skills = (
        [
            SecondarySkill(id=int(r["id"]), name=str(r["name"]))
            for r in cached["skills"]
            if isinstance(r, dict) and "id" in r and "name" in r
        ]
        if isinstance(cached.get("skills"), list)
        else []
    )
    cached_spells = (
        [
            Spell(
                id=int(r["id"]),
                name=str(r["name"]),
                level=int(r.get("level", 1)),
                schools=list(r.get("schools", [])),
                is_adventure=bool(r.get("is_adventure", False)),
            )
            for r in cached["spells"]
            if isinstance(r, dict) and "id" in r and "name" in r
        ]
        if isinstance(cached.get("spells"), list)
        else []
    )
    cached_artifacts = (
        [
            Artifact(
                id=int(r["id"]),
                name=str(r["name"]),
                slot_label=str(r.get("slot_label", "Особый")),
                allowed_slots=[int(s) for s in r.get("allowed_slots", [])],
                is_scroll=bool(r.get("is_scroll", False)),
            )
            for r in cached["artifacts"]
            if isinstance(r, dict) and "id" in r and "name" in r
        ]
        if isinstance(cached.get("artifacts"), list)
        else []
    )

    return {
        "creatures": cached_creatures,
        "skills": cached_skills,
        "spells": cached_spells,
        "artifacts": cached_artifacts,
        "town_buildings": parsed_tb,
    }


def _write_json_atomic(path: str, payload: Any) -> None:
    tmp_path = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as cf:
            json.dump(payload, cf, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp_path, path)
    except OSError:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def load_full_catalog(
    game_dir: str = DEFAULT_GAME_DIR,
    cache_path: str | None = None,
    creatures_cache_path: str | None = None,
) -> dict[str, Any]:
    """Load creatures, secondary skills, spells, artifacts, and town buildings with versioned JSON cache."""
    fingerprint = _compute_source_fingerprint(game_dir)
    has_game_sources = any(val is not None for val in fingerprint.values())

    cached_raw: dict[str, Any] | None = None
    if cache_path and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as cf:
                loaded = json.load(cf)
            if isinstance(loaded, dict):
                cached_raw = loaded
        except (OSError, ValueError, TypeError):
            cached_raw = None

    # Fast path: warm startup directly from verified fresh catalog_cache.json
    if (
        cached_raw is not None
        and has_game_sources
        and cached_raw.get("_cache_version") == CATALOG_CACHE_VERSION
        and cached_raw.get("_source_fingerprint") == fingerprint
    ):
        try:
            parsed = _deserialize_catalog_cache(cached_raw)
        except (ValueError, TypeError, KeyError):
            parsed = None
        if (
            parsed is not None
            and parsed["creatures"]
            and parsed["skills"]
            and parsed["spells"]
            and parsed["artifacts"]
            and parsed["town_buildings"]
        ):
            return parsed

    # Cold path (or cache miss / invalidated fingerprint): open each LOD and HotA.dat ONCE
    if has_game_sources:
        lod_entries = _read_first_lod_batch(
            game_dir,
            (
                "CRTRAITS.TXT",
                "SSTRAITS.TXT",
                "SPTRAITS.TXT",
                "artraits.txt",
                "BLDGNEUT.TXT",
                "BLDGSPEC.TXT",
                "DWELLING.TXT",
            ),
        )
        hota_entries = _parse_hota_dat_entries(os.path.join(game_dir, "HotA.dat"))

        creatures = load_creatures(
            game_dir,
            cache_path=creatures_cache_path,
            _lod_cache=lod_entries,
            _hota_entries=hota_entries,
        )
        skills = load_secondary_skills(game_dir, _lod_cache=lod_entries, _hota_entries=hota_entries)
        spells = load_spells(game_dir, _lod_cache=lod_entries)
        artifacts = load_artifacts(game_dir, _lod_cache=lod_entries, _hota_entries=hota_entries)
        town_buildings = load_town_buildings(game_dir, _lod_cache=lod_entries, _hota_entries=hota_entries)
    else:
        creatures = load_creatures(game_dir, cache_path=creatures_cache_path, _lod_cache={}, _hota_entries=[])
        skills = []
        spells = []
        artifacts = []
        town_buildings = {}

    if creatures and skills and spells and artifacts:
        if cache_path:
            payload = {
                "_cache_version": CATALOG_CACHE_VERSION,
                "_source_fingerprint": fingerprint,
                "creatures": [asdict(c) for c in creatures],
                "skills": [asdict(s) for s in skills],
                "spells": [asdict(sp) for sp in spells],
                "artifacts": [asdict(a) for a in artifacts],
                "town_buildings": {
                    str(k): [asdict(b) for b in v] for k, v in town_buildings.items()
                },
            }
            _write_json_atomic(cache_path, payload)
        return {
            "creatures": creatures,
            "skills": skills,
            "spells": spells,
            "artifacts": artifacts,
            "town_buildings": town_buildings,
        }

    # Offline fallback: game files missing or unreadable -> use whatever is in catalog_cache.json
    if cached_raw is not None:
        try:
            parsed = _deserialize_catalog_cache(cached_raw)
        except (ValueError, TypeError, KeyError):
            parsed = None
        if parsed is not None:
            return {
                "creatures": creatures or parsed["creatures"],
                "skills": skills or parsed["skills"],
                "spells": spells or parsed["spells"],
                "artifacts": artifacts or parsed["artifacts"],
                "town_buildings": parsed["town_buildings"] or town_buildings,
            }

    return {
        "creatures": creatures,
        "skills": skills,
        "spells": spells,
        "artifacts": artifacts,
        "town_buildings": town_buildings,
    }
