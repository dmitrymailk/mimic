from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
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

LABEL = "dev.mimic.serve"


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


def _plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _unit_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / "mimic.service"


def _autostart_on() -> str:
    exe = [sys.executable, "-m", "mimic", "serve"]
    log = config.home() / "serve.log"
    env_path = os.environ.get("PATH", "/usr/bin:/bin")
    if platform.system() == "Darwin":
        import plistlib

        plist = {
            "Label": LABEL, "ProgramArguments": exe, "WorkingDirectory": str(config.REPO),
            "EnvironmentVariables": {"PATH": env_path, "PYTHONPATH": str(config.REPO),
                                     "MIMIC_HOME": str(config.home())},
            "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 10,
            "StandardOutPath": str(log), "StandardErrorPath": str(log),
        }
        path = _plist_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
        path.write_bytes(plistlib.dumps(plist))
        r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(path)], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"launchctl bootstrap: {r.stderr.strip()}")
        return f"LaunchAgent {path}"
    if platform.system() == "Linux" and shutil.which("systemctl"):
        unit = (f"[Unit]\nDescription=Mimic panel and bridge\n\n[Service]\nWorkingDirectory={config.REPO}\n"
                f"Environment=PATH={env_path}\nEnvironment=PYTHONPATH={config.REPO}\n"
                f"Environment=MIMIC_HOME={config.home()}\nExecStart={' '.join(exe)}\nRestart=on-failure\n\n"
                f"[Install]\nWantedBy=default.target\n")
        path = _unit_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(unit)
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
        r = subprocess.run(["systemctl", "--user", "enable", "--now", "mimic.service"], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"systemctl: {r.stderr.strip()}")
        return f"systemd {path}"
    raise RuntimeError("автозапуск поддерживается на macOS (launchd) и Linux (systemd --user)")


def _autostart_off() -> None:
    if platform.system() == "Darwin":
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        _plist_path().unlink(missing_ok=True)
    elif platform.system() == "Linux" and shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "disable", "--now", "mimic.service"], capture_output=True)
        _unit_path().unlink(missing_ok=True)


def _autostart_state() -> bool:
    return _plist_path().exists() if platform.system() == "Darwin" else _unit_path().exists()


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
    elif _autostart_state():
        if platform.system() == "Darwin":
            subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(_plist_path())], capture_output=True)
            subprocess.run(["launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        else:
            subprocess.run(["systemctl", "--user", "start", "mimic.service"], capture_output=True)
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
    if _autostart_state() and platform.system() == "Darwin":
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        print("Остановлено (автозапуск включится снова при следующем входе в систему или `mimic up`).")
    elif _autostart_state():
        subprocess.run(["systemctl", "--user", "stop", "mimic.service"], capture_output=True)
        print("Остановлено.")
    try:
        pid = int((config.home() / "serve.pid").read_text())
        os.kill(pid, signal.SIGTERM)
        print(f"Остановлен процесс {pid}.")
    except (OSError, ValueError):
        pass
    if a.restart:
        time.sleep(1)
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
        "autostart": _autostart_state(),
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
    print(f"  · кейсов {s['cases']}, прогонов {s['runs']}, данные {s['home']}")
    print(f"  · автозапуск {'включён' if s['autostart'] else 'выключен'}")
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
    config.bridge_token()
    n = config.seed_examples()
    if not config.settings_path().exists():
        config.save_settings({})
    print(f"Данные: {config.home()}; кейсы: {config.cases_dir()}" + (f" (добавлено примеров: {n})" if n else ""))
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
    print(f"   прогон: {run['status']}" + (f" — {run['error']}" if run.get("error") else ""))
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
        raise SystemExit(f"нет прогонов для «{ref}»")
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


def cmd_autostart(a: argparse.Namespace) -> int:
    if a.state == "on":
        print(f"Автозапуск включён: {_autostart_on()}")
    else:
        _autostart_off()
        print("Автозапуск выключен.")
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
    sub.add_parser("setup", help="папка данных и примеры кейсов").set_defaults(fn=cmd_setup)
    sub.add_parser("open", help="открыть панель").set_defaults(fn=cmd_open)
    s = sub.add_parser("run", help="прогнать кейсы здесь же (all — все)")
    s.add_argument("cases", nargs="*")
    s.add_argument("--judge", action="store_true", help="сразу позвать судью")
    s.add_argument("--label", help="метка запуска (для отчёта); по умолчанию «cli дата время»")
    s.add_argument("-q", "--quiet", action="store_true")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("judge", help="судья по прогонам (id прогона, id кейса или last)")
    s.add_argument("runs", nargs="*")
    s.set_defaults(fn=cmd_judge)
    s = sub.add_parser("show", help="всё о прогоне для разбора: шаги, ошибки, итог, вердикт, пути к скриншотам")
    s.add_argument("run", help="id прогона, id кейса (последний его прогон) или last")
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("report", help="сводный HTML-отчёт: по прогону, по метке или последний прогон каждого кейса")
    s.add_argument("--label")
    s.add_argument("--batch")
    s.add_argument("-o", "--output")
    s.set_defaults(fn=cmd_report)
    sub.add_parser("config", help="где настройки и что сейчас выбрано").set_defaults(fn=cmd_config)
    sub.add_parser("cases", help="список кейсов").set_defaults(fn=cmd_cases)
    s = sub.add_parser("runs", help="последние прогоны")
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
    s = sub.add_parser("autostart", help="запуск при входе в систему")
    s.add_argument("state", choices=["on", "off"])
    s.set_defaults(fn=cmd_autostart)
    a = p.parse_args(argv)
    try:
        return a.fn(a) or 0
    except (cases.CaseError, runner.RunError, judge.JudgeError) as e:
        print(f"ошибка: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
