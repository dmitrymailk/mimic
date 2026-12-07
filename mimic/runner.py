from __future__ import annotations

import json
import os
import re
import secrets
import signal
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from mimic import cases, config, engine, prompts
from mimic.bridge import BridgeError, call, health

CAUSE_RU = {"ok": "всё как ждали", "app": "баг приложения", "case": "неточный кейс", "mimic": "ограничение Mimic",
            "env": "окружение (сеть, вход, капча)"}
RUN_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-z0-9._-]+-[0-9a-f]{4}$")
FINAL = {"done", "error", "stopped", "timeout"}
ACTIVE = {"queued", "starting", "running"}
_lock = threading.Lock()


class RunError(Exception):
    pass


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_dir(run_id: str) -> Path:
    if not RUN_ID_RE.match(run_id or ""):
        raise RunError("неверный id запуска")
    return config.runs_dir() / run_id


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def update(run_id: str, **changes: Any) -> dict[str, Any]:
    with _lock:
        path = run_dir(run_id) / "run.json"
        data = read_json(path, {})
        data.update(changes)
        write_json(path, data)
        return data


def auto_label(origin: str = "panel") -> str:
    return f"{origin} {datetime.now():%d.%m %H:%M}"


def create(case: dict[str, Any], origin: str = "panel", label: str | None = None, batch: str | None = None,
           params: dict[str, Any] | None = None) -> dict[str, Any]:
    if case.get("error"):
        raise RunError(f"кейс «{case['id']}» с ошибкой: {case['error']}")
    rid = f"{datetime.now():%Y%m%d-%H%M%S}-{case['id']}-{secrets.token_hex(2)}"
    d = config.runs_dir() / rid
    d.mkdir(parents=True)
    run = {"id": rid, "case_id": case["id"], "status": "queued", "created": now_iso(), "origin": origin,
           "label": (label or "").strip() or auto_label(origin), "batch": batch, "params": params or {},
           "url": cases.expand_url(case["url"]),
           "case": {k: case.get(k) for k in ("title", "url", "steps", "expect", "files", "tags", "group", "device", "timeout_min")}}
    write_json(d / "run.json", run)
    return run


def load(run_id: str) -> dict[str, Any]:
    d = run_dir(run_id)
    run = read_json(d / "run.json")
    if not run:
        raise RunError(f"запуска {run_id} нет")
    run["driver"] = read_json(d / "result.json")
    run["verdict"] = read_json(d / "verdict.json")
    return run


def read_lines(path: Path) -> list[dict[str, Any]]:
    out = []
    try:
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def steps(run_id: str) -> list[dict[str, Any]]:
    return read_lines(run_dir(run_id) / "steps.jsonl")


def transcript(run_id: str) -> list[dict[str, Any]]:
    return read_lines(run_dir(run_id) / "transcript.jsonl")


def page_text(run_id: str, n: int) -> str:
    try:
        return (run_dir(run_id) / "pages" / f"{int(n):03d}.txt").read_text(encoding="utf-8")
    except OSError:
        return ""


def _duration(run: dict[str, Any]) -> float | None:
    try:
        a = datetime.fromisoformat(run["started"])
        b = datetime.fromisoformat(run["finished"]) if run.get("finished") else datetime.now().astimezone()
        return round((b - a).total_seconds(), 1)
    except (KeyError, ValueError, TypeError):
        return None


_cache: dict[str, tuple[tuple, dict[str, Any]]] = {}


def summary(run_id: str) -> dict[str, Any] | None:
    d = config.runs_dir() / run_id
    sig = []
    for name in ("run.json", "result.json", "verdict.json", "steps.jsonl"):
        try:
            st = (d / name).stat()
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    key = tuple(sig)
    hit = _cache.get(run_id)
    if hit and hit[0] == key and hit[1]["status"] not in ACTIVE:
        return hit[1]
    run = read_json(d / "run.json")
    if not run:
        return None
    result = read_json(d / "result.json") or {}
    verdict = read_json(d / "verdict.json") or {}
    step_list = read_lines(d / "steps.jsonl")
    last = step_list[-1] if step_list else {}
    out = {
        "id": run_id, "case_id": run.get("case_id"), "title": (run.get("case") or {}).get("title"),
        "label": run.get("label") or "", "batch": run.get("batch"), "tags": (run.get("case") or {}).get("tags") or [],
        "group": (run.get("case") or {}).get("group") or "",
        "status": run.get("status"), "created": run.get("created"), "started": run.get("started"),
        "finished": run.get("finished"), "duration": _duration(run), "error": run.get("error"),
        "engine": run.get("engine"), "model": run.get("model"),
        "driver_status": result.get("status"), "driver_summary": result.get("summary"),
        "verdict": verdict.get("verdict"), "verdict_status": verdict.get("status"),
        "verdict_reason": verdict.get("reason"), "cause": verdict.get("cause"),
        "mimic_issue": result.get("mimic_issue") or "",
        "steps": len(step_list), "last_step": last.get("caption"), "thumb": last.get("thumb"),
        "cost_usd": (run.get("stats") or {}).get("cost_usd"),
    }
    _cache[run_id] = (key, out)
    return out


def list_ids() -> list[str]:
    root = config.runs_dir()
    if not root.exists():
        return []
    return sorted((p.name for p in root.iterdir() if p.is_dir() and RUN_ID_RE.match(p.name)), reverse=True)


def list_runs(limit: int = 300, case_id: str | None = None) -> list[dict[str, Any]]:
    out = []
    for rid in list_ids():
        s = summary(rid)
        if not s or (case_id and s["case_id"] != case_id):
            continue
        out.append(s)
        if len(out) >= limit:
            break
    return out


def pid_alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True
    return True


def _kill_group(proc: subprocess.Popen, grace: float = 5) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    try:
        proc.wait(grace)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def events_of(msg: dict[str, Any]) -> list[dict[str, Any]]:
    kind = msg.get("type")
    if kind == "system" and msg.get("subtype") == "api_retry":
        return [{"kind": "retry", "status": msg.get("error_status"), "error": msg.get("error"),
                 "attempt": msg.get("attempt"), "max": msg.get("max_retries")}]
    if kind == "system" and msg.get("subtype") == "init":
        servers = {s.get("name"): s.get("status") for s in msg.get("mcp_servers") or []}
        return [{"kind": "init", "model": msg.get("model"), "mcp": servers.get("mimic")}]
    if kind == "assistant":
        out = []
        for b in (msg.get("message") or {}).get("content") or []:
            if b.get("type") == "text" and b.get("text", "").strip():
                out.append({"kind": "text", "text": b["text"].strip()})
            elif b.get("type") == "tool_use":
                out.append({"kind": "tool", "id": b.get("id"), "name": str(b.get("name", "")).removeprefix("mcp__mimic__"),
                            "input": b.get("input") or {}})
        return out
    if kind == "user":
        out = []
        content = (msg.get("message") or {}).get("content")
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                text = _text_of(b.get("content"))
                out.append({"kind": "result", "id": b.get("tool_use_id"), "error": bool(b.get("is_error")),
                            "text": text[:600]})
        return out
    if kind == "result":
        err = msg.get("result") if msg.get("is_error") else None
        return [{"kind": "end", "ok": not msg.get("is_error"), "turns": msg.get("num_turns"),
                 "cost_usd": msg.get("total_cost_usd"), "duration_ms": msg.get("duration_ms"),
                 "error": err, "api_error": msg.get("api_error_status")}]
    return []


def auth_failure(ev: dict[str, Any]) -> str | None:
    if ev.get("kind") == "retry" and (ev.get("status") in (401, 403) or ev.get("error") == "authentication_failed"):
        return (f"модель отклонила ключ доступа (HTTP {ev.get('status')}): проверьте ключ, адрес и модель "
                "в настройках панели")
    return None


def _notify(run_id: str, title: str, state: str, msg: str) -> None:
    try:
        call("status", run=run_id, title=title, state=state, msg=msg, timeout=5)
    except BridgeError:
        pass


def _close_tab(d: Path) -> None:
    tab = (read_json(d / "tab.json") or {}).get("tab")
    if tab:
        try:
            call("close", tabId=tab, timeout=10)
        except BridgeError:
            pass


def _tail(path: Path, n: int = 600) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-n:].strip()
    except OSError:
        return ""


def _fail(run_id: str, error: str) -> dict[str, Any]:
    update(run_id, status="error", error=error, finished=now_iso())
    return load(run_id)


def execute(run_id: str, echo: Callable[[str], None] | None = None) -> dict[str, Any]:
    d = run_dir(run_id)
    run = read_json(d / "run.json") or {}
    if run.get("status") in FINAL:
        return load(run_id)
    settings = config.load_settings()
    params = run.get("params") or {}
    for key in ("auto_judge", "viewport"):
        if key in params:
            settings[key] = params[key]
    eng = engine.resolve(settings)
    update(run_id, status="running", started=now_iso(), pid=os.getpid(), engine=eng["label"],
           model=eng["model"] or "по умолчанию", provider=eng["provider"])
    title = run["case"]["title"]
    if eng["error"]:
        return _fail(run_id, eng["error"])
    h = health()
    if not h:
        return _fail(run_id, "мост Mimic не запущен: выполните `mimic up`")
    if not h.get("extension"):
        return _fail(run_id, "расширение Mimic не подключено: установите его и проверьте значок ON")
    case = run["case"]
    mcp_path = d / "mcp.json"
    write_json(mcp_path, engine.mcp_config(d, run["url"], eng["driver_vision"], settings.get("viewport") or "",
                                           step_delay=float(params.get("step_delay") or 0),
                                           background=not params.get("focus"), device=case.get("device") or "",
                                           self_tools=bool(settings.get("self_tools", True))))
    cmd = engine.driver_cmd(eng, prompts.DRIVER_SYSTEM, mcp_path)
    timeout = int(case.get("timeout_min") or settings["timeout_min"]) * 60
    _notify(run_id, title, "running", "запуск агента")
    with (d / "agent.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, cwd=d, env=engine.child_env(eng), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=log, text=True, encoding="utf-8", start_new_session=True)
    update(run_id, agent_pid=proc.pid)
    try:
        from mimic import toolbox

        tools = toolbox.catalog_text() if settings.get("self_tools", True) else ""
        proc.stdin.write(prompts.driver_prompt(case, run["url"], case.get("files") or [], tools))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    reason: dict[str, str | None] = {"why": None}

    def stop(why: str) -> None:
        if reason["why"] is None:
            reason["why"] = why
        _kill_group(proc)

    def on_signal(signum: int, frame: Any) -> None:
        threading.Thread(target=stop, args=("stopped",), daemon=True).start()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, on_signal)
    timer = threading.Timer(timeout, stop, args=("timeout",))
    timer.daemon = True
    timer.start()
    stats: dict[str, Any] = {}
    t0 = time.time()
    try:
        with (d / "transcript.jsonl").open("a", encoding="utf-8") as tr:
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                for ev in events_of(msg):
                    ev["t"] = round(time.time() - t0, 1)
                    tr.write(json.dumps(ev, ensure_ascii=False) + "\n")
                    tr.flush()
                    if ev["kind"] == "init":
                        stats["model"] = ev.get("model")
                        if ev.get("mcp") != "connected":
                            stats["error"] = f"MCP-сервер mimic не подключился ({ev.get('mcp')})"
                    elif ev["kind"] == "end":
                        stats.update({k: ev.get(k) for k in ("turns", "cost_usd", "duration_ms")})
                        if not ev["ok"]:
                            stats["error"] = ev.get("error") or f"ошибка API ({ev.get('api_error')})"
                    elif auth_failure(ev):
                        stats["error"] = auth_failure(ev)
                        threading.Thread(target=stop, args=("auth",), daemon=True).start()
                    if echo:
                        echo(_echo_line(ev))
    except KeyboardInterrupt:
        stop("stopped")
    proc.wait()
    timer.cancel()
    result = read_json(d / "result.json")
    if not settings.get("keep_tab"):
        _close_tab(d)
    if reason["why"] == "stopped":
        status, error = "stopped", "остановлен пользователем"
    elif reason["why"] == "timeout":
        status, error = "timeout", f"не уложился в {timeout // 60} мин"
    elif reason["why"] == "auth":
        status, error = "error", stats.get("error")
    elif result:
        status, error = "done", None
    else:
        status = "error"
        error = stats.get("error") or _tail(d / "agent.log") or "агент закончил без итога (finish не вызван)"
    update(run_id, status=status, error=error, finished=now_iso(), stats=stats, actual_model=stats.get("model"))
    final_state = (result or {}).get("status") if status == "done" else status
    _notify(run_id, title, final_state or status, (result or {}).get("summary") or error or "")
    if settings.get("auto_judge") and status in ("done", "error", "timeout") and steps(run_id):
        from mimic import judge

        judge.execute(run_id)
    return load(run_id)


def _echo_line(ev: dict[str, Any]) -> str:
    t = f"[{ev.get('t', 0):5.1f}s]"
    if ev["kind"] == "init":
        return f"{t} модель {ev.get('model')}, MCP: {ev.get('mcp')}"
    if ev["kind"] == "text":
        return f"{t} 💬 {ev['text']}"
    if ev["kind"] == "tool":
        args = ", ".join(f"{k}={v!r}" for k, v in (ev.get("input") or {}).items() if k != "what")
        return f"{t} → {ev['name']}({args})"
    if ev["kind"] == "result":
        first = (ev.get("text") or "").split("\n", 1)[0]
        return f"{t}   {'✗' if ev.get('error') else '✓'} {first}"
    if ev["kind"] == "retry":
        return f"{t} ↻ API: {ev.get('error')} (HTTP {ev.get('status')}), попытка {ev.get('attempt')}/{ev.get('max')}"
    if ev["kind"] == "end":
        return f"{t} конец: ходов {ev.get('turns')}" + (f", ошибка: {ev.get('error')}" if ev.get("error") else "")
    return t


def request_stop(run_id: str) -> str:
    run = load(run_id)
    if run["status"] in ("queued", "starting") and not pid_alive(run.get("pid")):
        update(run_id, status="stopped", error="остановлен до старта", finished=now_iso())
        return "stopped"
    if run["status"] == "running" and pid_alive(run.get("pid")):
        os.kill(int(run["pid"]), signal.SIGTERM)
        return "stopping"
    return run["status"]


def delete(run_id: str) -> None:
    import shutil

    run = load(run_id)
    if run["status"] in ACTIVE and pid_alive(run.get("pid")):
        raise RunError("запуск ещё идёт: сначала остановите его")
    if (run.get("verdict") or {}).get("status") == "judging" and pid_alive((run.get("verdict") or {}).get("pid")):
        raise RunError("судья ещё оценивает этот запуск")
    shutil.rmtree(run_dir(run_id))
    _cache.pop(run_id, None)


def describe(run_id: str) -> str:
    d = run_dir(run_id)
    run = load(run_id)
    case = run["case"]
    drv = run.get("driver") or {}
    v = run.get("verdict") or {}
    out = [f"# Прогон {run_id}", "",
           f"Кейс: {case['title']} ({run['case_id']}) — файл {config.cases_dir() / (run['case_id'] + '.yaml')}",
           f"Адрес: {run.get("url")}", f"Метка: {run.get("label") or "—"}",
           f"Модель: {run.get('engine', '')}" + (f" ({run.get('actual_model')})" if run.get("actual_model") else ""),
           f"Статус: {run.get('status')}" + (f" — {run['error']}" if run.get("error") else ""),
           f"Начат: {run.get('started', '—')}, закончен: {run.get('finished', '—')}", "",
           "## Шаги кейса", case["steps"].strip(), "", "## Ожидаемый результат", (case.get("expect") or "—").strip(), "",
           "## Итог агента", f"{drv.get('status')}: {drv.get('summary')}" if drv else "агент не подвёл итог",
           *( [f"ЖАЛОБА НА MIMIC: {drv['mimic_issue']}"] if drv.get("mimic_issue") else [] ), "",
           "## Судья"]
    if v.get("status") == "done":
        out.append(f"{v['verdict']} (причина: {CAUSE_RU.get(v.get('cause'), v.get('cause'))}): {v['reason']} "
                   f"(доказательства — шаги {', '.join(map(str, v.get('evidence_steps') or [])) or '—'}; модель {v.get('model')})")
    else:
        out.append(v.get("error") or v.get("status") or "не оценивался")
    out += ["", "## Шаги запуска"]
    for st in steps(run_id):
        line = f"{st['n']}. [{st.get('t', 0):.0f} с] {st.get('caption')}"
        if st.get("error"):
            line += f" — ОШИБКА: {st['error']}"
        out.append(line)
        if st.get("url"):
            out.append(f"   {st['url']}")
        for key in ("shot", "page"):
            if st.get(key):
                out.append(f"   {d / st[key]}")
    tail = [e for e in transcript(run_id) if e["kind"] in ("text", "retry", "end")][-8:]
    if tail:
        out += ["", "## Конец хода агента"]
        for e in tail:
            if e["kind"] == "text":
                out.append(f"- {e['text']}")
            elif e["kind"] == "retry":
                out.append(f"- повтор API: {e.get('error')} (HTTP {e.get('status')}) {e.get('attempt')}/{e.get('max')}")
            else:
                out.append(f"- конец: ходов {e.get('turns')}" + (f", ошибка: {e['error']}" if e.get("error") else ""))
    out += ["", f"Файлы запуска: {d} (steps.jsonl, transcript.jsonl, agent.log, judge_prompt.md, judge.log)"]
    return "\n".join(out)


def issues(limit: int = 200, include_resolved: bool = False) -> list[dict[str, Any]]:
    clean: dict[str, str] = {}
    out = []
    for s in list_runs(limit=limit):
        if s.get("mimic_issue") or s.get("cause") == "mimic":
            fixed_by = clean.get(s["case_id"])
            if include_resolved or not fixed_by:
                out.append({**s, "resolved_by": fixed_by})
        elif s.get("status") == "done" and s.get("driver_status") in ("passed", "failed"):
            clean.setdefault(s["case_id"], s["id"])
    return out
