from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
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
        raise JudgeError("прогон ещё идёт — судья подключится после него")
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


def parse_output(stdout: str) -> dict[str, Any]:
    data = None
    for line in reversed(stdout.strip().splitlines()):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and (item.get("type") == "result" or data is None):
            data = item
            if item.get("type") == "result":
                break
    if not isinstance(data, dict):
        raise JudgeError(f"судья ответил не JSON: {stdout[-300:]}")
    if data.get("is_error"):
        raise JudgeError(str(data.get("result") or data.get("api_error_status") or "ошибка модели"))
    out = data.get("structured_output")
    if not isinstance(out, dict):
        try:
            out = json.loads(data.get("result") or "")
        except ValueError:
            raise JudgeError(f"нет структурированного ответа: {str(data.get('result'))[:300]}") from None
    if out.get("verdict") not in ("pass", "fail") or not str(out.get("reason", "")).strip():
        raise JudgeError(f"неполный вердикт: {out}")
    return {"verdict": out["verdict"], "reason": str(out["reason"]).strip(),
            "evidence_steps": [int(x) for x in out.get("evidence_steps") or [] if str(x).isdigit()],
            "cause": out.get("cause") if out.get("cause") in ("ok", "app", "case", "mimic", "env") else
            ("ok" if out["verdict"] == "pass" else "app"),
            "cost_usd": data.get("total_cost_usd")}


def execute(run_id: str) -> dict[str, Any]:
    d = runner.run_dir(run_id)
    run = runner.load(run_id)
    if run["status"] not in runner.FINAL:
        raise JudgeError("прогон ещё идёт")
    settings = config.load_settings()
    eng = engine.resolve(settings)
    started = runner.now_iso()
    _write(run_id, {"status": "judging", "started": started, "pid": os.getpid()})
    if eng["error"]:
        return _write(run_id, {"status": "error", "error": eng["error"], "at": runner.now_iso()})
    step_list = runner.steps(run_id)
    prompt = prompts.judge_prompt(run, step_list, pick_pages(run_id, step_list), eng["vision"])
    (d / "judge_prompt.md").write_text(prompt, encoding="utf-8")
    cmd = engine.judge_cmd(eng, prompts.JUDGE_SYSTEM, d)
    err_path = d / "judge.log"
    with err_path.open("w", encoding="utf-8") as err:
        proc = subprocess.Popen(cmd, cwd=d, env=engine.child_env(eng), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=err, text=True, encoding="utf-8", start_new_session=True)
    why: dict[str, str | None] = {"stop": None}

    def kill(reason: str) -> None:
        why["stop"] = why["stop"] or reason
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    timer = threading.Timer(TIMEOUT, kill, args=(f"судья не ответил за {TIMEOUT // 60} мин",))
    timer.daemon = True
    timer.start()
    try:
        proc.stdin.write(prompt)
        proc.stdin.close()
    except BrokenPipeError:
        pass
    lines = []
    for line in proc.stdout:
        lines.append(line)
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        failure = next((runner.auth_failure(ev) for ev in runner.events_of(msg) if runner.auth_failure(ev)), None)
        if failure:
            kill(failure)
    proc.wait()
    timer.cancel()
    stdout = "".join(lines)
    stderr = err_path.read_text(encoding="utf-8", errors="replace")
    with err_path.open("a", encoding="utf-8") as err:
        err.write("\n--- stdout ---\n" + stdout)
    if why["stop"]:
        return _write(run_id, {"status": "error", "error": why["stop"], "at": runner.now_iso()})
    try:
        verdict = parse_output(stdout)
    except JudgeError as e:
        tail = stderr.strip()[-300:]
        return _write(run_id, {"status": "error", "error": str(e) + (f" · {tail}" if tail else ""),
                               "at": runner.now_iso()})
    result = {"status": "done", **verdict, "model": eng["judge_model"] or "по умолчанию", "engine": eng["label"],
              "vision": eng["vision"], "started": started, "at": runner.now_iso()}
    _write(run_id, result)
    try:
        call("status", run=run_id, title=run["case"]["title"], state="passed" if verdict["verdict"] == "pass" else "failed",
             msg="судья: " + verdict["reason"], timeout=5)
    except BridgeError:
        pass
    return result
