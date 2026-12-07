import json
import threading
import urllib.error
import urllib.request

import pytest

from mimic import config
from mimic.bridge import BridgeError, call, health, start_bridge
from tests.conftest import FakeExtension


def _req(path, method="GET", headers=None, body=None, host=None):
    url = f"http://127.0.0.1:{config.BRIDGE_PORT}{path}"
    req = urllib.request.Request(url, method=method, data=body, headers=headers or {})
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_roundtrip_and_health(bridge):
    assert call("tabs")[0] == {"id": 77, "url": "http://example.test/", "group": "Mimic · project"}
    h = health()
    assert h["extension"] is True and h["version"] == "0.1.0"
    assert h["panel"].startswith("http://127.0.0.1:")


def test_extension_error_is_reported(bridge):
    with pytest.raises(BridgeError, match="unknown action"):
        call("nope")


def test_cmd_requires_token(bridge):
    body = json.dumps({"action": "tabs"}).encode()
    assert _req("/cmd", "POST", {"Content-Type": "application/json"}, body) == 403
    assert _req("/cmd", "POST", {"Content-Type": "application/json", "X-Mimic-Token": "wrong"}, body) == 403


def test_browser_pages_are_rejected(bridge):
    token = config.bridge_token()
    body = json.dumps({"action": "tabs"}).encode()
    hdr = {"Content-Type": "application/json", "X-Mimic-Token": token, "Origin": "https://evil.example"}
    assert _req("/cmd", "POST", hdr, body) == 403
    assert _req("/poll", headers={"X-Mimic": "ext", "X-Mimic-Instance": "x", "Origin": "https://evil.example"}) == 403
    assert _req("/poll") == 403
    assert _req("/health", host="evil.example:80") == 403
    assert _req("/cmd", "OPTIONS") == 403


def test_second_browser_is_busy(bridge):
    from mimic.bridge import extension_build

    status = _req("/poll", headers={"X-Mimic": "ext", "X-Mimic-Instance": "another", "X-Mimic-Build": extension_build()})
    assert status == 409
    assert health()["other_browsers"] == 1
    assert _req("/poll", headers={"X-Mimic": "ext", "X-Mimic-Instance": "legacy"}) == 200
    assert _req("/poll", headers={"X-Mimic": "ext", "X-Mimic-Instance": "legacy"}) == 409


def test_no_extension_fails_fast(home, monkeypatch):
    from mimic import bridge as b

    monkeypatch.setattr(b, "CONNECT_GRACE", 0.3)
    server, _ = start_bridge(config.BRIDGE_PORT)
    try:
        with pytest.raises(BridgeError, match="не подключено"):
            call("tabs", timeout=2)
    finally:
        server.shutdown()


def test_outdated_extension_gets_reload_once(bridge):
    from mimic.bridge import extension_build

    def poll(build):
        r = urllib.request.Request(f"http://127.0.0.1:{config.BRIDGE_PORT}/poll",
                                   headers={"X-Mimic": "ext", "X-Mimic-Instance": "test-ext", "X-Mimic-Build": build})
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read() or b"null") if resp.status == 200 else None

    bridge.stop.set()
    import time
    time.sleep(0.5)
    assert poll("old-build") == {"id": 0, "action": "reloadExtension", "args": {}}
    assert health()["outdated"] is True
    assert extension_build() and len(extension_build()) == 16


def test_guest_extension_is_not_reloaded(home):
    from urllib.parse import quote

    from mimic.bridge import BridgeState

    state = BridgeState(17367)
    ours, other = quote(str(config.root())), quote("/elsewhere/копия")
    assert state.claim("ext-1", "0.1.0", other)
    assert state.guest() and not state.needs_reload("ext-1", "old-build")
    h = state.health()
    assert h["guest"] and h["home"] == "/elsewhere/копия" and not h["outdated"] and h["root"] == str(config.root())
    assert state.claim("ext-2", "0.1.0", ours)
    assert not state.guest() and not state.claim("ext-1", "0.1.0", other)
    assert not state.claim("ext-3", "0.1.0", ours)


def test_legacy_extension_is_asked_to_reload(home):
    from mimic.bridge import BridgeState

    state = BridgeState(17365)
    assert state.claim("old-owner", "0.1.0")
    assert state.legacy_reload("old-other", "stale-build")
    assert not state.legacy_reload("old-other", "stale-build")
    assert state.claim("new-home", "0.1.0", str(config.root())) and state.owner == "new-home"
