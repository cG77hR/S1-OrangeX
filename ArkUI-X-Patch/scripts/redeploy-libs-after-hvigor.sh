#!/usr/bin/env bash
# hvigor assembleApp 之后，把 app/libs 里被官方回填的 .so 换回自建产物。
# 规则：只替换 app/libs 中已存在的同名库（保持 App 现有库集合不变）；找不到同名自建产物则保留官方库。
#
# 用法:
#   bash redeploy-libs-after-hvigor.sh \
#        <SDK_OUT>/out/arkui-x/arkui-x/linux/arkui-x \
#        <APP_LIBS>/app/libs/arm64-v8a
#
# 例:
#   bash redeploy-libs-after-hvigor.sh \
#        /home/user/arkui-x/out/arkui-x/arkui-x/linux/arkui-x \
#        /path/to/app/libs/arm64-v8a
set -eu

SDK="${1:-}"
DEST="${2:-}"
if [ -z "$SDK" ] || [ -z "$DEST" ] || [ ! -d "$SDK" ] || [ ! -d "$DEST" ]; then
  echo "用法: bash redeploy-libs-after-hvigor.sh <SDK_OUT_ROOT> <app/libs/arm64-v8a>" >&2
  exit 2
fi

ENGINE="$SDK/engine/lib/arkui/android-arm64-release/libarkui_android.so"
if [ -f "$ENGINE" ]; then
  cp -f "$ENGINE" "$DEST/libarkui_android.so"
  echo "engine: $(stat -c%s "$DEST/libarkui_android.so")"
else
  echo "ERROR: 找不到引擎 $ENGINE" >&2
  exit 3
fi

INDEX=$(mktemp)
trap 'rm -f "$INDEX"' EXIT
find "$SDK/plugins/component/lib" "$SDK/engine/lib/arkui" "$SDK/plugins/api/lib" \
     -name "lib*.so" -path "*arm64*" 2>/dev/null | sort -u > "$INDEX"

ncopy=0; nkeep=0
for f in "$DEST"/*.so; do
  b=$(basename "$f")
  [ "$b" = "libarkui_android.so" ] && continue
  src=$(grep -E "/$b\$" "$INDEX" | grep "android-arm64-release" | head -1 || true)
  [ -z "$src" ] && src=$(grep -E "/$b\$" "$INDEX" | head -1 || true)
  if [ -n "$src" ]; then
    cp -f "$src" "$f"; ncopy=$((ncopy+1))
  else
    echo "keep(official, no self-built): $b"; nkeep=$((nkeep+1))
  fi
done
echo "replaced=$ncopy kept=$nkeep total=$(ls "$DEST"/*.so | wc -l)"
