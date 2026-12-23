"""H3/HotA memory layout constants, dataclasses, XP table, and Win32 helpers."""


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

NON_TRANSFERABLE_ARTIFACT_IDS: frozenset[int] = frozenset({SPELLBOOK_ARTIFACT_ID, 3})
WAR_MACHINE_ARTIFACT_IDS: frozenset[int] = frozenset({4, 5, 6, 146})
COMBO_ARTIFACT_IDS: frozenset[int] = frozenset({129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141, 142, 143, 160})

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


