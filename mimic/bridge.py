from __future__ import annotations

import itertools
import json
import queue
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from mimic import config

POLL_SECONDS = 20
OWNER_TTL = 45
CONNECT_GRACE = 8


EXT_FILES = ("manifest.json", "background.js", "popup.html", "popup.js")


class BridgeError(Exception):
    pass


_build_cache: dict[str, Any] = {"sig": None, "hash": None}


def extension_build() -> str | None:
    import hashlib

    files = [config.EXTENSION_DIR / f for f in EXT_FILES]
    try:
        sig = tuple((f.stat().st_mtime_ns, f.stat().st_size) for f in files)
    except OSError:
        return None
    if sig != _build_cache["sig"]:
        h = hashlib.sha256()
        for f in files:
            h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
        _build_cache.update(sig=sig, hash=h.hexdigest()[:16])
    return _build_cache["hash"]


class BridgeState:
    def __init__(self, port: int = 0) -> None:
        self.port = port
        self.root = str(config.root())
        self.owner_home: str | None = None
        self.commands: queue.Queue[dict[str, Any]] = queue.Queue()
        self.pending: dict[int, dict[str, Any]] = {}
        self.cancelled: set[int] = set()
        self.lock = threading.Lock()
        self.ids = itertools.count(1)
        self.owner: str | None = None
        self.owner_seen = 0.0
        self.owner_version: str | None = None
        self.owner_build: str | None = None
        self.reload_sent: set[tuple[str, str]] = set()
        self.legacy_sent: dict[str, float] = {}
        self.others: dict[str, float] = {}
        self.others_info: dict[str, dict[str, Any]] = {}

    def claim(self, instance: str, version: str | None, home: str | None = None) -> bool:
        from urllib.parse import unquote

        now = time.time()
        home_root = unquote(home) if home and not home.isdigit() else None
        with self.lock:
            stale = self.owner is None or now - self.owner_seen > OWNER_TTL
            takeover = home_root == self.root and self.owner_home != self.root
            if self.owner == instance or stale or takeover:
                if self.owner not in (None, instance) and not stale:
                    self.others[self.owner] = now
                self.others.pop(instance, None)
                self.owner, self.owner_seen, self.owner_version = instance, now, version
                self.owner_home = home_root
                return True
            self.others[instance] = now
            self.others_info[instance] = {"version": version, "home": home_root}
            return False

    def touch(self, instance: str) -> None:
        with self.lock:
            if self.owner == instance:
                self.owner_seen = time.time()

    def guest(self) -> bool:
        return bool(self.owner_home and self.owner_home != self.root)

    def needs_reload(self, instance: str, build: str | None) -> bool:
        disk = extension_build()
        with self.lock:
            self.owner_build = build
            if self.guest() or not build or not disk or build == disk or (instance, disk) in self.reload_sent:
                return False
            self.reload_sent.add((instance, disk))
            return True

    def legacy_reload(self, instance: str, build: str | None) -> bool:
        disk = extension_build()
        now = time.time()
        with self.lock:
            if not disk or build == disk or now - self.legacy_sent.get(instance, 0) < 300:
                return False
            self.legacy_sent[instance] = now
            return True

    def connected(self) -> bool:
        return self.owner is not None and time.time() - self.owner_seen < OWNER_TTL

    def health(self) -> dict[str, Any]:
        now = time.time()
        others = sum(1 for t in self.others.values() if now - t < OWNER_TTL)
        return {
            "panel": config.panel_url() + "/",
            "root": str(config.root()),
            "extension": self.connected(),
            "version": self.owner_version if self.connected() else None,
            "last_seen": round(now - self.owner_seen, 1) if self.owner else None,
            "other_browsers": others,
            "others": [{**self.others_info.get(k, {}), "age": round(now - t, 1)}
                       for k, t in self.others.items() if now - t < OWNER_TTL],
            "build": self.owner_build if self.connected() else None,
            "disk_build": extension_build(),
            "guest": self.connected() and self.guest(),
            "home": self.owner_home if self.connected() else None,
            "outdated": bool(self.connected() and not self.guest() and self.owner_build
                             and self.owner_build != extension_build()),
        }

    def submit(self, action: str, args: dict[str, Any], timeout: float) -> dict[str, Any]:
        deadline = time.time() + CONNECT_GRACE
        while not self.connected() and time.time() < deadline:
            time.sleep(0.25)
        if not self.connected():
            return {"ok": False, "error": "расширение Mimic не подключено: установите его и проверьте значок ON"}
        cid = next(self.ids)
        slot: dict[str, Any] = {"ev": threading.Event(), "res": None}
        with self.lock:
            self.pending[cid] = slot
        self.commands.put({"id": cid, "action": action, "args": args})
        done = slot["ev"].wait(timeout)
        with self.lock:
            self.pending.pop(cid, None)
            if not done:
                self.cancelled.add(cid)
        if done:
            return slot["res"]
        return {"ok": False, "error": f"timeout: расширение не ответило за {timeout:.0f} с"}

    def next_command(self, alive) -> dict[str, Any] | None:
        for _ in range(POLL_SECONDS):
            if not alive():
                return None
            try:
                cmd = self.commands.get(timeout=1)
            except queue.Empty:
                continue
            with self.lock:
                if cmd["id"] in self.cancelled:
                    self.cancelled.discard(cmd["id"])
                    continue
            if not alive():
                self.commands.put(cmd)
                return None
            return cmd
        return None

    def resolve(self, res: dict[str, Any]) -> None:
        with self.lock:
            slot = self.pending.get(res.get("id"))
        if slot:
            slot["res"] = res
            slot["ev"].set()


def allowed_host(header: str | None, port: int) -> bool:
    return (header or "").lower() in {f"127.0.0.1:{port}", f"localhost:{port}"}


def _handler(state: BridgeState, token: str, port: int):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def _send(self, code: int, obj: Any = None) -> None:
            body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            if body:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _guard(self) -> bool:
            if not allowed_host(self.headers.get("Host"), port):
                self._send(403, {"error": "host not allowed"})
                return False
            origin = self.headers.get("Origin") or ""
            if origin and not origin.startswith("chrome-extension://"):
                self._send(403, {"error": "origin not allowed"})
                return False
            return True

        def _from_extension(self) -> bool:
            if (self.headers.get("X-Mimic") or "").lower() != "ext" or not self.headers.get("X-Mimic-Instance"):
                self._send(403, {"error": "extension header required"})
                return False
            return True

        def _alive(self) -> bool:
            import select
            import socket

            r, _, _ = select.select([self.connection], [], [], 0)
            if not r:
                return True
            try:
                return self.connection.recv(1, socket.MSG_PEEK) != b""
            except OSError:
                return False

        def _body(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 64 * 1024 * 1024:
                raise ValueError("body too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def do_OPTIONS(self) -> None:
            self._send(403, {"error": "cors not allowed"})

        def do_GET(self) -> None:
            if not self._guard():
                return
            path = self.path.split("?", 1)[0]
            if path == "/health":
                self._send(200, state.health())
                return
            if path != "/poll" or not self._from_extension():
                if path != "/poll":
                    self._send(404, {"error": "not found"})
                return
            instance = self.headers["X-Mimic-Instance"]
            home = self.headers.get("X-Mimic-Home")
            if not state.claim(instance, self.headers.get("X-Mimic-Version"), home):
                state.others_info.setdefault(instance, {})["build"] = self.headers.get("X-Mimic-Build")
                if not home and state.legacy_reload(instance, self.headers.get("X-Mimic-Build")):
                    self._send(200, {"id": 0, "action": "reloadExtension", "args": {}})
                    return
                self._send(409, {"error": "busy", "detail": "мост уже обслуживает другое расширение Mimic"})
                return
            if state.needs_reload(instance, self.headers.get("X-Mimic-Build")):
                self._send(200, {"id": 0, "action": "reloadExtension", "args": {}})
                return
            cmd = state.next_command(self._alive)
            state.touch(instance)
            if cmd is None:
                if self._alive():
                    self._send(204)
                return
            self._send(200, cmd)

        def do_POST(self) -> None:
            if not self._guard():
                return
            if self.path == "/result":
                if not self._from_extension():
                    return
                try:
                    res = self._body()
                except ValueError:
                    self._send(400, {"error": "bad json"})
                    return
                state.touch(self.headers["X-Mimic-Instance"])
                state.resolve(res)
                self._send(200, {"ok": True})
            elif self.path == "/cmd":
                if self.headers.get("X-Mimic-Token") != token:
                    self._send(403, {"ok": False, "error": "bad token"})
                    return
                try:
                    req = self._body()
                except ValueError:
                    self._send(400, {"ok": False, "error": "bad json"})
                    return
                timeout = float(req.get("timeout") or 60)
                res = state.submit(str(req.get("action")), req.get("args") or {}, timeout)
                self._send(200 if res.get("ok") else 502, res)
            else:
                self._send(404, {"error": "not found"})

    return Handler


def start_bridge(port: int | None = None) -> tuple[ThreadingHTTPServer, BridgeState]:
    port = port or config.BRIDGE_PORT
    state = BridgeState(port)
    server = ThreadingHTTPServer((config.HOST, port), _handler(state, config.bridge_token(), port))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="mimic-bridge", daemon=True).start()
    return server, state


def call(action: str, timeout: float = 60, **args: Any) -> Any:
    body = json.dumps({"action": action, "args": args, "timeout": timeout}).encode()
    req = urllib.request.Request(
        f"http://{config.HOST}:{config.BRIDGE_PORT}/cmd",
        data=body,
        headers={"Content-Type": "application/json", "X-Mimic-Token": config.bridge_token()},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout + CONNECT_GRACE + 10) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            res = json.loads(e.read())
        except ValueError:
            raise BridgeError(f"{action}: HTTP {e.code}") from None
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise BridgeError(f"мост Mimic не отвечает ({e}); запустите `mimic up`") from None
    if not res.get("ok"):
        raise BridgeError(f"{action}: {res.get('error')}")
    return res.get("result")


def health(timeout: float = 2) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(f"http://{config.HOST}:{config.BRIDGE_PORT}/health", timeout=timeout) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None
