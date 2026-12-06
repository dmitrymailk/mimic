import plistlib
import subprocess

from mimic import cli, config


def test_autostart_plist_on_macos(home, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(cli.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(cli.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    where = cli._autostart_on()
    plist = plistlib.loads((tmp_path / "Library" / "LaunchAgents" / f"{cli.LABEL}.plist").read_bytes())
    assert where.startswith("LaunchAgent")
    assert plist["ProgramArguments"][1:] == ["-m", "mimic", "serve"]
    assert plist["EnvironmentVariables"]["MIMIC_HOME"] == str(config.home())
    assert plist["KeepAlive"] == {"SuccessfulExit": False} and plist["RunAtLoad"] is True
    assert any(c[:2] == ["launchctl", "bootstrap"] for c in calls)
    assert cli._autostart_state()
    cli._autostart_off()
    assert not cli._autostart_state()


def test_status_json_and_cases(home, capsys):
    config.seed_examples()
    assert cli.main(["cases"]) == 0
    out = capsys.readouterr().out
    assert "demo-add-task" in out
    cli.main(["status", "--json"])
    assert '"cases": 5' in capsys.readouterr().out


def test_config_yaml_roundtrip_and_migration(home):
    import json

    config.legacy_settings_path().write_text(json.dumps({"provider": "glm", "max_parallel": 5}))
    assert config.load_settings()["provider"] == "glm"
    config.save_settings({"timeout_min": 7})
    text = config.settings_path().read_text()
    assert "provider: \"glm\"" in text and "parallel: 5" in text and "timeout_min: 7" in text
    assert not config.legacy_settings_path().exists()
    text = text.replace("parallel: 5", "parallel: 2").replace("auto_judge: false", "auto_judge: true")
    config.settings_path().write_text(text)
    s = config.load_settings()
    assert s["max_parallel"] == 2 and s["auto_judge"] is True and s["timeout_min"] == 7
