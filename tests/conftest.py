from __future__ import annotations

import base64
import io
import json
import socket
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

import pytest
from PIL import Image

from mimic import config


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def foreign_copy(folder: Path) -> Path:
    pkg = folder / "foreign" / "mimic"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "__main__.py").write_text("print('чужой mimic')\nraise SystemExit(7)\n")
    return pkg.parent


def png_b64(w: int = 64, h: int = 40) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (240, 120, 40)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


@pytest.fixture()
def home(tmp_path, monkeypatch) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    root = project / ".mimic"
    monkeypatch.setenv("MIMIC_ROOT", str(project))
    monkeypatch.delenv("MIMIC_HOME", raising=False)
    monkeypatch.delenv("MIMIC_CASES", raising=False)
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.delenv("CUSTOM_API_KEY", raising=False)
    for name in ("MIMIC_HARNESS", "MIMIC_HARNESS_COMMAND", "MIMIC_ROLE", "MIMIC_JUDGE_RUN", "MIMIC_RUN_DIR"):
        monkeypatch.delenv(name, raising=False)
    bport, pport = free_port(), free_port()
    monkeypatch.setattr(config, "BRIDGE_PORT", bport)
    monkeypatch.setattr(config, "PANEL_PORT", pport)
    monkeypatch.setenv("MIMIC_BRIDGE_PORT", str(bport))
    monkeypatch.setenv("MIMIC_PORT", str(pport))
    monkeypatch.setattr(config, "extension_port_path", lambda: root / "extension-port.json")
    config.ensure_home()
    return root


class FakeExtension:
    def __init__(self, port: int, handler: Callable[[str, dict[str, Any]], Any], instance: str = "test-ext") -> None:
        self.port = port
        self.handler = handler
        self.instance = instance
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)

    def headers(self) -> dict[str, str]:
        return {"X-Mimic": "ext", "X-Mimic-Instance": self.instance, "X-Mimic-Version": "0.1.0"}

    def loop(self) -> None:
        while not self.stop.is_set():
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/poll", headers=self.headers())
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    if r.status == 204:
                        continue
                    cmd = json.loads(r.read())
            except (OSError, ValueError):
                if self.stop.wait(0.2):
                    return
                continue
            self.calls.append((cmd["action"], cmd.get("args") or {}))
            try:
                res = {"id": cmd["id"], "ok": True, "result": self.handler(cmd["action"], cmd.get("args") or {})}
            except Exception as e:  # noqa: BLE001
                res = {"id": cmd["id"], "ok": False, "error": str(e)}
            body = json.dumps(res).encode()
            post = urllib.request.Request(f"http://127.0.0.1:{self.port}/result", data=body,
                                          headers={**self.headers(), "Content-Type": "application/json"})
            try:
                urllib.request.urlopen(post, timeout=10).read()
            except OSError:
                pass


def page_handler(state: dict[str, Any] | None = None) -> Callable[[str, dict[str, Any]], Any]:
    state = state if state is not None else {}
    state.setdefault("items", [])

    def handle(action: str, args: dict[str, Any]) -> Any:
        if action in ("status", "noThrottle", "navigate", "close", "activate", "chooseFiles", "back", "cdp"):
            if action == "cdp" and args.get("method") == "Input.insertText":
                state["typed"] = args["params"]["text"]
            return "ok"
        if action == "open":
            return {"id": 77, "windowId": 1}
        if action == "dialog":
            if args.get("accept") is None:
                return state.get("dialog")
            state["answered"] = args["accept"]
            state["dialog"] = None
            return "ok"
        if action == "tabs":
            return [{"id": 77, "url": "http://example.test/", "group": "Mimic · project"}, {"id": 5, "url": "https://private.example/", "group": None}]
        if action == "screenshot":
            return png_b64()
        if action in ("click", "key"):
            if action == "click":
                state["clicked"] = (args.get("x"), args.get("y"))
                if state.get("confirm_on_click"):
                    state["dialog"] = {"type": "confirm", "message": "Удалить задачу?", "url": "http://example.test/"}
            return {"x": args.get("x"), "y": args.get("y")}
        if action == "eval":
            expr = args["expression"]
            if "const [quietMs, maxMs]" in expr:
                return 120
            if "const [maxText, maxEls]" in expr:
                return {"url": "http://example.test/", "title": "Тест", "text": "Список дел\n" + "\n".join(state["items"]),
                        "textLength": 10, "scrollY": 0, "scrollMax": 0, "more": 0,
                        "elements": [{"ref": 1, "tag": "button", "role": "", "name": "Добавить", "inView": True},
                                     {"ref": 2, "tag": "input", "role": "", "name": "Новая задача", "type": "text",
                                      "value": "", "inView": True}]}
            if "__mimic-outline" in expr:
                return True
            if "visualViewport" in expr:
                return {"x": 10, "y": 20, "left": 5, "top": 15, "w": 10, "h": 10, "tag": "button", "type": "",
                        "editable": False, "label": "Добавить", "covered": None, "size": True}
            if "el.select()" in expr:
                return True
            if "const args =" in expr:
                state["js"] = expr
                return {"found": 3}
            return None
        raise ValueError(f"unknown action {action}")

    return handle


@pytest.fixture()
def bridge(home):
    from mimic.bridge import start_bridge

    server, state = start_bridge(config.BRIDGE_PORT)
    ext_state: dict[str, Any] = {}
    ext = FakeExtension(config.BRIDGE_PORT, page_handler(ext_state))
    ext.state = ext_state
    ext.thread.start()
    for _ in range(100):
        if state.connected():
            break
        threading.Event().wait(0.05)
    yield ext
    ext.stop.set()
    server.shutdown()
