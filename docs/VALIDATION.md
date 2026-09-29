# 本次交付验收记录

日期：2026-09-04。环境：Windows / Python 3.13.2。项目位于 `D:\somework\android-testing-platform`。

## 自动化验收

实际运行：

```text
python -m pytest -q -p no:cacheprovider --basetemp .test-tmp3 --junitxml=test-results.xml
25 passed, 1 skipped, 2 warnings in 5.68s

node --check platform_app/static/app.js
退出码 0

python -m compileall -q platform_app scripts
退出码 0
```

通过项涵盖：
- 模拟设备的完整执行、截图/UI 树/日志上传、错误分类与报告。
- 原版本复现成功、修复版未复现、Bug 保持人工确认状态。
- 同设备并发领取只有一个成功者；旧租约更新被拒绝。
- Worker 到期任务中断、设备隔离、既有证据保留。
- 排队取消、运行取消、缺少用例结果时拒绝“完成”。
- 运行快照冻结、账号密文保存、输入值与截图遮挡。
- 项目 viewer 访问与跨项目拒绝、Cookie CSRF、跨来源登录拒绝。
- 无效 APK、缺少断言、凭据绑定缺失等输入校验。
- exact 目标进程的 Java 崩溃 / ANR 识别，旧日志过滤。
- random / DFS / BFS 探索与记录动作回放。
- 事件与结果幂等、CSV 公式转义、HTML 转义。
- 缺少日志证据时不悄然算作通过；崩溃后缺少截图时仍以明确日志判定。
- 标准要求模板与页面/API 文档可用。

跳过项：`tests/test_postgres.py`，原因是本机没有 PostgreSQL 实例和 `TEST_POSTGRES_URL`。仓库已包含对应 CI 服务和集成测试，但本次未运行远端 CI。

两条警告来自 Starlette TestClient/httpx 与 AnyIO 的弃用提示，测试未报错。

## 独立进程与网页验收

通过 `Start-Demo.ps1 -NoBrowser` 实际启动 Uvicorn 和独立模拟 Worker，不是在 Web 请求内直接执行测试。

| 运行 | 触发方式 | 实际结果 | 证据数量 |
|---|---|---|---|
| RUN-1 / 1.0-buggy | 启动器提交 5 条用例 + DFS 探索 | 1 通过、3 产品异常记录、1 受阻、1 执行异常；聚合为 2 个 Bug | 15 条事件、45 个证据文件 |
| RUN-2 / 2.0-fixed | 在浏览器表单选择 3 条关键业务用例并提交 | 3/3 通过，运行 completed | 11 条事件、33 个证据文件 |
| RUN-3 / 2.0-fixed | 在 Bug 中心选择修复版重放 | 1/1 通过，回归 `not_reproduced` | 6 条事件、18 个证据文件 |

**这些均为显式模拟设备结果，非实际 APK / 真机测试结论。** RUN-1 的第三条产品异常来自探索再次命中同一崩溃，因此 3 条产品异常记录只聚合为 2 个不同 Bug。

浏览器实际检查了：
- 登录与工作台布局；项目和设备信息展示。
- 新建测试表单、设备选择、用例选择、提交排队。
- 修复版本结果、逐项断言、截图、日志和 UI 树入口。
- 标准要求模板选择后自动填入编号、目的、预期结果。
- Bug 出现记录、修复版回归提交与结果。

启动/停止脚本经过实际重启验证。修复了 PowerShell 反序列化 ISO 日期后导致进程启动时间匹配失效的问题；现在按 UTC ticks 验证，再停止本次记录的进程。

## 真机闭环补充验收（2026-09-04）

设备：Redmi K60 Ultra / 23078RKD5C / Android 16，ADB 与独立真实 Worker；数据库仍为本机 SQLite 演示部署，设备与 APK 不是模拟数据。

- ApiDemos：RUN 5 的首页与导航两条用例通过，9 个事件、27 个证据文件。配置期间 RUN 4 的前台切换误报已标记，历史记录保留。
- 构建：完整 Temurin JDK 17.0.20.1+1、Gradle 8.11.1、AGP 8.9.2、SDK/Build Tools 35。IDE 自带 JBR 21 缺少 jlink 的首次构建失败已排查；完整 JDK 下构建成功。
- APK：`D:\somework\apks\quality-lab\quality-lab-buggy.apk` 与 `quality-lab-fixed.apk`；版本分别为 1.0-buggy / 2.0-fixed，包名 org.example.qualitylab，均通过 apksigner v1/v2 校验，使用同一调试签名。
- 构建依赖来自 Google、Gradle、Eclipse Temurin 官方源，校验值固定在工具准备脚本；不修改全局 Java/PATH。

| 运行 | 内容 | 实际结果 |
|---|---|---|
| RUN 6 | 初次诊断 | 首页通过、保存断言失败；详情崩溃被下游断言记录，分类问题已排查，原始记录保留 |
| RUN 7 | 修正采集后的故障版正式检测 | 首页通过，保存为 assertion Bug 4，详情为 Java crash Bug 6 |
| RUN 8 / 9 | 故障版分别重放 Bug 6 / 4 | 均 reproduced，按原指纹聚合 |
| RUN 10 | 修复版全部用例 | 3/3 passed |
| RUN 11 / 12 | 修复版第一轮关联回归 | Bug 6 / 4 均 passed、not_reproduced |
| RUN 13 / 14 | 修复版第二轮关联回归 | Bug 6 / 4 均 passed、not_reproduced |

已核对失败时 UI 标题 My notes、目标进程 IllegalStateException 栈、修复后的 Details / Saved 页面，并读取样例自身 SharedPreferences，确认测试文本已保存。经本次验收审查，Bug 4、6 由 confirmed 更新为 fixed；不是基于单次未复现自动关闭。RUN 6 的下游断言重复条目 Bug 5 标注为误报并说明原因，不作为第三个独立产品缺陷。

本次还修复了平台的真机日志洪峰问题：常规 2000 行窗口可能挤掉刚发生的 crash，现增加独立 crash 缓冲区窗口，合并去重且排除每条用例开始前的旧日志。不开放该缓冲区的设备保留常规日志能力。

最终测试结果为 **29 passed, 1 skipped, 2 warnings in 10.74s**；Python 编译校验通过。新增测试覆盖日志洪峰、旧崩溃隔离、跨包过滤、重复缓冲去重、部分重复栈的指纹稳定性和缓冲不可用回退。PostgreSQL 仍未在本机运行。

最终报告：`D:\somework\android-testing-platform\data\reports\quality-lab\index.html`，包含逐运行 HTML/CSV、192 个已逐文件校验大小与 SHA-256 的离线证据文件、Bug 审计记录和构建哈希清单。共 8 次正式运行 + 1 次诊断，64 个事件；页面探索为 0，不宣称代码覆盖率。

构建及分阶段验收命令见 `fixtures/android/README.md`。验收脚本保存检查点，重复运行已完成阶段只校验已有记录；新一轮测试需先安排同包名版本降级策略。

## 工作台与执行稳定性补充（2026-09-04）

- 新增安装前亮屏/锁屏预检、步骤前台范围检查，以及外部页面 UI 证据省略。锁屏、前台切换、断言期间切换、目标崩溃优先级和设备故障分类均有模拟单元测试；本轮未新增真机用例运行，也未操作个人应用。
- 标准系统权限步骤使用显式 `context: permission_dialog`；默认仍限定目标应用。真实厂商权限面板交互尚待专项验收。
- `/api/system/status` 检查数据库、APK 解析器及设备/Worker 心跳。浏览器实际打开服务诊断，确认 SQLite、aapt2 和两台在线设备（其中一台为模拟设备）显示正常。
- 浏览器实际发现并修复新建用例模板中的 `password is not defined`；编辑器现正常显示字面量凭据引用，新增 Node 回归测试。
- 无活动任务时实际停止 API 与两个 Worker：已打开的用例弹窗显示断线提示，标题草稿保留。恢复服务后提示消失，同一草稿仍存在；取消草稿，未创建验收垃圾用例。
- `Open-Workbench.ps1`、`Status-Workbench.ps1` 与更新后的 `Stop-Demo.ps1` 已执行验证；服务恢复后 API 健康、两个 Worker 进程运行、设备空闲。启动脚本不是常驻进程监管或开机自启服务。
- 本轮完整结果：**44 passed, 1 skipped, 2 warnings in 7.87s**；Node **8 passed**；JavaScript 语法检查通过。跳过项为 PostgreSQL，警告为既有测试依赖弃用提示。
- 草稿仅在页面内存保留；刷新/关闭页面不保留。网络中断的写请求不自动重试，须先核对服务器记录。前台检查与截图间仍存在竞态，当前不宣称原子隔离。

## 尚待扩展验收

1. 更多厂商、安卓版本及多设备矩阵；当前仅完成这台 Android 16 真机的上述用例。
2. ANR、持续日志流、native tombstone、弱网和长时间稳定性场景；当前闭环只覆盖预置 Java 崩溃与保存断言。
3. PostgreSQL 实例上的并发领取、Bug 聚合与事务行为。
4. Docker API 镜像构建与团队反向代理部署。本机未安装 Docker。
5. 多主机、多设备持续运行、日志洪峰和证据存储容量测试。

## 后续能力（未纳入本次实现）

性能基线、弱网、视觉识别、AI 用例生成、录制式用例编辑、大规模设备云、SSO、密钥轮换界面、正式数据库升级迁移、证据保留期策略和历史趋势图。

交付状态为**可运行的首期 MVP + 团队基础调度 + 单台真机已知故障闭环验收**，不宣称整个三阶段路线或完整设备矩阵已经完成。
