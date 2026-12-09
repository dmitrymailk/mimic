from __future__ import annotations

import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
EXTENSION_DIR = REPO / "extension"
WEB_DIST = REPO / "web" / "dist"
EXAMPLES = REPO / "examples"

DEFAULT_BRIDGE_PORT = 17365
DEFAULT_PANEL_PORT = 17366
HOST = "127.0.0.1"

PROVIDERS: dict[str, dict[str, Any]] = {
    "claude": {
        "title": "Claude Code — ваш логин",
        "model": "",
        "vision": True,
    },
    "glm": {
        "title": "GLM Coding Plan (Z.ai)",
        "model": "glm-5.3-flash",
        "small_model": "glm-5.3-flash",
        "base_url": "https://api.z.ai/api/anthropic",
        "key": "ZAI_API_KEY",
        "vision_models": ("glm-5.4",),
    },
    "custom": {
        "title": "Другой Anthropic-совместимый API",
        "model": "",
        "key": "CUSTOM_API_KEY",
        "vision": False,
    },
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "harness": "self",
    "harness_command": "",
    "provider": "claude",
    "model": "",
    "judge_model": "",
    "effort": "",
    "vision": "auto",
    "custom_base_url": "",
    "max_parallel": 2,
    "auto_judge": False,
    "timeout_min": 15,
    "viewport": "",
    "keep_tab": False,
    "self_tools": True,
}

SECRET_KEYS = ("ZAI_API_KEY", "CUSTOM_API_KEY")

_lock = threading.Lock()


def root() -> Path:
    return Path(os.environ.get("MIMIC_ROOT") or REPO).expanduser()


def home() -> Path:
    return root() / ".mimic"


def cases_dir() -> Path:
    raw = os.environ.get("MIMIC_CASES")
    return Path(raw).expanduser() if raw else root() / "cases"


def tools_dir() -> Path:
    return root() / "tools"


def runs_dir() -> Path:
    return home() / "runs"


def settings_path() -> Path:
    return root() / "config.yaml"


def local_settings_path() -> Path:
    return home() / "config.local.yaml"


def legacy_settings_path() -> Path:
    return home() / "settings.json"


def secrets_path() -> Path:
    return home() / "secrets.env"


def token_path() -> Path:
    return home() / "bridge.token"


def ports_path() -> Path:
    return home() / "ports.json"


def extension_port_path() -> Path:
    return EXTENSION_DIR / "port.json"


def _saved_ports() -> tuple[int, int] | None:
    try:
        data = json.loads(ports_path().read_text())
        return int(data["bridge"]), int(data["panel"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _initial_ports() -> tuple[int, int]:
    saved = _saved_ports() or (DEFAULT_BRIDGE_PORT, DEFAULT_PANEL_PORT)
    bridge = int(os.environ.get("MIMIC_BRIDGE_PORT") or saved[0])
    panel = int(os.environ.get("MIMIC_PORT") or saved[1])
    return bridge, panel


BRIDGE_PORT, PANEL_PORT = _initial_ports()


def port_owner(port: int) -> str | None:
    import socket
    import urllib.request

    with socket.socket() as s:
        s.settimeout(0.5)
        if s.connect_ex((HOST, port)) != 0:
            return None
    for path in ("/health", "/api/health"):
        try:
            with urllib.request.urlopen(f"http://{HOST}:{port}{path}", timeout=2) as r:
                data = json.loads(r.read())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("root"):
            return str(data["root"])
    return "?"


def _ours(port: int) -> bool:
    owner = port_owner(port)
    return owner is None or owner == str(root())


def ensure_ports() -> tuple[int, int, str | None]:
    global BRIDGE_PORT, PANEL_PORT
    if os.environ.get("MIMIC_BRIDGE_PORT") or os.environ.get("MIMIC_PORT"):
        return BRIDGE_PORT, PANEL_PORT, None
    saved = _saved_ports()
    first = saved or (DEFAULT_BRIDGE_PORT, DEFAULT_PANEL_PORT)
    moved = None
    pair = first
    if not (_ours(first[0]) and _ours(first[1])):
        busy = next((o for o in (port_owner(first[0]), port_owner(first[1])) if o), "?")
        moved = busy
        pair = next(((b, b + 1) for b in range(DEFAULT_BRIDGE_PORT + 2, DEFAULT_BRIDGE_PORT + 200, 2)
                     if port_owner(b) is None and port_owner(b + 1) is None), None)
        if pair is None:
            raise OSError("нет свободных портов для Mimic в диапазоне 17365–17565")
    if pair != saved:
        ensure_home()
        ports_path().write_text(json.dumps({"bridge": pair[0], "panel": pair[1]}))
    want = {"bridge": pair[0], "root": str(root())}
    try:
        cur = json.loads(extension_port_path().read_text())
    except (OSError, ValueError):
        cur = None
    if cur != want:
        extension_port_path().write_text(json.dumps(want, ensure_ascii=False) + "\n")
    BRIDGE_PORT, PANEL_PORT = pair
    return pair[0], pair[1], moved


def panel_url() -> str:
    return f"http://{HOST}:{PANEL_PORT}"


def ensure_home() -> Path:
    root = home()
    for d in (root, cases_dir(), runs_dir()):
        d.mkdir(parents=True, exist_ok=True)
    return root


YAML_MAP = {
    "harness": ("", "harness"),
    "harness_command": ("", "harness_command"),
    "provider": ("model", "provider"),
    "model": ("model", "agent"),
    "judge_model": ("model", "judge"),
    "effort": ("model", "effort"),
    "vision": ("model", "vision"),
    "custom_base_url": ("model", "base_url"),
    "max_parallel": ("runs", "parallel"),
    "timeout_min": ("runs", "timeout_min"),
    "auto_judge": ("runs", "auto_judge"),
    "viewport": ("runs", "viewport"),
    "keep_tab": ("runs", "keep_tab"),
    "self_tools": ("runs", "self_tools"),
}

CONFIG_TEMPLATE = """# Настройки Mimic этого проекта (в git). Панель и запуски перечитывают файл сами.
# Личное, что не должно попасть в git (свой агент, адрес API, модель), — в .mimic/config.local.yaml в том же
# формате: его ключи перекрывают эти. Ключи API — в .mimic/secrets.env (ZAI_API_KEY=…, CUSTOM_API_KEY=…, права 600).

# Кто проходит кейсы и судит:
#   self — сам агент, в котором вы работаете (Claude Code, Codex, ZCode, Qwen Code — любой с терминалом):
#          bin/mimic run <кейс> открывает ему кейс в вашем браузере и записывает каждый шаг
#   claude | codex | qwen — фоновые запуски отдельным процессом этого агента-CLI (кнопка «Запустить» в панели,
#          пачки, параллельно): как он у вас настроен — подписка, свои ключи, своя модель
harness: {harness}
# Фоновые запуски любым другим агентом — своей командой (тогда harness не важен). {{prompt}} — текст задания,
# {{prompt_file}} — путь к нему, {{mcp_config}} — JSON с MCP-сервером mimic (формат Claude Code). Без {{mcp_config}}
# агент работает с браузером командами bin/mimic browser … — нужен доступ к терминалу. Пример: "gemini --yolo -p {{prompt}}"
harness_command: {harness_command}

model:
  # Только для harness: claude — на какой модели гонять Claude Code:
  #   claude — как он у вас настроен (логин), ключи не нужны
  #   glm    — GLM Coding Plan (Z.ai), ключ ZAI_API_KEY
  #   custom — любой Anthropic-совместимый API: base_url ниже, ключ CUSTOM_API_KEY
  provider: {provider}
  base_url: {custom_base_url}   # только для custom
  agent: {model}   # модель агента-тестировщика; пусто — по умолчанию провайдера
  judge: {judge_model}   # модель судьи; пусто — та же, что у агента
  effort: {effort}   # low | medium | high | xhigh | max; пусто — по умолчанию
  vision: {vision}   # видит ли модель скриншоты: auto | on | off (off — судья смотрит текст страниц)

runs:
  parallel: {max_parallel}   # сколько запусков и судей одновременно
  timeout_min: {timeout_min}   # лимит на один кейс, минуты (у кейса можно свой: timeout_min)
  auto_judge: {auto_judge}   # звать судью сразу после каждого запуска
  viewport: {viewport}   # размер страницы, например 1280x800; пусто — как окно браузера
  keep_tab: {keep_tab}   # не закрывать вкладку после запуска
  self_tools: {self_tools}   # агент дописывает себе инструменты (run_js, save_tool → папка tools/)
"""


def _yaml_value(v: Any) -> str:
    import json as _json

    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return _json.dumps(str(v or ""), ensure_ascii=False)


def _flat(path: Path) -> dict[str, Any]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    flat: dict[str, Any] = {}
    if not isinstance(data, dict):
        return flat
    for key, (section, name) in YAML_MAP.items():
        sec = data if not section else data.get(section)
        if isinstance(sec, dict) and name in sec and sec[name] is not None:
            flat[key] = sec[name]
    return flat


def _read_raw() -> dict[str, Any]:
    import yaml

    out: dict[str, Any] = {}
    try:
        out.update(json.loads(legacy_settings_path().read_text()))
    except (OSError, ValueError):
        pass
    for path in (settings_path(), local_settings_path()):
        try:
            out.update(_flat(path))
        except (OSError, yaml.YAMLError):
            pass
    return out


def config_error() -> str | None:
    import yaml

    for path in (settings_path(), local_settings_path()):
        try:
            yaml.safe_load(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except yaml.YAMLError as e:
            return f"{path}: не YAML ({e})"
    return None


def load_settings() -> dict[str, Any]:
    data = _read_raw()
    out = dict(DEFAULT_SETTINGS)
    out.update({k: v for k, v in data.items() if k in DEFAULT_SETTINGS})
    for k in ("model", "judge_model", "effort", "custom_base_url", "viewport", "harness_command"):
        out[k] = str(out[k] or "").strip()
    if os.environ.get("MIMIC_HARNESS"):
        out["harness"], out["harness_command"] = os.environ["MIMIC_HARNESS"], ""
    if os.environ.get("MIMIC_HARNESS_COMMAND"):
        out["harness_command"] = os.environ["MIMIC_HARNESS_COMMAND"]
    out["harness"] = str(out["harness"] or "self").strip().lower()
    for k in ("auto_judge", "keep_tab", "self_tools"):
        out[k] = bool(out[k])
    if out["provider"] not in PROVIDERS:
        out["provider"] = DEFAULT_SETTINGS["provider"]
    if out["vision"] not in ("auto", "on", "off"):
        out["vision"] = "on" if out["vision"] is True else "off" if out["vision"] is False else "auto"
    try:
        out["max_parallel"] = max(1, min(8, int(out["max_parallel"])))
    except (TypeError, ValueError):
        out["max_parallel"] = DEFAULT_SETTINGS["max_parallel"]
    try:
        out["timeout_min"] = max(1, min(180, int(out["timeout_min"])))
    except (TypeError, ValueError):
        out["timeout_min"] = DEFAULT_SETTINGS["timeout_min"]
    return out


def _shared_settings() -> dict[str, Any]:
    import yaml

    out = dict(DEFAULT_SETTINGS)
    try:
        out.update({k: v for k, v in json.loads(legacy_settings_path().read_text()).items() if k in DEFAULT_SETTINGS})
    except (OSError, ValueError):
        pass
    try:
        out.update(_flat(settings_path()))
    except (OSError, yaml.YAMLError):
        pass
    return out


def save_settings(changes: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        cur = _shared_settings()
        cur.update({k: v for k, v in changes.items() if k in DEFAULT_SETTINGS})
        ensure_home()
        text = CONFIG_TEMPLATE.format(**{k: _yaml_value(v) for k, v in cur.items()})
        tmp = settings_path().with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(settings_path())
        legacy_settings_path().unlink(missing_ok=True)
    return load_settings()


def set_local(key: str, value: Any, note: str = "") -> None:
    import re

    with _lock:
        ensure_home()
        path = local_settings_path()
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        line = f"{key}: {_yaml_value(value)}" + (f"   # {note}" if note else "")
        lines = text.splitlines()
        for i, current in enumerate(lines):
            if re.match(rf"^{re.escape(key)}\s*:", current):
                lines[i] = line
                break
        else:
            lines.append(line)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def local_value(key: str) -> Any:
    try:
        return _flat(local_settings_path()).get(key)
    except Exception:  # noqa: BLE001
        return None


def load_secrets() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in secrets_path().read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    for k in SECRET_KEYS:
        if os.environ.get(k):
            out[k] = os.environ[k]
    return out


def save_secret(name: str, value: str) -> None:
    if name not in SECRET_KEYS:
        raise ValueError(f"unknown secret: {name}")
    with _lock:
        ensure_home()
        cur: dict[str, str] = {}
        try:
            for line in secrets_path().read_text().splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1)
                    cur[k.strip()] = v.strip()
        except OSError:
            pass
        value = value.strip()
        if value:
            cur[name] = value
        else:
            cur.pop(name, None)
        path = secrets_path()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("".join(f"{k}={v}\n" for k, v in cur.items()))
        os.chmod(path, 0o600)


def bridge_token() -> str:
    path = token_path()
    try:
        tok = path.read_text().strip()
        if tok:
            return tok
    except OSError:
        pass
    ensure_home()
    tok = secrets.token_urlsafe(24)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    return tok
