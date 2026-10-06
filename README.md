# Quality Lab · 安卓软件测试平台

面向个人与小团队的中文测试工作台：**APK → 表单用例 → 有序套件 → 设备执行 → 缺陷证据 → 版本对比与重跑**。

参考 [android-testing-platform](https://github.com/jinglingsun/android-testing-platform) 的分层、探索、断言和取证思路；沿用本地独立实现，并非上游仓库补丁。ADB/uiautomator2 驱动真实安卓设备，模拟数据在界面中明确标记。

本轮已于 2026-10-06 收尾。交付清单、各轮结果、服务状态、维护入口及未覆盖范围统一见 [最终交接](docs/CLOSEOUT.md)；真实设备验收日期为 2026-09-29。

## 能力

- APK 上传、包名/版本提取、SHA-256 校验，历史版本不可覆盖。
- 表单式用例：动作、定位字段、输入/断言、超时、上下文、前置条件；步骤复制、排序、删除与高级 JSON 双向切换。
- 要求与用例编辑携带版本号；过期编辑返回 409，保留草稿并提示重新核对。
- 测试套件保存有序用例，可复制、归档；套件变更不影响已提交的运行。
- 一次批次覆盖多个设备；冻结 APK、用例、要求、套件、配置及加密凭据。
- 设备互斥租约、独立 Worker、心跳、取消与失联隔离。
- 按设备/用例比较版本结果，区分恢复、退化、持续失败、条件变化及执行受阻。
- 失败项显式选择重跑：生成新批次，沿用原快照，不覆盖历史证据。
- 崩溃、ANR、业务断言、执行故障分类；截图、UI XML、日志、HTML/CSV 报告。
- 缺陷跨运行聚合、重放；已修复问题再次出现转为待确认，误报状态保留人工管理。
- 本地 SQLite / 团队 PostgreSQL、数据库升级迁移、账号加密与项目角色。

## Windows 快速开始

准备 Python 3.11+（验收环境 3.13）、Android Platform Tools、Build Tools，以及开启 USB 调试的测试手机或模拟器。ADB 与 aapt2/aapt 通过 PATH、ANDROID_HOME 或 ANDROID_SDK_ROOT 发现；兼容父目录 android-tools 工具目录。

在仓库目录打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\Start-Local.ps1
```

打开 [本地工作台](http://127.0.0.1:8000/)。首次登录令牌保存在本机 `data/local-config.json`，可在本机查看：

```powershell
(Get-Content .\data\local-config.json -Raw | ConvertFrom-Json).admin_token
```

令牌不应提交 Git，也不应发送到聊天或截图。浏览器登录后使用 HttpOnly 会话和 CSRF 校验。

```powershell
.\Open-Workbench.ps1          # 已在线时打开；离线时启动正式本地模式
.\Status-Workbench.ps1 -Json  # 服务、进程和设备诊断
.\Stop-Workbench.ps1          # 校验进程身份后停止，保留数据与证据
```

- 正式启动不自动创建示例、不提交测试、不安装或清理应用。只有用户提交运行后 Worker 才执行任务。
- 新机器 Worker 标识默认采用主机名；`Start-Local.ps1 -WorkerId android-worker-01` 可指定并保存标识。已登记设备应继续使用原 Worker 标识。
- `-NoWorker` 仅启动 API；APK 解析工具仍应就绪。端口 8000 已被占用时停止启动，不终止其他程序。
- 需要模拟展示时显式使用 `Start-Demo.ps1`；正式本地模式拒绝创建模拟版本的新任务。

## 旧项目升级与备份

先停止 API 与所有 Worker；远程部署也应停止写入。确保没有仍在操作设备的旧进程。

```powershell
.\Stop-Workbench.ps1
$env:DATABASE_URL='sqlite:///./data/platform.sqlite3'
$env:STORAGE_DIR='./data'
.\.venv\Scripts\python.exe -m platform_app.migrate
.\Start-Local.ps1
```

迁移命令备份存储目录与 SQLite 一致性副本，默认位置为仓库父目录的 quality-lab-backups；随后验证旧结构并迁移到 Alembic `0002`。已有旧库的普通启动会停止并提示迁移，不静默改表。新库自动初始化。

- 旧运行、证据、加密凭据保留；旧运行的批次字段为空，仍可独立查看。
- 本地延续旧 `.demo-key` 加密密钥文件以保持凭据兼容；外部配置 ENCRYPTION_KEY 时应独立备份该值。
- PostgreSQL 升级前自行完成数据库转储、证据卷及密钥备份，再运行 `python -m platform_app.migrate --postgres-backup-confirmed`。
- 升级失败不启动平台；停止服务后恢复整个升级前数据库、证据及密钥。此版本不提供破坏性 downgrade。
- SQLite 历史库迁移不重建存有证据关联的 runs 表；新增 batch_id 在 SQLite 由应用校验，在 PostgreSQL 另有外键。

## 测试手机上已安装的真实应用

创建单次任务或批次时，可选择“使用已安装应用”。仍需先导入该应用的单 APK 以保存版本指纹；Worker 在手机端核对 SHA-256，相同才启动，跳过安装与下载，禁止 reset_app。指纹不符、应用缺失或拆分 APK 会受阻。

该模式保留应用数据，但正常测试动作仍可能新增业务记录；用例之间会重启目标应用。勿对个人数据执行破坏性步骤。

已完成 [小米计算器真实验收：8/8 通过](docs/CALCULATOR_ACCEPTANCE.md)，并附 [真机实录](video/README.md)、[可核验对话片段](prompt/CONVERSATION_TRANSCRIPT.md) 和 [参考项目对照](docs/REFERENCE_ALIGNMENT.md)。

## 使用流程

1. **创建项目并上传 APK**：不接受 AAB 或拆分 APK；单文件最大 512 MiB。
2. **定义要求与用例**：选择业务要求，填写操作步骤，末步必须是 `assert_exists`、`assert_absent` 或 `assert_text`。
3. **组织套件**：加入用例并调整顺序；用例前置条件应独立准备。
4. **创建批次**：选择套件、版本、设备和环境，按需选择账号及数据重置。
5. **复核结果**：运行完成仅表示任务结束，不代表全部业务通过；通过率分母包括全部选定用例及探索项。
6. **版本对比**：选择基线与新批次；查看结论及条件变化。
7. **重跑与缺陷回归**：选择失败项重新执行，或从 Bug 页面在指定版本重放。

### 用例规则

- 动作：click、input、back、home、launch、restart、rotate、wait、assert_exists、assert_absent、assert_text。
- 定位：resource_id、text、description、class_name；多字段共同匹配。无唯一标识时可加 instance（0–99，从 0 开始的匹配序号）；必须同时提供至少一个定位字段，页面结构变化后需重新核对。
- `restart` 仅停止并重新启动当前任务指定的应用，先检查设备就绪；不安装、不清除应用数据。可用于验证保存后的持久化。
- 密码等数据通过 `${password}`、`${username}` 引用账号绑定，不写入普通步骤或报告。
- 默认上下文为 `app`；系统权限面板需显式指定 `permission_dialog`。首期适配 Android/Google 标准权限包。
- `reset_app` 在安装后仅清理目标应用一次；用例之间重启应用但保留数据。
- 高级 JSON 输入格式是 `{"steps":[...],"preconditions":[...]}`。无效 JSON 阻止模式切换并保留输入；页面关闭或刷新后草稿不保留。
- 版本冲突时草稿保留，但不自动合并：复制需要的内容，关闭、刷新并重新编辑。

### 结果与对比规则

业务断言失败及明确目标崩溃为产品异常；设备故障、前置受阻、不适用及证据不全单独分类。Android 16 前台识别读取明确焦点窗口，不将后台任务列表末项当作前台；焦点不明确时省略 UI 证据。

同一设备序列号及用例 ID 才直接匹配。更换设备表现为新增/缺失项；同序列号设备属性、用例/要求版本、账号绑定 ID、环境或配置变化标为条件变化。只有条件相同且两边均有 passed/product_error 结论时才判定功能退化或恢复。不同包名、模拟/真实来源不混同比较。

失败重跑默认包含 product_error、execution_error、blocked、suspected 及未完成项，排除 passed 和 not_applicable；需等待源批次终态。新批次保存来源，使用原用例、原版本、原配置和原凭据快照，不自动重试设备操作。

## API 与开发

运行后访问 [OpenAPI 文档](http://127.0.0.1:8000/docs)。原 `/api/projects/{id}/runs` 保持数组返回结构。

| 接口 | 行为 |
|---|---|
| GET/POST `/api/projects/{id}/suites` | 列出/创建套件 |
| PUT `/api/suites/{id}` | 修改或归档；必填 expected_revision |
| POST `/api/suites/{id}/copy` | 复制为未归档的新套件 |
| GET/POST `/api/projects/{id}/run-batches` | 列出/创建批次 |
| GET `/api/run-batches/{id}` | 运行、结果、证据、Bug 与统计 |
| GET `/api/run-batches/{id}/compare/{other}` | 基线到新批次的逐项对比 |
| POST `/api/run-batches/{id}/retry` | 全部默认失败项或显式 selections 重跑 |
| GET `/api/run-batches/{id}/report.html`、`report.csv` | 汇总导出 |

创建批次的 body 为 `{name, suite_id, execution}`；execution 沿用运行配置，但不提交 case_ids，服务端从套件读取。重跑可传 `{name, selections:[{run_id,case_keys:["8","9"]}]}`，省略 selections 表示默认失败集合。

**兼容变化**：要求与用例 PUT 新增必填 `expected_revision`；缺少时返回 422，冲突返回 409。所有前端编辑入口已同步升级。历史单次运行、旧报告及 Worker 协议保留。

批次 HTML 是汇总与取证索引，证据链接需登录；离线留存请另存各运行的完整 HTML 报告，单运行内嵌截图上限 20 MiB。CSV 对公式前缀做转义。

```text
platform_app/   API、模型、批次服务、执行引擎、设备适配、Worker、前端
migrations/     冻结旧结构与版本迁移
fixtures/       已知缺陷/修复 Android 样例源码
scripts/        样例准备与验收辅助脚本
tests/          单元、接口、迁移、并发及前端逻辑测试
docs/           验收记录与历史说明
```

```powershell
python -m pytest -q
node --check platform_app/static/app.js
node --check platform_app/static/editor.js
node --check platform_app/static/batches.js
node --test tests/*.cjs
```

PostgreSQL 测试需 `TEST_POSTGRES_URL`，在随机隔离 schema 中执行，结束后清理该 schema。GitHub Actions 配置 PostgreSQL 16 服务，不连接本机设备或真实数据库。

## 团队部署与边界

复制 `.env.example` 为 `.env`，设置不同的管理员/Worker 长令牌、数据库密码与固定 Fernet 密钥，再运行 `docker compose up --build -d`。API 镜像包含迁移代码及 APK 解析器；连接手机的主机原生运行 `python -m platform_app.worker`。团队入口置于 TLS 反向代理后，开启 COOKIE_SECURE，不暴露 ADB。

单 Worker 按序执行；同设备租约失效后隔离。新 Worker 标识不自动接管旧设备。首期不含用户令牌轮换、SSO、不受信任节点隔离、录制编辑器、性能/弱网专项、存储配额和保留期清理。工作台概览仍展示最近 300 条基础资产记录，适用于当前小团队规模。

禁止操作文本只是测试范围约束，不是业务副作用的强隔离。使用专用测试账号及环境；截图自绘区域仍需人工检查。

## 发布

已发布至私有仓库 [xinigamu/quality-lab](https://github.com/xinigamu/quality-lab)。仅发布源码、测试、样例工程、迁移和文档；数据、APK、凭据、密钥、设备日志及原始截图留在忽略目录；用户要求的已审查测试视频单独纳入 video/。暂未添加开源条款。

[首次 CI 已通过](https://github.com/xinigamu/quality-lab/actions/runs/36564548195)：Python 59 项、JavaScript 13 项；样例修复版真机 4 项通过。

最新实际验收结果见 [本轮验收记录](docs/VALIDATION_2026-09-29.md)。2026-09-04 的记录为历史结果，不能代表本轮验收。

## 网页闭环验收（2026-09-29）

已从真实工作台网页完成新建加法用例、双模式编辑校验、套件排序、真机执行、证据预览、取消后重跑、批次对比及报告导出。首次执行与重跑各 2/2 通过；取消记录独立保留，不记作产品缺陷。

详见 [网页验收记录](docs/WEB_WORKFLOW_ACCEPTANCE.md) 和 [网页 + 手机操作节点视频](video/web-workflow-calculator-20260929.mp4)。视频是带原时间戳的采样剪辑，不是连续桌面录屏。

## 第二个真实应用：mDays 倒数日（2026-09-29）

mDays 1.3.0 真机六项检查覆盖首页、分类入口、日历、今日事项新增、重命名及删除。首轮 5 项通过、1 项因启动广告等待超时记为疑似；该项原快照单次重跑通过，原始结果独立保留。未重装或清数据，临时事项已清理，首页可见文本与测试前一致。

详见 [mDays 验收记录与未覆盖范围](docs/MDAYS_ACCEPTANCE.md)、[首轮视频](video/mdays-20260929.mp4) 和 [重跑视频](video/mdays-retry-20260929.mp4)。这是经脱敏的真机低帧率采样与实际结果面板，不是网页录屏；尚未验证未来/过去日期天数算法及提醒等全部功能。
