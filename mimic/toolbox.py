from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from mimic import config

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
MAX_CODE = 20000
_lock = threading.Lock()

HELPERS = r"""
const deepRoots = () => { const roots = [document];
  for (let i = 0; i < roots.length; i++) for (const e of roots[i].querySelectorAll('*')) if (e.shadowRoot) roots.push(e.shadowRoot);
  return roots; };
const deepAll = (sel) => deepRoots().flatMap((r) => [...r.querySelectorAll(sel)]);
const visible = (e) => { const r = e.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
  const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none'; };
const markRef = (e) => { window.__mimicSeq = window.__mimicSeq || 0; let ref = e.getAttribute('data-mimic-ref');
  if (!ref) { ref = String(++window.__mimicSeq); e.setAttribute('data-mimic-ref', ref); } return Number(ref); };
const textOf = (e) => String(e.innerText || e.getAttribute('aria-label') || e.getAttribute('title') || e.value || '').replace(/\s+/g, ' ').trim();
"""


class ToolboxError(ValueError):
    pass


def root() -> Path:
    return config.tools_dir()


def wrap(code: str, args: dict[str, Any]) -> str:
    return f"(async () => {{ const args = {json.dumps(args, ensure_ascii=False)}; {HELPERS}\n{code}\n}})()"


def list_tools() -> list[dict[str, Any]]:
    if not root().exists():
        return []
    out = []
    for p in sorted(root().glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def get(name: str) -> dict[str, Any]:
    if not NAME_RE.match(name or ""):
        raise ToolboxError("имя инструмента: латиница в нижнем регистре, цифры, «_»")
    p = root() / f"{name}.json"
    if not p.exists():
        names = ", ".join(t["name"] for t in list_tools()) or "—"
        raise ToolboxError(f"инструмента {name} нет; есть: {names}")
    return json.loads(p.read_text(encoding="utf-8"))


def save(name: str, description: str, code: str, params: dict[str, str] | None, run_id: str | None) -> dict[str, Any]:
    if not NAME_RE.match(name or ""):
        raise ToolboxError("имя инструмента: латиница в нижнем регистре, цифры, «_», 2–41 символ")
    if not (description or "").strip():
        raise ToolboxError("нужно описание: когда и зачем вызывать инструмент")
    if not (code or "").strip() or len(code) > MAX_CODE:
        raise ToolboxError(f"код пустой или длиннее {MAX_CODE} символов")
    with _lock:
        root().mkdir(parents=True, exist_ok=True)
        p = root() / f"{name}.json"
        prev = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        tool = {"name": name, "description": description.strip(), "params": params or {}, "code": code,
                "version": int(prev.get("version", 0)) + 1, "created": prev.get("created") or time.strftime("%Y-%m-%dT%H:%M:%S"),
                "updated": time.strftime("%Y-%m-%dT%H:%M:%S"), "author_run": run_id, "uses": prev.get("uses", 0),
                "fails": prev.get("fails", 0)}
        p.write_text(json.dumps(tool, ensure_ascii=False, indent=1), encoding="utf-8")
    return tool


def record_use(name: str, ok: bool) -> None:
    with _lock:
        p = root() / f"{name}.json"
        try:
            tool = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        tool["uses" if ok else "fails"] = int(tool.get("uses" if ok else "fails", 0)) + 1
        p.write_text(json.dumps(tool, ensure_ascii=False, indent=1), encoding="utf-8")


def catalog_text() -> str:
    tools = list_tools()
    if not tools:
        return "Своих инструментов пока нет."
    lines = []
    for t in tools:
        params = ", ".join(f"{k} — {v}" for k, v in (t.get("params") or {}).items())
        lines.append(f"- {t['name']}({params}): {t['description']} [успехов {t.get('uses', 0)}, сбоев {t.get('fails', 0)}]")
    return "\n".join(lines)
