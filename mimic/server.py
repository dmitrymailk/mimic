from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from mimic import __version__, batches, cases, config, engine, judge, report, runner
from mimic.bridge import BridgeError, BridgeState, allowed_host, call, start_bridge

STARTING_GRACE = 40
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/svg+xml", ".svg")


def _spawn(kind: str, run_id: str) -> int:
    d = runner.run_dir(run_id)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(config.REPO) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    log = (d / f"{kind}-worker.log").open("a", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "mimic", "worker", kind, run_id], cwd=config.REPO, env=env,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    log.close()
    return p.pid


class Scheduler(threading.Thread):
    def __init__(self) -> None:
        super().__init__(name="mimic-scheduler", daemon=True)
        self.wake = threading.Event()
        self.active: set[str] = set()
        self.lock = threading.Lock()
        for rid in runner.list_ids():
            run = runner.read_json(runner.run_dir(rid) / "run.json") or {}
            v = runner.read_json(runner.run_dir(rid) / "verdict.json") or {}
            if run.get("status") in runner.ACTIVE or v.get("status") in ("queued", "judging"):
                self.active.add(rid)

    def track(self, run_id: str) -> None:
        with self.lock:
            self.active.add(run_id)
        self.wake.set()

    def run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self.wake.wait(1.0)
            self.wake.clear()

    def tick(self) -> None:
        limit = config.load_settings()["max_parallel"]
        per_batch: dict[str, int] = {}
        batch_limit: dict[str, int] = {}
        with self.lock:
            ids = sorted(self.active)
        runs, judges, queued_runs, queued_judges = 0, 0, [], []
        now = time.time()
        for rid in ids:
            d = runner.run_dir(rid)
            run = runner.read_json(d / "run.json")
            if not run:
                with self.lock:
                    self.active.discard(rid)
                continue
            v = runner.read_json(d / "verdict.json") or {}
            st = run.get("status")
            bkey = run.get("batch") or rid
            batch_limit[bkey] = int((run.get("params") or {}).get("parallel") or limit)
            if st == "queued":
                queued_runs.append((run.get("created") or "", rid, bkey))
            elif st == "starting":
                if run.get("pid") and runner.pid_alive(run.get("pid")):
                    runs += 1
                    per_batch[bkey] = per_batch.get(bkey, 0) + 1
                elif now - float(run.get("spawned_at") or 0) > STARTING_GRACE:
                    runner.update(rid, status="error", error="процесс запуска не запустился", finished=runner.now_iso())
                else:
                    runs += 1
                    per_batch[bkey] = per_batch.get(bkey, 0) + 1
            elif st == "running" and run.get("origin") == "agent":
                pass
            elif st == "running":
                if runner.pid_alive(run.get("pid")):
                    runs += 1
                    per_batch[bkey] = per_batch.get(bkey, 0) + 1
                else:
                    runner.update(rid, status="error", error="процесс запуска прервался", finished=runner.now_iso())
            vs = v.get("status")
            if vs == "queued":
                if run.get("status") in runner.FINAL:
                    queued_judges.append(rid)
            elif vs == "judging":
                if runner.pid_alive(v.get("pid")) or now - float(v.get("spawned_at") or 0) < STARTING_GRACE:
                    judges += 1
                else:
                    runner.write_json(d / "verdict.json", {"status": "error", "error": "процесс судьи прервался",
                                                           "at": runner.now_iso()})
            run = runner.read_json(d / "run.json") or {}
            v = runner.read_json(d / "verdict.json") or {}
            if run.get("status") in runner.FINAL and v.get("status") not in ("queued", "judging"):
                with self.lock:
                    self.active.discard(rid)
        for _, rid, bkey in sorted(queued_runs):
            if runs >= 8 or per_batch.get(bkey, 0) >= batch_limit.get(bkey, limit):
                continue
            runner.update(rid, status="starting", spawned_at=time.time())
            _spawn("run", rid)
            runs += 1
            per_batch[bkey] = per_batch.get(bkey, 0) + 1
        for rid in queued_judges[: max(0, limit - judges)]:
            runner.write_json(runner.run_dir(rid) / "verdict.json",
                              {"status": "judging", "spawned_at": time.time(), "started": runner.now_iso()})
            _spawn("judge", rid)


class App:
    def __init__(self, bridge_state: BridgeState | None) -> None:
        self.bridge = bridge_state
        try:
            batches.adopt_orphans()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        self.scheduler = Scheduler()

    def health(self) -> dict[str, Any]:
        b = self.bridge.health() if self.bridge else {"extension": False}
        return {**b, "root": str(config.root()), "bridge": self.bridge is not None, "harness": engine.harness_info(),
                "extension_expected": _extension_version()}

    def state(self) -> dict[str, Any]:
        settings = config.load_settings()
        eng = engine.resolve(settings)
        all_cases = cases.list_all()
        runs = runner.list_runs(limit=400)
        last: dict[str, dict[str, Any]] = {}
        judged: dict[str, dict[str, Any]] = {}
        counts: dict[str, int] = {}
        for r in runs:
            cid = r["case_id"]
            counts[cid] = counts.get(cid, 0) + 1
            last.setdefault(cid, r)
            if r.get("verdict") and cid not in judged:
                judged[cid] = r
        for c in all_cases:
            c["last_run"] = last.get(c["id"])
            c["last_verdict"] = judged.get(c["id"])
            c["runs"] = counts.get(c["id"], 0)
        return {
            "version": __version__,
            "web_build": web_build(),
            "health": self.health(),
            "engine": {k: eng.get(k) for k in ("harness", "title", "provider", "model", "judge_model", "driver_vision",
                                               "vision", "error", "label", "tools_via")},
            "settings": settings,
            "config": {"path": str(config.settings_path()), "error": config.config_error(),
                       "secrets": str(config.secrets_path())},
            "paths": {"home": str(config.home()), "cases": str(config.cases_dir()), "extension": str(config.EXTENSION_DIR)},
            "cases": all_cases,
            "runs": runs,
            "batches": batches.list_summaries(),
            "active": batches.latest_active(),
        }

    def start_batch(self, case_ids: list[str], label: str, params: dict[str, Any]) -> dict[str, Any]:
        if engine.resolve()["harness"] == "self":
            raise ValueError("фоновые запуски не включены (harness: self) — " + engine.SELF_HINT)
        batch = batches.create(case_ids, label=label, origin="панель", params=params)
        for rid in batch["runs"]:
            self.scheduler.track(rid)
        return batch

    def queue_judge(self, run_ids: list[str]) -> list[str]:
        if engine.resolve()["harness"] == "self":
            raise ValueError(f"судит сам агент (harness: self): попросите его — bin/mimic judge {' '.join(run_ids)}")
        out = []
        for rid in run_ids:
            judge.queue(rid)
            self.scheduler.track(rid)
            out.append(rid)
        return out


def web_build() -> str | None:
    try:
        st = (config.WEB_DIST / "index.html").stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        return None


def code_signature() -> tuple:
    out = []
    for f in sorted((config.REPO / "mimic").glob("*.py")):
        try:
            out.append((f.name, f.stat().st_mtime_ns))
        except OSError:
            pass
    return tuple(out)


def web_sources_newer() -> bool:
    try:
        built = (config.WEB_DIST / "index.html").stat().st_mtime_ns
    except OSError:
        return True
    roots = [config.REPO / "web" / "src", config.REPO / "web" / "index.html", config.REPO / "web" / "public"]
    for r in roots:
        files = [r] if r.is_file() else [f for f in r.rglob("*") if f.is_file()] if r.exists() else []
        if any(f.stat().st_mtime_ns > built for f in files):
            return True
    return False


def any_run_active() -> bool:
    for rid in runner.list_ids()[:200]:
        run = runner.read_json(runner.run_dir(rid) / "run.json") or {}
        v = runner.read_json(runner.run_dir(rid) / "verdict.json") or {}
        if run.get("status") in runner.ACTIVE or v.get("status") in ("queued", "judging"):
            return True
    return False


def _extension_version() -> str | None:
    try:
        return json.loads((config.EXTENSION_DIR / "manifest.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return None


def _safe_join(root: Path, rel: str) -> Path | None:
    root = root.resolve()
    p = (root / urllib.parse.unquote(rel)).resolve()
    if p != root and root not in p.parents:
        return None
    return p


def make_handler(app: App, port: int):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code: int, obj: Any) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _err(self, code: int, msg: str) -> None:
            self._json(code, {"error": msg})

        def _file(self, path: Path | None, cache: str = "no-cache") -> None:
            if not path or not path.is_file():
                self._err(404, "нет такого файла")
                return
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/json", "text/javascript"):
                ctype += "; charset=utf-8"
            self._send(200, path.read_bytes(), ctype, cache)

        def _guard(self, mutating: bool) -> bool:
            if not allowed_host(self.headers.get("Host"), port):
                self._err(403, "host not allowed")
                return False
            if mutating:
                origin = self.headers.get("Origin")
                if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                    self._err(403, "origin not allowed")
                    return False
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    self._err(415, "нужен Content-Type: application/json")
                    return False
            return True

        def _body(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2 * 1024 * 1024:
                raise ValueError("слишком большой запрос")
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("ожидается JSON-объект")
            return data

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            if not self._guard(False):
                return
            path = urllib.parse.urlsplit(self.path).path
            try:
                self._get(path)
            except (runner.RunError, cases.CaseError, batches.BatchError) as e:
                self._err(404, str(e))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                self._err(500, str(e))

        def _get(self, path: str) -> None:
            if path == "/api/state":
                self._json(200, app.state())
            elif path == "/api/health":
                self._json(200, app.health())
            elif m := re.fullmatch(r"/api/batches/([^/]+)", path):
                self._json(200, batches.detail(m.group(1)))
            elif m := re.fullmatch(r"/api/cases/([^/]+)/runs", path):
                self._json(200, runner.list_runs(limit=50, case_id=m.group(1)))
            elif m := re.fullmatch(r"/api/runs/([^/]+)", path):
                rid = m.group(1)
                self._json(200, {"run": runner.load(rid), "steps": runner.steps(rid), "transcript": runner.transcript(rid),
                                 "judge_steps": runner.judge_steps(rid), "judge_transcript": runner.judge_transcript(rid)})
            elif m := re.fullmatch(r"/api/runs/([^/]+)/page/(\d+)", path):
                self._send(200, runner.page_text(m.group(1), int(m.group(2))).encode(), "text/plain; charset=utf-8")
            elif m := re.fullmatch(r"/api/cases/([^/]+)", path):
                self._json(200, cases.load(m.group(1)))
            elif m := re.fullmatch(r"/files/runs/([^/]+)/((?:judge/)?(?:steps|pages)/[^/]+)", path):
                self._file(_safe_join(runner.run_dir(m.group(1)), m.group(2)), "max-age=86400")
            elif path == "/report.html":
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                body, name = report.render((q.get("label") or [""])[0] or None, (q.get("batch") or [""])[0] or None)
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                if q.get("download"):
                    self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}")
                self.end_headers()
                self.wfile.write(data)
            elif path.startswith("/demo/"):
                self._file(_safe_join(config.EXAMPLES / "site", path[len("/demo/"):] or "index.html"))
            elif path.startswith(("/api/", "/files/")):
                self._err(404, "нет такого адреса")
            else:
                self._static(path)

        def _static(self, path: str) -> None:
            dist = config.WEB_DIST
            if not (dist / "index.html").exists():
                self._send(503, ("Фронт панели не собран: выполните `./install.sh` "
                                 "или `cd web && npm ci && npm run build`.").encode(), "text/plain; charset=utf-8")
                return
            rel = path.lstrip("/")
            target = _safe_join(dist, rel) if rel else None
            if target and target.is_file():
                cache = "public, max-age=31536000, immutable" if rel.startswith("assets/") else "no-cache"
                self._file(target, cache)
            else:
                self._file(dist / "index.html")

        def do_POST(self) -> None:
            self._mutate("POST")

        def do_PUT(self) -> None:
            self._mutate("PUT")

        def do_DELETE(self) -> None:
            self._mutate("DELETE")

        def _mutate(self, method: str) -> None:
            if not self._guard(True):
                return
            path = urllib.parse.urlsplit(self.path).path
            try:
                body = self._body()
                self._json(200, self._route(method, path, body))
            except (ValueError, cases.CaseError, runner.RunError, judge.JudgeError, batches.BatchError, BridgeError) as e:
                self._err(400, str(e))
            except LookupError as e:
                self._err(404, str(e))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                self._err(500, str(e))

        def _route(self, method: str, path: str, body: dict[str, Any]) -> Any:
            if method == "POST" and path == "/api/batches":
                ids = [str(x) for x in body.get("case_ids") or []]
                if not ids:
                    raise ValueError("не выбраны кейсы")
                params = {k: body[k] for k in ("parallel", "auto_judge", "viewport", "step_delay", "focus") if k in body}
                if params.get("focus") and len(ids) > 1:
                    params["focus"] = False
                return app.start_batch(ids, str(body.get("label") or ""), params)
            if m := re.fullmatch(r"/api/batches/([^/]+)/stop", path):
                return {"stopped": batches.stop(m.group(1))}
            if m := re.fullmatch(r"/api/batches/([^/]+)", path):
                if method != "DELETE":
                    raise LookupError("метод не поддерживается")
                return {"deleted": batches.delete(m.group(1))}
            if method == "POST" and path == "/api/judge":
                ids = [str(x) for x in body.get("run_ids") or []]
                if not ids:
                    raise ValueError("не выбраны запуски")
                return {"ids": app.queue_judge(ids)}
            if m := re.fullmatch(r"/api/runs/([^/]+)/(stop|judge|show)", path):
                rid, action = m.groups()
                if method != "POST":
                    raise LookupError("метод не поддерживается")
                if action == "stop":
                    return {"status": runner.request_stop(rid)}
                if action == "judge":
                    return {"ids": app.queue_judge([rid])}
                tab = (runner.read_json(runner.run_dir(rid) / "tab.json") or {}).get("tab")
                if not tab:
                    raise ValueError("у запуска нет открытой вкладки")
                call("activate", tabId=tab, timeout=10)
                return {"ok": True}
            if m := re.fullmatch(r"/api/runs/([^/]+)", path):
                if method != "DELETE":
                    raise LookupError("метод не поддерживается")
                runner.delete(m.group(1))
                return {"ok": True}
            if method == "POST" and path == "/api/cases":
                cid = body.pop("id", None) or cases.new_id(str(body.get("title") or "case"))
                return cases.save(cid, body, create=True)
            if m := re.fullmatch(r"/api/cases/([^/]+)", path):
                cid = m.group(1)
                if method == "PUT":
                    if not cases.path_for(cid).exists():
                        raise LookupError(f"кейса «{cid}» нет")
                    return cases.save(cid, body)
                if method == "DELETE":
                    cases.delete(cid)
                    return {"ok": True}
            if method == "POST" and path == "/api/extension/reload":
                call("reloadExtension", timeout=10)
                return {"ok": True}
            raise LookupError("нет такого метода")

    return Handler


def supervise(open_browser: bool = False) -> None:
    config.ensure_home()
    pid_file = config.home() / "serve.pid"
    pid_file.write_text(str(os.getpid()))
    env = dict(os.environ, PYTHONPATH=str(config.REPO), MIMIC_BRIDGE_PORT=str(config.BRIDGE_PORT),
               MIMIC_PORT=str(config.PANEL_PORT))
    stopping = {"now": False}
    child: dict[str, subprocess.Popen | None] = {"p": None}

    def start(first: bool) -> None:
        args = [sys.executable, "-m", "mimic", "serve", "--child"] + (["--open"] if first and open_browser else [])
        child["p"] = subprocess.Popen(args, cwd=config.REPO, env=env)

    def stop_child() -> None:
        p = child["p"]
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()

    def on_signal(signum: int, frame: Any) -> None:
        stopping["now"] = True

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    sig = code_signature()
    start(True)
    building: subprocess.Popen | None = None
    pending_since = 0.0
    try:
        while not stopping["now"]:
            time.sleep(1.5)
            p = child["p"]
            if p and p.poll() == 0:
                break
            if p and p.poll() is not None and not stopping["now"]:
                print(f"сервер упал (код {p.returncode}) — перезапуск", flush=True)
                time.sleep(2)
                start(False)
                continue
            new = code_signature()
            if new != sig:
                if any_run_active():
                    if not pending_since:
                        pending_since = time.time()
                        print("код сервера изменился — перезапущу после текущих запусков", flush=True)
                else:
                    print("код сервера изменился — перезапуск", flush=True)
                    sig = new
                    pending_since = 0.0
                    stop_child()
                    start(False)
            if (building is None or building.poll() is not None) and web_sources_newer() \
                    and (config.REPO / "web" / "node_modules").exists() and shutil.which("npm"):
                print("исходники панели изменились — пересобираю", flush=True)
                building = subprocess.Popen(["npm", "run", "build", "--silent"], cwd=config.REPO / "web",
                                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    finally:
        stop_child()
        try:
            if pid_file.read_text().strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass


def _watch_parent() -> None:
    parent = os.getppid()
    while True:
        time.sleep(2)
        if os.getppid() != parent:
            os.kill(os.getpid(), signal.SIGTERM)
            return


def serve(open_browser: bool = False, child: bool = False) -> None:
    config.ensure_home()
    config.bridge_token()
    try:
        bridge_server, state = start_bridge()
    except OSError as e:
        from mimic.bridge import health

        h = health(1)
        if h and h.get("root") in (None, str(config.root())):
            print(f"Mimic уже запущен: {config.panel_url()}", flush=True)
            sys.exit(0)
        if h:
            sys.exit(f"порт {config.BRIDGE_PORT} занят Mimic из папки {h.get('root')}; запустите `bin/mimic up` — "
                     "эта копия возьмёт свободные порты")
        sys.exit(f"мост: порт {config.BRIDGE_PORT} занят другой программой ({e}); запустите `bin/mimic up`")
    app = App(state)
    app.scheduler.start()
    try:
        panel = ThreadingHTTPServer((config.HOST, config.PANEL_PORT), make_handler(app, config.PANEL_PORT))
    except OSError as e:
        bridge_server.shutdown()
        sys.exit(f"панель: порт {config.PANEL_PORT} занят ({e}).")
    panel.daemon_threads = True
    pid_file = config.home() / ("serve-child.pid" if child else "serve.pid")
    pid_file.write_text(str(os.getpid()))
    if child:
        threading.Thread(target=_watch_parent, daemon=True).start()
    print(f"Mimic {__version__}: панель {config.panel_url()} · мост http://{config.HOST}:{config.BRIDGE_PORT}"
          f" · данные {config.home()} · {datetime.now():%H:%M:%S}", flush=True)

    def stop(signum: int, frame: Any) -> None:
        threading.Thread(target=panel.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if open_browser:
        import webbrowser

        threading.Timer(0.8, lambda: webbrowser.open(config.panel_url())).start()
    try:
        panel.serve_forever()
    finally:
        bridge_server.shutdown()
        try:
            if pid_file.read_text().strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass
