#!/bin/bash
cd "$(dirname "$0")" || exit 1
if ! /bin/bash start.sh; then
  read -r -p "按回车键关闭窗口。"
  exit 1
fi
