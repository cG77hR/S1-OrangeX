# ArkUI-X 自建 SDK 与 Android 全量内置

**当前分发流程**见 [全量内置复现手册](docs/全量内置.md)。手册从锁定源码开始，说明怎样生成基线 APK、复用 Ninja 对象、验证最终 APK 并签名。已经有同批自建 SDK 和拆分版 APK 时可直接从手册第 3 节开始。

下文说明基础补丁及原有的拆分版部署流程。全量内置通过独立的链接和打包步骤完成，基础补丁本身不会减少组件库数量。

自建 ArkUI-X **Android 引擎**相对官方 `weekly_20260928` 的 9 个补丁，以及配套的构建 / 部署 / 验证说明。
目标是让其他开发者拿到官方 ArkUI-X 源码后，能自己打出**同样的引擎**并装进目标 App。

> 回帖页已切回上游的 `customKeyboard` 交互，Android 必须使用含 0004 的 SDK。已有 0001–0003 时按[焦点修复](docs/原理说明.md#keyboard)、[输入法改写修复](docs/原理说明.md#ime)和[冷启动优化](docs/Android冷启动.md)依次升级。

---

## 1. 基线

| 仓库 | 路径 | 基线提交 |
|---|---|---|
| ace_engine | `foundation/arkui/ace_engine` | `a09fe92b60e`（merge weekly_20260928） |
| ace_engine/adapter/android | `foundation/arkui/ace_engine/adapter/android` | `d970315d`（merge weekly_20260928） |

- 目标平台：Android arm64（ArkUI-X cross SDK，`--target-os android`）。
- 补丁按上述基线生成；更换版本时先用第 3 节的脚本检查并复核源码差异。

---

## 2. 补丁清单

| 编号 | 作用于 | 内容 | 解决的问题 |
|---|---|---|---|
| `0001-ace-engine-frame-vsync-and-onidle.patch` | `ace_engine` | ① 帧头预请求下一帧 vsync；② `OnIdle` 给 JS UINode 清理设 1ms 单帧上限；③ 触摸目标时刻超前时改用有界外插（≤8ms），并修正插值斜率单位 | 拖动时掉帧 / 帧尾被维护任务吃掉 / 滚动条拖动累积滞后 |
| `0002-adapter-android-touch-and-vsync.patch` | `adapter/android` | ① vsync 请求去重 + 动态刷新周期；② 触摸回调已在 UI 线程时直接执行，不再 PostTask；③ 触摸坐标改用浮点接口 | 触摸响应慢 1.5~2.5ms / 高刷设备按 60Hz 排帧 / 插值精度不足 |
| `0003-adapter-android-asset-copy-tolerance.patch` | `adapter/android` | `StageApplicationDelegate` 拷贝 assets 时，模块缺少 `resources(.index)` 只跳过、不判失败 | versionCode 永远不落盘 → 每次启动重复解压几十 MB |
| `0004-ace-engine-android-custom-keyboard.patch` | `ace_engine` | Android 编辑中切换自定义键盘，支持空构建器 | 回帖切表情丢选区、返回正文需要点两次 |
| `0005-ace-engine-android-ime-edit.patch` | `ace_engine` | 按完整文本差异排队执行编辑，再核对选区 | 输入法改写错删、光标跳到末尾 |
| `0006-adapter-android-ime-batch.patch` | `adapter/android` | 修正批量编辑返回值，保留反向选区 | 批次嵌套与选区回传 |
| `0007-adapter-android-stub-cache.patch` | `adapter/android` | 核对 stub.an 长度与 CRC，命中时复用 | 每次启动重复解压约 15 MB |
| `0008-adapter-android-lazy-web-ua.patch` | `adapter/android` | 首次查询时才读取 WebView 默认 User-Agent | 注册插件拖慢首屏 |
| `0009-ace-engine-android-gesture-selection.patch` | `ace_engine` | 长按选词或拖选结束时同步最终选区 | 输入法仍在旧光标处退格 |

各补丁的动机、数据、边界条件见 [docs/原理说明.md](docs/原理说明.md)。

---

## 3. 应用补丁

设置 APP_ROOT 和 ARKUI_ROOT 后使用脚本。Android 适配层是嵌套的独立仓库，其中一处源码采用 CRLF。脚本会对各文件分别处理换行符，避免在 Linux 检出后直接套用补丁失败。

```bash
PATCH="$APP_ROOT/ArkUI-X-Patch"
bash "$PATCH/apply-patches.sh" -c "$ARKUI_ROOT"  # 在未应用补丁的源码上检查
bash "$PATCH/apply-patches.sh" "$ARKUI_ROOT"     # 应用一次
# 仅在需要撤销时执行 bash "$PATCH/apply-patches.sh" -R "$ARKUI_ROOT"
```

---

## 4. 构建引擎

### 4.1 环境

- Ubuntu 22.04（WSL2 可用），JDK 18。另行安装 Android SDK 和 NDK，版本及依赖见全量内置手册。
- 参考脚本里显式 export（`bash -c` 不会读 `.bashrc`）：

```bash
export JAVA_HOME ANDROID_HOME
export ANDROID_SDK_ROOT=$ANDROID_HOME
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH
```

- WSL2 `.wslconfig` 建议 `memory=13GB`、`swap=4GB`；**并发用 `-j4`**。`-j6` 时 clang 峰值内存约 10GB，容易把 WSL VM 打挂。

### 4.2 首次构建 / 改了 BUILD.gn

```bash
cd "$ARKUI_ROOT"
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

## 5. 旧版拆分库回填（仅适用于库和 jar 已齐备的基线）

新工程请使用 [清单式准备步骤](docs/全量内置.md#stage)。下方旧脚本只替换已有文件，无法自动补齐缺失组件。第 5 节的 Gradle 产物仍需进行全量内置和签名。

> **先跑 App 构建（hvigor `assembleApp`），再部署 jar 与 .so，最后 gradle。**
> hvigor 会把官方 SDK 的 jar/.so 回填进 `.arkui-x/android/app/libs`，覆盖自建产物。

以 `<APP_ROOT>/.arkui-x/android` 为例（`<APP_ROOT>` 为 App 工程根目录）：

1. **编 ets**：DevEco / hvigor 执行 `assembleApp`，产出 `assets/arkui-x/entry/ets/modules.abc`。
2. **部署 jar（与 `.so` 同批）**：
   - `arkui_android_adapter.jar` → `app/libs/`
   - `app/libs` 中已存在的插件 jar → 换成同一次构建的同名产物（规则同 `.so`：只替换已存在的文件）

   > jar 与 `.so` 的 `RegisterNatives` 方法表必须对应。只换 `.so`、不换 jar 时插件注册会失败，
   > 不崩溃但功能静默失效。第 3 步的脚本会同时回填两者。
3. **部署 .so 与 jar**：把上表里的组件/插件/引擎库 **整批** 覆盖到 `app/libs/arm64-v8a/`，
   并把 `app/libs` 里的 jar 一起换成同批产物。
   不要只换 `libarkui_android.so`——不同批会出现 `cannot locate symbol` / `napi_send_event` 之类错误。
   脚本会索引 SDK 下所有 `android-arm64-release` 目录（plugins/component、plugins/api、
   engine/lib/arkui、engine/lib/utils、engine/lib/third_party），逐文件回填并校验；
   白名单外的库若在自建产物里找不到同名文件会直接报错退出（白名单目前只有 App 自带的 `libarkui_node.so`）。

   ```bash
   bash "$PATCH/scripts/redeploy-libs-after-hvigor.sh" \
        "$SDK" \
        "$HOST/app/libs/arm64-v8a"
   ```
4. **恢复 systemres**（**极易漏，漏了就是"组件第一次打开不显示"**）

   hvigor 打包进 APK 的 `assets/arkui-x/systemres` 来自 **DevEco 的官方 ArkUI-X SDK**，
   不是你刚构建出来的那一份。只换 `.so` 不换 systemres，就变成"自建引擎 + 官方 abc"。

   两者不同批时，`abc/*.abc`、`resources.index`、`icudt74l.dat` 等会有明显出入
   （`arkslider.abc`、`modifier.abc`、`resources.index` 通常最先看出差别）。
   具体数值取决于你用的 SDK 版本，**以你自建 `engine/systemres` 的同名文件为准**，
   用大小或哈希逐项比对即可：

   ```powershell
   # 对比 APK 里的 systemres 与自建产物是否同批（逐项输出 DIFF）
   $app = '<APP_ROOT>\.arkui-x\android\app\src\main\assets\arkui-x\systemres'
   # <SELF_BUILT_SDK_ROOT> 换成自建产物根目录，例如
   # \\wsl.localhost\<distro>\<path-to-arkui-x>\out\arkui-x\arkui-x\linux\arkui-x
   $sdk = '<SELF_BUILT_SDK_ROOT>\engine\systemres'
   Get-ChildItem $app -Recurse -File | ForEach-Object {
     $rel = $_.FullName.Substring($app.Length + 1)
     $ref = Join-Path $sdk $rel
     if ((Test-Path $ref) -and ((Get-FileHash $_.FullName).Hash -ne (Get-FileHash $ref).Hash)) {
       Write-Output ('DIFF ' + $rel)
     }
   }
   ```

   症状：Slider 等动态组件**第一次**创建失败、第二次才正常；`resources.index` 不同批还会导致
   新增 SVG 后图标串图。**卸载重装无效**，因为重装拿到的还是同一份不匹配的 abc。

   ```powershell
   $sdk = '<SELF_BUILT_SDK_ROOT>'
   robocopy "$sdk\engine\systemres" `
     '<APP_ROOT>\.arkui-x\android\app\src\main\assets\arkui-x\systemres' /MIR /NFL /NDL /NJH /NJS /NP
   Copy-Item "$sdk\engine\extras\stub\android-arm64-release\stub.an" `
     '<APP_ROOT>\.arkui-x\android\app\src\main\assets\arkui-x\stub\arm64-v8a\stub.an' -Force
   ```

   这一步每次 `assembleApp` 之后都要重做（hvigor 会覆盖回去），并且改了 systemres 必须升 `versionCode`（见 5.1）。
5. 清缓存后打包：

```powershell
Remove-Item -Recurse -Force .\app\build\intermediates\merged_jni_libs,
  .\app\build\intermediates\merged_native_libs,
  .\app\build\intermediates\assets -ErrorAction SilentlyContinue
.\gradlew.bat assembleRelease --console=plain
```

产物：`app/build/outputs/apk/release/app-release.apk`。

### 5.1 版本号与资源更新

发布构建按版本号刷新 `systemres`、各模块的 `resources` 和 `resources.index`。修改这些内容需提高 versionCode，避免旧图标、字体或系统 ABC 与新引擎混用。业务模块的 `ets/modules.abc` 随 APK 更新。0007 对 `stub.an` 单独核对长度和 CRC。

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
| systemres 同批 | APK 内 `systemres/*` 与自建 `engine/systemres` 同名文件大小/哈希一致（逐项比对无 DIFF） |
| 输入 | 连续拖动列表/滚动条无累积滞后 |

---

## 7. 已知边界（踩过的坑）

- **adapter jar 必须是自建那一个**：官方 jar 与自建 `.so` 的 `RegisterNatives` 表不一致时会启动即崩
  （`NoSuchMethodError: nativeSetStubFilePath` 一类）。
- **插件 jar 也必须与 `.so` 同批**：注册失败不会崩溃，只是插件静默不可用（见第 5 节第 2 步）。
- **网络请求一直转圈、`@ohos.net.http` 为 undefined**：`engine/lib/utils`（如 `libnet_utils.so`）或
  `engine/lib/third_party` 的库没跟 `.so` 一起回填，`libnet_http.so` 会因缺符号加载失败
  （logcat 里是 `cannot locate symbol ... ModuleTemplate::OnSharedManager`）。回填脚本已覆盖这两个目录。
- **systemres 必须与引擎同批**：hvigor 会灌回官方 SDK 的版本（见第 5 节第 4 步）。
  表现为"组件第一次打开不显示、第二次才正常"，且**卸载重装无法解决**；改完必须升 `versionCode`。
- 触摸/帧循环改动与设备刷新率有关：预请求机制在停止渲染后靠"上一帧是否提交过工作"自然收敛，
  若你在别处也调用 `RequestVsync`，注意不要绕过 `pendingVsyncRequest_` 去重。

---

## 8. 主要文件

```
ArkUI-X-Patch/
├── README.md                                  ← 本文件
├── apply-patches.sh                           ← 应用/检查/回退补丁
├── manifest-locked.xml                        ← 锁定多仓提交
├── docs/
│   ├── 全量内置.md                            ← 当前分发流程
│   ├── Android冷启动.md                       ← 启动测量与复现
│   └── 原理说明.md                            ← 0001–0006 的动机、数据与边界
├── scripts/
│   ├── measure_startup.py                     ← Android 列表可见耗时
│   ├── size_inputs.json                       ← 拆分版原生库与 jar 清单
│   ├── size_stage.py                          ← 准备或校验基线
│   ├── size_build.sh                          ← 全量内置入口
│   ├── size_link.py                           ← 工厂表与原生重链接
│   ├── size_package.py                        ← APK 构建与校验
│   └── redeploy-libs-after-hvigor.sh          ← hvigor 之后把官方回填的 .so/jar 换回自建版（未命中即失败）
└── patches/
    ├── 0001-ace-engine-frame-vsync-and-onidle.patch
    ├── 0002-adapter-android-touch-and-vsync.patch
    ├── 0003-adapter-android-asset-copy-tolerance.patch
    ├── 0004-ace-engine-android-custom-keyboard.patch
    ├── 0005-ace-engine-android-ime-edit.patch
    ├── 0006-adapter-android-ime-batch.patch
    ├── 0007-adapter-android-stub-cache.patch
    ├── 0008-adapter-android-lazy-web-ua.patch
    └── 0009-ace-engine-android-gesture-selection.patch
```
