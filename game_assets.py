"""Read-only extractor for classic Heroes III sprite atlases from LOD archives.

Packs classic Heroes III portraits & icons once into 7 compact lossless WebP sprite sheets
inside `assets_cache/` (instead of 600+ individual files) so the UI loads all
game artwork in at most 7 cached HTTP requests. Never writes to the game folder.
"""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
import struct
import threading
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

try:
    from PIL import Image, features as _pil_features
except ImportError:  # pragma: no cover - optional runtime dependency fallback
    Image = None  # type: ignore[assignment]
    _pil_features = None  # type: ignore[assignment]

from game_data import DEFAULT_GAME_DIR, _read_lod_entries

logger = logging.getLogger("hota_editor.assets")

APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets_cache"
ASSETS_VERSION = 6
_SENTINEL_FILE = ASSETS_DIR / f".v{ASSETS_VERSION}.ready"
_HOTA_HEROES_CACHE_DIR = ASSETS_DIR / "hota_heroes"
_HOTA_ARTIFACTS_CACHE_DIR = ASSETS_DIR / "hota_artifacts"
_WIKI_API_URL = "https://heroes.thelazy.net/api.php"
_WIKI_USER_AGENT = "HotAEditorAssetFetcher/1.0"

_STRUCT_3U32 = struct.Struct("<III")
_STRUCT_4U32 = struct.Struct("<IIII")
_STRUCT_DEF_FRAME = struct.Struct("<IIIIIIii")

# Deterministic sprite atlas grid specs (must match ui/js/constants.js & ui/styles.css)
ATLAS_SPECS: dict[str, dict[str, int]] = {
    "heroes": {"cols": 16, "rows": 14, "cell_w": 48, "cell_h": 32, "count": 215},
    "creatures": {"cols": 16, "rows": 10, "cell_w": 32, "cell_h": 32, "count": 149},
    "artifacts": {"cols": 16, "rows": 11, "cell_w": 44, "cell_h": 44, "count": 166},
    "spells": {"cols": 10, "rows": 8, "cell_w": 48, "cell_h": 36, "count": 78},
    "skills": {"cols": 12, "rows": 7, "cell_w": 32, "cell_h": 32, "count": 84},
    "resources": {"cols": 7, "rows": 1, "cell_w": 32, "cell_h": 32, "count": 7},
    "towns": {"cols": 9, "rows": 1, "cell_w": 48, "cell_h": 32, "count": 9},
}

# Canonical Heroes 3 SoD/AB hero ID -> HPS*.pcx filename mapping for special IDs (128..155)
# Verified against h3hota.exe H3HeroInfo table (VA 0x679E00, stride 0x5C) & HOTRAITS.TXT
_SPECIAL_HERO_PORTRAITS: dict[int, str] = {
    128: "HPS000PL.pcx",   # Pasis
    129: "HPS001PL.pcx",   # Thunar
    130: "HPS002PL.pcx",   # Ignissa
    131: "HPS003PL.pcx",   # Lacus
    132: "HPS004PL.pcx",   # Monere
    133: "HPS005PL.pcx",   # Erdamon
    134: "HPS006PL.pcx",   # Fiur
    135: "HPS007PL.pcx",   # Kalt
    136: "HPS000EL.pcx",   # Luna
    137: "HPS001EL.pcx",   # Brissa
    138: "HPS002EL.pcx",   # Ciele
    139: "HPS003EL.pcx",   # Labetha
    140: "HPS004EL.pcx",   # Inteus
    141: "HPS005EL.pcx",   # Aenain
    142: "HPS006EL.pcx",   # Gelare
    143: "HPS007EL.pcx",   # Grindan
    144: "HPS130Kn.pcx",   # Sir Mullich
    145: "HPS000Sh.pcx",   # Adrienne
    146: "HPS128Qc.pcx",   # Catherine
    147: "HPS003Sh.pcx",   # Dracon
    148: "HPS004Sh.pcx",   # Gelu
    149: "HPS005Sh.pcx",   # Kilgor
    150: "HPS006Sh.pcx",   # Lord Haart (Lich)
    151: "HPS007Sh.pcx",   # Mutare
    152: "HPS009Sh.pcx",   # Roland
    153: "HPS008Sh.pcx",   # Mutare Drake
    154: "HPS001Sh.pcx",   # Boragus
    155: "HPS131Dm.pcx",   # Xeron
}

# HotA 1.8.1 hero ID (156..214) -> heroes.thelazy.net Hero_<Name>_small.png name.
# Used only to populate the gitignored local assets_cache/ (HotA.lod is not extracted).
_HOTA_HERO_WIKI_NAMES: dict[int, str] = {
    156: "Corkes",
    157: "Jeremy",
    158: "Illor",
    159: "Derek",
    160: "Leena",
    161: "Anabel",
    162: "Cassiopeia",
    163: "Miriam",
    164: "Casmetra",
    165: "Eovacius",
    166: "Spint",
    167: "Andal",
    168: "Manfred",
    169: "Zilare",
    170: "Astra",
    171: "Dargem",
    172: "Bidley",
    173: "Tark",
    174: "Elmore",
    175: "Beatrice",
    176: "Kinkeria",
    177: "Ranloo",
    178: "Giselle",
    179: "Henrietta",
    180: "Sam",
    181: "Tancred",
    182: "Melchior",
    183: "Floribert",
    184: "Wynona",
    185: "Dury",
    186: "Morton",
    187: "Celestine",
    188: "Todd",
    189: "Agar",
    190: "Bertram",
    191: "Wrathmont",
    192: "Ziph",
    193: "Victoria",
    194: "Eanswythe",
    195: "Frederick",
    196: "Tavin",
    197: "Murdoch",
    198: "Dhuin",
    199: "Oidana",
    200: "Neia",
    201: "Eikthurn",
    202: "Creyle",
    203: "Spadum",
    204: "Kynr",
    205: "Ergon",
    206: "Kriv",
    207: "Glacius",
    208: "Sial",
    209: "Dalton",
    210: "Biarma",
    211: "Akka",
    212: "Vehr",
    213: "Allora",
    214: "Haugir",
}

# HotA 1.8.1 artifact ID (146..165) -> heroes.thelazy.net Artifact_<Name>.gif filename.
_HOTA_ARTIFACT_WIKI_FILES: dict[int, str] = {
    146: "File:Artifact Cannon.gif",
    147: "File:Artifact Trident of Dominion.gif",
    148: "File:Artifact Shield of Naval Glory.gif",
    149: "File:Artifact Royal Armor of Nix.gif",
    150: "File:Artifact Crown of the Five Seas.gif",
    151: "File:Artifact Wayfarer's Boots.gif",
    152: "File:Artifact Runes of Imminency.gif",
    153: "File:Artifact Demon's Horseshoe.gif",
    154: "File:Artifact Shaman's Puppet.gif",
    155: "File:Artifact Hideous Mask.gif",
    156: "File:Artifact Ring of Suppression.gif",
    157: "File:Artifact Pendant of Downfall.gif",
    158: "File:Artifact Ring of Oblivion.gif",
    159: "File:Artifact Cape of Silence.gif",
    160: "File:Artifact Golden Goose.gif",
    161: "File:Artifact Horn of the Abyss.gif",
    162: "File:Artifact Charm of Eclipse.gif",
    163: "File:Artifact Seal of Sunset.gif",
    164: "File:Artifact Plate of Dying Light.gif",
    165: "File:Artifact Sleepkeeper.gif",
}

# Mapping of ITPA.def frame index for classic towns (0..8)
_ITPA_TOWN_FRAME: dict[int, int] = {
    0: 2,   # Castle
    1: 4,   # Rampart
    2: 6,   # Tower
    3: 8,   # Inferno
    4: 10,  # Necropolis
    5: 12,  # Dungeon
    6: 14,  # Stronghold
    7: 16,  # Fortress
    8: 18,  # Conflux
}

_CLASS_CODE_BY_GROUP: tuple[str, ...] = (
    "KN", "CL", "RN", "DR", "AL", "WZ", "HR", "DM",
    "DK", "NC", "OV", "WL", "BR", "BM", "BS", "WH",
)

# Pre-computed C-level alpha LUTs for DEF transparency/shadow indices
_ALPHA_LUT_TRANSPARENT: bytes = bytes(
    [0, 64, 128, 0, 64] + [255] * 251
)
_ALPHA_LUT_OPAQUE: bytes = bytes([255] * 256)


def _decode_h3_pcx(data: bytes) -> Any | None:
    """Decode a Heroes III internal .PCX bitmap (8-bit paletted or 24-bit BGR)."""
    if Image is None or len(data) < 12:
        return None
    size, w, h = _STRUCT_3U32.unpack_from(data, 0)
    if w <= 0 or h <= 0 or w > 2048 or h > 2048:
        return None
    pixel_data = data[12:]
    try:
        if size == w * h and len(pixel_data) >= size + 768:
            pal = pixel_data[-768:]
            img = Image.frombytes("P", (w, h), pixel_data[:size])
            img.putpalette(pal)
            return img.convert("RGBA")
        if size == w * h * 3 and len(pixel_data) >= size:
            img = Image.frombytes("RGB", (w, h), pixel_data[:size], "raw", "BGR")
            return img.convert("RGBA")
    except ValueError:
        return None
    return None


def _prepare_def_palette(raw_pal: bytes, transparent_shadow: bool) -> tuple[bytes, bytes]:
    """Return (rgb_768_palette, alpha_256_lut) for fast C-level PIL decoding."""
    if not transparent_shadow:
        return raw_pal[:768], _ALPHA_LUT_OPAQUE
    # Zero RGB for shadow/transparent indices (0..4) so semi-transparent shadows are dark
    pal = bytearray(raw_pal[:768])
    pal[0:15] = b"\x00" * 15
    return bytes(pal), _ALPHA_LUT_TRANSPARENT


def _decode_def_frame(
    data: bytes, offset: int, rgb_pal: bytes, alpha_lut: bytes, transparent_shadow: bool
) -> Any | None:
    """Decode a single frame from a Heroes III .DEF sprite archive using C-level PIL."""
    if Image is None or offset < 0 or offset + 32 > len(data):
        return None
    _size, fmt, fw, fh, w, h, left, top = _STRUCT_DEF_FRAME.unpack_from(data, offset)
    if fw == 0 or fh == 0 or fw > 1024 or fh > 1024 or w > 1024 or h > 1024:
        return None
    if w == 0 or h == 0:
        return Image.new("RGBA", (fw, fh), (0, 0, 0, 0))

    pbase = offset + 32
    data_len = len(data)
    pixels = bytearray(w * h)

    try:
        if fmt == 0:
            raw = data[pbase : pbase + w * h]
            pixels[: len(raw)] = raw
        elif fmt == 1:
            row_offs = struct.unpack_from(f"<{h}I", data, pbase)
            for y in range(h):
                pos = pbase + row_offs[y]
                x = 0
                row_start = y * w
                while x < w and pos + 2 <= data_len:
                    code = data[pos]
                    length = data[pos + 1] + 1
                    pos += 2
                    end = w if x + length > w else x + length
                    count = end - x
                    if code == 0xFF:
                        if count > 0:
                            if pos + count > data_len:
                                return None
                            pixels[row_start + x : row_start + end] = data[pos : pos + count]
                        pos += length
                    elif count > 0:
                        pixels[row_start + x : row_start + end] = bytes((code,)) * count
                    x += length
        elif fmt == 2:
            row_offs = struct.unpack_from(f"<{h}H", data, pbase)
            for y in range(h):
                pos = pbase + row_offs[y]
                x = 0
                row_start = y * w
                while x < w and pos < data_len:
                    seg = data[pos]
                    pos += 1
                    code = seg >> 5
                    length = (seg & 0x1F) + 1
                    end = w if x + length > w else x + length
                    count = end - x
                    if code == 7:
                        if count > 0:
                            if pos + count > data_len:
                                return None
                            pixels[row_start + x : row_start + end] = data[pos : pos + count]
                        pos += length
                    elif count > 0:
                        pixels[row_start + x : row_start + end] = bytes((code,)) * count
                    x += length
        elif fmt == 3:
            blocks_per_row = w // 32
            if blocks_per_row <= 0:
                return None
            row_offs = struct.unpack_from(f"<{h * blocks_per_row}H", data, pbase)
            for y in range(h):
                row_start = y * w
                base_idx = y * blocks_per_row
                for bx in range(blocks_per_row):
                    pos = pbase + row_offs[base_idx + bx]
                    x = bx * 32
                    x_end = x + 32
                    while x < x_end and pos < data_len:
                        seg = data[pos]
                        pos += 1
                        code = seg >> 5
                        length = (seg & 0x1F) + 1
                        end = x_end if x + length > x_end else x + length
                        count = end - x
                        if code == 7:
                            if count > 0:
                                if pos + count > data_len:
                                    return None
                                pixels[row_start + x : row_start + end] = data[pos : pos + count]
                            pos += length
                        elif count > 0:
                            pixels[row_start + x : row_start + end] = bytes((code,)) * count
                        x += length
        else:
            return None
    except (struct.error, IndexError, ValueError):
        return None

    try:
        idx_bytes = bytes(pixels)
        p_img = Image.frombytes("P", (w, h), idx_bytes)
        p_img.putpalette(rgb_pal)
        rgb = p_img.convert("RGB")
        if transparent_shadow:
            alpha = Image.frombytes("L", (w, h), idx_bytes.translate(alpha_lut))
            sub = rgb.convert("RGBA")
            sub.putalpha(alpha)
        else:
            sub = rgb.convert("RGBA")
    except ValueError:
        return None

    if w == fw and h == fh and left == 0 and top == 0:
        return sub
    canvas = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
    canvas.paste(sub, (left, top))
    return canvas


def _extract_def_frames(data: bytes, transparent_shadow: bool = True) -> list[Any]:
    """Decode all frames from block 0 of a Heroes III .DEF file."""
    if Image is None or len(data) < 16 + 768 + 16:
        return []
    try:
        _dtype, _fw, _fh, nblocks = _STRUCT_4U32.unpack_from(data, 0)
        if nblocks == 0:
            return []
        rgb_pal, alpha_lut = _prepare_def_palette(data[16 : 16 + 768], transparent_shadow)
        pos = 16 + 768
        _bidx, nframes, _u1, _u2 = _STRUCT_4U32.unpack_from(data, pos)
        if nframes == 0 or nframes > 10000:
            return []
        pos += 16 + nframes * 13
        if pos + nframes * 4 > len(data):
            return []
        offsets = struct.unpack_from(f"<{nframes}I", data, pos)
    except struct.error:
        return []
    frames: list[Any] = []
    for off in offsets:
        img = _decode_def_frame(data, off, rgb_pal, alpha_lut, transparent_shadow)
        if img is not None:
            frames.append(img)
    return frames


def _save_atlas(name: str, items: dict[int, Any]) -> int:
    """Pack indexed images into a single deterministic lossless WebP sprite atlas."""
    if Image is None or not items:
        return 0
    spec = ATLAS_SPECS[name]
    cols, rows = spec["cols"], spec["rows"]
    cw, ch = spec["cell_w"], spec["cell_h"]
    atlas = Image.new("RGBA", (cols * cw, rows * ch), (0, 0, 0, 0))
    saved = 0
    for idx, img in items.items():
        if idx < 0 or idx >= cols * rows:
            continue
        col = idx % cols
        row = idx // cols
        x0 = col * cw
        y0 = row * ch
        src = img
        if src.width > cw or src.height > ch:
            cx0 = max(0, (src.width - cw) // 2)
            cy0 = max(0, (src.height - ch) // 2)
            src = src.crop((cx0, cy0, min(src.width, cx0 + cw), min(src.height, cy0 + ch)))
        if src.width == cw and src.height == ch:
            atlas.paste(src, (x0, y0))
        else:
            ox = x0 + (cw - src.width) // 2
            oy = y0 + (ch - src.height) // 2
            atlas.paste(src, (ox, oy))
        saved += 1

    if saved == 0:
        return 0

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ASSETS_DIR / f"{name}.webp"
    tmp_path = ASSETS_DIR / f".{name}.webp.{os.getpid()}.tmp"
    try:
        atlas.save(tmp_path, format="WEBP", lossless=True, method=2)
        os.replace(tmp_path, out_path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    return saved


def _cleanup_legacy_asset_subdirs() -> None:
    """Remove old per-icon subdirectories and older atlas files once current WebP atlases exist."""
    for sub in ("heroes", "creatures", "artifacts", "spells", "skills", "resources", "towns"):
        sub_path = ASSETS_DIR / sub
        if sub_path.is_dir():
            shutil.rmtree(sub_path, ignore_errors=True)
        legacy_png = ASSETS_DIR / f"{sub}.png"
        if legacy_png.is_file():
            try:
                legacy_png.unlink()
            except OSError:
                pass
    for old_v in (".v1.ready", ".v2.ready", ".v3.ready", ".v4.ready", ".v5.ready"):
        p = ASSETS_DIR / old_v
        if p.is_file():
            try:
                p.unlink()
            except OSError:
                pass


def _fetch_wiki_file_urls(id_to_title: dict[int, str]) -> dict[int, str]:
    """Resolve image URLs on heroes.thelazy.net in batched MediaWiki API calls."""
    title_to_id = {title: obj_id for obj_id, title in id_to_title.items()}
    urls: dict[int, str] = {}
    titles = list(title_to_id.keys())
    for start in range(0, len(titles), 50):
        chunk = titles[start : start + 50]
        params = {
            "action": "query",
            "titles": "|".join(chunk),
            "prop": "imageinfo",
            "iiprop": "url",
            "format": "json",
        }
        api_url = f"{_WIKI_API_URL}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(api_url, headers={"User-Agent": _WIKI_USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            logger.warning("[ASSETS] Failed querying wiki image URLs: %s", exc)
            continue

        norm_map: dict[str, str] = {}
        for item in data.get("query", {}).get("normalized", []):
            norm_map[item.get("to", "")] = item.get("from", "")

        for page in data.get("query", {}).get("pages", {}).values():
            title = page.get("title", "")
            orig_title = norm_map.get(title, title)
            obj_id = title_to_id.get(title) or title_to_id.get(orig_title)
            if obj_id is None:
                continue
            ii = page.get("imageinfo") or []
            if ii and isinstance(ii[0], dict):
                raw_url = str(ii[0].get("url", "")).replace("//images/", "/images/")
                if raw_url.startswith("https://") or raw_url.startswith("http://"):
                    urls[obj_id] = raw_url
    return urls


def _download_single_image(obj_id: int, url: str) -> tuple[int, bytes | None]:
    req = urllib.request.Request(url, headers={"User-Agent": _WIKI_USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return obj_id, resp.read()
    except Exception as exc:
        logger.warning("[ASSETS] Failed downloading wiki image %d (%s): %s", obj_id, url, exc)
        return obj_id, None


def _fit_rgba_cell(rgba: Any, cell_w: int, cell_h: int, *, exact_stretch: bool = False) -> Any:
    if getattr(rgba, "n_frames", 1) > 1:
        rgba.seek(0)
        rgba = rgba.convert("RGBA")
    elif rgba.mode != "RGBA":
        rgba = rgba.convert("RGBA")
    if rgba.width == cell_w and rgba.height == cell_h:
        return rgba
    if exact_stretch:
        return rgba.resize((cell_w, cell_h), Image.Resampling.LANCZOS)
    fitted = rgba.copy()
    if fitted.width > cell_w or fitted.height > cell_h:
        fitted.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (cell_w, cell_h), (0, 0, 0, 0))
    ox = (cell_w - fitted.width) // 2
    oy = (cell_h - fitted.height) // 2
    canvas.paste(fitted, (ox, oy))
    return canvas


def _load_wiki_cached_images(
    cache_dir: Path,
    id_to_title: dict[int, str],
    cell_w: int,
    cell_h: int,
    *,
    allow_download: bool = True,
    exact_stretch: bool = False,
) -> dict[int, Any]:
    """Load HotA wiki images from local cache, optionally downloading missing ones."""
    if Image is None:
        return {}
    images: dict[int, Any] = {}
    missing: dict[int, str] = {}

    for obj_id in sorted(id_to_title):
        cache_path = cache_dir / f"{obj_id}.png"
        if cache_path.is_file():
            try:
                with Image.open(cache_path) as im:
                    if getattr(im, "n_frames", 1) > 1:
                        im.seek(0)
                    rgba = im.convert("RGBA")
                images[obj_id] = _fit_rgba_cell(rgba, cell_w, cell_h, exact_stretch=exact_stretch)
                continue
            except Exception as exc:
                logger.warning("[ASSETS] Corrupt cached wiki image %s: %s", cache_path, exc)
                try:
                    cache_path.unlink()
                except OSError:
                    pass
        missing[obj_id] = id_to_title[obj_id]

    if not missing or not allow_download:
        return images

    urls = _fetch_wiki_file_urls(missing)
    if not urls:
        return images

    cache_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_download_single_image, obj_id, url) for obj_id, url in urls.items()]
        for fut in as_completed(futures):
            obj_id, raw = fut.result()
            if not raw:
                continue
            tmp_path = cache_dir / f".{obj_id}.png.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                with Image.open(io.BytesIO(raw)) as im:
                    if getattr(im, "n_frames", 1) > 1:
                        im.seek(0)
                    rgba = im.convert("RGBA")
                fitted = _fit_rgba_cell(rgba, cell_w, cell_h, exact_stretch=exact_stretch)
                fitted.save(tmp_path, format="PNG")
                os.replace(tmp_path, cache_dir / f"{obj_id}.png")
                images[obj_id] = fitted
            except Exception as exc:
                logger.warning("[ASSETS] Invalid wiki image for %d: %s", obj_id, exc)
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                except OSError:
                    pass

    return images


def _load_hota_hero_portraits(*, allow_download: bool = True) -> dict[int, Any]:
    id_to_title = {hid: f"File:Hero {name} small.png" for hid, name in _HOTA_HERO_WIKI_NAMES.items()}
    return _load_wiki_cached_images(
        _HOTA_HEROES_CACHE_DIR, id_to_title, 48, 32, allow_download=allow_download, exact_stretch=True
    )


def _load_hota_artifact_icons(*, allow_download: bool = True) -> dict[int, Any]:
    return _load_wiki_cached_images(
        _HOTA_ARTIFACTS_CACHE_DIR,
        _HOTA_ARTIFACT_WIKI_FILES,
        44,
        44,
        allow_download=allow_download,
        exact_stretch=False,
    )


def _list_lod_hps_names(lod_path: str) -> dict[str, str]:
    """Map lowercase HPS filename -> actual filename inside H3bitmap.lod."""
    result: dict[str, str] = {}
    if not os.path.isfile(lod_path):
        return result
    try:
        with open(lod_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_size = f.tell()
            if file_size < 92:
                return result
            f.seek(0)
            header = f.read(12)
            if len(header) < 12 or header[:4] != b"LOD\x00":
                return result
            count = struct.unpack_from("<I", header, 8)[0]
            max_entries = max(0, (file_size - 92) // 32)
            count = min(count, max_entries)
            if count == 0:
                return result
            f.seek(92)
            tbl = f.read(count * 32)
            for idx in range(len(tbl) // 32):
                off = idx * 32
                nul = tbl.find(b"\x00", off, off + 16)
                name = tbl[off : (nul if nul != -1 else off + 16)].decode("cp1251", errors="replace")
                low = name.lower()
                if low.startswith("hps") and low.endswith(".pcx"):
                    result[low] = name
    except (OSError, struct.error):
        return {}
    return result


def ensure_assets_extracted(game_dir: str = DEFAULT_GAME_DIR, force: bool = False) -> dict[str, Any]:
    """Extract classic Heroes III sprite atlases into assets_cache/ if not yet ready."""
    if _SENTINEL_FILE.is_file() and not force:
        if all((ASSETS_DIR / f"{name}.webp").is_file() for name in ATLAS_SPECS):
            return {"status": "cached", "dir": str(ASSETS_DIR)}

    if Image is None:
        logger.warning("[ASSETS] Pillow is not installed; skipping sprite atlas extraction")
        return {"status": "missing_pillow", "dir": str(ASSETS_DIR)}

    if _pil_features is not None and not _pil_features.check("webp"):
        logger.warning("[ASSETS] Pillow WebP support is unavailable; skipping sprite atlas extraction")
        return {"status": "missing_webp", "dir": str(ASSETS_DIR)}

    sprite_lod = os.path.join(game_dir, "Data", "H3sprite.lod")
    bitmap_lod = os.path.join(game_dir, "Data", "H3bitmap.lod")
    if not os.path.isfile(sprite_lod) or not os.path.isfile(bitmap_lod):
        logger.warning("[ASSETS] LOD archives not found in %s", game_dir)
        return {"status": "missing_lod", "dir": str(ASSETS_DIR)}

    counts: dict[str, int] = {}

    # 1. Extract sprite DEFs from H3sprite.lod in a single pass
    try:
        def_entries = _read_lod_entries(
            sprite_lod,
            ("CPRSMALL.def", "Artifact.def", "SpellInt.def", "SECSK32.def", "RESOURCE.def", "ITPA.def"),
        )
    except (OSError, zlib.error) as exc:
        logger.warning("[ASSETS] Failed reading %s: %s", sprite_lod, exc)
        def_entries = {}

    if "CPRSMALL.def" in def_entries:
        frames = _extract_def_frames(def_entries["CPRSMALL.def"], transparent_shadow=True)
        items = {fid - 2: frames[fid] for fid in range(2, len(frames))}
        if items:
            counts["creatures"] = _save_atlas("creatures", items)

    if "Artifact.def" in def_entries:
        frames = _extract_def_frames(def_entries["Artifact.def"], transparent_shadow=True)
        items = {aid: img for aid, img in enumerate(frames)}
        # Overlay HotA-only artifact icons (146..165) from local cache / public wiki
        hota_arts = _load_hota_artifact_icons(allow_download=True)
        for aid, img in hota_arts.items():
            items[aid] = img
        if items:
            counts["artifacts"] = _save_atlas("artifacts", items)

    if "SpellInt.def" in def_entries:
        frames = _extract_def_frames(def_entries["SpellInt.def"], transparent_shadow=False)
        items = {fid - 1: frames[fid] for fid in range(1, len(frames))}
        if items:
            counts["spells"] = _save_atlas("spells", items)

    if "SECSK32.def" in def_entries:
        frames = _extract_def_frames(def_entries["SECSK32.def"], transparent_shadow=False)
        items = {}
        # SECSK32.def frames 0..2 are blank (skl32000.pcx); skill 0 Basic begins at frame 3
        for skill_id in range(28):
            for level in (1, 2, 3):
                frame_idx = 3 + skill_id * 3 + (level - 1)
                if frame_idx < len(frames):
                    items[skill_id * 3 + (level - 1)] = frames[frame_idx]
        if items:
            counts["skills"] = _save_atlas("skills", items)

    if "RESOURCE.def" in def_entries:
        frames = _extract_def_frames(def_entries["RESOURCE.def"], transparent_shadow=True)
        items = {rid: img for rid, img in enumerate(frames[:7])}
        if items:
            counts["resources"] = _save_atlas("resources", items)

    if "ITPA.def" in def_entries:
        frames = _extract_def_frames(def_entries["ITPA.def"], transparent_shadow=True)
        items = {
            town_type: frames[frame_idx]
            for town_type, frame_idx in _ITPA_TOWN_FRAME.items()
            if frame_idx < len(frames)
        }
        if items:
            counts["towns"] = _save_atlas("towns", items)

    # 2. Extract hero portraits from H3bitmap.lod into heroes.webp atlas
    hps_map = _list_lod_hps_names(bitmap_lod)
    hero_targets: dict[int, str] = {}
    for hid in range(128):
        cls_code = _CLASS_CODE_BY_GROUP[hid // 8]
        key = f"hps{hid:03d}{cls_code.lower()}.pcx"
        if key in hps_map:
            hero_targets[hid] = hps_map[key]
    for hid, fname in _SPECIAL_HERO_PORTRAITS.items():
        low = fname.lower()
        if low in hps_map:
            hero_targets[hid] = hps_map[low]

    if hero_targets:
        try:
            raw_portraits = _read_lod_entries(bitmap_lod, list(hero_targets.values()))
        except (OSError, zlib.error) as exc:
            logger.warning("[ASSETS] Failed reading %s: %s", bitmap_lod, exc)
            raw_portraits = {}
        hero_items: dict[int, Any] = {}
        for hid, fname in hero_targets.items():
            raw = raw_portraits.get(fname)
            if not raw:
                continue
            img = _decode_h3_pcx(raw)
            if img is not None:
                hero_items[hid] = img
        # Overlay HotA-only hero portraits (156..214) from local cache / public wiki
        hota_heroes = _load_hota_hero_portraits(allow_download=True)
        for hid, img in hota_heroes.items():
            hero_items[hid] = img
        if hero_items:
            counts["heroes"] = _save_atlas("heroes", hero_items)

    all_ready = (
        all(counts.get(name, 0) > 0 for name in ATLAS_SPECS)
        and all((ASSETS_DIR / f"{name}.webp").is_file() for name in ATLAS_SPECS)
    )
    if all_ready:
        _cleanup_legacy_asset_subdirs()
        ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        _SENTINEL_FILE.write_text(f"v{ASSETS_VERSION}\n", encoding="utf-8")
        logger.info("[ASSETS] Built %d sprite atlases: %s", len(ATLAS_SPECS), counts)
        return {"status": "extracted", "counts": counts, "dir": str(ASSETS_DIR)}

    logger.warning("[ASSETS] Incomplete sprite atlas extraction: %s", counts)
    return {"status": "partial", "counts": counts, "dir": str(ASSETS_DIR)}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    res = ensure_assets_extracted(force=True)
    print(res)
