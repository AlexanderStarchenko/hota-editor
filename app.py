"""Локальный сервер и окно приложения для редактора героев HotA."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from app_config import (  # noqa: E402, F401
    ASSET_CATEGORIES,
    ASSETS_DIR,
    BROWSER_CANDIDATES,
    CACHE_PATH,
    CATALOG_CACHE_PATH,
    EXPECTED_ASSETS_VERSION,
    LOG_PATH,
    MAX_JSON_BODY_BYTES,
    MIME_TYPES,
    PREFERRED_PORTS,
    SETTINGS_PATH,
    STARTUP_PREWARM_TTL_SECONDS,
    UI_DIR,
    _compact_log_data,
    logger,
)
from backend import EditorBackend  # noqa: E402, F401
from http_server import (  # noqa: E402, F401
    EditorHTTPServer,
    EditorRequestHandler,
    create_preferred_server,
    create_server,
)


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
