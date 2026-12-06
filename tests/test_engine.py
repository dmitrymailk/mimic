from pathlib import Path

from mimic import config, engine


def _settings(**kw):
    s = dict(config.DEFAULT_SETTINGS)
    s.update(kw)
    return s


def test_claude_provider_uses_login(home, monkeypatch):
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", "/bin/echo")
    eng = engine.resolve(_settings(), {})
    assert eng["error"] is None and eng["env"] == {} and eng["model"] == ""
    cmd = engine.driver_cmd(eng, "SYS", Path("/tmp/mcp.json"))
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
    cmd = engine.driver_cmd(eng, "SYS", Path("/tmp/mcp.json"))
    assert cmd[cmd.index("--model") + 1] == "glm-5.3-flash"


def test_vision_rules(home, monkeypatch):
    monkeypatch.setenv("MIMIC_CLAUDE_BIN", "/bin/echo")
    eng = engine.resolve(_settings(provider="glm", judge_model="glm-5.4"), {"ZAI_API_KEY": "k"})
    assert eng["vision"] is True and eng["driver_vision"] is False
    eng = engine.resolve(_settings(provider="glm", vision="on"), {"ZAI_API_KEY": "k"})
    assert eng["vision"] is True
    eng = engine.resolve(_settings(vision="off"), {})
    assert eng["vision"] is False
    judge = engine.judge_cmd(engine.resolve(_settings(), {}), "S", Path("/tmp/run"))
    assert judge[judge.index("--tools") + 1] == "Read" and "--json-schema" in judge
    judge = engine.judge_cmd(eng, "S", Path("/tmp/run"))
    assert judge[judge.index("--tools") + 1] == ""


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
