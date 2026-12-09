import subprocess

import pytest

from mimic import cli, config
from tests.conftest import foreign_copy


def test_bin_runs_its_own_copy_from_any_folder(tmp_path):
    if not (config.REPO / ".venv" / "bin" / "python").exists():
        pytest.skip("нет .venv")
    out = subprocess.run([str(config.REPO / "bin" / "mimic"), "--version"], cwd=foreign_copy(tmp_path),
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and out.stdout.startswith("mimic "), out.stdout + out.stderr


def test_status_json_and_cases(home, capsys, monkeypatch):
    monkeypatch.setenv("MIMIC_CASES", str(config.REPO / "cases"))
    assert cli.main(["cases"]) == 0
    out = capsys.readouterr().out
    assert "demo-add-task" in out
    cli.main(["status", "--json"])
    n = len(list((config.REPO / "cases").glob("*.yaml")))
    assert f'"cases": {n}' in capsys.readouterr().out


def test_setup_is_project_local(home, capsys):
    assert cli.main(["setup"]) == 0
    root = config.root()
    assert (root / "config.yaml").exists() and (root / ".mimic" / "bridge.token").exists()
    assert (root / "cases").is_dir() and (root / "tools").is_dir()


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


def test_local_overlay_never_written_to_shared_config(home):
    config.local_settings_path().parent.mkdir(parents=True, exist_ok=True)
    config.local_settings_path().write_text('model:\n  provider: "custom"\n  base_url: "https://internal.example/anthropic"\n')
    assert config.load_settings()["custom_base_url"] == "https://internal.example/anthropic"
    config.save_settings({"timeout_min": 9})
    shared = config.settings_path().read_text()
    assert "internal.example" not in shared and 'provider: "claude"' in shared and "timeout_min: 9" in shared
    assert config.load_settings()["provider"] == "custom"
