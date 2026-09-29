# 真机验收 APK 源码

此目录是实际 Android 工程，不是演示设备。包含同包名 `org.example.qualitylab` 的两个变体：

- `buggyDebug`：保存时丢弃内容；点击详情抛出 Java 异常。
- `fixedDebug`：保存后显示 `Saved`，详情正常显示。

构建环境：JDK 17 或 21、Gradle 8.11.1、Android SDK Platform 35、Build Tools 35.0.0；Java 源码目标为 17。
版本搭配依据 [Android 官方 AGP 8.9 文档](https://developer.android.com/build/releases/agp-8-9-0-release-notes)。

```powershell
# 在本目录运行；先设置 ANDROID_HOME 或通过 Android Studio 配置 SDK。
gradle :app:assembleBuggyDebug :app:assembleFixedDebug
```

输出为 `app/build/outputs/apk/buggy/debug/app-buggy-debug.apk` 和对应 fixed 目录的 APK。
本仓库不捆绑 Gradle wrapper 二进制；使用指定 Gradle，或在 Android Studio 中生成 wrapper。

### 工作区一键构建与验收

`scripts/prepare_fixture_tools.py` 从 Google / Gradle / Eclipse Temurin 官方源下载固定版本并校验压缩包，工具与缓存保存到工作区的 `android-tools`，不修改全局 PATH。

```powershell
& D:\somework\.venv\Scripts\python.exe D:\somework\android-testing-platform\scripts\prepare_fixture_tools.py
& D:\somework\android-testing-platform\fixtures\android\Build-Fixture.ps1 -JavaHome 'D:\somework\android-tools\jdk-17'
```

上述 JDK 路径为脚本准备的完整 Temurin JDK 17。其他机器可传入自己的完整 JDK 17/21 路径（需要 `javac` 与 `jlink`；部分 IDE 内置 JBR 缺少 `jlink`，不适用于此构建）。
两个 APK 输出到 `D:\somework\apks\quality-lab`。脚本通过平台 API 上传、排队，由真实 Worker 操作手机，按以下阶段执行：

```powershell
$python = 'D:\somework\.venv\Scripts\python.exe'
$script = 'D:\somework\android-testing-platform\scripts\run_fixture_acceptance.py'
& $python $script prepare
& $python $script discover
& $python $script replay
& $python $script regress
& $python $script export
```

验收脚本使用本机配置文件；通过 ANDROID_SERIAL 指定设备，多台设备时必须显式选择。优先读取 local-config.json，兼容旧 demo-config.json。测试会清除 **仅 `org.example.qualitylab`** 的样例数据。手机保持解锁，勿同时手动操作；开启 USB 调试、USB 安装以及设备要求的输入调试开关。

每阶段保存运行编号到 `data/quality-lab-acceptance.json`；重复调用已完成阶段只检查已保存运行，不会制造重复执行。新的完整验收应先安排故障版降级/安装策略，而不是直接删除检查点。脚本不自动将 Bug 状态改为已修复；审查证据后另行更新。

验收流程：
1. 启动真实 Worker（不传 `--demo`），确认 `adb devices` 中设备为 `device`。
2. 新建普通项目，上传 buggy APK。
3. 为“首页正常显示”“保存后显示 Saved”“详情页保持运行”创建要求和用例。选择器 ID 分别为 `org.example.qualitylab:id/add`、`input`、`save`、`details`。
4. 运行后预期：首页通过、保存断言失败、详情产生 crash；证据包含动作、截图、UI 树、目标日志。
5. 上传 fixed APK，对两个 Bug 分别发起回归，预期 `not_reproduced`，Bug 状态仍由人工确认。
6. 固定版 versionCode 较高；再测 buggy 版前需卸载测试样例应用，或使用另一台测试设备。卸载会移除该样例的数据。

环境未安装 Android SDK 时，此工程应记录为“待构建 / 待真机验收”，不要把模拟 Worker 的结果作为 APK 的通过证明。
