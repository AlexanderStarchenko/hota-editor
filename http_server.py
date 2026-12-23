"""Local HTTP/1.1 Keep-Alive server with Gzip, ETag/304, and immutable WebP atlases."""

from __future__ import annotations

import gzip
import json
import os
import socket
import sys
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from app_config import (
    MAX_JSON_BODY_BYTES,
    MIME_TYPES,
    PREFERRED_PORTS,
    UI_DIR,
    _UI_DIR_REAL,
    _compact_log_data,
    logger,
)
from backend import EditorBackend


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
        parts = rel.split("/")
        valid_rel = (
            bool(rel)
            and "\\" not in rel
            and ":" not in rel
            and "\x00" not in rel
            and ".." not in parts
            and all(part and not part.startswith(".") for part in parts)
            and (len(parts) == 1 or (len(parts) == 2 and parts[0] == "js" and parts[1].endswith(".js")))
        )
        if not valid_rel:
            self._safe_send_error(HTTPStatus.NOT_FOUND)
            return

        file_path = os.path.join(UI_DIR, *parts)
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
            elif route == "/api/artifact/transfer":
                body = self._read_json_body()
                res = self.backend.transfer_artifact(body)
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


