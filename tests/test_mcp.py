import json
import os
import subprocess
import sys

from mimic import config


class Client:
    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, "-m", "mimic", "mcp"], cwd=config.REPO, env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.n = 0

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        if notify:
            return None
        while True:
            line = self.p.stdout.readline()
            assert line, self.p.stderr.read()
            data = json.loads(line)
            if data.get("id") == self.n:
                assert "error" not in data, data
                return data["result"]

    def tool(self, name, **args):
        return self.send("tools/call", {"name": name, "arguments": args})

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)


def test_mcp_tools_record_steps(bridge, home, tmp_path):
    run_dir = config.runs_dir() / "20261206-120000-demo-abcd"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({"id": run_dir.name, "case": {"title": "Демо"}}))
    files_root = tmp_path / "cases"
    (files_root / "files").mkdir(parents=True)
    (files_root / "files" / "a.txt").write_text("hi")
    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent), MIMIC_RUN_DIR=str(run_dir),
               MIMIC_START_URL="http://example.test/", MIMIC_FILES_ROOT=str(files_root), MIMIC_VISION="1",
               MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    c = Client(env)
    try:
        init = c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "test", "version": "1"}})
        assert init["serverInfo"]["name"] == "mimic"
        c.send("notifications/initialized", notify=True)
        names = {t["name"] for t in c.send("tools/list")["tools"]}
        assert {"snapshot", "click", "type", "press", "upload", "wait", "finish", "dialog", "screenshot"} <= names

        snap = c.tool("snapshot")
        text = snap["content"][0]["text"]
        assert "[1] button «Добавить»" in text and "Список дел" in text
        opened = [a for a, args in bridge.calls if a == "open"]
        assert opened and dict(bridge.calls)["open"]["background"] is True and dict(bridge.calls)["open"]["group"] == "Mimic · project"

        res = c.tool("click", ref=1, what="кнопка Добавить")
        assert not res.get("isError")
        assert res["content"][0]["text"].startswith("Шаг 2.")
        steps = [json.loads(x) for x in (run_dir / "steps.jsonl").read_text().splitlines()]
        assert [s["action"] for s in steps] == ["open", "click"]
        assert steps[1]["caption"] == "Клик: кнопка Добавить"
        assert (run_dir / steps[1]["shot"]).exists() and (run_dir / steps[1]["thumb"]).exists()
        assert (run_dir / "pages" / "002.txt").read_text().startswith("URL: http://example.test/")
        assert json.loads((run_dir / "tab.json").read_text())["tab"] == 77

        c.tool("type", ref=2, text="Купить молоко", submit=True, what="поле задачи")
        assert bridge.state["typed"] == "Купить молоко"

        bad = c.tool("upload", ref=2, files=["../../etc/passwd"])
        assert bad.get("isError") and "вне папки кейсов" in bad["content"][0]["text"]
        ok = c.tool("upload", ref=2, files=["files/a.txt"])
        assert not ok.get("isError")

        pic = c.tool("screenshot")
        assert any(part["type"] == "image" for part in pic["content"])

        done = c.tool("finish", status="passed", summary="Задача добавилась.")
        assert "Итог записан" in done["content"][0]["text"]
        result = json.loads((run_dir / "result.json").read_text())
        assert result["status"] == "passed" and result["steps"] >= 5
    finally:
        c.close()


def test_interactive_mcp_records_agent_check(bridge, home):
    from mimic import live, runner

    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent),
               MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    env.pop("MIMIC_RUN_DIR", None)
    c = Client(env)
    try:
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "test", "version": "1"}})
        c.send("notifications/initialized", notify=True)
        names = {t["name"] for t in c.send("tools/list")["tools"]}
        assert {"open", "finish", "tabs", "switch_tab", "downloads"} <= names
        res = c.tool("snapshot")
        assert res.get("isError") and "open" in res["content"][0]["text"]
        res = c.tool("open", url="http://example.test/")
        assert not res.get("isError") and "[2] input" in res["content"][0]["text"]
        rid = live.state()["run"]
        run = runner.load(rid)
        assert run["origin"] == "agent" and run["status"] == "running" and run["batch"]
        c.tool("click", ref=1, what="кнопка Добавить")
        assert [s["caption"] for s in runner.steps(rid)][-1] == "Клик: кнопка Добавить"
        assert "example.test" in c.tool("tabs")["content"][0]["text"]
        assert not c.tool("switch_tab", tab="example").get("isError")
        out = c.tool("finish", status="passed", summary="Добавил задачу.")
        assert rid in out["content"][0]["text"]
        done = runner.load(rid)
        assert done["status"] == "done" and done["driver"]["status"] == "passed" and "run" not in live.state()
    finally:
        c.close()


def test_agent_extends_itself(bridge, home):
    run_dir = config.runs_dir() / "20261207-120000-demo-abcd"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({"id": run_dir.name, "case": {"title": "Демо"}}))
    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent), MIMIC_RUN_DIR=str(run_dir),
               MIMIC_START_URL="http://example.test/", MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    c = Client(env)
    try:
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        c.send("notifications/initialized", notify=True)
        names = {t["name"] for t in c.send("tools/list")["tools"]}
        assert {"run_js", "save_tool", "use_tool"} <= names
        out = c.tool("run_js", code="return deepAll('label').length", what="посчитать подписи")
        assert '"found": 3' in out["content"][0]["text"] and "markRef" in bridge.state["js"]
        call = lambda tool, **a: c.send("tools/call", {"name": tool, "arguments": a})  # noqa: E731
        saved = call("save_tool", name="open_menu", description="открыть меню языков", code="return 1",
                     params={"lang": "код языка"})
        assert "сохранён" in saved["content"][0]["text"]
        assert json.loads((config.tools_dir() / "open_menu.json").read_text())["author_run"] == run_dir.name
        call("use_tool", name="open_menu", args={"lang": "en"})
        assert '"lang": "en"' in bridge.state["js"]
        assert json.loads((config.tools_dir() / "open_menu.json").read_text())["uses"] == 1
        bad = call("use_tool", name="nope")
        assert bad.get("isError") and "open_menu" in bad["content"][0]["text"]
        captions = [json.loads(x)["caption"] for x in (run_dir / "steps.jsonl").read_text().splitlines()]
        assert "JavaScript: посчитать подписи" in captions and any(c.startswith("Свой инструмент open_menu") for c in captions)
    finally:
        c.close()


def test_dialog_step_gets_drawn_screenshot(bridge, home):
    from PIL import Image

    run_dir = config.runs_dir() / "20261207-130000-demo-dlg1"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({"id": run_dir.name, "case": {"title": "Демо"}}))
    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent), MIMIC_RUN_DIR=str(run_dir),
               MIMIC_START_URL="http://example.test/", MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    bridge.state["confirm_on_click"] = True
    c = Client(env)
    try:
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        c.send("notifications/initialized", notify=True)
        c.tool("snapshot")
        out = c.tool("click", ref=1, what="кнопка Удалить")
        assert "Удалить задачу?" in out["content"][0]["text"]
        bridge.state["confirm_on_click"] = False
        c.tool("dialog", accept=False)
        assert bridge.state["answered"] is False
        steps = [json.loads(x) for x in (run_dir / "steps.jsonl").read_text().splitlines()]
        click = [s for s in steps if s["action"] == "click"]
        assert len(click) == 1 and "диалог «Удалить задачу?»" in click[0]["caption"]
        assert click[0]["shot"] and Image.open(run_dir / click[0]["shot"]).width > 0
        assert not any(s["action"] == "dialog-open" for s in steps)
        assert all(s["shot"] for s in steps)
    finally:
        c.close()


def test_judge_role_tools_and_verdict(bridge, home):
    from PIL import Image as PILImage

    run_dir = config.runs_dir() / "20261207-140000-demo-jdg1"
    (run_dir / "steps").mkdir(parents=True)
    (run_dir / "pages").mkdir()
    (run_dir / "run.json").write_text(json.dumps({"id": run_dir.name, "case": {"title": "Демо"}}))
    PILImage.new("RGB", (40, 30), (10, 200, 10)).save(run_dir / "steps" / "001.jpg")
    (run_dir / "pages" / "001.txt").write_text("URL: x\nЗадача «Купить молоко» в списке", encoding="utf-8")
    (run_dir / "steps.jsonl").write_text(json.dumps({"n": 1, "caption": "Клик: Добавить", "shot": "steps/001.jpg",
                                                     "page": "pages/001.txt"}, ensure_ascii=False) + "\n")
    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent), MIMIC_RUN_DIR=str(run_dir / "judge"),
               MIMIC_ROLE="judge", MIMIC_JUDGE_RUN=str(run_dir), MIMIC_START_URL="", MIMIC_VISION="1",
               MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    c = Client(env)
    try:
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        c.send("notifications/initialized", notify=True)
        names = {t["name"] for t in c.send("tools/list")["tools"]}
        assert {"step_screenshot", "step_page", "verdict", "open", "snapshot"} <= names
        assert not {"finish", "upload", "save_tool"} & names
        page = c.tool("step_page", n=1)
        assert "Купить молоко" in page["content"][0]["text"]
        shot = c.tool("step_screenshot", n=1)
        assert any(part["type"] == "image" for part in shot["content"])
        assert c.tool("step_page", n=9).get("isError")
        out = c.tool("verdict", verdict="pass", reason="Задача видна на шаге 1", cause="ok", evidence_steps=[1],
                     checked="")
        assert "Вердикт записан" in out["content"][0]["text"]
        v = json.loads((run_dir / "verdict.json").read_text())
        assert v["status"] == "done" and v["verdict"] == "pass" and v["evidence_steps"] == [1] and v["by"] == "judge"
        c.tool("open", url="http://example.test/")
        assert (run_dir / "judge" / "steps.jsonl").exists() and not (run_dir / "result.json").exists()
    finally:
        c.close()


def test_terminal_browser_records_agent_check(bridge, home):
    from mimic import live, runner

    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent),
               MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    env.pop("MIMIC_RUN_DIR", None)
    run = lambda *a: subprocess.run([sys.executable, "-m", "mimic", *a], cwd=config.REPO, env=env,  # noqa: E731
                                    capture_output=True, text=True, timeout=60)
    out = run("browser", "snapshot")
    assert out.returncode != 0 and "нет начатой проверки" in out.stderr
    out = run("browser", "open", "http://example.test/", "--title", "Проверка задач")
    assert out.returncode == 0 and "[2] input" in out.stdout and "Запись проверки" in out.stdout, out.stderr
    rid = live.state()["run"]
    d = runner.run_dir(rid)
    assert json.loads((d / "tab.json").read_text())["tab"] == 77
    assert runner.load(rid)["case"]["title"] == "Проверка задач"
    out = run("browser", "click", "1", "кнопка", "Добавить")
    assert out.returncode == 0 and "Готово" in out.stdout, out.stderr
    out = run("browser", "screenshot")
    assert out.returncode == 0 and str(d / "steps") in out.stdout
    assert [s["caption"] for s in runner.steps(rid)] == ["Открыта страница http://example.test/", "Клик: кнопка Добавить",
                                                         "Снимок экрана"]
    assert "example.test" in run("browser", "tabs").stdout
    out = run("finish", "passed", "--summary", "Задача добавлена.")
    assert out.returncode == 0 and f"#/run/{rid}" in out.stdout, out.stderr
    final = runner.load(rid)
    assert final["status"] == "done" and final["driver"]["status"] == "passed" and "run" not in live.state()
    assert any(a == "close" for a, _ in bridge.calls)
    assert run("browser", "click", "1").returncode != 0


def test_self_run_opens_case_for_the_agent(bridge, home):
    from mimic import cases, live, runner

    cases.save("demo", {"title": "Демо", "url": "http://example.test/", "steps": "Добавь задачу «Молоко»",
                        "expect": "Задача в списке"})
    cases.save("demo2", {"title": "Демо 2", "url": "http://example.test/", "steps": "Удали задачу"})
    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent),
               MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    env.pop("MIMIC_RUN_DIR", None)
    run = lambda *a: subprocess.run([sys.executable, "-m", "mimic", *a], cwd=config.REPO, env=env,  # noqa: E731
                                    capture_output=True, text=True, timeout=60)
    out = run("run", "demo", "demo2", "--label", "проба")
    assert out.returncode == 0, out.stderr
    assert "проходишь ты сам" in out.stdout and "Добавь задачу «Молоко»" in out.stdout and "[2] input" in out.stdout
    assert "bin/mimic run demo2 --label 'проба'" in out.stdout and "bin/mimic finish" in out.stdout
    rid = live.state()["run"]
    started = runner.load(rid)
    assert started["case_id"] == "demo" and started["label"] == "проба" and started["origin"] == "agent"
    c = Client(env)
    try:
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "test", "version": "1"}})
        c.send("notifications/initialized", notify=True)
        res = c.tool("click", ref=1, what="кнопка Добавить")
        assert not res.get("isError"), res
        assert [s["caption"] for s in runner.steps(rid)] == ["Открыта страница http://example.test/",
                                                             "Клик: кнопка Добавить"]
        assert rid in c.tool("finish", status="passed", summary="Задача добавлена.")["content"][0]["text"]
    finally:
        c.close()
    out = run("judge", rid)
    assert out.returncode == 0 and "Судишь ты сам" in out.stdout and f"--run {rid}" in out.stdout, out.stderr
    out = run("verdict", "pass", "--run", rid, "--cause", "ok", "--reason", "Задача видна на шаге 2.", "--steps", "2")
    assert out.returncode == 0, out.stderr
    final = runner.load(rid)
    assert final["status"] == "done" and final["verdict"]["verdict"] == "pass" and final["verdict"]["by"] == "agent"


def test_tab_tools_hide_foreign_tabs(bridge, home):
    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_ROOT=str(home.parent),
               MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT))
    env.pop("MIMIC_RUN_DIR", None)
    c = Client(env)
    try:
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        c.send("notifications/initialized", notify=True)
        text = c.tool("tabs")["content"][0]["text"]
        assert "example.test" in text and "private.example" not in text
        assert c.tool("switch_tab", tab="private").get("isError")
    finally:
        c.close()
