#!/bin/bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
swiftc -module-cache-path "$here/module-cache" -framework AppKit icon.swift -o icon
./icon "$here/AppIcon.iconset" "${1:-../../ship/AppIcon.icns}"
