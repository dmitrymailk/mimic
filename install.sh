#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
OPEN=1
for a in "$@"; do
  case "$a" in
    --no-open) OPEN=0 ;;
    -h|--help) echo "Установка Mimic в этой папке: ./install.sh [--no-open]. Ничего не ставится в систему."; exit 0 ;;
    *) echo "неизвестный флаг: $a"; exit 2 ;;
  esac
done

say() { printf '\033[1;38;5;63m▸\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; exit 1; }

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
[ -n "$PY" ] || die "нужен Python 3.10+ (macOS: brew install python; Linux: apt install python3 python3-venv)"

say "Python-окружение в .venv"
[ -x "$ROOT/.venv/bin/python" ] || "$PY" -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/python" -m pip install -q -r "$ROOT/requirements.txt"

if [ ! -f "$ROOT/web/dist/index.html" ] || [ -n "$(find "$ROOT/web/src" "$ROOT/web/index.html" "$ROOT/web/package.json" -newer "$ROOT/web/dist/index.html" 2>/dev/null | head -1)" ]; then
  command -v npm >/dev/null 2>&1 || die "панель не собрана, а npm нет: поставьте Node.js 20+"
  say "Сборка панели"
  (cd "$ROOT/web" && npm ci --no-audit --no-fund --no-update-notifier --loglevel=error && npm run build --silent >/dev/null)
fi

"$ROOT/bin/mimic" setup
AGENT_CHECK="$(PYTHONPATH="$ROOT" "$ROOT/.venv/bin/python" -c 'from mimic import engine; e = engine.resolve(); print(e["error"] or "")' 2>/dev/null)"
[ -z "$AGENT_CHECK" ] || warn "агент-CLI для запусков и судьи: $AGENT_CHECK"

say "Запуск панели"
"$ROOT/bin/mimic" up
URL="$("$ROOT/.venv/bin/python" -c 'from mimic import config; print(config.panel_url())')"
if [ "$OPEN" = 1 ]; then
  if command -v open >/dev/null 2>&1; then open "$URL"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1 || true; fi
fi

cat <<TXT

$(printf '\033[1m')Mimic готов в $ROOT$(printf '\033[0m') · панель $URL
Всё — в этой папке: кейсы cases/, свои инструменты агента tools/, настройки config.yaml, запуски .mimic/.
Кейсы проходит сам агент, в котором вы работаете: bin/mimic run <кейс> открывает кейс в Chrome и пишет каждый шаг.

Последний шаг — расширение в Chrome (один раз; если Mimic в Chrome уже есть из другой копии — не нужно):
chrome://extensions → «Режим разработчика» → «Загрузить распакованное» → $ROOT/extension. Значок Mimic покажет ON.
Команды: bin/mimic status · bin/mimic --help
TXT
