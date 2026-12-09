import json
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from mimic import cases, config
from mimic.server import App, make_handler


@pytest.fixture()
def panel(home):
    app = App(None)
    app.scheduler.start()
    srv = ThreadingHTTPServer(("127.0.0.1", config.PANEL_PORT), make_handler(app, config.PANEL_PORT))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app
    srv.shutdown()


def req(path, method="GET", body=None, headers=None):
    hdr = {"Content-Type": "application/json"} if body is not None else {}
    hdr.update(headers or {})
    data = json.dumps(body).encode() if body is not None and not isinstance(body, bytes) else body
    r = urllib.request.Request(f"http://127.0.0.1:{config.PANEL_PORT}{path}", method=method, data=data, headers=hdr)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, json.loads(raw) if "json" in ctype else raw.decode()
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode()


def test_state_and_case_crud(panel):
    code, state = req("/api/state")
    assert code == 200 and state["cases"] == [] and state["paths"]["extension"].endswith("extension")
    code, made = req("/api/cases", "POST", {"title": "Вход в кабинет", "url": "https://example.com", "steps": "Войди"})
    assert code == 200 and made["id"] == "vhod-v-kabinet"
    code, upd = req("/api/cases/vhod-v-kabinet", "PUT", {"title": "Вход", "url": "https://example.com", "steps": "Войди",
                                                        "expect": "Кабинет"})
    assert code == 200 and upd["expect"] == "Кабинет"
    code, err = req("/api/cases", "POST", {"title": "", "url": "x", "steps": ""})
    assert code == 400 and "title" in err["error"]
    code, _ = req("/api/cases/vhod-v-kabinet", "DELETE", {})
    assert code == 200 and req("/api/state")[1]["cases"] == []


def test_state_reads_config_yaml_and_hides_keys(panel):
    config.save_secret("CUSTOM_API_KEY", "secret-123")
    config.save_settings({"provider": "custom", "custom_base_url": "https://x/anthropic", "model": "m", "max_parallel": 3})
    state = req("/api/state")[1]
    assert state["settings"]["provider"] == "custom" and state["settings"]["max_parallel"] == 3
    assert state["config"]["path"].endswith("config.yaml") and state["config"]["error"] is None
    assert "secret-123" not in json.dumps(state)
    assert req("/api/settings", "POST", {"provider": "claude"})[0] == 404
    config.settings_path().write_text("model: [unclosed")
    assert "не YAML" in req("/api/state")[1]["config"]["error"]


def test_mutations_need_json_and_same_origin(panel):
    raw = json.dumps({"title": "t", "url": "https://a", "steps": "s"}).encode()
    assert req("/api/cases", "POST", raw, {"Content-Type": "text/plain"})[0] == 415
    assert req("/api/cases", "POST", {"title": "t"}, {"Origin": "https://evil.example"})[0] == 403
    assert req("/api/state", headers={"Host": "evil.example:80"})[0] == 403


def test_static_demo_and_traversal(panel):
    assert req("/demo/todo.html")[0] == 200
    assert req("/demo/../../mimic/config.py")[0] == 404
    assert req("/files/runs/20261206-120000-x-abcd/steps/../../../etc/passwd")[0] == 404
    code, body = req("/")
    assert code in (200, 503)
    if code == 200:
        assert 'id="app"' in body


def test_run_and_judge_through_panel(panel, bridge, monkeypatch, tmp_path):
    script = tmp_path / "claude"
    script.write_text(f"#!/bin/sh\nexec {sys.executable} {config.REPO / 'tests' / 'fake_claude.py'} \"$@\"\n")
    script.chmod(0o755)
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", str(script))
    cases.save("demo", {"title": "Демо", "url": "https://example.com", "steps": "Добавь задачу"})
    assert req("/api/state")[1]["engine"]["harness"] == "self"
    code, res = req("/api/batches", "POST", {"case_ids": ["demo"], "label": "smoke", "parallel": 1})
    assert code == 400 and "harness: self" in res["error"]
    code, res = req("/api/judge", "POST", {"run_ids": ["x"]})
    assert code == 400 and "bin/mimic judge x" in res["error"]
    monkeypatch.setenv("MIMIC_HARNESS", "claude")
    code, res = req("/api/batches", "POST", {"case_ids": ["demo"], "label": "smoke", "parallel": 1})
    assert code == 200 and len(res["runs"]) == 1
    rid = res["runs"][0]
    assert req(f"/api/batches/{res['id']}")[1]["batch"]["label"] == "smoke"
    for _ in range(150):
        run = req(f"/api/runs/{rid}")[1]["run"]
        if run["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert run["status"] == "done", run
    code, _ = req(f"/api/runs/{rid}/judge", "POST", {})
    assert code == 200
    for _ in range(150):
        run = req(f"/api/runs/{rid}")[1]["run"]
        if (run.get("verdict") or {}).get("status") == "done":
            break
        time.sleep(0.1)
    assert run["verdict"]["verdict"] == "fail"
    state = req("/api/state")[1]
    assert state["cases"][0]["last_run"]["verdict"] == "fail"
    assert state["batches"][0]["label"] == "smoke" and state["batches"][0]["fail"] == 1
    code, html = req("/report.html?label=smoke")
    assert code == 200 and "Демо" in html and rid in html and "не пройден" in html
    assert req(f"/api/batches/{res['id']}", "DELETE", {})[0] == 200
    assert req("/api/state")[1]["batches"] == []
