#!/usr/bin/env bash
# 应用 / 检查 / 回退 ArkUI-X 自建补丁
# 用法:
#   bash apply-patches.sh <arkui-x-root>        # 应用
#   bash apply-patches.sh -c <arkui-x-root>     # 只检查（用于还没有打过补丁的干净源码）
#   bash apply-patches.sh -R <arkui-x-root>     # 回退
set -eu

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
  if [ ! -d "$d/.git" ]; then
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
  ( cd "$repo" && git apply $FLAGS "$patch" )
  echo "   ok"
}

run "$ACE"     "$PATCHES/0001-ace-engine-frame-vsync-and-onidle.patch"        "$MODE"
run "$ADAPTER" "$PATCHES/0002-adapter-android-touch-and-vsync.patch"          "$MODE"
run "$ADAPTER" "$PATCHES/0003-adapter-android-asset-copy-tolerance.patch"     "$MODE"

if [ "$MODE" = "apply" ]; then
  echo
  echo "补丁已应用。下一步："
  echo "  cd $ROOT && ./build.sh --product-name arkui-x --target-os android"
  echo "（增量构建：./prebuilts/build-tools/linux-x86/bin/ninja -w dupbuild=warn -C out/arkui-x -j4 arkui_targets）"
fi
