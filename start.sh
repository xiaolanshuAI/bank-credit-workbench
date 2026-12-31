#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
for python in python3 python3.15 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if "$python" -I -B -c 'import sys;sys.exit(sys.version_info < (3,10))' >/dev/null 2>&1; then
    exec "$python" -I -B -X utf8 scripts/serve.py --setup
  fi
done
echo "请安装 Python 3.10 或更高版本及 venv 组件，然后重新启动。"
exit 1
