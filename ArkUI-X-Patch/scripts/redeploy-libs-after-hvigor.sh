#!/usr/bin/env bash
# hvigor assembleApp 之后，把 app/libs 里被官方回填的 .so 与 jar 换回自建产物。
# 规则：只替换 app/libs 中已存在的同名文件（保持 App 现有库/jar 集合不变）；
#       白名单外的库若找不到同名自建产物则打印 ERROR 并以非零码退出。
#       白名单可用 KEEP_WHITELIST 环境变量覆盖（空格分隔），默认 libarkui_node.so。
#
# 用法:
#   bash redeploy-libs-after-hvigor.sh \
#        <SDK_OUT>/out/arkui-x/arkui-x/linux/arkui-x \
#        <APP_LIBS>/app/libs/arm64-v8a
#
# 例:
#   bash redeploy-libs-after-hvigor.sh \
#        /path/to/arkui-x/out/arkui-x/arkui-x/linux/arkui-x \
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
find "$SDK/plugins/component/lib" "$SDK/engine/lib/arkui" "$SDK/engine/lib/utils" \
     "$SDK/engine/lib/third_party" "$SDK/plugins/api/lib" \
     -name "lib*.so" -path "*arm64*" 2>/dev/null | sort -u > "$INDEX"

# App 侧自带、自建 SDK 无同名产物的库；白名单外的未命中一律视为部署失败
KEEP_WHITELIST="${KEEP_WHITELIST:-libarkui_node.so}"
is_whitelisted() {
  case " $KEEP_WHITELIST " in
    *" $1 "*) return 0 ;;
  esac
  return 1
}

ncopy=0; nkeep=0; failed=0
for f in "$DEST"/*.so; do
  b=$(basename "$f")
  [ "$b" = "libarkui_android.so" ] && continue
  src=$(grep -E "/$b\$" "$INDEX" | grep "android-arm64-release" | head -1 || true)
  [ -z "$src" ] && src=$(grep -E "/$b\$" "$INDEX" | head -1 || true)
  if [ -n "$src" ]; then
    cp -f "$src" "$f" || { echo "ERROR: copy failed $b" >&2; failed=1; continue; }
    cmp -s "$src" "$f" || { echo "ERROR: content mismatch after copy $b" >&2; failed=1; }
    ncopy=$((ncopy+1))
  elif is_whitelisted "$b"; then
    echo "keep(app-provided): $b"; nkeep=$((nkeep+1))
  else
    echo "ERROR: no self-built source for $b (add to KEEP_WHITELIST only if app-provided)" >&2
    failed=1
  fi
done
echo "so  replaced=$ncopy kept=$nkeep failed=$failed total=$(ls "$DEST"/*.so 2>/dev/null | wc -l)"

# jar 与 .so 必须同批：插件 Java 类与 .so 的 RegisterNatives 方法表一一对应。
JAR_DEST="$(dirname "$DEST")"
njarcopy=0; narkeep=0
if [ -d "$JAR_DEST" ]; then
  JAR_INDEX=$(mktemp)
  find "$SDK/plugins/api/lib" -name "*.jar" -type f 2>/dev/null | sort -u > "$JAR_INDEX"
  for f in "$JAR_DEST"/*.jar; do
    [ -f "$f" ] || continue
    b=$(basename "$f")
    if [ "$b" = "arkui_android_adapter.jar" ]; then
      src="$SDK/engine/lib/arkui/$b"
    else
      src=$(grep -E "/$b\$" "$JAR_INDEX" | head -1 || true)
    fi
    if [ -n "$src" ] && [ -f "$src" ]; then
      cp -f "$src" "$f" || { echo "ERROR: copy failed $b" >&2; failed=1; continue; }
      cmp -s "$src" "$f" || { echo "ERROR: content mismatch after copy $b" >&2; failed=1; }
      njarcopy=$((njarcopy+1))
    else
      echo "ERROR: no self-built source for jar $b" >&2
      narkeep=$((narkeep+1)); failed=1
    fi
  done
  rm -f "$JAR_INDEX"
  echo "jar replaced=$njarcopy missing=$narkeep total=$(ls "$JAR_DEST"/*.jar 2>/dev/null | wc -l)"
fi

if [ "$failed" != "0" ]; then
  echo "FAILED: some libs/jars have no self-built source, see ERROR above" >&2
  exit 1
fi
echo "OK: all libs/jars are from the self-built SDK (whitelist: $KEEP_WHITELIST)"
