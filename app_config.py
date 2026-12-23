"""Shared paths, constants, and rotating file logger for HotA Editor."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
from typing import Any

APP_DIR = os.path.dirname(os.path.abspath(__file__))
UI_DIR = os.path.join(APP_DIR, "ui")
_UI_DIR_REAL = os.path.realpath(UI_DIR)
ASSETS_DIR = os.path.join(APP_DIR, "assets_cache")
ASSET_CATEGORIES = frozenset(
    {"heroes", "creatures", "artifacts", "spells", "skills", "resources", "towns"}
)
EXPECTED_ASSETS_VERSION = 6  # Must match game_assets.ASSETS_VERSION
PREFERRED_PORTS = tuple(range(47831, 47841))
STARTUP_PREWARM_TTL_SECONDS = 3.0
CACHE_PATH = os.path.join(APP_DIR, "creatures_cache.json")
CATALOG_CACHE_PATH = os.path.join(APP_DIR, "catalog_cache.json")
SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
LOG_PATH = os.path.join(APP_DIR, "app.log")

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
