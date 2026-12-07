from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from mimic import batches, cases, config, runner

IDLE_SECONDS = 3600


def state_path() -> Path:
    return config.home() / "browser.json"


def state() -> dict[str, Any]:
    return runner.read_json(state_path()) or {}


def save_state(data: dict[str, Any]) -> None:
    config.ensure_home()
    runner.write_json(state_path(), data)


def _last_activity(d: Path) -> float:
    times = [p.stat().st_mtime for p in (d / "steps.jsonl", d / "run.json") if p.exists()]
    return max(times) if times else 0.0


def current() -> str | None:
    rid = state().get("run")
    if not rid:
        return None
    try:
        run = runner.load(rid)
    except runner.RunError:
        return None
    if run.get("status") != "running":
        return None
    if time.time() - _last_activity(runner.run_dir(rid)) > IDLE_SECONDS:
        end("агент бросил проверку: больше часа без действий")
        return None
    return rid


def _adhoc_case(url: str, title: str | None) -> dict[str, Any]:
    host = urlparse(url).hostname or "страница"
    slug = re.sub(r"[^a-z0-9]+", "-", host.lower()).strip("-")[:40] or "page"
    return {"id": f"agent-{slug}", "title": (title or "").strip() or f"Проверка агентом: {host}", "url": url,
            "steps": "Агент обвязки проверял сам, без кейса: что он делал — в шагах записи.", "expect": "",
            "files": [], "tags": ["агент"], "group": "проверки агентом", "device": "", "timeout_min": None}


def start(url: str, case_id: str | None = None, title: str | None = None, label: str | None = None,
          device: str = "") -> str:
    end("агент начал новую проверку, не подведя итог")
    case = cases.load(case_id) if case_id else _adhoc_case(url, title)
    if device and not case.get("device"):
        case = {**case, "device": device}
    run = runner.create(case, origin="agent", label=(label or "").strip() or runner.auto_label("агент"))
    batch = batches.wrap([run["id"]], run["label"], "agent")
    runner.update(run["id"], batch=batch["id"], status="running", started=runner.now_iso(), engine="агент обвязки",
                  model="вручную", harness="вручную")
    save_state({"run": run["id"]})
    return run["id"]


def end(error: str | None = None) -> str | None:
    rid = state().get("run")
    if not rid:
        return None
    try:
        run = runner.load(rid)
    except runner.RunError:
        run = None
    if run and run.get("status") == "running":
        if not config.load_settings().get("keep_tab"):
            runner._close_tab(runner.run_dir(rid))
        done = bool(run.get("driver"))
        runner.update(rid, status="done" if done else "error",
                      error=None if done else (error or "агент не подвёл итог (bin/mimic finish)"),
                      finished=runner.now_iso())
    st = state()
    st.pop("run", None)
    save_state(st)
    return rid
