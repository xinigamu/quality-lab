# 历史使用说明（2026-09-04）

本文件仅保留升级前说明，当前行为以根目录 README 为准。

# Quality Lab · 安卓软件测试平台

面向团队内部的测试工作台：**APK → 测试要求与用例 → 设备执行 → 异常证据 → Bug 复现与版本回归**。

本项目在空工作区独立实现，参考 [android-testing-platform](https://github.com/jinglingsun/android-testing-platform) 的执行分层与探索/断言/取证思路；没有复制其源码。代码不是对上游仓库的原地补丁，也不导入上游 SQLite 历史数据。

## 已交付

- 中文 Jinja2 工作台：质量概览、版本、要求与用例、设备、任务、Bug、测试账号。
- APK 上传与 `aapt2/aapt` 元数据解析，SHA-256 校验，版本不可覆盖。
- 七类标准要求模板；业务用例支持前置条件、步骤、明确断言、安卓版本约束。
- PostgreSQL 持久化队列、独立 HTTP Worker、设备互斥租约、心跳、中断隔离与取消。
- ADB + uiautomator2 真机适配；random / DFS / BFS 图探索；禁止操作过滤。
- 通过、产品异常、执行异常、受阻、不适用、疑似问题独立分类。
- 截图、UI XML、日志、动作时间线，HTML 离线报告、CSV 导出。
- 跨版本缺陷聚合、每次出现记录、指定版本重放、人工确认/误报/修复状态。
- 用户级 API 令牌、项目 viewer/editor 角色、Cookie 会话 + CSRF、Fernet 凭据存储、输入截图遮挡、审计记录。
- 明确标注的模拟设备与故障样例；真实 Android 故障/修复样例工程。

**交付阶段：首期核心闭环 + 团队调度基础。** 性能基线、弱网、视觉检查、AI 用例生成、大规模设备云留作后续扩展。当前用例编辑使用有类型校验的 JSON 步骤，不是录制式编辑器。

## 1. Windows 本地演示（无需手机）

要求 Python 3.11+，本次开发验收使用 Python 3.13。演示仅监听本机回环地址。

```powershell
cd D:\somework\android-testing-platform
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\Start-Demo.ps1
```

启动器创建并持久化随机的管理员和 Worker 令牌，后台启动 API 与模拟 Worker，载入示例并提交一次测试。访问 [本地工作台](http://127.0.0.1:8000)。

首次登录令牌查看方式：

```powershell
(Get-Content .\data\demo-config.json -Raw | ConvertFrom-Json).admin_token
```

启动器也识别父目录的 `.venv`，适用于本次工作区已有环境。后台进程通过 `Start-Process -WindowStyle Hidden` 启动。

```powershell
.\Stop-Demo.ps1
```

停止脚本校验进程 ID 与启动时间；保留全部数据及证据。如果强制停止时正在运行任务，其租约到期后标记中断；重新启动后在设备中心确认旧 Worker 已停止，再解除隔离。

### 模拟数据说明

- `1.0-buggy`：首页通过；保存断言失败；详情崩溃；登录前置条件受阻；模拟断连为执行异常。
- `2.0-fixed`：前三项通过；登录前置条件与断连仍属于模拟分类验收场景。
- **模拟版本没有实际 APK，不得与真实设备混用。** 工作台、截图和报告均标注模拟来源。

## 2. 团队部署（PostgreSQL）

团队模式要求 PostgreSQL、稳定的加密密钥、不同的管理员/Worker 长令牌。SQLite 仅限 `DEMO_MODE=1` 的本地演示和自动化验收。

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# 编辑 .env：填入 POSTGRES_PASSWORD、ADMIN_TOKEN、WORKER_TOKEN、ENCRYPTION_KEY。
docker compose up --build -d
```

Compose 将数据库和 API 映射到本机地址。API 镜像包含 APK 元数据工具；证据与数据库使用不同的持久化卷。数据库密码写入连接串时需要 URL 编码特殊字符，初次部署可用十六进制随机密码。

也可只启动数据库，在 Windows 原生运行 API：

```powershell
docker compose up -d db
# 在当前 PowerShell 中设置 .env 所列环境变量，或使用 uvicorn --env-file .env。
python -m uvicorn platform_app.api:create_app --factory --env-file .env --host 127.0.0.1 --port 8000
```

原生 API 主机须将 Android SDK Build Tools 的 `aapt2` 或 `aapt` 加入 PATH。上传流程先验证 APK 容器和 Manifest，再解析包名/版本。AAB、拆分 APK 暂不在首期范围。

### 接入安卓设备

在连接设备的 Windows/Linux 主机安装 Python 依赖与 Android Platform Tools，开启测试设备 USB 调试：

```powershell
adb devices
$env:WORKER_TOKEN = '<与平台相同的 Worker 令牌>'
$env:PLATFORM_URL = 'http://127.0.0.1:8000'
$env:WORKER_ID = 'android-worker-01'
python -m platform_app.worker
```

Worker 自动注册在线设备、领取任务、校验 APK 哈希并执行。`--once` 只领取和处理一次，适合诊断。

单个 Worker 进程顺序处理其设备，多个 Worker 主机可并行处理各自设备；同一设备序列号只属于一个 Worker。数据库租约为 90 秒，运行中心跳每 3 秒续租；主机另持有每设备文件锁。

远程团队接入应在内网反向代理后配置 TLS，设置 `COOKIE_SECURE=1`，仅让代理访问 API；不要直接暴露 ADB。所有同机 Worker 必须使用相同 `WORKER_DATA_DIR`，以共享设备文件锁。设备隔离解除前必须停止旧执行进程，数据库租约不等于操作系统级终止 ADB。

## 3. 要求、用例和账号

新建要求时可选择安装启动、业务功能、输入校验、权限处理、生命周期、兼容性、稳定性模板。模板中的业务预期需根据待测应用补充。

用例必须以 `assert_exists`、`assert_absent` 或 `assert_text` 结束。示例：

```json
[
  {"action":"click", "selector":{"resource_id":"org.example.qualitylab:id/add"}},
  {"action":"input", "selector":{"resource_id":"org.example.qualitylab:id/input"}, "value":"Test note"},
  {"action":"click", "selector":{"resource_id":"org.example.qualitylab:id/save"}},
  {"action":"assert_exists", "selector":{"text":"Saved"}, "timeout":3}
]
```

账号绑定保存 `{"username":"...","password":"..."}`。用例用 `"value":"${password}"` 引用，提交任务时检查引用存在。凭据加密冻结在运行记录中，仅分配到该任务的有效 Worker 租约可读取。用户端运行快照中的输入值隐藏。

- `reset_app` 仅在安装后清除指定待测应用数据一次；每条用例重启应用但保留数据。需要业务初始数据时，用例应自行准备；不同用例应避免顺序依赖。
- 前置条件不满足 → `blocked`；安卓版本不适用 → `not_applicable`。
- 明确断言失败 → `product_error`；控件定位/导航受阻 → `blocked`；等待超时或证据不完整 → `suspected`。
- 安装环境或设备故障 → `execution_error`，不计为产品 Bug。初始化连接失败可能直接使运行 `failed`，未执行用例计入未完成项。
- Java 崩溃按目标进程名与本次日志观察窗口识别；ANR 仅在系统日志明确记录目标应用时认定。常规日志与独立 crash 缓冲区各采集最近 2000 行，按时间合并、去重并排除用例开始前的基线，减少系统日志洪峰导致的崩溃漏检。设备未开放 crash 缓冲区时使用常规日志；有限窗口仍可能丢失较早证据，当前不含持续流式日志与 native tombstone 解析。
- 探索通过只表示预算内未观察到运行异常，不代表业务正确或完整覆盖。

禁止操作根据选择器/控件文本和 ID 片段过滤。它是测试范围约束，不是强隔离机制；仅对测试账号和测试环境运行有业务副作用的应用。

## 4. API 与集成

[本地 OpenAPI 文档](http://127.0.0.1:8000/docs)。用户 API 使用 `Authorization: Bearer <用户令牌>`，浏览器使用 HttpOnly 会话及 CSRF 请求头。

| 接口 | 用途 |
|---|---|
| `POST /api/projects` | 管理员创建项目 |
| `POST /api/users` | 管理员创建普通用户，令牌只返回一次 |
| `PUT /api/projects/{id}/members` | 分配 viewer/editor 角色 |
| `POST /api/projects/{id}/versions` | multipart APK 上传 |
| `GET /api/requirement-templates` | 标准要求模板 |
| `GET /api/system/status` | 登录后检查数据库、APK 解析器与设备心跳统计 |
| `POST /api/projects/{id}/requirements` | 新建要求 |
| `POST /api/projects/{id}/cases` | 新建自动化用例 |
| `PUT /api/cases/{id}` | 修改用例并提升版本号 |
| `POST /api/projects/{id}/credentials` | 加密存储账号绑定 |
| `POST /api/projects/{id}/runs` | 创建设备矩阵运行 |
| `GET /api/runs/{id}` | 状态、逐项结果、时间线、证据和统计 |
| `POST /api/runs/{id}/cancel` | 取消等待任务 / 通知 Worker 停止 |
| `PATCH /api/bugs/{id}` | 人工确认、误报或修复记录 |
| `POST /api/bugs/{id}/replay` | 指定 occurrence_id / version_id 重放与回归 |
| `GET /api/runs/{id}/report.html` | HTML 报告，截图内嵌上限 20 MiB |
| `GET /api/runs/{id}/report.csv` | 逐项 CSV，公式注入转义 |
| `GET /api/artifacts/{id}` | 校验项目访问权后读取证据 |

Worker 使用独立令牌，调用 `/api/worker/register`、`claim` 及 `/api/worker/runs/{id}/heartbeat|events|artifacts|results|finish`。运行接口额外要求 `X-Lease-Token`。事件序号和用例结果具有幂等约束，过期租约的写入返回 409。

CI 可使用项目 editor 用户提交运行并轮询到终态；质量门禁应读取逐项 `results`，不要仅看运行 `completed`。

### 缺陷与回归语义

同项目、同包名、同异常指纹或断言规则聚合为一个 Bug。每次出现保留独立 occurrence 与运行证据。严重度为初始建议值，团队可人工调整。误报标记不删除证据，也不隐藏原始结果。

重放固定用例使用原用例快照；探索错误使用记录的动作序列。结果为 `reproduced` / `not_reproduced` / `blocked`。新版本单次未复现不自动标记修复；设备或后端数据状态变化可能影响复现。

## 5. 验收与工程结构

```powershell
python -m pytest -q
node --check platform_app/static/app.js
node --test tests/test_transport.cjs
# 可选：使用独立测试数据库检查 PostgreSQL 并发领取与端到端取证。
$env:TEST_POSTGRES_URL = 'postgresql+psycopg://quality:password@127.0.0.1:5432/quality_test'
python -m pytest -q tests/test_postgres.py
```

PostgreSQL 测试创建随机隔离 schema，结束后清理该 schema。GitHub Actions 已配置 PostgreSQL 16 服务执行这项验收。真实设备样例见 [Android 验收工程](fixtures/android/README.md)。

```text
platform_app/
  api.py, schemas.py          API、访问控制与输入校验
  models.py, services.py      数据、任务调度、Bug 聚合与回归
  worker.py                  独立执行进程与心跳
  device.py, engine.py        真机适配、业务断言、证据与分类
  exploration.py             可扩展的 random / DFS / BFS 图策略
  templates/, static/        中文工作台和离线报告
tests/                       模拟端到端、并发、隔离、脱敏、报告测试
fixtures/android/            真机用缺陷/修复 APK 源工程
```

### 部署与维护边界

- 初版 schema 自动创建，面向新数据库；现有上游 SQLite 数据迁移及后续 schema 升级脚本未纳入本版。
- 保存并备份 PostgreSQL、证据卷和 `ENCRYPTION_KEY`。丢失密钥会使已保存的账号及历史重放凭据失效。
- 初始管理员令牌来自环境配置；更新后需重启 API。当前用户管理仅提供创建及角色分配接口，令牌轮换、SSO、会话管理页留作团队上线前加固项。
- 当前按全局受信任 Worker 令牌接入节点；多租户/不受信任节点环境需要每节点身份、项目设备配额和更细的证据权限。
- 截图遮挡基于 UI XML 中的密码/输入控件及命中的敏感文本。自绘 UI 或图像内的敏感信息仍需人工复核。
- 一次 APK 上传上限 512 MiB、证据文件 12 MiB；未实现保留期清理、存储配额和持续流式录像。运维应监控磁盘占用与 Worker 健康。
- 当前工作台列表展示最近 300 条记录；大型历史检索与趋势图尚待后续扩展。

以上边界在 `docs/VALIDATION.md` 中与已实际执行的验收结果分别列出。

## 6. 工作台恢复与真机执行预检

本机启动与只读诊断：

```powershell
& "D:\somework\android-testing-platform\Open-Workbench.ps1"
& "D:\somework\android-testing-platform\Status-Workbench.ps1" -Json
```

`Open-Workbench.ps1` 在 API 已在线时只打开页面；API 离线时启动本地演示服务及真实 Worker。它不是开机自启服务，也不自动修复单独退出的 Worker。停止脚本按 PID、启动时间和命令验证本平台进程及其 Python 子进程，保留数据库和证据。

已加载的工作台每 5 秒检查连接：断线提示保留当前页面和未提交表单，恢复后继续读取状态。写请求发生网络中断时不自动重发，先核对记录再手工提交，避免重复创建任务。草稿仅保存在当前页面内存中，刷新或关闭页面仍会丢失。浏览器首次打开时若后端尚未启动，应先运行上述打开脚本。

- 设备列表区分离线、心跳过期、占用、租约过期与隔离；在线只代表 Worker/ADB 心跳，不代表手机已解锁。
- 安装与清理数据前检查屏幕和锁屏，明确锁屏时记为 `blocked`，不自动解锁或截取锁屏。
- 点击、输入、旋转与选择器断言检查当前应用；离开步骤范围时记为受阻，而非断言 Bug。目标应用的明确崩溃证据优先判为产品异常。
- 步骤 `context` 默认 `app`。确需操作系统权限面板时显式填写 `"context":"permission_dialog"`，仅额外接受标准 Android/Google permissioncontroller 包；其他厂商面板需单独适配。
- 前台不在步骤范围时省略 UI 树和截图，保留日志与原因；截图前再次核对前台以减少切换竞态，但这不是原子隔离机制。
