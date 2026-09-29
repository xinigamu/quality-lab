# 参考项目对照

2026-09-29 读取了 [jinglingsun/android-testing-platform](https://github.com/jinglingsun/android-testing-platform/tree/main) 的 README、SPEC、依赖及目录树；当时树 SHA 为 `3b7a2c9755ef6ba9a24367601d0eadd0f6877511`。

| 参考项目 | Quality Lab 对应 |
|---|---|
| FastAPI + Jinja2 + SQLite + uiautomator2 | 同类技术分层；另有 SQLAlchemy、独立 Worker 与 PostgreSQL |
| `source_code/platform_code/device.py` | `platform_app/device.py` 设备适配 |
| runner / actions / properties | engine / schemas 与声明式用例；末步明确断言 |
| state / algorithms | exploration 状态识别、random / DFS / BFS |
| reports / replay / false_positives | 事件证据、HTML/CSV、缺陷重放、误报人工状态 |
| `video/` | 检查后的真实计算器实录 |
| `prompt/CONVERSATION_TRANSCRIPT.md` | 当前可核验的需求片段及实施纪要；完整导出待补 |

保留当前项目目录，不为模仿目录名整体搬迁源码。该项目是独立实现，未声称完全复刻参考项目。重要差异：

- 不开放网页提交任意 Python 性质/算法插件；当前采用受限动作和声明式断言。
- 不默认每条用例清空应用数据、清空设备 logcat或自动允许所有权限；以任务配置与明确上下文为准。
- 新增项目角色、加密凭据、不可变批次、套件、版本冲突及迁移。
- 完整算法插件教学、性质概率调度及逐条随机探索事件的完整复刻不属于本轮新增承诺。

真实应用验收与原自建样例分开呈现；支持连接真机不等于已经验证任意应用的全部业务。
