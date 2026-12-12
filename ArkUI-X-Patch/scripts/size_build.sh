#!/usr/bin/env bash
# Run with ARKUI_ROOT, APK, ZIPALIGN and optionally LAB set to absolute paths.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "${ARKUI_ROOT:?Set ARKUI_ROOT to the SDK source root}"
apk=${APK:?Set APK to the baseline APK}
lab=${LAB:-"$HOME/ark-size-$(date +%Y%m%d-%H%M%S)"}
export ZIPALIGN=${ZIPALIGN:-$(command -v zipalign || true)}
[[ -x "$ZIPALIGN" && -f "$apk" && -d out/arkui-x/aosp_clang_arm64_release ]] ||
    { echo 'Check ZIPALIGN, APK and the completed SDK build' >&2; exit 2; }
python3 -B "$here/size_stage.py" out/arkui-x/arkui-x/linux/arkui-x --check-apk "$apk"
mkdir "$lab"
echo "Output $lab"
profiles=(control)
if (($#)); then
    profiles+=("$@")
else
    profiles+=(final)
fi
variants=()
packing=()
for name in "${profiles[@]}"; do
    case "$name" in
        control) flags=(--mode control) ;;
        canvas) flags=(--mode canvas) ;;
        balanced) flags=(--mode canvas --plugins) ;;
        narrow) flags=(--mode canvas --plugins --narrow) ;;
        merged) flags=(--mode all) ;;
        plus) flags=(--mode all --plugins) ;;
        final) flags=(--mode all --plugins --share-crypto); packing=(--dense) ;;
        *) echo "Unknown profile $name" >&2; exit 2 ;;
    esac
    variants+=("$lab/$name")
    echo "Linking $name"
    python3 -B "$here/size_link.py" "$apk" "$lab/$name" "${flags[@]}" 2>&1 | tee "$lab/$name.log"
done
python3 -B "$here/size_package.py" "$apk" "$lab/packages" "${variants[@]}" "${packing[@]}"
