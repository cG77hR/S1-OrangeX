#!/usr/bin/env bash
# 应用 / 检查 / 回退 ArkUI-X 自建补丁
# 用法:
#   bash apply-patches.sh <arkui-x-root>        # 应用
#   bash apply-patches.sh -c <arkui-x-root>     # 只检查（用于还没有打过补丁的干净源码）
#   bash apply-patches.sh -R <arkui-x-root>     # 回退
set -euo pipefail

MODE="apply"
if [ "${1:-}" = "-c" ]; then MODE="check"; shift; fi
if [ "${1:-}" = "-R" ]; then MODE="revert"; shift; fi

ROOT="${1:-}"
if [ -z "$ROOT" ] || [ ! -d "$ROOT" ]; then
  echo "用法: bash apply-patches.sh [-c|-R] <arkui-x-root>" >&2
  exit 2
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
PATCHES="$HERE/patches"
ACE="$ROOT/foundation/arkui/ace_engine"
ADAPTER="$ACE/adapter/android"

for d in "$ACE" "$ADAPTER"; do
  if [ ! -e "$d/.git" ]; then
    echo "错误: $d 不是 git 仓库（adapter/android 在 repo 下是独立仓库，必须单独存在）" >&2
    exit 3
  fi
done

case "$MODE" in
  apply)  FLAGS="-p1" ;;
  check)  FLAGS="-p1 --check" ;;
  revert) FLAGS="-p1 -R" ;;
esac

run() {
  local repo="$1"; local patch="$2"; local what="$3"
  echo "== $what: $(basename "$patch")"
  # Git may have normalized the patch to LF. Match each source file's
  # line endings, including the CRLF hunks of mmi_event_convertor.cpp.
  python3 - "$repo" "$patch" <<'PY' | ( cd "$repo" && git apply $FLAGS - )
from pathlib import Path
import sys
repo, patch = map(Path, sys.argv[1:])
eol = b'\n'
in_hunk = False
for line in patch.read_bytes().replace(b'\r\n', b'\n').splitlines():
    if line.startswith(b'diff --git '):
        in_hunk = False
    if not in_hunk and line.startswith(b'+++ b/'):
        source = (repo / line[6:].decode()).resolve()
        if not source.is_relative_to(repo.resolve()):
            raise ValueError('Invalid patch path')
        eol = b'\r\n' if source.read_bytes().split(b'\n', 1)[0].endswith(b'\r') else b'\n'
    if line.startswith(b'@@ '):
        in_hunk = True
    sys.stdout.buffer.write(line + (eol if in_hunk and line[:1] in (b' ', b'+', b'-') else b'\n'))
PY
  echo "   ok"
}

run "$ACE"     "$PATCHES/0001-ace-engine-frame-vsync-and-onidle.patch"        "$MODE"
run "$ADAPTER" "$PATCHES/0002-adapter-android-touch-and-vsync.patch"          "$MODE"
run "$ADAPTER" "$PATCHES/0003-adapter-android-asset-copy-tolerance.patch"     "$MODE"
run "$ACE"     "$PATCHES/0004-ace-engine-android-custom-keyboard.patch"       "$MODE"
run "$ACE"     "$PATCHES/0005-ace-engine-android-ime-edit.patch"              "$MODE"
run "$ADAPTER" "$PATCHES/0006-adapter-android-ime-batch.patch"               "$MODE"
run "$ADAPTER" "$PATCHES/0007-adapter-android-stub-cache.patch"              "$MODE"
run "$ADAPTER" "$PATCHES/0008-adapter-android-lazy-web-ua.patch"             "$MODE"
run "$ACE"     "$PATCHES/0009-ace-engine-android-gesture-selection.patch"    "$MODE"

if [ "$MODE" = "apply" ]; then
  echo
  echo "补丁已应用。下一步："
  echo "  cd $ROOT && ./build.sh --product-name arkui-x --target-os android"
  echo "（增量构建：./prebuilts/build-tools/linux-x86/bin/ninja -w dupbuild=warn -C out/arkui-x -j4 arkui_targets）"
fi
