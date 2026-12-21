"""Safe Win32 memory reader/writer for Heroes of Might and Magic III: HotA."""

from __future__ import annotations

import bisect
import ctypes
import hashlib
import re
import struct
from ctypes import wintypes
from dataclasses import dataclass, field

PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_QUERY_INFORMATION = 0x0400

TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

TARGET_PROCESSES = ("h3hota HD.exe", "h3hota.exe")

# Verified global pointers in h3hota HD.exe / h3hota.exe (image base 0x400000)
ADDR_GAME_MGR = 0x699538
ADDR_ACTIVE_PLAYER = 0x69CCF4
ADDR_HERO_COUNT_IMM = 0x4BD145
ADDR_HERO_LEA_SITE = 0x41C6B2
ADDR_HERO_LEA_DISP = 0x41C6B5

# H3Main offsets
OFF_MAIN_PLAYER_DEAD = 0x1F636
OFF_MAIN_GRAIL_X = 0x1F690
OFF_MAIN_GRAIL_Y = 0x1F692
OFF_MAIN_GRAIL_Z = 0x1F694
OFF_MAIN_HAS_GRAIL = 0x1F696
OFF_MAIN_MAP_FILENAME = 0x1F6D9
OFF_MAIN_MAP_SIZE = 0x1F884
OFF_MAIN_TWO_LEVELS = 0x1F888
OFF_MAIN_MAP_ITEMS = 0x1FC40
OFF_MAIN_PLAYERS = 0x20AD0
OFF_MAIN_TOWNS_VEC = 0x21614
OFF_MAIN_SYNC_START = OFF_MAIN_PLAYER_DEAD
OFF_MAIN_SYNC_END = OFF_MAIN_TOWNS_VEC + 12
MAIN_SYNC_SLICE_SIZE = OFF_MAIN_SYNC_END - OFF_MAIN_SYNC_START

# Precompiled struct codecs for hot paths
_STRUCT_U32 = struct.Struct("<I")
_STRUCT_I32 = struct.Struct("<i")
_STRUCT_I8 = struct.Struct("<b")
_STRUCT_I16 = struct.Struct("<h")
_STRUCT_U16 = struct.Struct("<H")
_STRUCT_U64 = struct.Struct("<Q")
_STRUCT_2U64 = struct.Struct("<QQ")
_STRUCT_3I16 = struct.Struct("<hhh")
_STRUCT_4I8 = struct.Struct("<4b")
_STRUCT_2I8 = struct.Struct("<2b")
_STRUCT_7I32 = struct.Struct("<7i")
_STRUCT_14I32 = struct.Struct("<14i")
_STRUCT_7I16 = struct.Struct("<7h")
_STRUCT_14I16 = struct.Struct("<14h")
_STRUCT_2I32 = struct.Struct("<ii")
_STRUCT_2U32 = struct.Struct("<II")
_STRUCT_3I32 = struct.Struct("<iii")
_STRUCT_3U32 = struct.Struct("<III")
_STRUCT_IIB = struct.Struct("<IIB")
_STRUCT_GRAIL = struct.Struct("<hhBBB")
_STRUCT_NAME_HDR = struct.Struct("<Ii")
_STRUCT_BODY_ARTS = struct.Struct("<38i")
_STRUCT_HERO_MOV_EXP_LVL = struct.Struct("<iih")
_STRUCT_HERO_MAXMOV_EXP_LVL = struct.Struct("<iiih")
_STRUCT_TOWN_BUILT3 = struct.Struct("<QQQ")
_ZERO_SPELLS = b"\x00" * 70
_HERO_HOTA_EXT_CACHE_LIMIT = 1024

# H3MapItem (38 bytes) & H3Town (0x168 bytes) offsets
MAP_ITEM_SIZE = 38
OFF_MAP_ITEM_SETUP = 0x00
OFF_MAP_ITEM_LAND = 0x04
OFF_MAP_ITEM_FLAGS = 0x0C  # uint16 (bit 12 = 0x1000 is entranceTile)
OFF_MAP_ITEM_ACCESS = 0x0D  # uint8 (0x10 is entranceTile)
OFF_MAP_ITEM_OBJ_TYPE = 0x1E  # int32

OBJ_TYPE_HERO = 34
OBJ_TYPE_TOWN = 98

TOWN_SIZE = 0x168
OFF_TOWN_NUMBER = 0x00
OFF_TOWN_OWNER = 0x01
OFF_TOWN_BUILT_THIS_TURN = 0x02
OFF_TOWN_TYPE = 0x04
OFF_TOWN_X = 0x05
OFF_TOWN_Y = 0x06
OFF_TOWN_Z = 0x07
OFF_TOWN_GARRISON_HERO = 0x0C
OFF_TOWN_VISITING_HERO = 0x10
OFF_TOWN_MAGE_LEVEL = 0x14
OFF_TOWN_RECRUITS_BASE = 0x16  # INT16[7] unupgraded
OFF_TOWN_RECRUITS_UPG = 0x24   # INT16[7] upgraded
OFF_TOWN_MANA_VORTEX_AVAIL = 0x33
OFF_TOWN_NAME_PTR = 0xC8
OFF_TOWN_NAME_LEN = 0xCC
OFF_TOWN_GUARDS_TYPES = 0xE0
OFF_TOWN_GUARDS_COUNTS = 0xFC
OFF_TOWN_BUILT = 0x150
OFF_TOWN_BUILT2 = 0x158
OFF_TOWN_BUILDABLE_MASK = 0x160

TERRAIN_NAMES: dict[int, str] = {
    0: "Грязь",
    1: "Песок",
    2: "Трава",
    3: "Снег",
    4: "Болото",
    5: "Камни",
    6: "Подземелье",
    7: "Лава",
    8: "Вода",
    9: "Скала",
    10: "Высокогорье",
    11: "Выжженная земля",
}

# H3Player struct (0x168 bytes) offsets
PLAYER_SIZE = 0x168
OFF_PLAYER_OWNER = 0x00
OFF_PLAYER_NUM_HEROES = 0x01
OFF_PLAYER_RESOURCES = 0x9C
OFF_PLAYER_IS_HUMAN = 0xE2

# H3Hero struct (0x492 bytes) offsets
HERO_SIZE = 0x492
OFF_X = 0x00
OFF_Y = 0x02
OFF_Z = 0x04
OFF_IS_VISIBLE = 0x06
OFF_MIXED_POS = 0x07
OFF_OBJ_TYPE_UNDER = 0x0C
OFF_OBJ_FLAG_UNDER = 0x10
OFF_OBJ_SETUP_UNDER = 0x14
OFF_SPELL_POINTS = 0x18
OFF_ID = 0x1A
OFF_OWNER = 0x22
OFF_NAME = 0x23
OFF_DEST_X = 0x35
OFF_DEST_Y = 0x39
OFF_DEST_Z = 0x3D
OFF_MAX_MOVEMENT = 0x49
OFF_MOVEMENT = 0x4D
OFF_EXPERIENCE = 0x51
OFF_LEVEL = 0x55
OFF_ARMY_TYPES = 0x91
OFF_ARMY_COUNTS = 0xAD
OFF_SEC_SKILL_LEVELS = 0xC9
OFF_SEC_SKILL_ORDERS_SOD = 0xE5
OFF_SEC_SKILL_COUNT = 0x101
OFF_HERO_FLAGS = 0x105
HERO_FLAG_IN_BOAT = 0x40000
OFF_MORALE_BONUS = 0x11A
OFF_LUCK_BONUS = 0x11B
OFF_BODY_ARTIFACTS = 0x12D
OFF_LOCKED_SLOTS = 0x1C6
OFF_BACKPACK_ARTIFACTS = 0x1D4
OFF_BACKPACK_COUNT = 0x3D4
OFF_LEARNED_SPELLS = 0x3EA
OFF_AVAILABLE_SPELLS = 0x430
OFF_PRIMARY_SKILLS = 0x476
OFF_HERO_EXT_PTR = 0x47A
OFF_HERO_EXT_SEC_ORDER = 0x08

SPELL_SLOT_COUNT = 70
BODY_SLOT_COUNT = 19
BACKPACK_CAPACITY = 64
SKILL_COUNT_HOTA = 30
SKILL_COUNT_SOD = 28
MAX_ACTIVE_SKILLS = 8
SPELLBOOK_SLOT = 17
SPELLBOOK_ARTIFACT_ID = 0
LOCKED_ARTIFACT_ID = 145
SCROLL_ARTIFACT_ID = 1

RING_BODY_SLOTS: tuple[int, ...] = (6, 7)
MISC_BODY_SLOTS: tuple[int, ...] = (9, 10, 11, 12, 18)


def is_body_slot_locked(
    body_artifacts: list[tuple[int, int]],
    locked_slots: list[int],
    slot: int,
) -> bool:
    """Return True if hero body slot (0..18) is locked by a combination artifact.

    In H3Hero, hero + 0x1C5 + slotType (1..14) stores per-slotType lock counts,
    so locked_slots[0..13] (at 0x1C6..0x1D3) maps:
      0..5   -> Head..Torso (body slots 0..5)
      6      -> Rings lock count (body slots 6, 7)
      7      -> Feet (body slot 8)
      8      -> Misc lock count (body slots 9, 10, 11, 12, 18)
      9..13  -> War machines & Spellbook (body slots 13..17)
    """
    if not (0 <= slot < BODY_SLOT_COUNT):
        return False
    cur_aid = body_artifacts[slot][0] if slot < len(body_artifacts) else -1
    if cur_aid == LOCKED_ARTIFACT_ID:
        return True
    if cur_aid >= 0:
        return False

    if 0 <= slot <= 5:
        return slot < len(locked_slots) and locked_slots[slot] > 0
    if slot == 8:
        return len(locked_slots) > 7 and locked_slots[7] > 0
    if 13 <= slot <= 17:
        idx = slot - 4
        return idx < len(locked_slots) and locked_slots[idx] > 0
    if slot in RING_BODY_SLOTS:
        locked_cnt = locked_slots[6] if len(locked_slots) > 6 else 0
        if locked_cnt <= 0:
            return False
        empty_rings = [
            s for s in RING_BODY_SLOTS
            if (body_artifacts[s][0] if s < len(body_artifacts) else -1) < 0
        ]
        occ_rings = len(RING_BODY_SLOTS) - len(empty_rings)
        if occ_rings + locked_cnt >= len(RING_BODY_SLOTS):
            return True
        return slot in empty_rings[:locked_cnt]
    if slot in MISC_BODY_SLOTS:
        locked_cnt = locked_slots[8] if len(locked_slots) > 8 else 0
        if locked_cnt <= 0:
            return False
        empty_misc = [
            s for s in MISC_BODY_SLOTS
            if (body_artifacts[s][0] if s < len(body_artifacts) else -1) < 0
        ]
        occ_misc = len(MISC_BODY_SLOTS) - len(empty_misc)
        if occ_misc + locked_cnt >= len(MISC_BODY_SLOTS):
            return True
        return slot in empty_misc[:locked_cnt]
    return False


def compute_locked_body_slots(
    body_artifacts: list[tuple[int, int]],
    locked_slots: list[int],
) -> tuple[bool, ...]:
    """Compute locked flags for all 19 body slots in a single pass (matches is_body_slot_locked)."""
    art_len = len(body_artifacts)
    has_any_lock = any(locked_slots)
    if not has_any_lock:
        return tuple(
            (body_artifacts[s][0] == LOCKED_ARTIFACT_ID) if s < art_len else False
            for s in range(BODY_SLOT_COUNT)
        )

    ls_len = len(locked_slots)
    result = [False] * BODY_SLOT_COUNT

    # Pre-resolve multi-slot lock sets (rings and misc) once
    ring_locked_cnt = locked_slots[6] if ls_len > 6 else 0
    ring_locked_set: set[int] = set()
    if ring_locked_cnt > 0:
        empty_rings = [s for s in RING_BODY_SLOTS if (body_artifacts[s][0] if s < art_len else -1) < 0]
        if (len(RING_BODY_SLOTS) - len(empty_rings)) + ring_locked_cnt >= len(RING_BODY_SLOTS):
            ring_locked_set.update(empty_rings)
        else:
            ring_locked_set.update(empty_rings[:ring_locked_cnt])

    misc_locked_cnt = locked_slots[8] if ls_len > 8 else 0
    misc_locked_set: set[int] = set()
    if misc_locked_cnt > 0:
        empty_misc = [s for s in MISC_BODY_SLOTS if (body_artifacts[s][0] if s < art_len else -1) < 0]
        if (len(MISC_BODY_SLOTS) - len(empty_misc)) + misc_locked_cnt >= len(MISC_BODY_SLOTS):
            misc_locked_set.update(empty_misc)
        else:
            misc_locked_set.update(empty_misc[:misc_locked_cnt])

    for slot in range(BODY_SLOT_COUNT):
        cur_aid = body_artifacts[slot][0] if slot < art_len else -1
        if cur_aid == LOCKED_ARTIFACT_ID:
            result[slot] = True
        elif cur_aid >= 0:
            continue
        elif slot <= 5:
            result[slot] = slot < ls_len and locked_slots[slot] > 0
        elif slot == 8:
            result[slot] = ls_len > 7 and locked_slots[7] > 0
        elif 13 <= slot <= 17:
            idx = slot - 4
            result[slot] = idx < ls_len and locked_slots[idx] > 0
        elif slot in ring_locked_set or slot in misc_locked_set:
            result[slot] = True
    return tuple(result)

MAX_EXPERIENCE = 2_000_000_000


def _build_level_xp_table() -> tuple[int, ...]:
    table = [0, 1000, 2000, 3200, 4600, 6200, 8000, 10000, 12200, 14700, 17500, 20600]
    xp = table[-1]
    diff = table[-1] - table[-2]
    while True:
        diff = int(diff * 1.2)
        xp += diff
        if xp > MAX_EXPERIENCE:
            break
        table.append(xp)
    return tuple(table)


LEVEL_XP_TABLE: tuple[int, ...] = _build_level_xp_table()
MAX_XP_LEVEL: int = len(LEVEL_XP_TABLE)


def xp_for_level(level: int) -> int:
    lvl = max(1, min(MAX_XP_LEVEL, int(level)))
    return LEVEL_XP_TABLE[lvl - 1]


def level_for_xp(experience: int) -> int:
    xp = max(0, min(MAX_EXPERIENCE, int(experience)))
    return max(1, min(MAX_XP_LEVEL, bisect.bisect_right(LEVEL_XP_TABLE, xp)))

BODY_SLOT_NAMES: tuple[str, ...] = (
    "Голова",
    "Плечи",
    "Шея",
    "Правая рука",
    "Левая рука",
    "Торс",
    "Правое кольцо",
    "Левое кольцо",
    "Ноги",
    "Разное 1",
    "Разное 2",
    "Разное 3",
    "Разное 4",
    "Баллиста / Пушка",
    "Подвода",
    "Палатка",
    "Катапульта",
    "Книга заклинаний",
    "Разное 5",
)

RESOURCE_NAMES: tuple[str, ...] = (
    "Дерево",
    "Ртуть",
    "Руда",
    "Сера",
    "Кристаллы",
    "Самоцветы",
    "Золото",
)

PLAYER_COLORS: dict[int, tuple[str, str]] = {
    0: ("Красный", "#e05a5a"),
    1: ("Синий", "#5a9be0"),
    2: ("Коричневый", "#b88456"),
    3: ("Зелёный", "#5cc46e"),
    4: ("Оранжевый", "#e8944a"),
    5: ("Фиолетовый", "#b370e0"),
    6: ("Бирюзовый", "#4ac4c4"),
    7: ("Розовый", "#e878b8"),
}


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", ctypes.c_void_p),
        ("szModule", wintypes.WCHAR * 256),
        ("szExePath", wintypes.WCHAR * 260),
    ]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.Module32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32FirstW.restype = wintypes.BOOL
kernel32.Module32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32NextW.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.ReadProcessMemory.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.ReadProcessMemory.restype = wintypes.BOOL
kernel32.WriteProcessMemory.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.WriteProcessMemory.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.restype = wintypes.BOOL


@dataclass
class HeroData:
    index: int
    hero_id: int
    owner: int
    name: str
    level: int
    x: int
    y: int
    z: int
    attack: int
    defense: int
    spell_power: int
    knowledge: int
    army_types: list[int]
    army_counts: list[int]
    spell_points: int = 0
    max_movement: int = 0
    movement: int = 0
    experience: int = 0
    morale_bonus: int = 0
    luck_bonus: int = 0
    sec_skill_levels: list[int] = field(default_factory=lambda: [0] * SKILL_COUNT_HOTA)
    sec_skill_orders: list[int] = field(default_factory=lambda: [0] * SKILL_COUNT_HOTA)
    sec_skill_count: int = 0
    body_artifacts: list[tuple[int, int]] = field(
        default_factory=lambda: [(-1, -1)] * BODY_SLOT_COUNT
    )
    locked_slots: list[int] = field(default_factory=lambda: [0] * 14)
    backpack_artifacts: list[tuple[int, int]] = field(default_factory=list)
    learned_spells: list[int] = field(default_factory=lambda: [0] * SPELL_SLOT_COUNT)
    available_spells: list[int] = field(default_factory=lambda: [0] * SPELL_SLOT_COUNT)

    def clone(self) -> HeroData:
        return HeroData(
            index=self.index,
            hero_id=self.hero_id,
            owner=self.owner,
            name=self.name,
            level=self.level,
            x=self.x,
            y=self.y,
            z=self.z,
            attack=self.attack,
            defense=self.defense,
            spell_power=self.spell_power,
            knowledge=self.knowledge,
            army_types=list(self.army_types),
            army_counts=list(self.army_counts),
            spell_points=self.spell_points,
            max_movement=self.max_movement,
            movement=self.movement,
            experience=self.experience,
            morale_bonus=self.morale_bonus,
            luck_bonus=self.luck_bonus,
            sec_skill_levels=list(self.sec_skill_levels),
            sec_skill_orders=list(self.sec_skill_orders),
            sec_skill_count=self.sec_skill_count,
            body_artifacts=list(self.body_artifacts),
            locked_slots=list(self.locked_slots),
            backpack_artifacts=list(self.backpack_artifacts),
            learned_spells=list(self.learned_spells),
            available_spells=list(self.available_spells),
        )


@dataclass
class PlayerData:
    owner: int
    num_heroes: int
    is_human: bool
    resources: list[int]

    def clone(self) -> PlayerData:
        return PlayerData(
            owner=self.owner,
            num_heroes=self.num_heroes,
            is_human=self.is_human,
            resources=list(self.resources),
        )


@dataclass
class GrailInfo:
    has_grail: bool
    x: int
    y: int
    z: int
    land: int = -1
    land_name: str = ""


@dataclass
class TownMapMarker:
    owner: int
    town_type: int
    x: int
    y: int
    z: int


@dataclass
class TownData:
    index: int
    number: int
    owner: int
    town_type: int
    name: str
    x: int
    y: int
    z: int
    built_this_turn: bool
    mana_vortex_available: bool
    mage_level: int
    garrison_hero_id: int
    visiting_hero_id: int
    recruits_base: list[int]
    recruits_upg: list[int]
    army_types: list[int]
    army_counts: list[int]
    built: int
    built2: int
    buildable_mask: int

    def clone(self) -> TownData:
        return TownData(
            index=self.index,
            number=self.number,
            owner=self.owner,
            town_type=self.town_type,
            name=self.name,
            x=self.x,
            y=self.y,
            z=self.z,
            built_this_turn=self.built_this_turn,
            mana_vortex_available=self.mana_vortex_available,
            mage_level=self.mage_level,
            garrison_hero_id=self.garrison_hero_id,
            visiting_hero_id=self.visiting_hero_id,
            recruits_base=list(self.recruits_base),
            recruits_upg=list(self.recruits_upg),
            army_types=list(self.army_types),
            army_counts=list(self.army_counts),
            built=self.built,
            built2=self.built2,
            buildable_mask=self.buildable_mask,
        )


@dataclass
class MapSnapshot:
    map_size: int
    has_underground: bool
    grail: GrailInfo
    layers: list[bytes] = field(default_factory=list)
    towns: list[TownMapMarker] = field(default_factory=list)


def _find_game_process() -> tuple[int, str] | None:
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE:
        return None
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            return None
        found: dict[str, int] = {}
        while True:
            exe = entry.szExeFile
            for target in TARGET_PROCESSES:
                if exe.lower() == target.lower() and target not in found:
                    found[target] = entry.th32ProcessID
            if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                break
        for target in TARGET_PROCESSES:
            if target in found:
                return found[target], target
        return None
    finally:
        kernel32.CloseHandle(snap)


def _find_module(pid: int, module_name: str) -> tuple[int, int] | None:
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if snap == INVALID_HANDLE_VALUE:
        return None
    try:
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(MODULEENTRY32W)
        if not kernel32.Module32FirstW(snap, ctypes.byref(me)):
            return None
        while True:
            if me.szModule.lower() == module_name.lower():
                return int(me.modBaseAddr or 0), int(me.modBaseSize)
            if not kernel32.Module32NextW(snap, ctypes.byref(me)):
                break
        return None
    finally:
        kernel32.CloseHandle(snap)


class HotABridge:
    """Reads and edits Heroes 3 HotA hero and player structures safely in live memory."""

    def __init__(self) -> None:
        self.pid: int | None = None
        self.process_name: str = ""
        self.handle: int | None = None
        self.world_addr: int = 0
        self.heroes_base: int = 0
        self.hero_count: int = 0
        self.session_tiles_ptr: int = 0
        self._hero_ext_session_key: tuple[int | None, int, int, int] = ()
        self._hero_ext_order_ptrs: dict[int, int] = {}

    def _invalidate_session_caches(self) -> None:
        self._hero_ext_session_key = ()
        self._hero_ext_order_ptrs.clear()

    def _ensure_hero_ext_cache_session(self) -> None:
        key = (self.pid, self.world_addr, self.heroes_base, self.session_tiles_ptr)
        if key != self._hero_ext_session_key or len(self._hero_ext_order_ptrs) > _HERO_HOTA_EXT_CACHE_LIMIT:
            self._hero_ext_order_ptrs.clear()
            self._hero_ext_session_key = key

    def close(self) -> None:
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None
        self.pid = None
        self.process_name = ""
        self.world_addr = 0
        self.heroes_base = 0
        self.hero_count = 0
        self.session_tiles_ptr = 0
        self._invalidate_session_caches()

    def _read_bytes(self, addr: int, size: int) -> bytes:
        if size < 0:
            raise ValueError("Размер чтения памяти не может быть отрицательным.")
        if not self.handle or addr <= 0:
            raise RuntimeError("Процесс игры не открыт.")
        if size == 0:
            return b""
        buf = ctypes.create_string_buffer(size)
        read = ctypes.c_size_t(0)
        ok = kernel32.ReadProcessMemory(self.handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(read))
        if not ok or read.value != size:
            err = ctypes.get_last_error()
            raise RuntimeError(f"Ошибка чтения памяти по адресу 0x{addr:08X} (WinErr {err}).")
        return buf.raw

    def _write_bytes(self, addr: int, data: bytes) -> None:
        if not self.handle or addr <= 0:
            raise RuntimeError("Процесс игры не открыт.")
        buf = ctypes.create_string_buffer(data, len(data))
        written = ctypes.c_size_t(0)
        ok = kernel32.WriteProcessMemory(self.handle, ctypes.c_void_p(addr), buf, len(data), ctypes.byref(written))
        if not ok or written.value != len(data):
            err = ctypes.get_last_error()
            raise RuntimeError(f"Ошибка записи памяти по адресу 0x{addr:08X} (WinErr {err}).")

    def _read_u32(self, addr: int) -> int:
        return _STRUCT_U32.unpack(self._read_bytes(addr, 4))[0]

    def _read_i32(self, addr: int) -> int:
        return _STRUCT_I32.unpack(self._read_bytes(addr, 4))[0]

    def _read_scattered(self, regions: list[tuple[int, int]]) -> dict[int, bytes]:
        """Batch-read scattered small regions, coalescing reads within the same 4KB page.

        Falls back to individual reads if a coalesced span raises RuntimeError (e.g. partial mock memory).
        """
        if not regions:
            return {}
        by_addr: dict[int, int] = {}
        for addr, size in regions:
            if addr >= 0x10000 and size > 0:
                prev = by_addr.get(addr, 0)
                if size > prev:
                    by_addr[addr] = size
        if not by_addr:
            return {}

        sorted_items = sorted(by_addr.items())
        result: dict[int, bytes] = {}

        batch_items: list[tuple[int, int]] = []
        batch_start = 0
        batch_end = 0
        batch_page = -1

        def _flush() -> None:
            if not batch_items:
                return
            if len(batch_items) == 1:
                a, s = batch_items[0]
                try:
                    result[a] = self._read_bytes(a, s)
                except RuntimeError:
                    pass
                return
            try:
                span = self._read_bytes(batch_start, batch_end - batch_start)
                for a, s in batch_items:
                    off = a - batch_start
                    result[a] = span[off : off + s]
                return
            except RuntimeError:
                pass
            for a, s in batch_items:
                try:
                    result[a] = self._read_bytes(a, s)
                except RuntimeError:
                    pass

        for addr, size in sorted_items:
            end = addr + size
            start_page = addr >> 12
            end_page = (end - 1) >> 12
            if (
                batch_items
                and start_page == batch_page
                and end_page == batch_page
                and ((batch_end - 1) >> 12) == batch_page
            ):
                if end > batch_end:
                    batch_end = end
                batch_items.append((addr, size))
            else:
                _flush()
                batch_items = [(addr, size)]
                batch_start = addr
                batch_end = end
                batch_page = start_page if start_page == end_page else -1
        _flush()
        return result

    @staticmethod
    def _verify_hero_block(block: bytes, count: int) -> bool:
        if not (156 <= count <= 512) or len(block) < HERO_SIZE + 0x34:
            return False
        for idx in (0, 1):
            off = idx * HERO_SIZE
            hid = _STRUCT_I32.unpack_from(block, off + OFF_ID)[0]
            owner = _STRUCT_I8.unpack_from(block, off + OFF_OWNER)[0]
            name_start = off + OFF_NAME
            nul = block.find(b"\x00", name_start, name_start + 13)
            name_len = (nul - name_start) if nul != -1 else 13
            if hid != idx or owner < -1 or owner > 7 or name_len <= 0:
                return False
        return True

    def _verify_hero_array(self, base: int, count: int) -> bool:
        if base < 0x10000 or not (156 <= count <= 512):
            return False
        try:
            raw = self._read_bytes(base, HERO_SIZE + 0x34)
            return self._verify_hero_block(raw, count)
        except RuntimeError:
            return False

    def _resolve_heroes_via_hota_dll(self) -> tuple[int, int] | None:
        if not self.pid:
            return None
        mod = _find_module(self.pid, "HotA.dll")
        if not mod:
            return None
        mod_base, mod_size = mod
        scan_len = min(mod_size, 0x280000)
        try:
            mem = self._read_bytes(mod_base, scan_len)
        except RuntimeError:
            return None

        pat = re.compile(
            rb"\x69\x05(.{4})\x92\x04\x00\x00\x50\xa1\x38\x95\x69\x00\x05\x20\x16\x02\x00\x50\xe8.{4}\x8b\xf0\x56\xe8.{4}\xa1(.{4})\xc1\xe0\x02\x6a\x00\x50\xa1(.{4})\xc1\xe0\x02\x50\x89\x35(.{4})",
            re.DOTALL,
        )
        m = pat.search(mem)
        if not m:
            return None

        cnt_addr = struct.unpack("<I", m.group(1))[0]
        ptr_addr = struct.unpack("<I", m.group(4))[0]
        try:
            count = self._read_i32(cnt_addr)
            heroes_base = self._read_u32(ptr_addr)
        except RuntimeError:
            return None
        if self._verify_hero_array(heroes_base, count):
            return heroes_base, count
        return None

    def _resolve_heroes_via_engine_patch(self, world: int) -> tuple[int, int] | None:
        try:
            hero_count = self._read_i32(ADDR_HERO_COUNT_IMM)
            lea_bytes = self._read_bytes(ADDR_HERO_LEA_SITE, 3)
            if lea_bytes == b"\x8d\xb4\x50":
                disp32 = self._read_u32(ADDR_HERO_LEA_DISP)
                heroes_base = (world + disp32) & 0xFFFFFFFF
                if self._verify_hero_array(heroes_base, hero_count):
                    return heroes_base, hero_count
        except RuntimeError:
            pass
        return None

    def connect(self) -> tuple[bool, str]:
        self.close()
        proc = _find_game_process()
        if not proc:
            return False, "Игра не запущена (ожидание h3hota HD.exe / h3hota.exe)"

        pid, name = proc
        access = PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION | PROCESS_QUERY_INFORMATION
        handle = kernel32.OpenProcess(access, False, pid)
        if not handle:
            err = ctypes.get_last_error()
            return False, f"Не удалось открыть процесс {name} (WinErr {err}). Попробуйте запуск от администратора."

        self.pid = pid
        self.process_name = name
        self.handle = handle

        try:
            world = self._read_u32(ADDR_GAME_MGR)
        except RuntimeError as exc:
            self.close()
            return False, str(exc)

        if world < 0x10000:
            self.close()
            return False, f"Подключено к {name}, но партия не загружена (зайдите на карту)."

        self.world_addr = world

        resolved = self._resolve_heroes_via_engine_patch(world)
        if not resolved:
            resolved = self._resolve_heroes_via_hota_dll()
        if not resolved:
            fallback_base = (world + 0x21620) & 0xFFFFFFFF
            if self._verify_hero_array(fallback_base, 156):
                resolved = (fallback_base, 156)

        if not resolved:
            self.close()
            return False, f"Партия не найдена в памяти {name} (начните или загрузите игру)."

        self.heroes_base, self.hero_count = resolved
        try:
            self.session_tiles_ptr = self._read_u32(world + OFF_MAIN_MAP_ITEMS)
        except RuntimeError:
            self.session_tiles_ptr = 0
        return True, f"Подключено: {name} (PID {pid}, героев в базе: {self.hero_count})"

    def get_session_signature(self) -> tuple[int | None, int, int, int, str]:
        tiles_ptr = 0
        map_name = ""
        if self.handle and self.world_addr:
            try:
                tiles_ptr = self._read_u32(self.world_addr + OFF_MAIN_MAP_ITEMS)
            except RuntimeError:
                tiles_ptr = 0
            try:
                raw_name = self._read_bytes(self.world_addr + OFF_MAIN_MAP_FILENAME, 128)
                map_name = raw_name.split(b"\x00", 1)[0].decode("cp1251", errors="replace")
            except RuntimeError:
                map_name = ""
        return (self.pid, self.world_addr, self.heroes_base, tiles_ptr, map_name)

    def verify_session(self) -> bool:
        if not self.handle or not self.world_addr or not self.heroes_base:
            return False
        try:
            world = self._read_u32(ADDR_GAME_MGR)
        except RuntimeError:
            self._invalidate_session_caches()
            return False
        if world != self.world_addr:
            self._invalidate_session_caches()
            return False
        if self.session_tiles_ptr != 0:
            try:
                if self._read_u32(self.world_addr + OFF_MAIN_MAP_ITEMS) != self.session_tiles_ptr:
                    self._invalidate_session_caches()
                    return False
            except RuntimeError:
                self._invalidate_session_caches()
                return False
        ok = self._verify_hero_array(self.heroes_base, self.hero_count)
        if not ok:
            self._invalidate_session_caches()
        return ok

    def verify_session_and_signature(
        self, expected_session_key: tuple[int | None, int, int, int, str] | tuple[()]
    ) -> bool:
        """Combined verify_session + session signature check in 3 reads (instead of 6)."""
        if not self.handle or not self.world_addr or not self.heroes_base:
            return False
        try:
            world = self._read_u32(ADDR_GAME_MGR)
        except RuntimeError:
            self._invalidate_session_caches()
            return False
        if world != self.world_addr:
            self._invalidate_session_caches()
            return False

        try:
            span_len = (OFF_MAIN_MAP_ITEMS + 4) - OFF_MAIN_MAP_FILENAME
            raw = self._read_bytes(self.world_addr + OFF_MAIN_MAP_FILENAME, span_len)
        except RuntimeError:
            self._invalidate_session_caches()
            return False

        tiles_ptr = _STRUCT_U32.unpack_from(raw, OFF_MAIN_MAP_ITEMS - OFF_MAIN_MAP_FILENAME)[0]
        if self.session_tiles_ptr != 0 and tiles_ptr != self.session_tiles_ptr:
            self._invalidate_session_caches()
            return False

        if expected_session_key:
            nul = raw.find(b"\x00", 0, 128)
            map_name = raw[: (nul if nul != -1 else 128)].decode("cp1251", errors="replace")
            if (self.pid, self.world_addr, self.heroes_base, tiles_ptr, map_name) != expected_session_key:
                self._invalidate_session_caches()
                return False

        ok = self._verify_hero_array(self.heroes_base, self.hero_count)
        if not ok:
            self._invalidate_session_caches()
        return ok

    def get_active_player(self) -> int:
        if not self.handle:
            return -1
        try:
            p = self._read_i32(ADDR_ACTIVE_PLAYER)
            return p if 0 <= p <= 7 else -1
        except RuntimeError:
            return -1

    def _get_sec_skill_order_location(self, hero_index: int, hero_raw: bytes | None = None) -> tuple[int, int]:
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        if hero_raw is not None:
            ext_ptr = struct.unpack_from("<I", hero_raw, OFF_HERO_EXT_PTR)[0]
        else:
            ext_ptr = self._read_u32(hero_addr + OFF_HERO_EXT_PTR)
        if ext_ptr >= 0x10000:
            try:
                order_ptr = self._read_u32(ext_ptr + OFF_HERO_EXT_SEC_ORDER)
                if order_ptr >= 0x10000:
                    return order_ptr, SKILL_COUNT_HOTA
            except RuntimeError:
                pass
        return hero_addr + OFF_SEC_SKILL_ORDERS_SOD, SKILL_COUNT_SOD

    def _read_sec_skill_orders(self, hero_index: int, hero_raw: bytes, offset: int = 0) -> tuple[list[int], bool]:
        ext_ptr = _STRUCT_U32.unpack_from(hero_raw, offset + OFF_HERO_EXT_PTR)[0]
        if ext_ptr >= 0x10000:
            self._ensure_hero_ext_cache_session()
            cached_order_ptr = self._hero_ext_order_ptrs.get(ext_ptr)
            if cached_order_ptr is not None:
                try:
                    return list(self._read_bytes(cached_order_ptr, SKILL_COUNT_HOTA)), True
                except RuntimeError:
                    self._hero_ext_order_ptrs.pop(ext_ptr, None)
            try:
                order_ptr = self._read_u32(ext_ptr + OFF_HERO_EXT_SEC_ORDER)
                if order_ptr >= 0x10000:
                    orders = list(self._read_bytes(order_ptr, SKILL_COUNT_HOTA))
                    self._hero_ext_order_ptrs[ext_ptr] = order_ptr
                    return orders, True
            except RuntimeError:
                pass
        sod_start = offset + OFF_SEC_SKILL_ORDERS_SOD
        sod_orders = list(hero_raw[sod_start : sod_start + SKILL_COUNT_SOD])
        return sod_orders + [0, 0], False

    def _read_sec_skill_orders_batch(
        self, block: bytes, hero_offsets: list[tuple[int, int]]
    ) -> list[tuple[list[int], bool]]:
        """Batch-read HotA secondary skill order arrays for active heroes using session cache + page coalescing."""
        self._ensure_hero_ext_cache_session()
        ext_ptrs: list[int] = []
        missing_ext_regions: list[tuple[int, int]] = []
        for _idx, off in hero_offsets:
            ext_ptr = _STRUCT_U32.unpack_from(block, off + OFF_HERO_EXT_PTR)[0]
            ext_ptrs.append(ext_ptr)
            if ext_ptr >= 0x10000 and ext_ptr not in self._hero_ext_order_ptrs:
                missing_ext_regions.append((ext_ptr + OFF_HERO_EXT_SEC_ORDER, 4))

        if missing_ext_regions:
            ext_data = self._read_scattered(missing_ext_regions)
            for ext_ptr in ext_ptrs:
                if ext_ptr >= 0x10000 and ext_ptr not in self._hero_ext_order_ptrs:
                    raw_ptr = ext_data.get(ext_ptr + OFF_HERO_EXT_SEC_ORDER)
                    if raw_ptr and len(raw_ptr) == 4:
                        order_ptr = _STRUCT_U32.unpack(raw_ptr)[0]
                        if order_ptr >= 0x10000:
                            self._hero_ext_order_ptrs[ext_ptr] = order_ptr

        order_regions: list[tuple[int, int]] = []
        resolved_order_ptrs: list[int] = []
        for ext_ptr in ext_ptrs:
            optr = self._hero_ext_order_ptrs.get(ext_ptr, 0) if ext_ptr >= 0x10000 else 0
            resolved_order_ptrs.append(optr)
            if optr >= 0x10000:
                order_regions.append((optr, SKILL_COUNT_HOTA))

        order_data = self._read_scattered(order_regions) if order_regions else {}

        results: list[tuple[list[int], bool]] = []
        for (idx, off), ext_ptr, optr in zip(hero_offsets, ext_ptrs, resolved_order_ptrs):
            if optr >= 0x10000:
                raw_orders = order_data.get(optr)
                if raw_orders is not None and len(raw_orders) == SKILL_COUNT_HOTA:
                    results.append((list(raw_orders), True))
                    continue
                # Cached pointer failed -> evict and retry once via single-hero fallback
                self._hero_ext_order_ptrs.pop(ext_ptr, None)
                results.append(self._read_sec_skill_orders(idx, block, off))
                continue
            sod_start = off + OFF_SEC_SKILL_ORDERS_SOD
            sod_orders = list(block[sod_start : sod_start + SKILL_COUNT_SOD])
            results.append((sod_orders + [0, 0], False))
        return results

    def _parse_hero(
        self,
        index: int,
        raw: bytes,
        offset: int = 0,
        *,
        sec_skill_orders: list[int] | None = None,
        has_hota_ext: bool | None = None,
    ) -> HeroData:
        x, y, z = _STRUCT_3I16.unpack_from(raw, offset + OFF_X)
        spell_points = _STRUCT_I16.unpack_from(raw, offset + OFF_SPELL_POINTS)[0]
        hero_id = _STRUCT_I32.unpack_from(raw, offset + OFF_ID)[0]
        owner = _STRUCT_I8.unpack_from(raw, offset + OFF_OWNER)[0]
        name_start = offset + OFF_NAME
        nul = raw.find(b"\x00", name_start, name_start + 13)
        name_bytes = raw[name_start : (nul if nul != -1 else name_start + 13)]
        name = name_bytes.decode("cp1251", errors="replace")
        max_movement, movement, experience, level = _STRUCT_HERO_MAXMOV_EXP_LVL.unpack_from(
            raw, offset + OFF_MAX_MOVEMENT
        )
        army_types = list(_STRUCT_7I32.unpack_from(raw, offset + OFF_ARMY_TYPES))
        army_counts = list(_STRUCT_7I32.unpack_from(raw, offset + OFF_ARMY_COUNTS))
        if sec_skill_orders is None or has_hota_ext is None:
            sec_skill_orders, has_hota_ext = self._read_sec_skill_orders(index, raw, offset)
        lvl_start = offset + OFF_SEC_SKILL_LEVELS
        if has_hota_ext:
            sec_skill_levels = list(raw[lvl_start : lvl_start + SKILL_COUNT_HOTA])
        else:
            sec_skill_levels = list(raw[lvl_start : lvl_start + SKILL_COUNT_SOD]) + [0, 0]
        sec_skill_count = _STRUCT_I32.unpack_from(raw, offset + OFF_SEC_SKILL_COUNT)[0]
        morale_bonus, luck_bonus = _STRUCT_2I8.unpack_from(raw, offset + OFF_MORALE_BONUS)

        body_vals = _STRUCT_BODY_ARTS.unpack_from(raw, offset + OFF_BODY_ARTIFACTS)
        body_artifacts = [(body_vals[i], body_vals[i + 1]) for i in range(0, BODY_SLOT_COUNT * 2, 2)]

        lock_start = offset + OFF_LOCKED_SLOTS
        locked_slots = list(raw[lock_start : lock_start + 14])

        bp_count = raw[offset + OFF_BACKPACK_COUNT]
        if bp_count > BACKPACK_CAPACITY:
            bp_count = BACKPACK_CAPACITY
        backpack_artifacts: list[tuple[int, int]] = []
        if bp_count > 0:
            bp_vals = struct.unpack_from(f"<{bp_count * 2}i", raw, offset + OFF_BACKPACK_ARTIFACTS)
            for i in range(0, bp_count * 2, 2):
                aid = bp_vals[i]
                if aid >= 0:
                    backpack_artifacts.append((aid, bp_vals[i + 1]))

        ls_start = offset + OFF_LEARNED_SPELLS
        ls_raw = raw[ls_start : ls_start + SPELL_SLOT_COUNT]
        learned_spells = [0] * SPELL_SLOT_COUNT if ls_raw == _ZERO_SPELLS else [1 if b else 0 for b in ls_raw]

        as_start = offset + OFF_AVAILABLE_SPELLS
        as_raw = raw[as_start : as_start + SPELL_SLOT_COUNT]
        available_spells = [0] * SPELL_SLOT_COUNT if as_raw == _ZERO_SPELLS else [1 if b else 0 for b in as_raw]

        atk, dfn, pwr, knw = _STRUCT_4I8.unpack_from(raw, offset + OFF_PRIMARY_SKILLS)

        return HeroData(
            index=index,
            hero_id=hero_id,
            owner=owner,
            name=name,
            level=level,
            x=x,
            y=y,
            z=z,
            attack=atk,
            defense=dfn,
            spell_power=pwr,
            knowledge=knw,
            army_types=army_types,
            army_counts=army_counts,
            spell_points=spell_points,
            max_movement=max_movement,
            movement=movement,
            experience=experience,
            morale_bonus=morale_bonus,
            luck_bonus=luck_bonus,
            sec_skill_levels=sec_skill_levels,
            sec_skill_orders=sec_skill_orders,
            sec_skill_count=sec_skill_count,
            body_artifacts=body_artifacts,
            locked_slots=locked_slots,
            backpack_artifacts=backpack_artifacts,
            learned_spells=learned_spells,
            available_spells=available_spells,
        )

    def get_hero(self, index: int) -> HeroData | None:
        if not self.handle or not self.heroes_base or not (0 <= index < self.hero_count):
            return None
        raw = self._read_bytes(self.heroes_base + index * HERO_SIZE, HERO_SIZE)
        return self._parse_hero(index, raw)

    def _parse_active_heroes_from_block(self, block: bytes) -> list[HeroData]:
        active_entries: list[tuple[int, int]] = []
        for idx in range(self.hero_count):
            off = idx * HERO_SIZE
            # Signed byte 0..7 equals unsigned byte 0..7
            if block[off + OFF_OWNER] <= 7:
                active_entries.append((idx, off))
        if not active_entries:
            return []
        orders_list = self._read_sec_skill_orders_batch(block, active_entries)
        return [
            self._parse_hero(idx, block, off, sec_skill_orders=orders, has_hota_ext=has_ext)
            for (idx, off), (orders, has_ext) in zip(active_entries, orders_list)
        ]

    def get_active_heroes(
        self, active_player: int | None = None, *, sort_heroes: bool = True
    ) -> list[HeroData]:
        if not self.handle or not self.heroes_base or self.hero_count <= 0:
            return []
        block = self._read_bytes(self.heroes_base, self.hero_count * HERO_SIZE)
        active = self._parse_active_heroes_from_block(block)
        if sort_heroes:
            ap = self.get_active_player() if active_player is None else active_player
            active.sort(
                key=lambda h: (0 if h.owner == ap else 1, h.owner, -h.level, -h.experience, h.name, h.index)
            )
        return active

    def set_primary_skills(
        self, hero_index: int, attack: int, defense: int, spell_power: int, knowledge: int
    ) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        vals = [max(0, min(127, int(v))) for v in (attack, defense, spell_power, knowledge)]
        addr = self.heroes_base + hero_index * HERO_SIZE + OFF_PRIMARY_SKILLS
        self._write_bytes(addr, struct.pack("<4b", *vals))

    def set_hero_stats(
        self,
        hero_index: int,
        *,
        experience: int,
        level: int,
        spell_points: int,
        movement: int,
        max_movement: int | None = None,
        morale_bonus: int | None = None,
        luck_bonus: int | None = None,
    ) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        exp = max(0, min(2_000_000_000, int(experience)))
        lvl = max(1, min(1000, int(level)))
        mana = max(0, min(30000, int(spell_points)))
        mov = max(0, min(999999, int(movement)))

        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        self._write_bytes(hero_addr + OFF_SPELL_POINTS, _STRUCT_I16.pack(mana))
        if max_movement is not None:
            max_mov = max(0, min(999999, int(max_movement)))
            self._write_bytes(
                hero_addr + OFF_MAX_MOVEMENT,
                _STRUCT_HERO_MAXMOV_EXP_LVL.pack(max_mov, mov, exp, lvl),
            )
        else:
            self._write_bytes(
                hero_addr + OFF_MOVEMENT,
                _STRUCT_HERO_MOV_EXP_LVL.pack(mov, exp, lvl),
            )
        if morale_bonus is not None and luck_bonus is not None:
            mor = max(-127, min(127, int(morale_bonus)))
            lck = max(-127, min(127, int(luck_bonus)))
            self._write_bytes(hero_addr + OFF_MORALE_BONUS, _STRUCT_2I8.pack(mor, lck))
        elif morale_bonus is not None:
            mor = max(-127, min(127, int(morale_bonus)))
            self._write_bytes(hero_addr + OFF_MORALE_BONUS, _STRUCT_I8.pack(mor))
        elif luck_bonus is not None:
            lck = max(-127, min(127, int(luck_bonus)))
            self._write_bytes(hero_addr + OFF_LUCK_BONUS, _STRUCT_I8.pack(lck))

    def set_army_slot(
        self,
        hero_index: int,
        slot: int,
        creature_id: int,
        count: int,
        *,
        valid_ids: set[int] | None = None,
        prevent_empty_army: bool = True,
    ) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        if not (0 <= slot < 7):
            raise ValueError("Слот армии должен быть от 0 до 6.")

        cid = int(creature_id)
        cnt = int(count)
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        if cid < 0 or cnt <= 0:
            if prevent_empty_army:
                army_raw = self._read_bytes(hero_addr + OFF_ARMY_TYPES, 56)
                army_vals = _STRUCT_14I32.unpack(army_raw)
                other_occupied = sum(
                    1
                    for i in range(7)
                    if i != slot and army_vals[i] >= 0 and army_vals[i + 7] > 0
                )
                if other_occupied == 0:
                    raise ValueError(
                        "Нельзя удалить последний отряд героя — в игре это может вызвать вылет."
                    )
            cid = -1
            cnt = 0
        else:
            if valid_ids is not None:
                if cid not in valid_ids:
                    raise ValueError(f"Недопустимый ID существа: {cid}.")
            elif not (0 <= cid < 512):
                raise ValueError(f"Недопустимый ID существа: {cid}.")
            cnt = min(cnt, 2_000_000_000)

        self._write_bytes(hero_addr + OFF_ARMY_TYPES + slot * 4, _STRUCT_I32.pack(cid))
        self._write_bytes(hero_addr + OFF_ARMY_COUNTS + slot * 4, _STRUCT_I32.pack(cnt))

    def add_creatures(
        self, hero_index: int, creature_id: int, count: int, preferred_slot: int | None = None
    ) -> tuple[bool, str]:
        hero = self.get_hero(hero_index)
        if not hero:
            return False, "Герой не найден в памяти."
        if count <= 0:
            return False, "Количество должно быть больше нуля."

        if preferred_slot is not None and 0 <= preferred_slot < 7:
            cur_id = hero.army_types[preferred_slot]
            cur_cnt = hero.army_counts[preferred_slot]
            if cur_id == creature_id and cur_cnt > 0:
                new_cnt = min(2_000_000_000, cur_cnt + count)
                self.set_army_slot(hero_index, preferred_slot, creature_id, new_cnt)
                return True, f"Добавлено +{count} в слот {preferred_slot + 1} (итого {new_cnt})."
            if cur_id < 0 or cur_cnt <= 0:
                new_cnt = min(2_000_000_000, count)
                self.set_army_slot(hero_index, preferred_slot, creature_id, new_cnt)
                return True, f"Выдано {new_cnt} в пустой слот {preferred_slot + 1}."

        for idx in range(7):
            if hero.army_types[idx] == creature_id and hero.army_counts[idx] > 0:
                new_cnt = min(2_000_000_000, hero.army_counts[idx] + count)
                self.set_army_slot(hero_index, idx, creature_id, new_cnt)
                return True, f"Прибавлено +{count} к отряду в слоте {idx + 1} (итого {new_cnt})."
        for idx in range(7):
            if hero.army_types[idx] < 0 or hero.army_counts[idx] <= 0:
                new_cnt = min(2_000_000_000, count)
                self.set_army_slot(hero_index, idx, creature_id, new_cnt)
                return True, f"Добавлено {new_cnt} в свободный слот {idx + 1}."

        return False, "Все 7 слотов армии заняты другими существами. Выберите слот для замены."

    def set_secondary_skill(self, hero_index: int, skill_id: int, level: int) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        lvl = int(level)
        if not (0 <= lvl <= 3):
            raise ValueError("Уровень навыка должен быть от 0 до 3.")

        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        raw = self._read_bytes(hero_addr, HERO_SIZE)
        order_addr, max_skills = self._get_sec_skill_order_location(hero_index, raw)
        if not (0 <= skill_id < max_skills):
            raise ValueError(f"Недопустимый ID навыка: {skill_id}.")

        levels = list(raw[OFF_SEC_SKILL_LEVELS : OFF_SEC_SKILL_LEVELS + max_skills])
        orders = list(self._read_bytes(order_addr, max_skills))

        # Re-normalize existing display slots so invariants stay strict
        learned_ids = [i for i in range(max_skills) if levels[i] > 0]
        learned_ids.sort(key=lambda i: (orders[i] if orders[i] > 0 else 999, i))
        orders = [0] * max_skills
        for slot_num, sid in enumerate(learned_ids, start=1):
            orders[sid] = slot_num
        active_count = len(learned_ids)

        old_lvl = levels[skill_id]
        if old_lvl == 0 and lvl > 0:
            if active_count >= MAX_ACTIVE_SKILLS:
                raise ValueError("У героя уже максимум 8 вторичных навыков.")
            levels[skill_id] = lvl
            orders[skill_id] = active_count + 1
        elif old_lvl > 0 and lvl > 0:
            levels[skill_id] = lvl
        elif old_lvl > 0 and lvl == 0:
            removed_slot = orders[skill_id]
            levels[skill_id] = 0
            orders[skill_id] = 0
            for i in range(max_skills):
                if orders[i] > removed_slot:
                    orders[i] -= 1

        new_count = sum(1 for v in levels if v > 0)
        self._write_bytes(hero_addr + OFF_SEC_SKILL_LEVELS, bytes(levels))
        self._write_bytes(order_addr, bytes(orders))
        self._write_bytes(hero_addr + OFF_SEC_SKILL_COUNT, struct.pack("<i", new_count))

    def set_spellbook(self, hero_index: int, enabled: bool) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        aid = SPELLBOOK_ARTIFACT_ID if enabled else -1
        self._write_bytes(hero_addr + OFF_BODY_ARTIFACTS + SPELLBOOK_SLOT * 8, struct.pack("<ii", aid, -1))

    def set_spells(
        self,
        hero_index: int,
        *,
        toggle: tuple[int, bool] | None = None,
        spell_ids: list[int] | None = None,
        ensure_spellbook: bool = True,
    ) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        hero_addr = self.heroes_base + hero_index * HERO_SIZE

        if spell_ids is not None:
            target_set = set()
            for sid in spell_ids:
                s = int(sid)
                if not (0 <= s < SPELL_SLOT_COUNT):
                    raise ValueError(f"Недопустимый ID заклинания: {s}.")
                target_set.add(s)
            raw_spells = self._read_bytes(hero_addr + OFF_LEARNED_SPELLS, SPELL_SLOT_COUNT * 2)
            old_learned = raw_spells[:SPELL_SLOT_COUNT]
            old_avail = raw_spells[SPELL_SLOT_COUNT:]
            learned = bytes(1 if i in target_set else 0 for i in range(SPELL_SLOT_COUNT))
            available = bytes(
                1 if (learned[i] or (old_avail[i] and not old_learned[i])) else 0
                for i in range(SPELL_SLOT_COUNT)
            )
            any_enabled = bool(target_set)
        elif toggle is not None:
            sid, enabled = int(toggle[0]), bool(toggle[1])
            if not (0 <= sid < SPELL_SLOT_COUNT):
                raise ValueError(f"Недопустимый ID заклинания: {sid}.")
            raw_spells = self._read_bytes(hero_addr + OFF_LEARNED_SPELLS, SPELL_SLOT_COUNT * 2)
            learned_ba = bytearray(1 if b else 0 for b in raw_spells[:SPELL_SLOT_COUNT])
            avail_ba = bytearray(1 if b else 0 for b in raw_spells[SPELL_SLOT_COUNT:])
            was_learned = learned_ba[sid]
            learned_ba[sid] = 1 if enabled else 0
            if enabled:
                avail_ba[sid] = 1
            elif was_learned:
                avail_ba[sid] = 0
            learned = bytes(learned_ba)
            available = bytes(avail_ba)
            any_enabled = enabled
        else:
            return

        # OFF_LEARNED_SPELLS (0x3EA) and OFF_AVAILABLE_SPELLS (0x430) are contiguous (70 + 70 bytes)
        self._write_bytes(hero_addr + OFF_LEARNED_SPELLS, learned + available)

        if ensure_spellbook and any_enabled:
            book_id = _STRUCT_I32.unpack(
                self._read_bytes(hero_addr + OFF_BODY_ARTIFACTS + SPELLBOOK_SLOT * 8, 4)
            )[0]
            if book_id != SPELLBOOK_ARTIFACT_ID:
                self.set_spellbook(hero_index, True)

    def set_body_artifact(
        self,
        hero_index: int,
        slot: int,
        artifact_id: int,
        subtype: int = -1,
        *,
        valid_ids: set[int] | None = None,
        allowed_slots: list[int] | None = None,
    ) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        if not (0 <= slot < BODY_SLOT_COUNT):
            raise ValueError("Слот экипировки должен быть от 0 до 18.")

        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        # Read body artifacts (0x12D..0x1C5) + locked slots (0x1C6..0x1D4) in one syscall
        span_len = (OFF_LOCKED_SLOTS + 14) - OFF_BODY_ARTIFACTS
        raw_span = self._read_bytes(hero_addr + OFF_BODY_ARTIFACTS, span_len)
        body_vals = _STRUCT_BODY_ARTS.unpack_from(raw_span, 0)
        body_arts = [(body_vals[i], body_vals[i + 1]) for i in range(0, BODY_SLOT_COUNT * 2, 2)]
        lock_off = OFF_LOCKED_SLOTS - OFF_BODY_ARTIFACTS
        locked_slots = list(raw_span[lock_off : lock_off + 14])
        if is_body_slot_locked(body_arts, locked_slots, slot):
            raise ValueError("Слот заблокирован сборным артефактом. Сначала снимите основной сборный артефакт.")

        aid = int(artifact_id)
        sub = int(subtype)
        if aid < 0:
            aid = -1
            sub = -1
        else:
            if valid_ids is not None:
                if aid not in valid_ids:
                    raise ValueError(f"Недопустимый ID артефакта: {aid}.")
            elif not (0 <= aid < 512) or aid in (144, LOCKED_ARTIFACT_ID):
                raise ValueError(f"Недопустимый ID артефакта: {aid}.")
            if allowed_slots is not None and slot not in allowed_slots:
                raise ValueError("Этот артефакт не подходит для выбранного слота.")
            if aid == SCROLL_ARTIFACT_ID and not (0 <= sub < SPELL_SLOT_COUNT):
                raise ValueError(f"Недопустимый ID заклинания для свитка: {sub}.")
            if not (-2_147_483_648 <= sub <= 2_147_483_647):
                raise ValueError("Некорректный подтип артефакта.")

        self._write_bytes(hero_addr + OFF_BODY_ARTIFACTS + slot * 8, struct.pack("<ii", aid, sub))

    def add_backpack_artifact(
        self,
        hero_index: int,
        artifact_id: int,
        subtype: int = -1,
        *,
        valid_ids: set[int] | None = None,
    ) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        aid = int(artifact_id)
        sub = int(subtype)
        if valid_ids is not None:
            if aid < 0 or aid not in valid_ids:
                raise ValueError(f"Недопустимый ID артефакта: {aid}.")
        elif not (0 <= aid < 512) or aid in (144, LOCKED_ARTIFACT_ID):
            raise ValueError(f"Недопустимый ID артефакта: {aid}.")
        if aid == SCROLL_ARTIFACT_ID and not (0 <= sub < SPELL_SLOT_COUNT):
            raise ValueError(f"Недопустимый ID заклинания для свитка: {sub}.")
        if not (-2_147_483_648 <= sub <= 2_147_483_647):
            raise ValueError("Некорректный подтип артефакта.")

        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        count = self._read_bytes(hero_addr + OFF_BACKPACK_COUNT, 1)[0]
        if count >= BACKPACK_CAPACITY:
            raise ValueError("Рюкзак героя полон (64/64).")

        self._write_bytes(hero_addr + OFF_BACKPACK_ARTIFACTS + count * 8, struct.pack("<ii", aid, sub))
        self._write_bytes(hero_addr + OFF_BACKPACK_COUNT, bytes([count + 1]))

    def remove_backpack_artifact(self, hero_index: int, bp_index: int) -> None:
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        # Backpack artifacts (512 bytes) and backpack count (1 byte) are contiguous (0x1D4..0x3D5)
        raw_bp = self._read_bytes(hero_addr + OFF_BACKPACK_ARTIFACTS, BACKPACK_CAPACITY * 8 + 1)
        bp_count = min(BACKPACK_CAPACITY, raw_bp[BACKPACK_CAPACITY * 8])
        items: list[tuple[int, int]] = []
        if bp_count > 0:
            bp_vals = struct.unpack_from(f"<{bp_count * 2}i", raw_bp, 0)
            for i in range(0, bp_count * 2, 2):
                if bp_vals[i] >= 0:
                    items.append((bp_vals[i], bp_vals[i + 1]))
        if not (0 <= bp_index < len(items)):
            raise ValueError("Предмет в рюкзаке не найден.")
        items.pop(bp_index)

        buf = bytearray(BACKPACK_CAPACITY * 8 + 1)
        for i in range(BACKPACK_CAPACITY):
            aid, sub = items[i] if i < len(items) else (-1, -1)
            _STRUCT_2I32.pack_into(buf, i * 8, aid, sub)
        buf[BACKPACK_CAPACITY * 8] = len(items)
        self._write_bytes(hero_addr + OFF_BACKPACK_ARTIFACTS, bytes(buf))

    def get_player(self, owner: int) -> PlayerData | None:
        if not self.handle or not self.world_addr or not (0 <= owner <= 7):
            return None
        p_addr = self.world_addr + OFF_MAIN_PLAYERS + owner * PLAYER_SIZE
        raw = self._read_bytes(p_addr, PLAYER_SIZE)
        return self._parse_player(owner, raw, 0)

    @staticmethod
    def _parse_player(owner: int, raw: bytes, offset: int) -> PlayerData | None:
        owner_id = _STRUCT_I8.unpack_from(raw, offset + OFF_PLAYER_OWNER)[0]
        if owner_id != owner:
            return None
        num_heroes = _STRUCT_I8.unpack_from(raw, offset + OFF_PLAYER_NUM_HEROES)[0]
        is_human = bool(raw[offset + OFF_PLAYER_IS_HUMAN])
        resources = list(_STRUCT_7I32.unpack_from(raw, offset + OFF_PLAYER_RESOURCES))
        return PlayerData(owner=owner, num_heroes=num_heroes, is_human=is_human, resources=resources)

    def _parse_players_from_buffers(
        self,
        dead_flags: bytes | list[int],
        players_raw: bytes,
        active_hero_owners: set[int] | None = None,
    ) -> list[PlayerData]:
        players: list[PlayerData] = []
        for owner in range(8):
            is_alive = dead_flags[owner] == 0
            has_hero = active_hero_owners is not None and owner in active_hero_owners
            if not (is_alive or has_hero):
                continue
            pdata = self._parse_player(owner, players_raw, owner * PLAYER_SIZE)
            if pdata is not None:
                players.append(pdata)
        return players

    def get_players(self, active_hero_owners: set[int] | None = None) -> list[PlayerData]:
        if not self.handle or not self.world_addr:
            return []
        try:
            dead_flags = self._read_bytes(self.world_addr + OFF_MAIN_PLAYER_DEAD, 8)
        except RuntimeError:
            dead_flags = b"\x00" * 8
        players_raw = self._read_bytes(self.world_addr + OFF_MAIN_PLAYERS, 8 * PLAYER_SIZE)
        return self._parse_players_from_buffers(dead_flags, players_raw, active_hero_owners)

    def set_player_resources(self, owner: int, resources: list[int]) -> None:
        if not self.handle or not self.world_addr:
            raise RuntimeError("Партия не подключена.")
        if not (0 <= owner <= 7):
            raise ValueError("Некорректный индекс игрока.")
        if len(resources) != 7:
            raise ValueError("Ожидается ровно 7 значений ресурсов.")
        vals = [max(0, min(999_999_999, int(r))) for r in resources]
        p_addr = self.world_addr + OFF_MAIN_PLAYERS + owner * PLAYER_SIZE + OFF_PLAYER_RESOURCES
        self._write_bytes(p_addr, struct.pack("<7i", *vals))

    def restore_player_snapshot(self, snap: PlayerData) -> None:
        self.set_player_resources(snap.owner, snap.resources)

    def restore_hero_snapshot(self, snap: HeroData) -> None:
        self.set_primary_skills(snap.index, snap.attack, snap.defense, snap.spell_power, snap.knowledge)
        self.set_hero_stats(
            snap.index,
            experience=snap.experience,
            level=snap.level,
            spell_points=snap.spell_points,
            movement=snap.movement,
            max_movement=snap.max_movement,
            morale_bonus=snap.morale_bonus,
            luck_bonus=snap.luck_bonus,
        )

        # Restore non-empty army slots first, then empty slots so army is never temporarily empty
        for slot in range(7):
            if snap.army_types[slot] >= 0 and snap.army_counts[slot] > 0:
                self.set_army_slot(
                    snap.index,
                    slot,
                    snap.army_types[slot],
                    snap.army_counts[slot],
                    prevent_empty_army=False,
                )
        for slot in range(7):
            if snap.army_types[slot] < 0 or snap.army_counts[slot] <= 0:
                self.set_army_slot(snap.index, slot, -1, 0, prevent_empty_army=False)

        hero_addr = self.heroes_base + snap.index * HERO_SIZE
        order_addr, max_skills = self._get_sec_skill_order_location(snap.index)
        lvls = (list(snap.sec_skill_levels) + [0] * max_skills)[:max_skills]
        ords = (list(snap.sec_skill_orders) + [0] * max_skills)[:max_skills]
        self._write_bytes(hero_addr + OFF_SEC_SKILL_LEVELS, bytes(lvls))
        self._write_bytes(order_addr, bytes(ords))
        self._write_bytes(hero_addr + OFF_SEC_SKILL_COUNT, struct.pack("<i", snap.sec_skill_count))

        body_buf = bytearray()
        for s in range(BODY_SLOT_COUNT):
            aid, sub = snap.body_artifacts[s] if s < len(snap.body_artifacts) else (-1, -1)
            body_buf.extend(struct.pack("<ii", aid, sub))
        self._write_bytes(hero_addr + OFF_BODY_ARTIFACTS, bytes(body_buf))
        locked_bytes = bytes((list(snap.locked_slots) + [0] * 14)[:14])
        self._write_bytes(hero_addr + OFF_LOCKED_SLOTS, locked_bytes)

        bp_buf = bytearray(BACKPACK_CAPACITY * 8 + 1)
        bp_items = snap.backpack_artifacts[:BACKPACK_CAPACITY]
        for s in range(BACKPACK_CAPACITY):
            aid, sub = bp_items[s] if s < len(bp_items) else (-1, -1)
            _STRUCT_2I32.pack_into(bp_buf, s * 8, aid, sub)
        bp_buf[BACKPACK_CAPACITY * 8] = len(bp_items)
        self._write_bytes(hero_addr + OFF_BACKPACK_ARTIFACTS, bytes(bp_buf))

        learned = bytes((list(snap.learned_spells) + [0] * SPELL_SLOT_COUNT)[:SPELL_SLOT_COUNT])
        available = bytes((list(snap.available_spells) + [0] * SPELL_SLOT_COUNT)[:SPELL_SLOT_COUNT])
        self._write_bytes(hero_addr + OFF_LEARNED_SPELLS, learned + available)

    @staticmethod
    def _parse_towns_vec_bytes(raw: bytes, offset: int = 0) -> tuple[int, int]:
        t_begin, t_end, _t_cap = _STRUCT_3U32.unpack_from(raw, offset)
        byte_len = t_end - t_begin
        if t_begin >= 0x10000 and 0 < byte_len <= 512 * TOWN_SIZE and byte_len % TOWN_SIZE == 0:
            return t_begin, byte_len // TOWN_SIZE
        return 0, 0

    def _read_towns_vec(self) -> tuple[int, int]:
        if not self.handle or not self.world_addr:
            return 0, 0
        return self._parse_towns_vec_bytes(self._read_bytes(self.world_addr + OFF_MAIN_TOWNS_VEC, 12), 0)

    def _read_town_name(self, raw: bytes, offset: int) -> str:
        try:
            name_ptr, name_len = _STRUCT_NAME_HDR.unpack_from(raw, offset + OFF_TOWN_NAME_PTR)
            if name_ptr >= 0x10000 and 0 < name_len <= 128:
                sbytes = self._read_bytes(name_ptr, name_len).split(b"\x00", 1)[0]
                return sbytes.decode("cp1251", errors="replace").strip()
        except RuntimeError:
            pass
        return ""

    def _read_town_names_batch(self, t_raw: bytes, count: int) -> list[str]:
        """Batch-read town name strings across all towns using same-page coalescing."""
        name_meta: list[tuple[int, int]] = []
        regions: list[tuple[int, int]] = []
        for i in range(count):
            name_ptr, name_len = _STRUCT_NAME_HDR.unpack_from(t_raw, i * TOWN_SIZE + OFF_TOWN_NAME_PTR)
            if name_ptr >= 0x10000 and 0 < name_len <= 128:
                name_meta.append((name_ptr, name_len))
                regions.append((name_ptr, name_len))
            else:
                name_meta.append((0, 0))
        data_map = self._read_scattered(regions) if regions else {}
        names: list[str] = []
        for name_ptr, name_len in name_meta:
            if name_ptr:
                raw_bytes = data_map.get(name_ptr)
                if raw_bytes:
                    sbytes = raw_bytes[:name_len].split(b"\x00", 1)[0]
                    names.append(sbytes.decode("cp1251", errors="replace").strip())
                    continue
            names.append("")
        return names

    def _parse_town(
        self, idx: int, raw: bytes, offset: int = 0, *, name: str | None = None, read_name: bool = True
    ) -> TownData:
        number = raw[offset + OFF_TOWN_NUMBER]
        owner = _STRUCT_I8.unpack_from(raw, offset + OFF_TOWN_OWNER)[0]
        built_this_turn = bool(raw[offset + OFF_TOWN_BUILT_THIS_TURN])
        town_type = raw[offset + OFF_TOWN_TYPE]
        x = raw[offset + OFF_TOWN_X]
        y = raw[offset + OFF_TOWN_Y]
        z = raw[offset + OFF_TOWN_Z]
        garrison_hero_id, visiting_hero_id = _STRUCT_2I32.unpack_from(raw, offset + OFF_TOWN_GARRISON_HERO)
        mage_level = _STRUCT_I8.unpack_from(raw, offset + OFF_TOWN_MAGE_LEVEL)[0]
        rec_all = _STRUCT_14I16.unpack_from(raw, offset + OFF_TOWN_RECRUITS_BASE)
        recruits_base = list(rec_all[:7])
        recruits_upg = list(rec_all[7:])
        mana_vortex_available = bool(raw[offset + OFF_TOWN_MANA_VORTEX_AVAIL])
        if name is None:
            name = self._read_town_name(raw, offset) if read_name else ""
        guards_all = _STRUCT_14I32.unpack_from(raw, offset + OFF_TOWN_GUARDS_TYPES)
        army_types = list(guards_all[:7])
        army_counts = list(guards_all[7:])
        built, built2, buildable_mask = _STRUCT_TOWN_BUILT3.unpack_from(raw, offset + OFF_TOWN_BUILT)

        return TownData(
            index=idx,
            number=number,
            owner=owner,
            town_type=town_type,
            name=name,
            x=x,
            y=y,
            z=z,
            built_this_turn=built_this_turn,
            mana_vortex_available=mana_vortex_available,
            mage_level=max(0, min(5, mage_level)),
            garrison_hero_id=garrison_hero_id,
            visiting_hero_id=visiting_hero_id,
            recruits_base=recruits_base,
            recruits_upg=recruits_upg,
            army_types=army_types,
            army_counts=army_counts,
            built=built,
            built2=built2,
            buildable_mask=buildable_mask,
        )

    def _read_towns_from_vec(self, t_begin: int, count: int) -> list[TownData]:
        if not t_begin or count <= 0:
            return []
        t_raw = self._read_bytes(t_begin, count * TOWN_SIZE)
        names = self._read_town_names_batch(t_raw, count)
        return [self._parse_town(i, t_raw, i * TOWN_SIZE, name=names[i]) for i in range(count)]

    def get_town(self, town_index: int, *, read_name: bool = True) -> TownData | None:
        t_begin, count = self._read_towns_vec()
        if not t_begin or not (0 <= town_index < count):
            return None
        raw = self._read_bytes(t_begin + town_index * TOWN_SIZE, TOWN_SIZE)
        return self._parse_town(town_index, raw, 0, read_name=read_name)

    def get_towns(self) -> list[TownData]:
        t_begin, count = self._read_towns_vec()
        return self._read_towns_from_vec(t_begin, count)

    @staticmethod
    def _calc_mage_level(mask: int) -> int:
        lvl = 0
        for i in range(5):
            if mask & (1 << i):
                lvl = i + 1
        return lvl

    def _town_addr_only(self, town_index: int) -> int:
        t_begin, count = self._read_towns_vec()
        if not t_begin or not (0 <= town_index < count):
            raise ValueError("Город не найден в памяти.")
        return t_begin + town_index * TOWN_SIZE

    def _town_addr(self, town_index: int, *, read_name: bool = False) -> tuple[int, TownData]:
        addr = self._town_addr_only(town_index)
        raw = self._read_bytes(addr, TOWN_SIZE)
        return addr, self._parse_town(town_index, raw, 0, read_name=read_name)

    def set_town_buildings_mask(
        self, town_index: int, new_mask: int, *, clear_built_this_turn: bool = False
    ) -> None:
        addr, town = self._town_addr(town_index, read_name=False)
        low_44 = (1 << 44) - 1
        mask = int(new_mask) & low_44
        old_mask = town.built2
        hi_built = town.built & ~low_44
        hi_built2 = town.built2 & ~low_44

        # OFF_TOWN_BUILT (0x150) and OFF_TOWN_BUILT2 (0x158) are contiguous (16 bytes)
        self._write_bytes(
            addr + OFF_TOWN_BUILT,
            _STRUCT_2U64.pack((hi_built | mask) & 0xFFFFFFFFFFFFFFFF, (hi_built2 | mask) & 0xFFFFFFFFFFFFFFFF),
        )
        self._write_bytes(addr + OFF_TOWN_MAGE_LEVEL, _STRUCT_I8.pack(self._calc_mage_level(mask)))

        # Keep recruits[0][tier] / recruits[1][tier] consistent with upgraded dwellings (bits 37..43)
        rec_base = [max(0, min(32767, int(v))) for v in town.recruits_base[:7]]
        rec_upg = [max(0, min(32767, int(v))) for v in town.recruits_upg[:7]]
        rec_changed = False
        for tier in range(7):
            upg_bit = 1 << (37 + tier)
            was_upg = bool(old_mask & upg_bit)
            now_upg = bool(mask & upg_bit)
            if not was_upg and now_upg and rec_base[tier] > 0:
                rec_upg[tier] = max(0, min(32767, rec_upg[tier] + rec_base[tier]))
                rec_base[tier] = 0
                rec_changed = True
            elif was_upg and not now_upg and rec_upg[tier] > 0:
                rec_base[tier] = max(0, min(32767, rec_base[tier] + rec_upg[tier]))
                rec_upg[tier] = 0
                rec_changed = True
        if rec_changed:
            # OFF_TOWN_RECRUITS_BASE (0x16) and OFF_TOWN_RECRUITS_UPG (0x24) are contiguous (28 bytes)
            self._write_bytes(addr + OFF_TOWN_RECRUITS_BASE, _STRUCT_14I16.pack(*rec_base, *rec_upg))

        if clear_built_this_turn:
            self._write_bytes(addr + OFF_TOWN_BUILT_THIS_TURN, b"\x00")

    def set_town_flags(
        self,
        town_index: int,
        *,
        built_this_turn: bool | None = None,
        mana_vortex_available: bool | None = None,
    ) -> None:
        addr = self._town_addr_only(town_index)
        if built_this_turn is not None:
            self._write_bytes(addr + OFF_TOWN_BUILT_THIS_TURN, bytes([1 if built_this_turn else 0]))
        if mana_vortex_available is not None:
            self._write_bytes(
                addr + OFF_TOWN_MANA_VORTEX_AVAIL, bytes([1 if mana_vortex_available else 0])
            )

    def set_town_army_slot(
        self,
        town_index: int,
        slot: int,
        creature_id: int,
        count: int,
        *,
        valid_ids: set[int] | None = None,
    ) -> None:
        if not (0 <= slot < 7):
            raise ValueError("Слот должен быть от 0 до 6.")
        addr = self._town_addr_only(town_index)
        cid = int(creature_id)
        cnt = int(count)
        if cid < 0 or cnt <= 0:
            cid = -1
            cnt = 0
        else:
            if valid_ids is not None:
                if cid not in valid_ids:
                    raise ValueError(f"Недопустимый ID существа: {cid}.")
            elif not (0 <= cid < 512):
                raise ValueError(f"Недопустимый ID существа: {cid}.")
            cnt = min(cnt, 2_000_000_000)
        self._write_bytes(addr + OFF_TOWN_GUARDS_TYPES + slot * 4, _STRUCT_I32.pack(cid))
        self._write_bytes(addr + OFF_TOWN_GUARDS_COUNTS + slot * 4, _STRUCT_I32.pack(cnt))

    def set_town_recruits(self, town_index: int, tier: int, count: int) -> None:
        if not (0 <= tier < 7):
            raise ValueError("Уровень существа должен быть от 0 до 6.")
        addr, town = self._town_addr(town_index, read_name=False)
        val = max(0, min(32767, int(count)))
        is_upg = bool(town.built2 & (1 << (37 + tier)))
        if is_upg:
            self._write_bytes(addr + OFF_TOWN_RECRUITS_BASE + tier * 2, _STRUCT_I16.pack(0))
            self._write_bytes(addr + OFF_TOWN_RECRUITS_UPG + tier * 2, _STRUCT_I16.pack(val))
        else:
            self._write_bytes(addr + OFF_TOWN_RECRUITS_BASE + tier * 2, _STRUCT_I16.pack(val))
            self._write_bytes(addr + OFF_TOWN_RECRUITS_UPG + tier * 2, _STRUCT_I16.pack(0))

    def set_town_recruits_batch(self, town_index: int, tier_counts: dict[int, int]) -> None:
        """Update multiple dwelling recruit counts in a single town read + single 28-byte write."""
        if not tier_counts:
            return
        addr, town = self._town_addr(town_index, read_name=False)
        rec_base = [max(-32768, min(32767, int(v))) for v in (list(town.recruits_base) + [0] * 7)[:7]]
        rec_upg = [max(-32768, min(32767, int(v))) for v in (list(town.recruits_upg) + [0] * 7)[:7]]
        for tier, count in tier_counts.items():
            if not (0 <= tier < 7):
                raise ValueError("Уровень существа должен быть от 0 до 6.")
            val = max(0, min(32767, int(count)))
            if town.built2 & (1 << (37 + tier)):
                rec_base[tier] = 0
                rec_upg[tier] = val
            else:
                rec_base[tier] = val
                rec_upg[tier] = 0
        self._write_bytes(addr + OFF_TOWN_RECRUITS_BASE, _STRUCT_14I16.pack(*rec_base, *rec_upg))

    @staticmethod
    def _pack_mixed_pos(x: int, y: int, z: int) -> int:
        return (x & 0x3FF) | ((y & 0x3FF) << 16) | ((z & 0xF) << 26)

    @staticmethod
    def _unpack_mixed_pos(mixed: int) -> tuple[int, int, int]:
        x = mixed & 0x3FF
        y = (mixed >> 16) & 0x3FF
        z = (mixed >> 26) & 0xF
        return x, y, z

    def _tile_addr(self, x: int, y: int, z: int) -> int:
        tiles_ptr, map_size, has_underground = self._read_map_dimensions()
        layer_count = 2 if has_underground else 1
        if tiles_ptr < 0x10000 or not (0 <= x < map_size and 0 <= y < map_size and 0 <= z < layer_count):
            raise RuntimeError("Недопустимые координаты тайла на карте.")
        tile_idx = (z * map_size + y) * map_size + x
        return tiles_ptr + tile_idx * MAP_ITEM_SIZE

    def _clear_hero_from_all_towns(self, hero_id: int) -> None:
        t_begin, count = self._read_towns_vec()
        if not t_begin or count <= 0:
            return
        t_raw = self._read_bytes(t_begin, count * TOWN_SIZE)
        for i in range(count):
            off = i * TOWN_SIZE
            g_id = struct.unpack_from("<i", t_raw, off + OFF_TOWN_GARRISON_HERO)[0]
            v_id = struct.unpack_from("<i", t_raw, off + OFF_TOWN_VISITING_HERO)[0]
            if g_id == hero_id:
                self._write_bytes(t_begin + off + OFF_TOWN_GARRISON_HERO, struct.pack("<i", -1))
            if v_id == hero_id:
                self._write_bytes(t_begin + off + OFF_TOWN_VISITING_HERO, struct.pack("<i", -1))

    def _hide_hero_on_map(self, hero_index: int) -> None:
        """Mirror of h3hota.exe H3Hero::Hide (0x4D7950)."""
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        raw = self._read_bytes(hero_addr, 0x20)
        is_visible = raw[OFF_IS_VISIBLE]
        hero_id = struct.unpack_from("<i", raw, OFF_ID)[0]

        if is_visible:
            mixed = struct.unpack_from("<I", raw, OFF_MIXED_POS)[0]
            ox, oy, oz = self._unpack_mixed_pos(mixed)
            obj_type_under = struct.unpack_from("<i", raw, OFF_OBJ_TYPE_UNDER)[0]
            obj_flag_under = raw[OFF_OBJ_FLAG_UNDER] & 1
            obj_setup_under = struct.unpack_from("<I", raw, OFF_OBJ_SETUP_UNDER)[0]

            tile_addr = self._tile_addr(ox, oy, oz)
            tile_flags = struct.unpack("<H", self._read_bytes(tile_addr + OFF_MAP_ITEM_FLAGS, 2))[0]
            tile_flags = (tile_flags & ~0x1000) | (obj_flag_under << 12)

            self._write_bytes(hero_addr + OFF_IS_VISIBLE, bytes([0]))
            self._write_bytes(tile_addr + OFF_MAP_ITEM_OBJ_TYPE, struct.pack("<i", obj_type_under))
            self._write_bytes(tile_addr + OFF_MAP_ITEM_FLAGS, struct.pack("<H", tile_flags))
            self._write_bytes(tile_addr + OFF_MAP_ITEM_SETUP, struct.pack("<I", obj_setup_under))

        self._clear_hero_from_all_towns(hero_id)

    def _show_hero_at_tile(self, hero_index: int, hero_id: int, x: int, y: int, z: int) -> tuple[int, int, int]:
        """Mirror of h3hota.exe H3Hero::Show (0x4D7840)."""
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        tile_addr = self._tile_addr(x, y, z)
        tile_raw = self._read_bytes(tile_addr, MAP_ITEM_SIZE)
        obj_setup = struct.unpack_from("<I", tile_raw, OFF_MAP_ITEM_SETUP)[0]
        tile_flags = struct.unpack_from("<H", tile_raw, OFF_MAP_ITEM_FLAGS)[0]
        obj_type = struct.unpack_from("<i", tile_raw, OFF_MAP_ITEM_OBJ_TYPE)[0]
        obj_flag = (tile_flags >> 12) & 1

        mixed = self._pack_mixed_pos(x, y, z)
        self._write_bytes(hero_addr + OFF_X, struct.pack("<hhh", x, y, z))
        self._write_bytes(hero_addr + OFF_MIXED_POS, struct.pack("<I", mixed))
        self._write_bytes(hero_addr + OFF_IS_VISIBLE, bytes([1]))
        self._write_bytes(hero_addr + OFF_OBJ_TYPE_UNDER, struct.pack("<i", obj_type))
        self._write_bytes(hero_addr + OFF_OBJ_FLAG_UNDER, bytes([obj_flag]))
        self._write_bytes(hero_addr + OFF_OBJ_SETUP_UNDER, struct.pack("<I", obj_setup))
        self._write_bytes(hero_addr + OFF_DEST_X, struct.pack("<iii", -1, -1, -1))

        new_access = tile_raw[OFF_MAP_ITEM_ACCESS] | 0x10
        self._write_bytes(tile_addr + OFF_MAP_ITEM_ACCESS, bytes([new_access]))
        self._write_bytes(tile_addr + OFF_MAP_ITEM_OBJ_TYPE, struct.pack("<i", OBJ_TYPE_HERO))
        self._write_bytes(tile_addr + OFF_MAP_ITEM_SETUP, struct.pack("<I", hero_id))
        return obj_type, obj_flag, obj_setup

    def _find_hero_index_by_id(self, hero_id: int) -> int | None:
        if hero_id < 0 or not self.handle or not self.heroes_base or self.hero_count <= 0:
            return None
        block = self._read_bytes(self.heroes_base, self.hero_count * HERO_SIZE)
        for idx in range(self.hero_count):
            hid = struct.unpack_from("<i", block, idx * HERO_SIZE + OFF_ID)[0]
            if hid == hero_id:
                return idx
        return None

    def _is_hero_in_boat(self, hero_index: int) -> bool:
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        flags = self._read_u32(hero_addr + OFF_HERO_FLAGS)
        return bool(flags & HERO_FLAG_IN_BOAT)

    def _place_hero_in_garrison(self, hero_index: int, hero_id: int, town_addr: int, town: TownData) -> None:
        hero_addr = self.heroes_base + hero_index * HERO_SIZE
        self._write_bytes(hero_addr + OFF_X, struct.pack("<hhh", town.x, town.y, town.z))
        self._write_bytes(hero_addr + OFF_MIXED_POS, struct.pack("<I", self._pack_mixed_pos(town.x, town.y, town.z)))
        self._write_bytes(hero_addr + OFF_IS_VISIBLE, bytes([0]))
        self._write_bytes(hero_addr + OFF_OBJ_TYPE_UNDER, struct.pack("<i", 0))
        self._write_bytes(hero_addr + OFF_OBJ_FLAG_UNDER, bytes([0]))
        self._write_bytes(hero_addr + OFF_OBJ_SETUP_UNDER, struct.pack("<I", 0xFFFFFFFF))
        self._write_bytes(hero_addr + OFF_DEST_X, struct.pack("<iii", -1, -1, -1))
        self._write_bytes(town_addr + OFF_TOWN_GARRISON_HERO, struct.pack("<i", hero_id))

    def move_hero_to_town(self, hero_index: int, town_index: int, mode: str = "visiting") -> None:
        if mode not in ("visiting", "garrison"):
            raise ValueError("Режим размещения должен быть 'visiting' или 'garrison'.")
        if not (0 <= hero_index < self.hero_count):
            raise ValueError("Некорректный индекс героя.")
        hero = self.get_hero(hero_index)
        if not hero:
            raise ValueError("Герой не найден в памяти.")
        town_addr, town = self._town_addr(town_index)

        if not (0 <= hero.owner <= 7):
            raise ValueError("Герой не принадлежит ни одному игроку.")
        if not (0 <= town.owner <= 7):
            raise ValueError("Нельзя перемещать героя в нейтральный замок.")
        if hero.owner != town.owner:
            raise ValueError("Можно перемещать только героя того же цвета, что и замок.")
        if self._is_hero_in_boat(hero_index):
            raise ValueError("Нельзя переместить героя в замок, пока он находится в лодке. Сначала высадитесь на берег.")

        tile_addr = self._tile_addr(town.x, town.y, town.z)

        if mode == "garrison":
            if town.garrison_hero_id == hero.hero_id:
                return
            if town.garrison_hero_id >= 0:
                raise ValueError("В гарнизоне замка уже стоит другой герой. Сначала освободите слот.")
            self._hide_hero_on_map(hero_index)
            self._place_hero_in_garrison(hero_index, hero.hero_id, town_addr, town)
            return

        # mode == "visiting"
        if town.visiting_hero_id == hero.hero_id:
            return
        if town.visiting_hero_id >= 0:
            raise ValueError("У ворот замка уже стоит другой герой. Сначала освободите слот.")

        tile_raw = self._read_bytes(tile_addr, MAP_ITEM_SIZE)
        tile_obj_type = struct.unpack_from("<i", tile_raw, OFF_MAP_ITEM_OBJ_TYPE)[0]
        tile_setup = struct.unpack_from("<I", tile_raw, OFF_MAP_ITEM_SETUP)[0]
        if tile_obj_type == OBJ_TYPE_HERO:
            if tile_setup != hero.hero_id:
                raise ValueError("Клетка у ворот замка занята другим героем.")
        elif tile_obj_type != OBJ_TYPE_TOWN:
            raise ValueError("Клетка входа в замок занята посторонним объектом.")

        self._hide_hero_on_map(hero_index)
        self._show_hero_at_tile(hero_index, hero.hero_id, town.x, town.y, town.z)
        self._write_bytes(town_addr + OFF_TOWN_VISITING_HERO, struct.pack("<i", hero.hero_id))

    def swap_town_heroes(self, town_index: int) -> None:
        town_addr, town = self._town_addr(town_index)
        g_id = town.garrison_hero_id
        v_id = town.visiting_hero_id
        if g_id < 0 and v_id < 0:
            raise ValueError("В замке нет героев.")
        if g_id >= 0 and g_id == v_id:
            raise ValueError("Некорректное состояние замка: один и тот же герой указан в обоих слотах.")

        g_idx = self._find_hero_index_by_id(g_id) if g_id >= 0 else None
        v_idx = self._find_hero_index_by_id(v_id) if v_id >= 0 else None

        tile_addr = self._tile_addr(town.x, town.y, town.z)
        if g_idx is not None and self._is_hero_in_boat(g_idx):
            raise ValueError("Герой в гарнизоне отмечен как находящийся в лодке.")
        if v_idx is not None and self._is_hero_in_boat(v_idx):
            raise ValueError("Герой у ворот отмечен как находящийся в лодке.")

        if g_idx is not None:
            tile_raw = self._read_bytes(tile_addr, MAP_ITEM_SIZE)
            tile_obj_type = struct.unpack_from("<i", tile_raw, OFF_MAP_ITEM_OBJ_TYPE)[0]
            tile_setup = struct.unpack_from("<I", tile_raw, OFF_MAP_ITEM_SETUP)[0]
            if tile_obj_type == OBJ_TYPE_HERO:
                allowed_on_tile = {hid for hid in (v_id, g_id) if hid >= 0}
                if tile_setup not in allowed_on_tile:
                    raise ValueError("Клетка у ворот замка занята другим героем.")
            elif tile_obj_type != OBJ_TYPE_TOWN:
                raise ValueError("Клетка входа в замок занята посторонним объектом.")

        if v_idx is not None:
            self._hide_hero_on_map(v_idx)
        elif v_id >= 0:
            self._write_bytes(town_addr + OFF_TOWN_VISITING_HERO, struct.pack("<i", -1))

        if g_idx is not None:
            self._hide_hero_on_map(g_idx)
            self._show_hero_at_tile(g_idx, g_id, town.x, town.y, town.z)
            self._write_bytes(town_addr + OFF_TOWN_VISITING_HERO, struct.pack("<i", g_id))
        else:
            self._write_bytes(town_addr + OFF_TOWN_VISITING_HERO, struct.pack("<i", -1))

        if v_idx is not None:
            self._place_hero_in_garrison(v_idx, v_id, town_addr, town)
        else:
            self._write_bytes(town_addr + OFF_TOWN_GARRISON_HERO, struct.pack("<i", -1))

    def restore_town_snapshot(self, snap: TownData) -> None:
        addr = self._town_addr_only(snap.index)
        self._write_bytes(
            addr + OFF_TOWN_BUILT,
            _STRUCT_2U64.pack(int(snap.built) & 0xFFFFFFFFFFFFFFFF, int(snap.built2) & 0xFFFFFFFFFFFFFFFF),
        )
        self._write_bytes(addr + OFF_TOWN_MAGE_LEVEL, _STRUCT_I8.pack(max(0, min(5, snap.mage_level))))
        self._write_bytes(addr + OFF_TOWN_BUILT_THIS_TURN, bytes([1 if snap.built_this_turn else 0]))
        self._write_bytes(
            addr + OFF_TOWN_MANA_VORTEX_AVAIL, bytes([1 if snap.mana_vortex_available else 0])
        )
        rec_base = [max(-32768, min(32767, int(v))) for v in (list(snap.recruits_base) + [0] * 7)[:7]]
        rec_upg = [max(-32768, min(32767, int(v))) for v in (list(snap.recruits_upg) + [0] * 7)[:7]]
        self._write_bytes(addr + OFF_TOWN_RECRUITS_BASE, _STRUCT_14I16.pack(*rec_base, *rec_upg))
        g_types: list[int] = []
        g_counts: list[int] = []
        for slot in range(7):
            cid = int(snap.army_types[slot]) if slot < len(snap.army_types) else -1
            cnt = int(snap.army_counts[slot]) if slot < len(snap.army_counts) else 0
            if cid < 0 or cnt <= 0:
                g_types.append(-1)
                g_counts.append(0)
            else:
                g_types.append(cid)
                g_counts.append(min(cnt, 2_000_000_000))
        self._write_bytes(addr + OFF_TOWN_GUARDS_TYPES, _STRUCT_14I32.pack(*g_types, *g_counts))

    @staticmethod
    def town_markers_from_towns(towns: list[TownData]) -> list[TownMapMarker]:
        return [
            TownMapMarker(owner=t.owner, town_type=t.town_type, x=t.x, y=t.y, z=t.z)
            for t in towns
        ]

    def _read_towns(self) -> list[TownMapMarker]:
        towns: list[TownMapMarker] = []
        try:
            t_begin, count = self._read_towns_vec()
            if t_begin and count > 0:
                t_raw = self._read_bytes(t_begin, count * TOWN_SIZE)
                for offset in range(0, count * TOWN_SIZE, TOWN_SIZE):
                    owner = _STRUCT_I8.unpack_from(t_raw, offset + OFF_TOWN_OWNER)[0]
                    ttype = t_raw[offset + OFF_TOWN_TYPE]
                    tx = t_raw[offset + OFF_TOWN_X]
                    ty = t_raw[offset + OFF_TOWN_Y]
                    tz = t_raw[offset + OFF_TOWN_Z]
                    towns.append(TownMapMarker(owner=owner, town_type=ttype, x=tx, y=ty, z=tz))
        except RuntimeError:
            towns = []
        return towns

    def _read_map_dimensions(self) -> tuple[int, int, bool]:
        tiles_ptr, map_size, two_levels = _STRUCT_IIB.unpack_from(
            self._read_bytes(self.world_addr + OFF_MAIN_MAP_ITEMS, 9), 0
        )
        if not (1 <= map_size <= 512):
            map_size = self._read_i32(self.world_addr + OFF_MAIN_MAP_SIZE)
            two_levels = self._read_bytes(self.world_addr + OFF_MAIN_TWO_LEVELS, 1)[0]
        map_size = max(0, min(512, int(map_size)))
        return tiles_ptr, map_size, bool(two_levels)

    def _parse_grail_info(
        self,
        raw_grail: bytes,
        grail_offset: int,
        map_size: int,
        has_underground: bool,
        *,
        tiles_ptr: int = 0,
        layers: list[bytes] | None = None,
    ) -> GrailInfo:
        gx, gy, gz, _pad, has_grail_byte = _STRUCT_GRAIL.unpack_from(raw_grail, grail_offset)
        layer_count = 2 if has_underground else 1
        has_grail = bool(
            has_grail_byte
            and 0 <= gx < map_size
            and 0 <= gy < map_size
            and 0 <= gz < layer_count
        )
        grail_land = -1
        grail_land_name = ""
        if has_grail:
            if layers is not None and 0 <= gz < len(layers):
                idx = gy * map_size + gx
                if 0 <= idx < len(layers[gz]):
                    grail_land = layers[gz][idx]
            elif tiles_ptr >= 0x10000 and map_size > 0:
                tile_idx = gz * (map_size * map_size) + gy * map_size + gx
                try:
                    grail_land = self._read_bytes(
                        tiles_ptr + tile_idx * MAP_ITEM_SIZE + OFF_MAP_ITEM_LAND, 1
                    )[0]
                except RuntimeError:
                    grail_land = -1
            if grail_land >= 0:
                grail_land_name = TERRAIN_NAMES.get(grail_land, f"Почва #{grail_land}")
        return GrailInfo(
            has_grail=has_grail,
            x=gx if has_grail else -1,
            y=gy if has_grail else -1,
            z=gz if has_grail else 0,
            land=grail_land,
            land_name=grail_land_name,
        )

    def _read_grail_info(
        self,
        map_size: int,
        has_underground: bool,
        *,
        tiles_ptr: int = 0,
        layers: list[bytes] | None = None,
    ) -> GrailInfo:
        raw_grail = self._read_bytes(self.world_addr + OFF_MAIN_GRAIL_X, 7)
        return self._parse_grail_info(
            raw_grail, 0, map_size, has_underground, tiles_ptr=tiles_ptr, layers=layers
        )

    def get_grail_info(self) -> GrailInfo:
        if not self.handle or not self.world_addr:
            raise RuntimeError("Партия не подключена.")
        tiles_ptr, map_size, has_underground = self._read_map_dimensions()
        return self._read_grail_info(map_size, has_underground, tiles_ptr=tiles_ptr)

    def get_map_dynamic_state(self) -> tuple[GrailInfo, list[TownMapMarker]]:
        if not self.handle or not self.world_addr:
            raise RuntimeError("Партия не подключена.")
        grail = self.get_grail_info()
        towns = self._read_towns()
        return grail, towns

    def get_map_snapshot(self, *, towns: list[TownMapMarker] | None = None) -> MapSnapshot:
        if not self.handle or not self.world_addr:
            raise RuntimeError("Партия не подключена.")

        tiles_ptr, map_size, has_underground = self._read_map_dimensions()
        layer_count = 2 if has_underground else 1
        layers: list[bytes] = []

        if tiles_ptr >= 0x10000 and map_size > 0:
            per_layer = map_size * map_size
            total_tiles = per_layer * layer_count
            try:
                raw_tiles = self._read_bytes(tiles_ptr, total_tiles * MAP_ITEM_SIZE)
                land_stream = raw_tiles[OFF_MAP_ITEM_LAND::MAP_ITEM_SIZE]
                for layer_idx in range(layer_count):
                    start = layer_idx * per_layer
                    layers.append(land_stream[start : start + per_layer])
            except RuntimeError:
                layers = []

        grail = self._read_grail_info(
            map_size, has_underground, tiles_ptr=tiles_ptr, layers=layers
        )
        town_markers = towns if towns is not None else self._read_towns()

        return MapSnapshot(
            map_size=map_size,
            has_underground=has_underground,
            grail=grail,
            layers=layers,
            towns=town_markers,
        )

    def read_sync_snapshot(
        self,
        expected_session_key: tuple[int | None, int, int, int, str],
        *,
        verify_world_and_heroes: bool = True,
        prev_raw_digest: bytes | None = None,
    ) -> dict[str, object] | None:
        """Read session check, active player, heroes, players, grail, and towns with minimal syscalls.

        Returns None when the live game session is invalid or has changed (caller should run full refresh).
        When `prev_raw_digest` matches the raw memory digest of all live buffers (including HotA external
        secondary skill orders, town name strings, and grail terrain), returns
        `{"unchanged": True, "raw_digest": raw_digest}` without building Python data models.
        """
        if not self.handle or not self.world_addr or not self.heroes_base or self.hero_count < 0:
            return None
        if verify_world_and_heroes:
            try:
                world = self._read_u32(ADDR_GAME_MGR)
            except RuntimeError:
                self._invalidate_session_caches()
                return None
            if world != self.world_addr or self.heroes_base < 0x10000 or not (156 <= self.hero_count <= 512):
                self._invalidate_session_caches()
                return None

        # Single contiguous 8170-byte H3Main slice covering dead_flags, grail, map_filename,
        # map_size/two_levels, map_items (tiles_ptr), all 8 H3Player structs, and towns_vec.
        try:
            wraw = self._read_bytes(self.world_addr + OFF_MAIN_SYNC_START, MAIN_SYNC_SLICE_SIZE)
        except RuntimeError:
            self._invalidate_session_caches()
            return None

        tiles_ptr, map_size, two_levels = _STRUCT_IIB.unpack_from(
            wraw, OFF_MAIN_MAP_ITEMS - OFF_MAIN_SYNC_START
        )
        if verify_world_and_heroes and self.session_tiles_ptr != 0 and tiles_ptr != self.session_tiles_ptr:
            self._invalidate_session_caches()
            return None

        name_start = OFF_MAIN_MAP_FILENAME - OFF_MAIN_SYNC_START
        nul = wraw.find(b"\x00", name_start, name_start + 128)
        map_name = wraw[name_start : (nul if nul != -1 else name_start + 128)].decode("cp1251", errors="replace")
        sig = (self.pid, self.world_addr, self.heroes_base, tiles_ptr, map_name)
        if sig != expected_session_key:
            self._invalidate_session_caches()
            return None

        active_player = self.get_active_player()
        try:
            hblock = (
                self._read_bytes(self.heroes_base, self.hero_count * HERO_SIZE)
                if self.hero_count > 0
                else b""
            )
        except RuntimeError:
            self._invalidate_session_caches()
            return None

        if verify_world_and_heroes and not self._verify_hero_block(hblock, self.hero_count):
            self._invalidate_session_caches()
            return None

        active_entries: list[tuple[int, int]] = []
        for idx in range(self.hero_count):
            off = idx * HERO_SIZE
            if hblock[off + OFF_OWNER] <= 7:
                active_entries.append((idx, off))
        orders_list = self._read_sec_skill_orders_batch(hblock, active_entries) if active_entries else []

        t_begin, t_count = self._parse_towns_vec_bytes(wraw, OFF_MAIN_TOWNS_VEC - OFF_MAIN_SYNC_START)
        t_raw = b""
        town_names: list[str] = []
        if t_begin and t_count > 0:
            try:
                t_raw = self._read_bytes(t_begin, t_count * TOWN_SIZE)
                town_names = self._read_town_names_batch(t_raw, t_count)
            except RuntimeError:
                t_raw = b""
                t_count = 0
                town_names = []

        if not (1 <= map_size <= 512):
            map_size = _STRUCT_I32.unpack_from(wraw, OFF_MAIN_MAP_SIZE - OFF_MAIN_SYNC_START)[0]
            two_levels = wraw[OFF_MAIN_TWO_LEVELS - OFF_MAIN_SYNC_START]
        map_size = max(0, min(512, int(map_size)))
        grail = self._parse_grail_info(
            wraw,
            OFF_MAIN_GRAIL_X - OFF_MAIN_SYNC_START,
            map_size,
            bool(two_levels),
            tiles_ptr=tiles_ptr,
        )

        hasher = hashlib.blake2b(digest_size=12)
        hasher.update(_STRUCT_I32.pack(active_player))
        hasher.update(wraw)
        hasher.update(hblock)
        for orders, has_ext in orders_list:
            if has_ext:
                hasher.update(b"\x01")
                hasher.update(bytes(orders))
            else:
                hasher.update(b"\x00")
        hasher.update(_STRUCT_2U32.pack(t_begin, t_count))
        hasher.update(t_raw)
        if town_names:
            hasher.update("\x00".join(town_names).encode("utf-8"))
        hasher.update(_STRUCT_I32.pack(grail.land))
        raw_digest = hasher.digest()

        if prev_raw_digest is not None and raw_digest == prev_raw_digest:
            return {"unchanged": True, "raw_digest": raw_digest}

        heroes = [
            self._parse_hero(idx, hblock, off, sec_skill_orders=orders, has_hota_ext=has_ext)
            for (idx, off), (orders, has_ext) in zip(active_entries, orders_list)
        ]

        active_owners = {h.owner for h in heroes}
        dead_flags = wraw[0:8]
        players_off = OFF_MAIN_PLAYERS - OFF_MAIN_SYNC_START
        players = self._parse_players_from_buffers(
            dead_flags, wraw[players_off : players_off + 8 * PLAYER_SIZE], active_owners
        )

        towns = (
            [self._parse_town(i, t_raw, i * TOWN_SIZE, name=town_names[i]) for i in range(t_count)]
            if t_raw and t_count > 0
            else []
        )

        return {
            "active_player": active_player,
            "heroes": heroes,
            "players": players,
            "grail": grail,
            "towns": towns,
            "raw_digest": raw_digest,
        }
