#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$repo_root"

python -m PyInstaller \
  --clean \
  --noconfirm \
  --onefile \
  --name codex-desktop-patcher-linux-x86_64 \
  --distpath "$repo_root/dist" \
  --workpath "$repo_root/build/pyinstaller" \
  --specpath "$repo_root/build/pyinstaller" \
  codex-desktop-patcher

binary="$repo_root/dist/codex-desktop-patcher-linux-x86_64"
test -x "$binary"
"$binary" --version
