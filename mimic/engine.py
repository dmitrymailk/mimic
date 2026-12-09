from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from mimic import config

BOOT = 'import runpy, sys; sys.path[0] = sys.argv.pop(1); runpy.run_module("mimic", run_name="__main__", alter_sys=True)'

HARNESSES: dict[str, dict[str, Any]] = {
    "claude": {
        "title": "Claude Code",
        "bin": "claude",
        "paths": ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"),
        "url": "https://claude.com/claude-code",
    },
    "codex": {
        "title": "Codex",
        "bin": "codex",
        "paths": ("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex", "/opt/homebrew/bin/codex",
                  "/usr/local/bin/codex", "~/.local/bin/codex"),
        "url": "https://developers.openai.com/codex/cli",
    },
    "qwen": {
        "title": "Qwen Code",
        "bin": "qwen",
        "paths": ("~/.local/bin/qwen", "/opt/homebrew/bin/qwen", "/usr/local/bin/qwen"),
        "url": "https://github.com/QwenLM/qwen-code",
    },
}

CAUSES = ("ok", "app", "case", "mimic", "env")

SELF_TITLE = "агент сам"
SELF_HINT = ("кейсы проходит сам агент, в котором вы работаете: bin/mimic run <кейс> открывает ему кейс и записывает "
             "каждый шаг. Фоновые запуски — только если вы их включили: harness: claude | codex | qwen или "
             "harness_command в .mimic/config.local.yaml")

class EngineError(Exception):
    pass


def find_bin(name: str) -> str | None:
    env = os.environ.get(f"MIMIC_{name.upper()}_BIN")
    if env:
        return env
    spec = HARNESSES[name]
    found = shutil.which(spec["bin"])
    if found:
        return found
    for cand in spec["paths"]:
        p = Path(cand).expanduser()
        if p.exists():
            return str(p)
    return None


def claude_bin() -> str | None:
    return find_bin("claude")


@lru_cache(maxsize=8)
def _version(path: str) -> str | None:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip().split("\n")[0] or None


def harness_info(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    eng = resolve(settings)
    path = eng.get("path")
    return {"name": eng["harness"], "title": eng["title"], "path": path,
            "version": _version(path) if path and eng["harness"] != "custom" else None}


def _claude(settings: dict[str, Any], secrets: dict[str, str]) -> dict[str, Any]:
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
            error = "не задан ключ Z.ai: впишите ZAI_API_KEY в .mimic/secrets.env"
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
            error = "не задан адрес API (Anthropic-совместимый): model.base_url в config.yaml"
        elif not key:
            error = "не задан ключ API: CUSTOM_API_KEY в .mimic/secrets.env"
        elif not model:
            error = "не задана модель: model.agent в config.yaml"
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

    path = claude_bin()
    if not path:
        error = error or "не найден Claude Code CLI (claude): установите его — https://claude.com/claude-code"
    label = "Claude Code" + (" · GLM" if provider == "glm" else "") + (f" · {model}" if model else "")
    return {"provider": provider, "model": model, "judge_model": judge_model, "effort": settings.get("effort") or "",
            "driver_vision": sees(model), "vision": sees(judge_model), "env": env, "unset": unset, "error": error,
            "path": path, "label": label}


def resolve(settings: dict[str, Any] | None = None, secrets: dict[str, str] | None = None) -> dict[str, Any]:
    settings = settings or config.load_settings()
    secrets = config.load_secrets() if secrets is None else secrets
    command = (settings.get("harness_command") or "").strip()
    name = "custom" if command else (settings.get("harness") or "self").strip().lower()
    sees = settings.get("vision", "auto") != "off"
    out: dict[str, Any] = {"harness": name, "command": command, "provider": name, "model": "", "judge_model": "",
                           "effort": "", "driver_vision": sees, "vision": sees, "env": {}, "unset": [], "error": None,
                           "path": None, "tools_via": "mcp"}
    if name == "self":
        out.update(title=SELF_TITLE, label=SELF_TITLE, tools_via="self")
    elif name == "claude":
        out.update(_claude(settings, secrets))
        out["title"] = "Claude Code"
    elif name in HARNESSES:
        spec = HARNESSES[name]
        out["title"] = out["label"] = spec["title"]
        out["path"] = find_bin(name)
        if not out["path"]:
            out["error"] = (f"не найден {spec['title']} ({spec['bin']}): установите его — {spec['url']} — "
                            "или выберите другой harness в config.yaml")
    elif name == "custom":
        try:
            argv0 = shlex.split(command)[0]
        except (ValueError, IndexError):
            argv0 = ""
        out["title"] = Path(argv0).name or "своя команда"
        out["label"] = f"{out['title']} (своя команда)"
        out["path"] = shutil.which(argv0) or (argv0 if argv0 and Path(argv0).expanduser().exists() else None)
        out["tools_via"] = "mcp" if "{mcp_config}" in command else "shell"
        if not out["path"]:
            out["error"] = f"harness_command: не найдена программа «{argv0}»"
    else:
        out["title"] = out["label"] = name
        out["error"] = f"неизвестный harness «{name}»: self, claude, codex, qwen — или своя команда в harness_command"
    return out


def child_env(engine: dict[str, Any], extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    for k in engine["unset"]:
        env.pop(k, None)
    env.update(engine["env"])
    env.update(extra or {})
    return env


def _claude_cmd(engine: dict[str, Any], model: str) -> list[str]:
    path = engine.get("path") or claude_bin()
    if not path:
        raise EngineError(engine["error"] or "claude не найден")
    cmd = [path, "-p", "--setting-sources", "local", "--no-session-persistence", "--permission-mode", "dontAsk"]
    if model:
        cmd += ["--model", model]
    if engine.get("effort"):
        cmd += ["--effort", engine["effort"]]
    return cmd


def _toml(value: Any) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k} = {_toml(v)}" for k, v in value.items()) + "}"
    return json.dumps(value, ensure_ascii=False)


def codex_mcp_overrides(server: dict[str, Any]) -> list[str]:
    out = []
    for key, value in (("command", server["command"]), ("args", server["args"]), ("env", server["env"]),
                       ("default_tools_approval_mode", "approve"), ("startup_timeout_sec", 30),
                       ("tool_timeout_sec", 600)):
        out += ["-c", f"mcp_servers.mimic.{key}={_toml(value)}"]
    return out


def launch(engine: dict[str, Any], role: str, mcp_path: Path, system: str, prompt: str) -> dict[str, Any]:
    name = engine["harness"]
    whole = f"{system}\n\n---\n\n{prompt}"
    if name == "claude":
        model = engine["model"] if role == "driver" else engine["judge_model"]
        cmd = _claude_cmd(engine, model) + [
            "--output-format", "stream-json", "--verbose",
            "--system-prompt", system,
            "--mcp-config", str(mcp_path), "--strict-mcp-config",
            "--tools", "", "--allowedTools", "mcp__mimic",
        ]
        return {"cmd": cmd, "stdin": prompt, "stream": "claude"}
    if not engine.get("path"):
        raise EngineError(engine["error"] or f"{name} не найден")
    if name == "qwen":
        cfg = json.loads(mcp_path.read_text(encoding="utf-8"))
        cfg["mcpServers"]["mimic"]["trust"] = True
        qwen_cfg = mcp_path.with_name("mcp.qwen.json")
        qwen_cfg.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        cmd = [engine["path"], "-p", whole, "-o", "stream-json", "--mcp-config", str(qwen_cfg),
               "--allowed-mcp-server-names", "mimic", "--approval-mode", "default"]
        return {"cmd": cmd, "stdin": "", "stream": "claude"}
    if name == "codex":
        server = json.loads(mcp_path.read_text(encoding="utf-8"))["mcpServers"]["mimic"]
        cmd = [engine["path"], "exec", "--json", "--ephemeral", "--skip-git-repo-check", "-s", "read-only",
               "-C", str(mcp_path.parent), "-c", 'approval_policy="never"', "--disable", "shell_tool",
               *codex_mcp_overrides(server), "-"]
        return {"cmd": cmd, "stdin": whole, "stream": "codex"}
    task = mcp_path.with_name("task.md")
    task.write_text(whole, encoding="utf-8")
    template = shlex.split(engine["command"])
    marks = {"{prompt_file}": str(task), "{prompt}": whole, "{mcp_config}": str(mcp_path), "{cwd}": str(mcp_path.parent)}
    cmd = []
    for arg in template:
        for mark, value in marks.items():
            arg = arg.replace(mark, value)
        cmd.append(arg)
    passes_prompt = any("{prompt}" in a or "{prompt_file}" in a for a in template)
    return {"cmd": cmd, "stdin": "" if passes_prompt else whole, "stream": "text"}


def mcp_config(run_dir: Path, start_url: str, vision: bool, viewport: str, step_delay: float = 0,
               background: bool = True, device: str = "", self_tools: bool = True, role: str = "driver",
               judge_of: Path | None = None, title: str = "", status_id: str = "") -> dict[str, Any]:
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
        "MIMIC_ROLE": role,
    }
    if viewport:
        env["MIMIC_VIEWPORT"] = viewport
    if device:
        env["MIMIC_DEVICE"] = device
    if judge_of:
        env["MIMIC_JUDGE_RUN"] = str(judge_of)
    if title:
        env["MIMIC_TITLE"] = title
    if status_id:
        env["MIMIC_STATUS_ID"] = status_id
    return {"mcpServers": {"mimic": {"command": sys.executable, "args": ["-m", "mimic", "mcp"], "env": env}}}


def shell_env(mcp: dict[str, Any]) -> dict[str, str]:
    return dict(mcp["mcpServers"]["mimic"]["env"])


def write_wrapper(folder: Path, mcp: dict[str, Any]) -> Path:
    lines = ["#!/bin/sh"] + [f"export {k}={shlex.quote(v)}" for k, v in shell_env(mcp).items()]
    lines.append(f'exec {shlex.quote(sys.executable)} -c {shlex.quote(BOOT)} {shlex.quote(str(config.REPO))} "$@"')
    path = folder / "mimic"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path
