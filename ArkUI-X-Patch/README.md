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
export DEVTOOLS=$HOME/devtools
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
   bash scripts/redeploy-libs-after-hvigor.sh \
        /path/to/arkui-x/out/arkui-x/arkui-x/linux/arkui-x \
        /path/to/app/libs/arm64-v8a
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

## 8. 目录结构

```
ArkUI-X-Patch/
├── README.md                                  ← 本文件
├── apply-patches.sh                           ← 应用/检查/回退补丁
├── docs/
│   └── 原理说明.md                            ← 每个补丁的动机、实测数据、边界
├── scripts/
│   └── redeploy-libs-after-hvigor.sh          ← hvigor 之后把官方回填的 .so/jar 换回自建版（未命中即失败）
└── patches/
    ├── 0001-ace-engine-frame-vsync-and-onidle.patch
    ├── 0002-adapter-android-touch-and-vsync.patch
    └── 0003-adapter-android-asset-copy-tolerance.patch
```
