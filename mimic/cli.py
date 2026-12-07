from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from mimic import __version__, batches, cases, config, engine, judge, report, runner
from mimic.bridge import BridgeError, call, health

def _panel_up(timeout: float = 2) -> bool:
    try:
        with urllib.request.urlopen(config.panel_url() + "/api/health", timeout=timeout) as r:
            return r.status == 200
    except OSError:
        return False


def _wait_up(seconds: float) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _panel_up(1) and health(1):
            return True
        time.sleep(0.3)
    return False


def cmd_serve(a: argparse.Namespace) -> int:
    from mimic.server import serve, supervise

    if a.child or a.no_reload:
        serve(open_browser=a.open, child=a.child)
    else:
        supervise(open_browser=a.open)
    return 0


def cmd_up(a: argparse.Namespace) -> int:
    if _panel_up():
        print(f"Mimic уже запущен: {config.panel_url()}")
    else:
        config.ensure_home()
        log = (config.home() / "serve.log").open("a")
        env = dict(os.environ, PYTHONPATH=str(config.REPO))
        subprocess.Popen([sys.executable, "-m", "mimic", "serve"], cwd=config.REPO, env=env, stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True)
    if not _wait_up(15):
        print(f"Не поднялся за 15 с — смотрите {config.home() / 'serve.log'}", file=sys.stderr)
        return 1
    print(f"Панель: {config.panel_url()}")
    if a.open:
        webbrowser.open(config.panel_url())
    return 0


def cmd_down(a: argparse.Namespace) -> int:
    try:
        pid = int((config.home() / "serve.pid").read_text())
        os.kill(pid, signal.SIGTERM)
        print(f"Остановлен процесс {pid}.")
        for _ in range(30):
            if not _panel_up(0.5):
                break
            time.sleep(0.3)
    except (OSError, ValueError):
        print("Mimic не запущен.")
    if a.restart:
        return cmd_up(argparse.Namespace(open=False))
    return 0


def _status() -> dict[str, Any]:
    h = health() or {}
    eng = engine.resolve()
    return {
        "panel": config.panel_url() if _panel_up() else None,
        "bridge": bool(h),
        "extension": h.get("extension", False),
        "extension_version": h.get("version"),
        "other_browsers": h.get("other_browsers", 0),
        "claude": engine.claude_info(),
        "engine": eng["label"],
        "engine_error": eng["error"],
        "cases": len(cases.list_all()),
        "runs": len(runner.list_ids()),
        "home": str(config.home()),
        "extension_dir": str(config.EXTENSION_DIR),
    }


def cmd_status(a: argparse.Namespace) -> int:
    s = _status()
    if a.json:
        print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0
    ok = lambda v: "✓" if v else "✗"  # noqa: E731
    print(f"Mimic {__version__}")
    print(f"  {ok(s['panel'])} панель       {s['panel'] or 'не запущена — mimic up'}")
    print(f"  {ok(s['bridge'])} мост         {'работает' if s['bridge'] else 'не запущен'}")
    ext = f"подключено (v{s['extension_version']})" if s["extension"] else f"не подключено — загрузите {s['extension_dir']}"
    print(f"  {ok(s['extension'])} расширение   {ext}")
    if s["other_browsers"]:
        print(f"    ! ещё браузеров с Mimic: {s['other_browsers']} — оставьте расширение в одном")
    c = s["claude"]
    print(f"  {ok(c['path'])} claude       {c['version'] or 'не найден'}" + (f" ({c['path']})" if c["path"] else ""))
    print(f"  {ok(not s['engine_error'])} модель       {s['engine']}" + (f" — {s['engine_error']}" if s["engine_error"] else ""))
    print(f"  · кейсов {s['cases']}, запусков {s['runs']}, данные {s['home']}")
    return 0 if s["panel"] and s["extension"] and not s["engine_error"] else 1


def cmd_doctor(a: argparse.Namespace) -> int:
    problems = []
    for mod in ("yaml", "PIL", "mcp"):
        try:
            __import__(mod)
        except ImportError:
            problems.append(f"нет Python-пакета {mod}: ./install.sh")
    if not (config.WEB_DIST / "index.html").exists():
        problems.append("фронт панели не собран: cd web && npm ci && npm run build")
    s = _status()
    if not s["panel"]:
        problems.append("панель не запущена: mimic up")
    if not s["extension"]:
        problems.append(f"расширение не подключено: chrome://extensions → «Режим разработчика» → "
                        f"«Загрузить распакованное» → {s['extension_dir']}")
    if not s["claude"]["path"]:
        problems.append("нет Claude Code CLI: https://claude.com/claude-code")
    if s["engine_error"]:
        problems.append(s["engine_error"])
    ver = None
    try:
        ver = json.loads((config.EXTENSION_DIR / "manifest.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        pass
    if s["extension"] and ver and s["extension_version"] != ver:
        problems.append(f"расширение устарело (v{s['extension_version']}, в папке v{ver}): mimic bridge reloadExtension")
    if not problems:
        print("Всё готово ✓")
        return 0
    print("Что поправить:")
    for p in problems:
        print(f"  - {p}")
    return 1


def cmd_setup(a: argparse.Namespace) -> int:
    config.ensure_home()
    config.tools_dir().mkdir(exist_ok=True)
    config.cases_dir().mkdir(exist_ok=True)
    config.bridge_token()
    if not config.settings_path().exists():
        config.save_settings({})
    print(f"Проект: {config.root()} · кейсы {config.cases_dir()} · служебное {config.home()} (не в git)")
    return 0


def cmd_open(a: argparse.Namespace) -> int:
    webbrowser.open(config.panel_url())
    return 0


def _resolve_cases(names: list[str]) -> list[dict[str, Any]]:
    all_cases = {c["id"]: c for c in cases.list_all()}
    if not names or names == ["all"]:
        return [c for c in all_cases.values() if not c.get("error")]
    out = []
    for n in names:
        if n not in all_cases:
            raise SystemExit(f"нет кейса «{n}»; есть: {', '.join(all_cases) or '—'}")
        out.append(all_cases[n])
    return out


def _print_result(run: dict[str, Any]) -> None:
    drv = run.get("driver") or {}
    print(f"\n== {run['case']['title']} · {run['id']}")
    print(f"   запуск: {run['status']}" + (f" — {run['error']}" if run.get("error") else ""))
    if drv:
        print(f"   агент: {drv.get('status')} — {drv.get('summary')}")
    v = run.get("verdict") or {}
    if v.get("status") == "done":
        print(f"   судья: {'✓ пройден' if v['verdict'] == 'pass' else '✗ не пройден'} — {v.get('reason')}")
    elif v.get("status") == "error":
        print(f"   судья: ошибка — {v.get('error')}")
    print(f"   панель: {config.panel_url()}/#/run/{run['id']}")


def cmd_run(a: argparse.Namespace) -> int:
    targets = _resolve_cases(a.cases)
    if not targets:
        raise SystemExit("кейсов нет")
    code = 0
    batch = batches.create([c["id"] for c in targets], label=a.label or "", origin="cli")
    for rid in batch["runs"]:
        runner.update(rid, status="starting", pid=os.getpid(), spawned_at=time.time())
    print(f"Прогон «{batch['label']}» ({batch['id']}), кейсов: {len(targets)}", flush=True)
    for case, rid in zip(targets, batch["runs"]):
        run = runner.load(rid)
        print(f"▶ {case['title']} ({run['id']})", flush=True)
        echo = (lambda line: print(line, flush=True)) if not a.quiet else None
        run = runner.execute(run["id"], echo=echo)
        if a.judge and not (run.get("verdict") or {}).get("status") == "done" and run["status"] in runner.FINAL:
            print("⚖ судья…", flush=True)
            judge.execute(run["id"])
            run = runner.load(run["id"])
        _print_result(run)
        v = (run.get("verdict") or {}).get("verdict")
        if run["status"] != "done" or v == "fail" or (not v and (run.get("driver") or {}).get("status") != "passed"):
            code = 1
    return code


def _resolve_run(ref: str) -> str:
    if runner.RUN_ID_RE.match(ref):
        return ref
    runs = runner.list_runs(limit=1, case_id=None if ref == "last" else ref)
    if not runs:
        raise SystemExit(f"нет запусков для «{ref}»")
    return runs[0]["id"]


def cmd_judge(a: argparse.Namespace) -> int:
    code = 0
    for ref in a.runs or ["last"]:
        rid = _resolve_run(ref)
        v = judge.execute(rid)
        _print_result(runner.load(rid))
        if v.get("status") != "done" or v.get("verdict") != "pass":
            code = 1
    return code


def cmd_show(a: argparse.Namespace) -> int:
    print(runner.describe(_resolve_run(a.run)))
    return 0


def cmd_report(a: argparse.Namespace) -> int:
    body, name = report.render(a.label, a.batch)
    out = Path(a.output or name)
    out.write_text(body, encoding="utf-8")
    print(f"Отчёт: {out.resolve()}  ·  в панели: {config.panel_url()}/report.html" + (f"?label={a.label}" if a.label else ""))
    return 0


def cmd_config(a: argparse.Namespace) -> int:
    if not config.settings_path().exists():
        config.save_settings({})
    err = config.config_error()
    print(f"Настройки: {config.settings_path()}\nКлючи:     {config.secrets_path()}")
    if err:
        print(f"ОШИБКА: {err}")
        return 1
    eng = engine.resolve()
    print(f"Сейчас:    {eng['label']} · судья {eng['judge_model'] or 'как агент'} · скриншоты судье: "
          f"{'да' if eng['vision'] else 'нет'}" + (f"\n!          {eng['error']}" if eng["error"] else ""))
    return 0


def cmd_issues(a: argparse.Namespace) -> int:
    found = runner.issues(limit=a.limit, include_resolved=a.all)
    open_ = [r for r in found if not r.get("resolved_by")]
    if not found:
        print("Открытых жалоб на инструменты Mimic нет." + ("" if a.all else " Закрытые: mimic issues --all"))
        return 0
    print(f"Где инструментам Mimic чего-то не хватило — открытых {len(open_)}"
          + (f", закрытых {len(found) - len(open_)}" if a.all else "")
          + ". Разбор: mimic show <id>; чинить: extension/background.js, mimic/browser.py, mimic/mcp_server.py "
          "(AGENTS.md → «Mimic дорабатывает себя сам»). Жалоба закрывается, когда тот же кейс проходит без неё.\n")
    for r in found:
        mark = f"✓ закрыта запуском {r['resolved_by']}" if r.get("resolved_by") else ""
        print(f"{'·' if mark else '•'} {r['id']}  {r['title']}" + (f"  [{mark}]" if mark else ""))
        if r.get("mimic_issue"):
            print(f"    агент: {r['mimic_issue']}")
        if r.get("cause") == "mimic":
            print(f"    судья: {r.get('verdict_reason')}")
    return 1 if open_ else 0


def cmd_cases(a: argparse.Namespace) -> int:
    for c in cases.list_all():
        mark = "!" if c.get("error") else "·"
        print(f"{mark} {c['id']:<32} {c['title']}" + (f"  [{c['error']}]" if c.get("error") else ""))
    print(f"\nпапка: {config.cases_dir()}")
    return 0


def cmd_runs(a: argparse.Namespace) -> int:
    for r in [x for x in runner.list_runs(limit=5000, case_id=a.case) if not a.label or x.get("label") == a.label][: a.limit]:
        v = {"pass": "✓", "fail": "✗"}.get(r.get("verdict") or "", " ")
        print(f"{v} {r['id']:<48} {r['status']:<8} {(r.get('driver_status') or ''):<8} {r.get('label') or '':<18} {r.get('title') or ''}")
    return 0


def cmd_mcp(a: argparse.Namespace) -> int:
    from mimic.mcp_server import main

    main()
    return 0


def cmd_worker(a: argparse.Namespace) -> int:
    if a.kind == "run":
        runner.execute(a.run_id)
    else:
        judge.execute(a.run_id)
    return 0


def cmd_bridge(a: argparse.Namespace) -> int:
    args = json.loads(a.args) if a.args else {}
    try:
        res = call(a.action, timeout=float(args.pop("timeout", 60)), **args)
    except BridgeError as e:
        print(e, file=sys.stderr)
        return 1
    print(res if isinstance(res, str) else json.dumps(res, ensure_ascii=False, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mimic", description="Mimic — ИИ проходит ваши UI-сценарии в настоящем браузере.")
    p.add_argument("--version", action="version", version=f"mimic {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="панель и мост в этом терминале")
    s.add_argument("--open", action="store_true", help="открыть панель в браузере")
    s.add_argument("--no-reload", action="store_true", help="без автоперезапуска при правках кода")
    s.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("up", help="запустить панель и мост в фоне")
    s.add_argument("--open", action="store_true")
    s.set_defaults(fn=cmd_up)
    s = sub.add_parser("down", help="остановить")
    s.add_argument("--restart", action="store_true")
    s.set_defaults(fn=cmd_down)
    s = sub.add_parser("status", help="что работает")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)
    sub.add_parser("doctor", help="что поправить").set_defaults(fn=cmd_doctor)
    sub.add_parser("setup", help="подготовить .mimic/ и config.yaml в папке проекта").set_defaults(fn=cmd_setup)
    sub.add_parser("open", help="открыть панель").set_defaults(fn=cmd_open)
    s = sub.add_parser("run", help="прогнать кейсы здесь же (all — все)")
    s.add_argument("cases", nargs="*")
    s.add_argument("--judge", action="store_true", help="сразу позвать судью")
    s.add_argument("--label", help="метка запуска (для отчёта); по умолчанию «cli дата время»")
    s.add_argument("-q", "--quiet", action="store_true")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("judge", help="судья по запускам (id запуска, id кейса или last)")
    s.add_argument("runs", nargs="*")
    s.set_defaults(fn=cmd_judge)
    s = sub.add_parser("show", help="всё о запуске для разбора: шаги, ошибки, итог, вердикт, пути к скриншотам")
    s.add_argument("run", help="id запуска, id кейса (последний его запуск) или last")
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("report", help="сводный HTML-отчёт: по запуску, по метке или последний запуск каждого кейса")
    s.add_argument("--label")
    s.add_argument("--batch")
    s.add_argument("-o", "--output")
    s.set_defaults(fn=cmd_report)
    sub.add_parser("config", help="где настройки и что сейчас выбрано").set_defaults(fn=cmd_config)
    s = sub.add_parser("issues", help="запуски, где инструментам Mimic чего-то не хватило — что доделать")
    s.add_argument("--limit", type=int, default=200)
    s.add_argument("--all", action="store_true", help="и закрытые: тот же кейс потом прошёл без жалобы")
    s.set_defaults(fn=cmd_issues)
    sub.add_parser("cases", help="список кейсов").set_defaults(fn=cmd_cases)
    s = sub.add_parser("runs", help="последние запуски")
    s.add_argument("--case")
    s.add_argument("--label")
    s.add_argument("--limit", type=int, default=20)
    s.set_defaults(fn=cmd_runs)
    sub.add_parser("mcp", help="MCP-сервер браузера (stdio) для агента").set_defaults(fn=cmd_mcp)
    s = sub.add_parser("worker", help=argparse.SUPPRESS)
    s.add_argument("kind", choices=["run", "judge"])
    s.add_argument("run_id")
    s.set_defaults(fn=cmd_worker)
    s = sub.add_parser("bridge", help="сырая команда расширению: mimic bridge tabs")
    s.add_argument("action")
    s.add_argument("args", nargs="?")
    s.set_defaults(fn=cmd_bridge)
    a = p.parse_args(argv)
    try:
        return a.fn(a) or 0
    except (cases.CaseError, runner.RunError, judge.JudgeError) as e:
        print(f"ошибка: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
