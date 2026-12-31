#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
# Prefer an already prepared interpreter. Do not download dependencies or invoke a model.
set -- python3 python3.15 python3.14 python3.13 python3.12 python3.11 python3.10
if [ "$(uname -s)" = Darwin ] && [ -n "${HOME:-}" ]; then
  set -- "$@" "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
fi
fallback=''
for python in "$@"; do
  if "$python" -I -B -c 'import sys; sys.exit(sys.version_info < (3,10))' >/dev/null 2>&1; then
    if "$python" -I -B -c 'import docx, lxml, openpyxl, PIL, pypdfium2' >/dev/null 2>&1; then
      exec "$python" -I -B -X utf8 scripts/serve.py --setup
    fi
    if [ -z "$fallback" ]; then fallback="$python"; fi
  fi
done
if [ -n "$fallback" ]; then exec "$fallback" -I -B -X utf8 scripts/serve.py --setup; fi
echo "未找到 Python 3.10+。请使用已配好依赖的本地环境或独立 Mac 应用。"
exit 1
