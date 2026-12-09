from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from mimic import config, engine, prompts, runner
from mimic.bridge import BridgeError, call

PAGE_LAST = 8000
PAGE_OTHER = 1500
PAGES_MAX = 6
TIMEOUT = 900


class JudgeError(Exception):
    pass


def _write(run_id: str, data: dict[str, Any]) -> dict[str, Any]:
    runner.write_json(runner.run_dir(run_id) / "verdict.json", data)
    return data


def queue(run_id: str) -> dict[str, Any]:
    run = runner.load(run_id)
    if run["status"] not in runner.FINAL:
        raise JudgeError("запуск ещё идёт — судья подключится после него")
    v = run.get("verdict") or {}
    if v.get("status") == "judging" and runner.pid_alive(v.get("pid")):
        return v
    return _write(run_id, {"status": "queued", "queued": runner.now_iso()})


def pick_pages(run_id: str, step_list: list[dict[str, Any]]) -> dict[int, str]:
    with_page = [s["n"] for s in step_list if s.get("page")]
    if not with_page:
        return {}
    last = with_page[-1]
    rest = with_page[:-1]
    if len(rest) > PAGES_MAX - 1:
        k = len(rest) / (PAGES_MAX - 1)
        rest = [rest[int(i * k)] for i in range(PAGES_MAX - 1)]
    out = {}
    for n in rest:
        text = runner.page_text(run_id, n)
        out[n] = text if len(text) <= PAGE_OTHER else text[:PAGE_OTHER] + "\n…(обрезано)"
    text = runner.page_text(run_id, last)
    out[last] = text if len(text) <= PAGE_LAST else text[:PAGE_LAST] + "\n…(обрезано)"
    return out


def clean(verdict: Any, reason: Any, cause: Any = None, evidence_steps: Any = None, checked: Any = "") -> dict[str, Any]:
    if verdict not in ("pass", "fail"):
        raise JudgeError(f"вердикт должен быть pass или fail, а не «{verdict}»")
    reason = str(reason or "").strip()
    if not reason:
        raise JudgeError("нет причины вердикта (reason)")
    if cause not in engine.CAUSES:
        cause = "ok" if verdict == "pass" else "app"
    steps = []
    for x in evidence_steps or []:
        try:
            steps.append(int(x))
        except (TypeError, ValueError):
            continue
    return {"verdict": verdict, "reason": reason, "cause": cause, "evidence_steps": steps,
            "checked": str(checked or "").strip()}


def record(run_dir: Path, verdict: Any, reason: Any, cause: Any = None, evidence_steps: Any = None,
           checked: Any = "", by: str = "judge", extra: dict[str, Any] | None = None) -> dict[str, Any]:
    if not (run_dir / "run.json").exists():
        raise JudgeError(f"запуска {run_dir.name} нет")
    prev = runner.read_json(run_dir / "verdict.json") or {}
    data = {**{k: prev[k] for k in ("started", "pid") if k in prev}, "status": "done",
            **clean(verdict, reason, cause, evidence_steps, checked), "by": by, "at": runner.now_iso(), **(extra or {})}
    runner.write_json(run_dir / "verdict.json", data)
    return data


def parse_final(text: str) -> dict[str, Any]:
    for chunk in reversed(re.findall(r"\{[^{}]*\"verdict\"[^{}]*\}", text or "", flags=re.S)):
        try:
            obj = json.loads(chunk)
        except ValueError:
            continue
        try:
            return clean(obj.get("verdict"), obj.get("reason"), obj.get("cause"), obj.get("evidence_steps"),
                         obj.get("checked"))
        except JudgeError:
            continue
    raise JudgeError("судья не вынес вердикт (не вызвал verdict)")


def site_steps(run_id: str) -> list[dict[str, Any]]:
    return runner.read_lines(runner.run_dir(run_id) / "judge" / "steps.jsonl")


def execute(run_id: str) -> dict[str, Any]:
    d = runner.run_dir(run_id)
    run = runner.load(run_id)
    if run["status"] not in runner.FINAL:
        raise JudgeError("запуск ещё идёт")
    settings = config.load_settings()
    eng = engine.resolve(settings)
    started = runner.now_iso()
    _write(run_id, {"status": "judging", "started": started, "pid": os.getpid()})
    if eng["harness"] == "self":
        return _write(run_id, {"status": "error", "error": f"судит сам агент (harness: self): bin/mimic judge {run_id}",
                               "at": runner.now_iso()})
    if eng["error"]:
        return _write(run_id, {"status": "error", "error": eng["error"], "at": runner.now_iso()})
    jd = d / "judge"
    shutil.rmtree(jd, ignore_errors=True)
    jd.mkdir(parents=True)
    step_list = runner.steps(run_id)
    prompt = prompts.judge_prompt(run, step_list, pick_pages(run_id, step_list), eng["vision"])
    (d / "judge_prompt.md").write_text(prompt, encoding="utf-8")
    title = run["case"]["title"]
    mcp = engine.mcp_config(jd, "", eng["vision"], settings.get("viewport") or "", device=run["case"].get("device") or "",
                            self_tools=bool(settings.get("self_tools", True)), role="judge", judge_of=d,
                            title=f"Судья: {title}", status_id=f"{run_id}-judge")
    mcp_path = jd / "mcp.json"
    runner.write_json(mcp_path, mcp)
    system = prompts.JUDGE_SYSTEM
    if eng["tools_via"] == "shell":
        system += "\n\n" + prompts.shell_help(engine.write_wrapper(jd, mcp), "judge")
    try:
        spec = engine.launch(eng, "judge", mcp_path, system, prompt)
    except engine.EngineError as e:
        return _write(run_id, {"status": "error", "error": str(e), "at": runner.now_iso()})
    out = runner.run_harness(spec, jd, engine.child_env(eng), jd / "transcript.jsonl", d / "judge.log", TIMEOUT)
    if not settings.get("keep_tab"):
        runner._close_tab(jd)
    stats = out["stats"]
    meta = {"model": eng["judge_model"] or stats.get("model") or "как настроен", "engine": eng["label"],
            "harness": eng["harness"], "vision": eng["vision"], "started": started, "at": runner.now_iso(),
            "site_steps": len(site_steps(run_id)), "cost_usd": stats.get("cost_usd")}
    if out["why"] in ("timeout", "stopped", "auth"):
        error = {"timeout": f"судья не ответил за {TIMEOUT // 60} мин", "stopped": "судью остановили"}.get(
            out["why"], stats.get("error") or "ошибка доступа к модели")
        return _write(run_id, {"status": "error", "error": error, **meta})
    v = runner.read_json(d / "verdict.json") or {}
    if v.get("status") == "done":
        result = {**v, **meta}
    else:
        try:
            result = {"status": "done", **parse_final(stats.get("last_text") or ""), "by": "judge", **meta}
        except JudgeError as e:
            tail = stats.get("error") or runner._tail(d / "judge.log", 300)
            return _write(run_id, {"status": "error", "error": str(e) + (f" · {tail}" if tail else ""), **meta})
    _write(run_id, result)
    try:
        call("status", run=run_id, title=title, state="passed" if result["verdict"] == "pass" else "failed",
             msg="судья: " + result["reason"], timeout=5)
    except BridgeError:
        pass
    return result
