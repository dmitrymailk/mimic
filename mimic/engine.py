from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from mimic import config

CLAUDE_CANDIDATES = (
    "~/.local/bin/claude",
    "~/.claude/local/claude",
    "/opt/homebrew/bin/claude",
    "/usr/local/bin/claude",
)

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
        "reason": {"type": "string"},
        "evidence_steps": {"type": "array", "items": {"type": "integer"}},
        "cause": {"type": "string", "enum": ["ok", "app", "case", "mimic", "env"]},
    },
    "required": ["verdict", "reason", "cause"],
    "additionalProperties": False,
}


class EngineError(Exception):
    pass


def claude_bin() -> str | None:
    env = os.environ.get("MIMIC_CLAUDE_BIN")
    if env:
        return env
    found = shutil.which("claude")
    if found:
        return found
    for cand in CLAUDE_CANDIDATES:
        p = Path(cand).expanduser()
        if p.exists():
            return str(p)
    return None


@lru_cache(maxsize=4)
def _version(path: str) -> str | None:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip().split("\n")[0] or None


def claude_info() -> dict[str, Any]:
    path = claude_bin()
    return {"path": path, "version": _version(path) if path else None}


def resolve(settings: dict[str, Any] | None = None, secrets: dict[str, str] | None = None) -> dict[str, Any]:
    settings = settings or config.load_settings()
    secrets = config.load_secrets() if secrets is None else secrets
    provider = settings["provider"]
    spec = config.PROVIDERS[provider]
    model = (settings.get("model") or spec.get("model") or "").strip()
    judge_model = (settings.get("judge_model") or model).strip()
    env: dict[str, str] = {}
    unset: list[str] = []
    error = None
    if provider == "glm":
        key = secrets.get(spec["key"], "")
        if not key:
            error = "не задан ключ Z.ai: откройте настройки панели и вставьте ключ GLM Coding Plan"
        env.update({
            "ANTHROPIC_BASE_URL": spec["base_url"],
            "ANTHROPIC_AUTH_TOKEN": key,
            "API_TIMEOUT_MS": "3000000",
            "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
            "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": spec["small_model"],
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        })
        unset.append("ANTHROPIC_API_KEY")
    elif provider == "custom":
        key = secrets.get(spec["key"], "")
        base = (settings.get("custom_base_url") or "").strip()
        if not base:
            error = "не задан адрес API (Anthropic-совместимый) в настройках"
        elif not key:
            error = "не задан ключ API в настройках"
        elif not model:
            error = "не задана модель в настройках"
        env.update({
            "ANTHROPIC_BASE_URL": base,
            "ANTHROPIC_AUTH_TOKEN": key,
            "API_TIMEOUT_MS": "3000000",
            "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
            "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        })
        unset.append("ANTHROPIC_API_KEY")
    vision_setting = settings.get("vision", "auto")

    def sees(m: str) -> bool:
        if vision_setting in ("on", "off"):
            return vision_setting == "on"
        if provider == "glm":
            return any(m.startswith(v) for v in spec.get("vision_models", ()))
        return bool(spec.get("vision"))

    if not claude_bin():
        error = error or "не найден Claude Code CLI (claude): установите его — https://claude.com/claude-code"
    return {"provider": provider, "model": model, "judge_model": judge_model, "effort": settings.get("effort") or "",
            "driver_vision": sees(model), "vision": sees(judge_model), "env": env, "unset": unset, "error": error,
            "label": f"{spec['title']}" + (f" · {model}" if model else "")}


def child_env(engine: dict[str, Any], extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    for k in engine["unset"]:
        env.pop(k, None)
    env.update(engine["env"])
    env.update(extra or {})
    return env


def base_cmd(engine: dict[str, Any], model: str) -> list[str]:
    path = claude_bin()
    if not path:
        raise EngineError(engine["error"] or "claude не найден")
    cmd = [path, "-p", "--setting-sources", "local", "--no-session-persistence", "--permission-mode", "dontAsk"]
    if model:
        cmd += ["--model", model]
    if engine.get("effort"):
        cmd += ["--effort", engine["effort"]]
    return cmd


def driver_cmd(engine: dict[str, Any], system_prompt: str, mcp_config: Path) -> list[str]:
    return base_cmd(engine, engine["model"]) + [
        "--output-format", "stream-json", "--verbose",
        "--system-prompt", system_prompt,
        "--mcp-config", str(mcp_config), "--strict-mcp-config",
        "--tools", "", "--allowedTools", "mcp__mimic",
    ]


def judge_cmd(engine: dict[str, Any], system_prompt: str, run_dir: Path) -> list[str]:
    cmd = base_cmd(engine, engine["judge_model"]) + [
        "--output-format", "stream-json", "--verbose",
        "--json-schema", json.dumps(VERDICT_SCHEMA),
        "--system-prompt", system_prompt,
        "--strict-mcp-config",
    ]
    if engine["vision"]:
        cmd += ["--tools", "Read", "--allowedTools", "Read", "--add-dir", str(run_dir)]
    else:
        cmd += ["--tools", ""]
    return cmd


def mcp_config(run_dir: Path, start_url: str, vision: bool, viewport: str, step_delay: float = 0,
               background: bool = True, device: str = "", self_tools: bool = True) -> dict[str, Any]:
    env = {
        "PYTHONPATH": str(config.REPO),
        "MIMIC_ROOT": str(config.root()),
        "MIMIC_CASES": str(config.cases_dir()),
        "MIMIC_BRIDGE_PORT": str(config.BRIDGE_PORT),
        "MIMIC_PORT": str(config.PANEL_PORT),
        "MIMIC_RUN_DIR": str(run_dir),
        "MIMIC_START_URL": start_url,
        "MIMIC_FILES_ROOT": str(config.cases_dir()),
        "MIMIC_VISION": "1" if vision else "0",
        "MIMIC_BACKGROUND": "1" if background else "0",
        "MIMIC_STEP_DELAY": str(max(0.0, min(10.0, step_delay))),
        "MIMIC_SELF_TOOLS": "1" if self_tools else "0",
    }
    if viewport:
        env["MIMIC_VIEWPORT"] = viewport
    if device:
        env["MIMIC_DEVICE"] = device
    return {"mcpServers": {"mimic": {"command": sys.executable, "args": ["-m", "mimic", "mcp"], "env": env}}}
