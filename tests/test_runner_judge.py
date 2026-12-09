import json
import os
import subprocess
import sys
import time

import pytest

from mimic import cases, config, judge, runner


@pytest.fixture()
def fake_claude(monkeypatch, tmp_path):
    script = tmp_path / "claude"
    script.write_text(f"#!/bin/sh\nexec {sys.executable} {config.REPO / 'tests' / 'fake_claude.py'} \"$@\"\n")
    script.chmod(0o755)
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", str(script))
    monkeypatch.setenv("MIMIC_HARNESS", "claude")
    return script


def _case():
    return cases.save("demo", {"title": "Демо", "url": "{panel}/demo/todo.html", "steps": "Добавь задачу",
                               "expect": "Задача в списке"})


def test_self_mode_never_starts_a_background_agent(home):
    run = runner.create(_case())
    out = runner.execute(run["id"])
    assert out["status"] == "error" and "harness: self" in out["error"]
    v = judge.execute(run["id"])
    assert v["status"] == "error" and f"bin/mimic judge {run['id']}" in v["error"]


def test_run_done_then_judge(bridge, fake_claude):
    run = runner.create(_case())
    assert run["url"].endswith("/demo/todo.html") and run["url"].startswith("http://127.0.0.1:")
    done = runner.execute(run["id"])
    assert done["status"] == "done", done
    assert done["driver"]["status"] == "passed"
    assert done["stats"]["turns"] == 3 and done["actual_model"] == "fake-model"
    kinds = [e["kind"] for e in runner.transcript(run["id"])]
    assert kinds == ["init", "text", "tool", "result", "end"]
    assert any(a == "status" and args.get("state") == "passed" for a, args in bridge.calls)
    s = runner.summary(run["id"])
    assert s["steps"] == 2 and s["driver_status"] == "passed" and s["title"] == "Демо"

    judge.queue(run["id"])
    v = judge.execute(run["id"])
    assert v["status"] == "done" and v["verdict"] == "fail" and v["evidence_steps"] == [2]
    prompt = (runner.run_dir(run["id"]) / "judge_prompt.md").read_text()
    assert "# Запись запуска" in prompt and "step_screenshot" in prompt and "Скриншотов ты не видишь" not in prompt
    assert (runner.run_dir(run["id"]) / "judge" / "mcp.json").exists()
    env = json.loads((runner.run_dir(run["id"]) / "judge" / "mcp.json").read_text())["mcpServers"]["mimic"]["env"]
    assert env["MIMIC_ROLE"] == "judge" and env["MIMIC_JUDGE_RUN"] == str(runner.run_dir(run["id"]))
    assert v["harness"] == "claude" and v["engine"].startswith("Claude Code")
    assert runner.summary(run["id"])["verdict"] == "fail"


def test_run_without_finish_is_error(bridge, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "noresult")
    run = runner.create(_case())
    out = runner.execute(run["id"])
    assert out["status"] == "error" and "finish" in out["error"]


def test_api_error_is_reported(bridge, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "apierror")
    run = runner.create(_case())
    out = runner.execute(run["id"])
    assert out["status"] == "error" and "401" in out["error"]


def test_glm_without_key_fails_before_start(bridge, fake_claude):
    config.save_settings({"provider": "glm"})
    run = runner.create(_case())
    out = runner.execute(run["id"])
    assert out["status"] == "error" and "Z.ai" in out["error"]


def test_stop_kills_agent(bridge, fake_claude, home):
    run = runner.create(_case())
    env = dict(os.environ, FAKE_MODE="hang", PYTHONPATH=str(config.REPO))
    worker = subprocess.Popen([sys.executable, "-m", "mimic", "worker", "run", run["id"]], cwd=config.REPO, env=env)
    try:
        for _ in range(100):
            data = runner.load(run["id"])
            if data.get("agent_pid") and runner.transcript(run["id"]):
                break
            time.sleep(0.1)
        runner.update(run["id"], pid=worker.pid)
        assert runner.request_stop(run["id"]) == "stopping"
        worker.wait(20)
        data = runner.load(run["id"])
        assert data["status"] == "stopped"
        assert not runner.pid_alive(data["agent_pid"])
    finally:
        if worker.poll() is None:
            worker.kill()


def test_judge_refuses_running_and_bad_output(bridge, fake_claude, monkeypatch):
    run = runner.create(_case())
    with pytest.raises(judge.JudgeError):
        judge.queue(run["id"])
    runner.execute(run["id"])
    monkeypatch.setenv("FAKE_MODE", "judge-garbage")
    v = judge.execute(run["id"])
    assert v["status"] == "error" and "не вынес вердикт" in v["error"]
    monkeypatch.setenv("FAKE_MODE", "judge-text")
    v = judge.execute(run["id"])
    assert v["status"] == "done" and v["verdict"] == "pass" and v["cause"] == "ok"


def test_parse_final_variants():
    text = 'Смотрел шаги. {"verdict": "pass", "reason": "Видно на шаге 3", "evidence_steps": [3]}'
    assert judge.parse_final(text)["evidence_steps"] == [3]
    assert judge.parse_final(text)["cause"] == "ok"
    with pytest.raises(judge.JudgeError):
        judge.parse_final("просто текст")
    with pytest.raises(judge.JudgeError):
        judge.parse_final('{"verdict": "maybe", "reason": "x"}')


def test_verdict_command_records_agent_verdict(bridge, fake_claude, capsys):
    from mimic import cli

    run = runner.create(_case())
    runner.execute(run["id"])
    assert cli.main(["verdict", "fail", "--run", run["id"], "--cause", "app", "--reason", "Задачи нет на шаге 2",
                     "--steps", "2"]) == 0
    v = runner.load(run["id"])["verdict"]
    assert v["verdict"] == "fail" and v["cause"] == "app" and v["evidence_steps"] == [2] and v["by"] == "agent"
    assert "Вердикт записан" in capsys.readouterr().out


def test_delete_run(bridge, fake_claude):
    run = runner.create(_case())
    runner.execute(run["id"])
    runner.delete(run["id"])
    assert not runner.run_dir(run["id"]).exists()
    with pytest.raises(runner.RunError):
        runner.run_dir("../../etc")


def test_bad_key_aborts_fast(bridge, fake_claude, monkeypatch):
    import time as _t

    monkeypatch.setenv("FAKE_MODE", "auth")
    run = runner.create(_case())
    t0 = _t.time()
    out = runner.execute(run["id"])
    assert _t.time() - t0 < 15
    assert out["status"] == "error" and "отклонила ключ" in out["error"] and "401" in out["error"]
    assert any(e["kind"] == "retry" for e in runner.transcript(run["id"]))
    t0 = _t.time()
    v = judge.execute(run["id"])
    assert _t.time() - t0 < 15
    assert v["status"] == "error" and "отклонила ключ" in v["error"]


def test_label_show_and_report(bridge, fake_claude, capsys):
    from mimic import cli, report

    run = runner.create(_case(), label="ночной")
    runner.execute(run["id"])
    judge.execute(run["id"])
    assert runner.summary(run["id"])["label"] == "ночной"
    text = runner.describe(run["id"])
    assert "Метка: ночной" in text and "## Шаги запуска" in text and "fail (причина" in text
    assert cli.main(["show", run["id"]]) == 0 and run["id"] in capsys.readouterr().out
    html, name = report.render("ночной")
    assert run["id"] in html and "не пройден" in html and name.endswith(".html")
    assert report.select("нет-такой") == []
