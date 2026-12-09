import json
import subprocess
from pathlib import Path

from mimic import config, engine, runner
from tests.conftest import foreign_copy


def _settings(**kw):
    s = dict(config.DEFAULT_SETTINGS)
    s.update(kw)
    return s


def test_claude_provider_uses_login(home, monkeypatch):
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", "/bin/echo")
    eng = engine.resolve(_settings(), {})
    assert eng["error"] is None and eng["env"] == {} and eng["model"] == ""
    cmd = engine.launch(eng, "driver", Path("/tmp/mcp.json"), "SYS", "P")["cmd"]
    assert cmd[:2] == ["/bin/echo", "-p"]
    assert "--model" not in cmd
    for flag in ("--strict-mcp-config", "--no-session-persistence"):
        assert flag in cmd
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--allowedTools") + 1] == "mcp__mimic"
    assert cmd[cmd.index("--setting-sources") + 1] == "local"


def test_glm_needs_key_and_sets_env(home, monkeypatch):
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", "/bin/echo")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-dropped")
    eng = engine.resolve(_settings(provider="glm"), {})
    assert "ключ Z.ai" in eng["error"]
    eng = engine.resolve(_settings(provider="glm"), {"ZAI_API_KEY": "k"})
    assert eng["error"] is None
    assert eng["model"] == "glm-5.3-flash" and eng["judge_model"] == "glm-5.3-flash"
    assert eng["vision"] is False and eng["driver_vision"] is False
    env = engine.child_env(eng)
    assert env["ANTHROPIC_BASE_URL"] == "https://api.z.ai/api/anthropic"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "k"
    assert "ANTHROPIC_API_KEY" not in env
    cmd = engine.launch(eng, "driver", Path("/tmp/mcp.json"), "SYS", "P")["cmd"]
    assert cmd[cmd.index("--model") + 1] == "glm-5.3-flash"


def test_vision_rules(home, monkeypatch):
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", "/bin/echo")
    eng = engine.resolve(_settings(provider="glm", judge_model="glm-5.4"), {"ZAI_API_KEY": "k"})
    assert eng["vision"] is True and eng["driver_vision"] is False
    eng = engine.resolve(_settings(provider="glm", vision="on"), {"ZAI_API_KEY": "k"})
    assert eng["vision"] is True
    eng = engine.resolve(_settings(vision="off"), {})
    assert eng["vision"] is False
    spec = engine.launch(engine.resolve(_settings(), {}), "judge", Path("/tmp/mcp.json"), "S", "P")
    assert spec["cmd"][spec["cmd"].index("--tools") + 1] == "" and "--json-schema" not in spec["cmd"]
    assert spec["cmd"][spec["cmd"].index("--allowedTools") + 1] == "mcp__mimic" and spec["stdin"] == "P"


def test_custom_provider_validation(home, monkeypatch):
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", "/bin/echo")
    assert "адрес" in engine.resolve(_settings(provider="custom"), {})["error"]
    eng = engine.resolve(_settings(provider="custom", custom_base_url="https://x/anthropic", model="m"),
                         {"CUSTOM_API_KEY": "k"})
    assert eng["error"] is None and eng["env"]["ANTHROPIC_BASE_URL"] == "https://x/anthropic"


def test_missing_claude(home, monkeypatch):
    monkeypatch.setattr(engine, "claude_bin", lambda: None)
    assert "Claude Code CLI" in engine.resolve(_settings(), {})["error"]


def test_mcp_config_points_to_run(home, tmp_path):
    cfg = engine.mcp_config(tmp_path, "https://a", True, "1280x800")["mcpServers"]["mimic"]
    assert cfg["args"] == ["-m", "mimic", "mcp"]
    assert cfg["env"]["MIMIC_RUN_DIR"] == str(tmp_path)
    assert cfg["env"]["MIMIC_VIEWPORT"] == "1280x800"
    assert cfg["env"]["MIMIC_BRIDGE_PORT"] == str(config.BRIDGE_PORT)


def _mcp_file(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps(engine.mcp_config(tmp_path, "https://a", True, "")))
    return path


def test_codex_harness(home, monkeypatch, tmp_path):
    monkeypatch.setenv("MIMIC_CODEX_BIN", "/bin/echo")
    eng = engine.resolve(_settings(harness="codex"), {})
    assert eng["error"] is None and eng["label"] == "Codex" and eng["tools_via"] == "mcp"
    spec = engine.launch(eng, "judge", _mcp_file(tmp_path), "SYS", "P")
    cmd = spec["cmd"]
    assert cmd[:2] == ["/bin/echo", "exec"] and cmd[-1] == "-" and spec["stream"] == "codex"
    assert cmd[cmd.index("-s") + 1] == "read-only" and cmd[cmd.index("--disable") + 1] == "shell_tool"
    joined = " ".join(cmd)
    assert 'mcp_servers.mimic.default_tools_approval_mode="approve"' in joined
    assert "mcp_servers.mimic.env={" in joined and "MIMIC_RUN_DIR = " in joined
    assert spec["stdin"].startswith("SYS") and spec["stdin"].endswith("P")


def test_qwen_harness(home, monkeypatch, tmp_path):
    monkeypatch.setenv("MIMIC_QWEN_BIN", "/bin/echo")
    eng = engine.resolve(_settings(harness="qwen"), {})
    spec = engine.launch(eng, "driver", _mcp_file(tmp_path), "SYS", "P")
    cmd = spec["cmd"]
    assert cmd[cmd.index("-o") + 1] == "stream-json" and spec["stream"] == "claude"
    assert cmd[cmd.index("--allowed-mcp-server-names") + 1] == "mimic"
    cfg = json.loads(Path(cmd[cmd.index("--mcp-config") + 1]).read_text())
    assert cfg["mcpServers"]["mimic"]["trust"] is True


def test_custom_harness_command(home, tmp_path):
    eng = engine.resolve(_settings(harness_command="/bin/echo --yolo -p {prompt}"), {})
    assert eng["harness"] == "custom" and eng["tools_via"] == "shell" and eng["error"] is None
    spec = engine.launch(eng, "driver", _mcp_file(tmp_path), "SYS", "TASK")
    assert spec["cmd"][:3] == ["/bin/echo", "--yolo", "-p"] and spec["cmd"][3].endswith("TASK") and spec["stdin"] == ""
    eng = engine.resolve(_settings(harness_command="/bin/cat --mcp {mcp_config}"), {})
    assert eng["tools_via"] == "mcp"
    spec = engine.launch(eng, "driver", _mcp_file(tmp_path), "SYS", "TASK")
    assert spec["cmd"][-1].endswith("mcp.json") and spec["stdin"].endswith("TASK")
    assert "не найдена" in engine.resolve(_settings(harness_command="nope-agent -p {prompt}"), {})["error"]
    assert "неизвестный" in engine.resolve(_settings(harness="foo"), {})["error"]


def test_wrapper_sets_run_env(home, tmp_path):
    mcp = engine.mcp_config(tmp_path, "https://a", True, "", role="judge", judge_of=tmp_path)
    wrapper = engine.write_wrapper(tmp_path, mcp)
    text = wrapper.read_text()
    assert "export MIMIC_ROLE=judge" in text and f"export MIMIC_RUN_DIR={tmp_path}" in text
    out = subprocess.run([str(wrapper), "--version"], cwd=foreign_copy(tmp_path), capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0 and out.stdout.startswith("mimic "), out.stdout + out.stderr


def test_codex_events():
    lines = [
        {"type": "thread.started", "thread_id": "x"},
        {"type": "item.completed", "item": {"id": "i0", "type": "agent_message", "text": "Открываю"}},
        {"type": "item.started", "item": {"id": "i1", "type": "mcp_tool_call", "server": "mimic", "tool": "open",
                                          "arguments": {"url": "https://a"}}},
        {"type": "item.completed", "item": {"id": "i1", "type": "mcp_tool_call", "tool": "open", "status": "completed",
                                            "result": {"content": [{"type": "text", "text": "Страница открыта."}]}}},
        {"type": "item.completed", "item": {"id": "i2", "type": "mcp_tool_call", "tool": "snapshot", "status": "failed",
                                            "result": None, "error": {"message": "нужно подтверждение"}}},
        {"type": "turn.completed", "usage": {"input_tokens": 10}},
        {"type": "turn.failed", "error": {"message": "лимит"}},
    ]
    evs = [e for line in lines for e in runner.parse_line("codex", json.dumps(line))]
    assert [e["kind"] for e in evs] == ["init", "text", "tool", "result", "result", "end", "end"]
    assert evs[2]["name"] == "open" and evs[3]["text"] == "Страница открыта." and not evs[3]["error"]
    assert evs[4]["error"] and evs[4]["text"] == "нужно подтверждение"
    assert evs[5]["ok"] and not evs[6]["ok"] and evs[6]["error"] == "лимит"
    assert runner.parse_line("text", "  строка  ") == [{"kind": "text", "text": "строка"}]
    assert runner.parse_line("codex", "не json") == []


def test_harness_from_env(home, monkeypatch):
    monkeypatch.setenv("MIMIC_HARNESS", "codex")
    assert config.load_settings()["harness"] == "codex"


def test_detect_harness_from_env():
    assert engine.detect_harness({"CODEX_THREAD_ID": "x", "CLAUDECODE": "1"}) == "codex"
    assert engine.detect_harness({"QWEN_CODE": "1"}) == "qwen"
    assert engine.detect_harness({"CLAUDECODE": "1"}) == "claude"
    assert engine.detect_harness({}) is None


def test_setup_adopts_installing_agent(home, monkeypatch):
    from mimic import cli

    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "QWEN_CODE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "t1")
    monkeypatch.setattr(config, "ensure_ports", lambda: (config.BRIDGE_PORT, config.PANEL_PORT, None))
    config.local_settings_path().write_text("# личное\nmodel:\n  agent: \"m\"\n")
    assert cli.main(["setup"]) == 0
    assert config.load_settings()["harness"] == "codex"
    text = config.local_settings_path().read_text()
    assert text.startswith("# личное") and "agent: \"m\"" in text
    monkeypatch.setenv("CODEX_THREAD_ID", "")
    monkeypatch.setenv("QWEN_CODE", "1")
    assert cli.main(["setup"]) == 0
    assert config.load_settings()["harness"] == "codex"


def test_ports_move_when_another_copy_runs(home, monkeypatch):
    owners = {17365: "/elsewhere/mimic", 17366: "/elsewhere/mimic"}
    monkeypatch.delenv("MIMIC_BRIDGE_PORT", raising=False)
    monkeypatch.delenv("MIMIC_PORT", raising=False)
    monkeypatch.setattr(config, "port_owner", lambda p: owners.get(p))
    bridge, panel, moved = config.ensure_ports()
    assert (bridge, panel) == (17367, 17368) and moved == "/elsewhere/mimic"
    assert json.loads(config.ports_path().read_text()) == {"bridge": 17367, "panel": 17368}
    assert json.loads(config.extension_port_path().read_text()) == {"bridge": 17367, "root": str(config.root())}
    owners[17367] = str(config.root())
    assert config.ensure_ports()[:2] == (17367, 17368)
