from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from mimic import config

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
FIELDS = ("title", "url", "steps", "expect", "files", "tags", "group", "device", "timeout_min")

_TRANSLIT = dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
     "u", "f", "h", "ts", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"],
))


class CaseError(ValueError):
    pass


class _Dumper(yaml.SafeDumper):
    pass


def _str(dumper: yaml.SafeDumper, value: str) -> yaml.Node:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str)


def slugify(text: str) -> str:
    s = "".join(_TRANSLIT.get(ch, ch) for ch in text.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return (s or "case")[:48]


def path_for(case_id: str) -> Path:
    if not ID_RE.match(case_id or ""):
        raise CaseError("id кейса: латиница в нижнем регистре, цифры, «-», «_», «.»; до 64 символов")
    return config.cases_dir() / f"{case_id}.yaml"


def expand_url(url: str) -> str:
    return (url or "").replace("{panel}", config.panel_url())


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CaseError("кейс должен быть YAML-словарём")
    out: dict[str, Any] = {}
    for key in ("title", "url", "steps", "expect", "group"):
        val = raw.get(key)
        out[key] = str(val).strip() if val is not None else ""
    for key in ("files", "tags"):
        val = raw.get(key) or []
        if isinstance(val, str):
            val = [v.strip() for v in val.split(",")]
        out[key] = [str(v).strip() for v in val if str(v).strip()]
    out["device"] = str(raw.get("device") or "").strip().lower()
    if out["device"] not in ("", "desktop", "mobile"):
        raise CaseError("device: mobile или desktop")
    if out["device"] == "desktop":
        out["device"] = ""
    if raw.get("timeout_min") not in (None, ""):
        try:
            out["timeout_min"] = max(1, min(180, int(raw["timeout_min"])))
        except (TypeError, ValueError):
            raise CaseError("timeout_min — число минут") from None
    return out


def validate(case: dict[str, Any]) -> None:
    if not case["title"]:
        raise CaseError("нужно название кейса (title)")
    url = expand_url(case["url"])
    if not re.match(r"^https?://", url):
        raise CaseError("адрес (url) должен начинаться с http:// или https://")
    if not case["steps"]:
        raise CaseError("опишите шаги (steps): что делает пользователь")
    for f in case["files"]:
        resolve_file(f)


def resolve_file(name: str) -> Path:
    root = config.cases_dir().resolve()
    p = (root / name).resolve()
    if root not in p.parents and p != root:
        raise CaseError(f"файл «{name}» должен лежать в папке кейсов ({root})")
    return p


def load(case_id: str) -> dict[str, Any]:
    path = path_for(case_id)
    if not path.exists():
        raise CaseError(f"кейса «{case_id}» нет")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise CaseError(f"{path.name}: не YAML ({e})") from None
    case = normalize(raw)
    case["id"] = case_id
    return case


def list_all() -> list[dict[str, Any]]:
    root = config.cases_dir()
    if not root.exists():
        return []
    out = []
    for path in sorted(root.glob("*.yaml")):
        cid = path.stem
        try:
            case = load(cid)
            case["missing_files"] = [f for f in case["files"] if not resolve_file(f).exists()]
        except CaseError as e:
            case = {"id": cid, "title": cid, "error": str(e), "url": "", "steps": "", "expect": "",
                    "files": [], "tags": []}
        out.append(case)
    return out


def save(case_id: str, raw: dict[str, Any], *, create: bool = False) -> dict[str, Any]:
    path = path_for(case_id)
    if create and path.exists():
        raise CaseError(f"кейс «{case_id}» уже есть")
    case = normalize(raw)
    validate(case)
    data = {k: case[k] for k in FIELDS if k in case and case[k] not in ("", [], None)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=110), encoding="utf-8")
    tmp.replace(path)
    return load(case_id)


def delete(case_id: str) -> None:
    path = path_for(case_id)
    if not path.exists():
        raise CaseError(f"кейса «{case_id}» нет")
    path.unlink()


def new_id(title: str) -> str:
    base = slugify(title)
    cid, n = base, 2
    while path_for(cid).exists():
        cid, n = f"{base}-{n}", n + 1
    return cid
