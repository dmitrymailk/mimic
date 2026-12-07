from __future__ import annotations

import re
import secrets
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

from mimic import cases, config, runner

BATCH_RE = re.compile(r"^b\d{8}-\d{6}-[0-9a-f]{4}$")


class BatchError(Exception):
    pass


def root() -> Path:
    return config.home() / "batches"


def path_for(batch_id: str) -> Path:
    if not BATCH_RE.match(batch_id or ""):
        raise BatchError("неверный id запуска")
    return root() / f"{batch_id}.json"


def create(case_ids: list[str], label: str = "", origin: str = "panel", params: dict[str, Any] | None = None) -> dict[str, Any]:
    if not case_ids:
        raise BatchError("не выбраны кейсы")
    settings = config.load_settings()
    params = dict(params or {})
    params.setdefault("parallel", settings["max_parallel"])
    params.setdefault("auto_judge", settings["auto_judge"])
    params.setdefault("viewport", settings["viewport"])
    params["parallel"] = max(1, min(8, int(params["parallel"] or 1)))
    bid = f"b{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    label = (label or "").strip() or runner.auto_label(origin)
    runs = []
    for cid in case_ids:
        run = runner.create(cases.load(cid), origin=origin, label=label, batch=bid, params=params)
        runs.append(run["id"])
    batch = {"id": bid, "label": label, "created": runner.now_iso(), "origin": origin, "params": params, "runs": runs}
    root().mkdir(parents=True, exist_ok=True)
    runner.write_json(path_for(bid), batch)
    return batch


def wrap(run_ids: list[str], label: str, origin: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    bid = f"b{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    batch = {"id": bid, "label": label, "created": runner.now_iso(), "origin": origin,
             "params": {"parallel": 1, **(params or {})}, "runs": list(run_ids)}
    root().mkdir(parents=True, exist_ok=True)
    runner.write_json(path_for(bid), batch)
    return batch


def load(batch_id: str) -> dict[str, Any]:
    data = runner.read_json(path_for(batch_id))
    if not data:
        raise BatchError(f"запуска {batch_id} нет")
    return data


def list_ids() -> list[str]:
    if not root().exists():
        return []
    return sorted((p.stem for p in root().glob("b*.json") if BATCH_RE.match(p.stem)), reverse=True)


def summarize(batch: dict[str, Any], rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    rows = rows if rows is not None else [s for s in (runner.summary(r) for r in batch["runs"]) if s]
    done = [r for r in rows if r["status"] in runner.FINAL]
    durations = [r["duration"] for r in done if r.get("duration") is not None]
    starts = [r["started"] for r in rows if r.get("started")]
    ends = [r["finished"] for r in done if r.get("finished")]
    wall = None
    if starts and ends:
        try:
            wall = (max(datetime.fromisoformat(x) for x in ends) - min(datetime.fromisoformat(x) for x in starts)).total_seconds()
        except ValueError:
            wall = None
    costs = [r["cost_usd"] for r in rows if r.get("cost_usd") is not None]
    running = [r for r in rows if r["status"] in runner.ACTIVE]
    current = next((r for r in rows if r["status"] == "running"), None)
    return {
        "id": batch["id"], "label": batch.get("label", ""), "created": batch.get("created"),
        "origin": batch.get("origin"), "params": batch.get("params", {}),
        "total": len(batch["runs"]), "present": len(rows), "done": len(done), "running": len(running),
        "pass": sum(1 for r in rows if r.get("verdict") == "pass"),
        "fail": sum(1 for r in rows if r.get("verdict") == "fail"),
        "wait": sum(1 for r in done if not r.get("verdict")),
        "errors": sum(1 for r in done if r["status"] != "done"),
        "agent_passed": sum(1 for r in done if r.get("driver_status") == "passed"),
        "p50_sec": statistics.median(durations) if durations else None,
        "wall_sec": wall, "cost_usd": sum(costs) if costs else None,
        "current": {"title": current["title"], "step": current.get("last_step"), "steps": current.get("steps")} if current else None,
        "engine": next((r.get("engine") for r in rows if r.get("engine")), None),
    }


def list_summaries(limit: int = 200) -> list[dict[str, Any]]:
    out = []
    for bid in list_ids()[:limit]:
        b = runner.read_json(path_for(bid))
        if b:
            out.append(summarize(b))
    return out


def detail(batch_id: str) -> dict[str, Any]:
    batch = load(batch_id)
    rows = []
    for rid in batch["runs"]:
        s = runner.summary(rid)
        if not s:
            continue
        run = runner.read_json(runner.run_dir(rid) / "run.json") or {}
        s = dict(s)
        s["steps_text"] = (run.get("case") or {}).get("steps", "")
        s["expect"] = (run.get("case") or {}).get("expect", "")
        rows.append(s)
    return {"batch": summarize(batch, rows), "rows": rows}


def stop(batch_id: str) -> int:
    n = 0
    for rid in load(batch_id)["runs"]:
        try:
            st = runner.request_stop(rid)
        except runner.RunError:
            continue
        n += st in ("stopped", "stopping")
    return n


def delete(batch_id: str) -> int:
    batch = load(batch_id)
    n = 0
    for rid in batch["runs"]:
        try:
            runner.delete(rid)
            n += 1
        except runner.RunError as e:
            if "нет" in str(e):
                continue
            raise BatchError(str(e)) from None
    path_for(batch_id).unlink(missing_ok=True)
    return n


def latest_active() -> str | None:
    for bid in list_ids()[:20]:
        b = runner.read_json(path_for(bid)) or {}
        for rid in b.get("runs", []):
            s = runner.summary(rid)
            if s and s["status"] in runner.ACTIVE:
                return bid
    return None


def adopt_orphans() -> None:
    claimed = set()
    for bid in list_ids():
        claimed.update((runner.read_json(path_for(bid)) or {}).get("runs", []))
    groups: dict[str, list[str]] = {}
    for rid in reversed(runner.list_ids()):
        if rid in claimed:
            continue
        run = runner.read_json(runner.run_dir(rid) / "run.json") or {}
        key = run.get("batch") or run.get("label") or rid[:13]
        groups.setdefault(key, []).append(rid)
    for key, rids in groups.items():
        first = runner.read_json(runner.run_dir(rids[0]) / "run.json") or {}
        created = first.get("created") or runner.now_iso()
        try:
            stamp = datetime.fromisoformat(created).strftime("%Y%m%d-%H%M%S")
        except ValueError:
            stamp = rids[0][:15]
        bid = f"b{stamp}-{secrets.token_hex(2)}"
        label = first.get("label") or f"старые {datetime.fromisoformat(created):%d.%m %H:%M}"
        root().mkdir(parents=True, exist_ok=True)
        runner.write_json(path_for(bid), {"id": bid, "label": label, "created": created, "origin": first.get("origin", "cli"),
                                          "params": {}, "runs": rids})
        for rid in rids:
            runner.update(rid, batch=bid, label=label)

