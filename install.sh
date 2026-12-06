#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTOSTART=1
AGENT=1
OPEN=1

usage() {
  cat <<'TXT'
Установка Mimic: ./install.sh [--no-autostart] [--no-agent] [--no-open]
  --no-autostart  не запускать панель при входе в систему (тогда: mimic up)
  --no-agent      не подключать навык и MCP-инструменты к Claude Code
  --no-open       не открывать панель в браузере
TXT
}

for a in "$@"; do
  case "$a" in
    --no-autostart) AUTOSTART=0 ;;
    --no-agent) AGENT=0 ;;
    --no-open) OPEN=0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "неизвестный флаг: $a"; usage; exit 2 ;;
  esac
done

say() { printf '\033[1;38;5;208m▸\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; exit 1; }

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"
    break
  fi
done
[ -n "$PY" ] || die "нужен Python 3.10+ (macOS: brew install python; Linux: apt install python3 python3-venv)"

say "Python-окружение ($("$PY" --version))"
[ -x "$ROOT/.venv/bin/python" ] || "$PY" -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/python" -m pip install -q -r "$ROOT/requirements.txt"

if [ ! -f "$ROOT/web/dist/index.html" ] || [ -n "$(find "$ROOT/web/src" "$ROOT/web/index.html" "$ROOT/web/package.json" -newer "$ROOT/web/dist/index.html" 2>/dev/null | head -1)" ]; then
  command -v npm >/dev/null 2>&1 || die "панель не собрана, а npm нет: поставьте Node.js 20+ (brew install node)"
  say "Сборка панели (исходники новее сборки)"
  (cd "$ROOT/web" && npm ci --no-audit --no-fund --no-update-notifier --loglevel=error && npm run build --silent --no-update-notifier >/dev/null)
else
  say "Панель уже собрана (web/dist)"
fi

say "Папка данных и примеры кейсов"
"$ROOT/bin/mimic" setup

say "Команда mimic"
mkdir -p "$HOME/.local/bin"
ln -sfn "$ROOT/bin/mimic" "$HOME/.local/bin/mimic"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) warn "добавьте ~/.local/bin в PATH, чтобы звать просто mimic (или используйте $ROOT/bin/mimic)" ;;
esac

if [ "$AGENT" = 1 ]; then
  say "Навык и инструменты браузера для Claude Code"
  mkdir -p "$HOME/.claude/skills"
  ln -sfn "$ROOT/skills/mimic" "$HOME/.claude/skills/mimic"
  if command -v claude >/dev/null 2>&1; then
    claude mcp remove --scope user mimic >/dev/null 2>&1 || true
    claude mcp add --scope user mimic -- "$ROOT/bin/mimic" mcp >/dev/null
  fi
fi
command -v claude >/dev/null 2>&1 || [ -x "$HOME/.local/bin/claude" ] || \
  warn "не найден Claude Code CLI — прогоны и судья работают через него: https://claude.com/claude-code"

say "Запуск панели"
if [ "$AUTOSTART" = 1 ]; then
  "$ROOT/bin/mimic" autostart on || warn "автозапуск не настроился — панель запущена до перезагрузки"
fi
"$ROOT/bin/mimic" up

URL="$("$ROOT/.venv/bin/python" -c 'from mimic import config; print(config.panel_url())')"
if [ "$OPEN" = 1 ]; then
  if command -v open >/dev/null 2>&1; then open "$URL"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1 || true; fi
fi

cat <<TXT

$(printf '\033[1m')Mimic установлен.$(printf '\033[0m') Панель: $URL

Последний шаг — расширение в Chrome (один раз):
  1. откройте chrome://extensions
  2. включите «Режим разработчика» (переключатель справа сверху)
  3. «Загрузить распакованное» → папка $ROOT/extension
  4. значок Mimic на панели браузера покажет ON

Проверка: mimic status · помощь: mimic --help
TXT
