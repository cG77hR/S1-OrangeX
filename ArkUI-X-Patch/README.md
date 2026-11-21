# ArkUI-X 自建补丁包

自建 ArkUI-X **Android 引擎**相对官方 `weekly_20260928` 的 3 个补丁，以及配套的构建 / 部署 / 验证说明。
目标是让其他开发者拿到官方 ArkUI-X 源码后，能自己打出**同样的引擎**并装进目标 App。

> 补丁只改引擎侧（C++ / Java），**不需要改 App 的 ets 代码**。

---

## 1. 基线

| 仓库 | 路径 | 基线提交 |
|---|---|---|
| ace_engine | `foundation/arkui/ace_engine` | `a09fe92b60e`（merge weekly_20260928） |
| ace_engine/adapter/android | `foundation/arkui/ace_engine/adapter/android` | `d970315d`（merge weekly_20260928） |

- 目标平台：Android arm64（ArkUI-X cross SDK，`--target-os android`）。
- 补丁按上述基线生成；换到别的 weekly tag 时大概率能 apply，但请先 `git apply --check`，冲突就手工合并（改动都很小，见 `docs/原理说明.md`）。

---

## 2. 补丁清单

| 编号 | 作用于 | 内容 | 解决的问题 |
|---|---|---|---|
| `0001-ace-engine-frame-vsync-and-onidle.patch` | `ace_engine` | ① 帧头预请求下一帧 vsync；② `OnIdle` 给 JS UINode 清理设 1ms 单帧上限；③ 触摸目标时刻超前时改用有界外插（≤8ms），并修正插值斜率单位 | 拖动时掉帧 / 帧尾被维护任务吃掉 / 滚动条拖动累积滞后 |
| `0002-adapter-android-touch-and-vsync.patch` | `adapter/android` | ① vsync 请求去重 + 动态刷新周期；② 触摸回调已在 UI 线程时直接执行，不再 PostTask；③ 触摸坐标改用浮点接口 | 触摸响应慢 1.5~2.5ms / 高刷设备按 60Hz 排帧 / 插值精度不足 |
| `0003-adapter-android-asset-copy-tolerance.patch` | `adapter/android` | `StageApplicationDelegate` 拷贝 assets 时，模块缺少 `resources(.index)` 只跳过、不判失败 | versionCode 永远不落盘 → 每次启动重复解压几十 MB |

各补丁的动机、数据、边界条件见 [docs/原理说明.md](docs/原理说明.md)。

---

## 3. 应用补丁

```bash
cd /path/to/arkui-x

# 注意：adapter/android 是 repo 管理下的独立 git 仓库（嵌套），要分开 apply
cd foundation/arkui/ace_engine
git apply -p1 /path/to/ArkUI-X-Patch/patches/0001-ace-engine-frame-vsync-and-onidle.patch

cd adapter/android
git apply -p1 /path/to/ArkUI-X-Patch/patches/0002-adapter-android-touch-and-vsync.patch
git apply -p1 /path/to/ArkUI-X-Patch/patches/0003-adapter-android-asset-copy-tolerance.patch
```

或者直接用脚本：

```bash
bash /path/to/ArkUI-X-Patch/apply-patches.sh /path/to/arkui-x          # 应用
bash /path/to/ArkUI-X-Patch/apply-patches.sh -c /path/to/arkui-x       # 只检查（干净源码；已打过补丁时会报 patch does not apply）
bash /path/to/ArkUI-X-Patch/apply-patches.sh -R /path/to/arkui-x       # 回退
```

---

## 4. 构建引擎

### 4.1 环境

- Ubuntu 22.04（WSL2 可用），JDK 18，Android SDK / NDK 由 `build.sh` 的 prebuilts 提供。
- 参考脚本里显式 export（`bash -c` 不会读 `.bashrc`）：

```bash
export DEVTOOLS=/home/user/devtools
export JAVA_HOME=$DEVTOOLS/jdk-18.0.2
export ANDROID_HOME=$DEVTOOLS/android-sdk
export ANDROID_SDK_ROOT=$ANDROID_HOME
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH
```

- WSL2 `.wslconfig` 建议 `memory=13GB`、`swap=4GB`；**并发用 `-j4`**。`-j6` 时 clang 峰值内存约 10GB，容易把 WSL VM 打挂。

### 4.2 首次构建 / 改了 BUILD.gn

```bash
cd /path/to/arkui-x
./build.sh --product-name arkui-x --target-os android
```

### 4.3 只改 C++/Java（增量）

```bash
./prebuilts/build-tools/linux-x86/bin/ninja -w dupbuild=warn -C out/arkui-x -j4 arkui_targets
```

### 4.4 产物位置（`out/arkui-x/arkui-x/linux/arkui-x/`）

| 产物 | 路径 |
|---|---|
| 引擎 | `engine/lib/arkui/android-arm64-release/libarkui_android.so` |
| adapter jar | `engine/lib/arkui/arkui_android_adapter.jar` |
| 系统资源 | `engine/systemres/`（abc / resources.index / 字体 / icudt74l.dat） |
| 组件动态库 | `plugins/component/lib/*/android-arm64-release/libarkui_*.so` |
| 插件动态库 / jar | `plugins/api/lib/**`（如 `file/picker/ace_filepicker_android.jar`） |

---

## 5. App 侧部署（顺序铁律）

> **先跑 App 构建（hvigor `assembleApp`），再部署 jar 与 .so，最后 gradle。**
> hvigor 会把官方 SDK 的 jar/.so 回填进 `.arkui-x/android/app/libs`，覆盖自建产物。

以 `<APP_ROOT>/.arkui-x/android` 为例（`<APP_ROOT>` 为 App 工程根目录）：

1. **编 ets**：DevEco / hvigor 执行 `assembleApp`，产出 `assets/arkui-x/entry/ets/modules.abc`。
2. **部署 jar**（与引擎同批）：
   - `arkui_android_adapter.jar` → `app/libs/`
   - 插件 jar → `app/libs/`（尤其 `ace_filepicker_android.jar`：Java 侧 `onPickerResult` 必须是 3 参，否则 `RegisterNatives` 失败、唤起文件选择器会崩）
3. **部署 .so**：把上表里的组件/插件/引擎 `.so` **整批**覆盖到 `app/libs/arm64-v8a/`。
   不要只换 `libarkui_android.so`——不同批会出现 `cannot locate symbol` / `napi_send_event` 之类错误。
   可以用脚本按"只替换已存在的同名库"的方式回填（不新增、不删除 `.so`）：

   ```bash
   bash scripts/redeploy-libs-after-hvigor.sh \
        /home/user/arkui-x/out/arkui-x/arkui-x/linux/arkui-x \
        /path/to/app/libs/arm64-v8a
   ```
4. **恢复 systemres**：用 `out/.../engine/systemres` 覆盖 `app/src/main/assets/arkui-x/systemres`。
5. 清缓存后打包：

```powershell
Remove-Item -Recurse -Force .\app\build\intermediates\merged_jni_libs,
  .\app\build\intermediates\merged_native_libs,
  .\app\build\intermediates\assets -ErrorAction SilentlyContinue
.\gradlew.bat assembleRelease --console=plain
```

产物：`app/build/outputs/apk/release/app-release.apk`。

### 5.1 版本号（改 assets 必须 +1）

引擎运行时不读 APK 里的 assets，而是读首次安装时解压到
`/data/user/0/<pkg>/files/arkui-x/` 的副本；**只有 versionCode 变大才会重新解压**。

- 改过 `assets/arkui-x` 下任何东西（新增 SVG、abc、resources.index、字体）→ 必须升 `versionCode`，
  否则设备继续用旧副本，表现为：图标串图、组件第一次不显示第二次正常、改了 ets 却像没生效。
- gradle 读的是 `assets/arkui-x/entry/module.json` 里的 `app.versionCode`（由 hvigor 从 `AppScope/app.json5` 生成）。
- versionCode 只能升不能降（`INSTALL_FAILED_VERSION_DOWNGRADE`）。

---

## 6. 验证

```bash
adb logcat | grep -E "First load|FilePicker JNI|Version check|Resources (already )?copied"
adb shell dumpsys package <pkg> | grep versionCode
```

| 项 | 期望 |
|---|---|
| 启动 | 无 `Fatal signal`、无 `ArkUI-x native crash` |
| 文件选择器 | 日志只有 `FilePicker JNI: Register enter / NativeInit enter`，无 `RegisterNatives fail`；实际能唤起并返回 |
| 资源解压 | 首次 `Resources copied successfully, saving version code`；再次启动 `Resources already copied, skipping` |
| 动态组件首次使用 | 展开含 Slider 的下拉，滑条首帧就在；`SegmentButton` 正常显示 |
| 输入 | 连续拖动列表/滚动条无累积滞后 |

---

## 7. 已知边界（踩过的坑）

- **adapter jar 必须是自建那一个**：官方 jar 与自建 `.so` 的 `RegisterNatives` 表不一致时会启动即崩
  （`NoSuchMethodError: nativeSetStubFilePath` 一类）。
- 触摸/帧循环改动与设备刷新率有关：预请求机制在停止渲染后靠"上一帧是否提交过工作"自然收敛，
  若你在别处也调用 `RequestVsync`，注意不要绕过 `pendingVsyncRequest_` 去重。

---

## 8. 目录结构

```
ArkUI-X-Patch/
├── README.md                                  ← 本文件
├── apply-patches.sh                           ← 应用/检查/回退补丁
├── docs/
│   └── 原理说明.md                            ← 每个补丁的动机、实测数据、边界
├── scripts/
│   └── redeploy-libs-after-hvigor.sh          ← hvigor 之后把官方回填的 .so 换回自建版
└── patches/
    ├── 0001-ace-engine-frame-vsync-and-onidle.patch
    ├── 0002-adapter-android-touch-and-vsync.patch
    └── 0003-adapter-android-asset-copy-tolerance.patch
```
