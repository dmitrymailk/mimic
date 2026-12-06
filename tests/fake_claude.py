import json
import os
import sys
import time

argv = sys.argv[1:]
mode = os.environ.get("FAKE_MODE", "ok")

def auth_loop():
    for attempt in range(1, 11):
        print(json.dumps({"type": "system", "subtype": "api_retry", "error": "authentication_failed",
                          "attempt": attempt, "max_retries": 10, "error_status": 401}), flush=True)
        time.sleep(5)


if "--json-schema" in argv:
    sys.stdin.read()
    if mode == "judge-garbage":
        print("not json at all")
        sys.exit(0)
    if mode == "auth":
        auth_loop()
    verdict = {"verdict": "fail", "reason": "Выполненная задача осталась, а невыполненная исчезла (шаг 2).",
               "evidence_steps": [2]}
    print(json.dumps({"type": "system", "subtype": "init", "model": "fake-model", "mcp_servers": []}))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": json.dumps(verdict),
                      "structured_output": verdict, "total_cost_usd": 0.01}))
    sys.exit(0)

prompt = sys.stdin.read()
cfg = json.loads(open(argv[argv.index("--mcp-config") + 1]).read())
run_dir = cfg["mcpServers"]["mimic"]["env"]["MIMIC_RUN_DIR"]


def out(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


out({"type": "system", "subtype": "init", "model": "fake-model", "mcp_servers": [{"name": "mimic", "status": "connected"}]})
if mode == "auth":
    auth_loop()
out({"type": "assistant", "message": {"content": [{"type": "text", "text": "Начинаю: " + prompt.splitlines()[0]},
                                                  {"type": "tool_use", "id": "t1", "name": "mcp__mimic__click",
                                                   "input": {"ref": 1, "what": "кнопка"}}]}})
out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": False,
                                              "content": [{"type": "text", "text": "Шаг 2. Готово.\n\nURL: x"}]}]}})
if mode == "hang":
    time.sleep(60)
with open(os.path.join(run_dir, "steps.jsonl"), "a") as f:
    for n, cap in ((1, "Открыта страница"), (2, "Клик: кнопка")):
        f.write(json.dumps({"n": n, "t": n, "action": "click", "caption": cap, "ok": True, "error": None,
                            "url": "http://x/", "shot": None, "thumb": None, "page": None}, ensure_ascii=False) + "\n")
if mode == "ok":
    with open(os.path.join(run_dir, "result.json"), "w") as f:
        json.dump({"status": "passed", "summary": "Всё получилось."}, f, ensure_ascii=False)
if mode == "apierror":
    out({"type": "result", "subtype": "error", "is_error": True, "result": "API Error: 401 invalid token",
         "num_turns": 1, "api_error_status": 401})
else:
    out({"type": "result", "subtype": "success", "is_error": False, "result": "ok", "num_turns": 3,
         "total_cost_usd": 0.02, "duration_ms": 1200})
