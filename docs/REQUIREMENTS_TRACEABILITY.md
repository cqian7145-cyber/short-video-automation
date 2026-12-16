# 规格书验收对照

| 规格条款 | 本次状态 | 实施或验证位置 |
| --- | --- | --- |
| §1.3、§14 Phase 0、§17.4 Windows 可启动 | CI 验收方案覆盖旧 3.14 环境、自定义端口、API、首页、停止与保留前端产物；用户本机待核验 | start.ps1、status.ps1、CI windows-startup |
| §3、§4 视觉规范、镜头、素材与依赖图 | 基础流程已实现。领域实体、业务边类型和失效传播仍不完整 | studio/schema.py、web/Graph.jsx、web/Panels.jsx |
| §5.2–§5.6 CLI 版本及能力 | 有帮助和 JSON 探测。预检票据固定探测摘要；真实本机版本、账户能力和参数组合待验证 | studio/flow.py、docs/GFLOW_INTEGRATION.md |
| §5.7 人工确认与积分上限 | 预检、确认、单任务领取、费用未知类别和预算账本均有实现；Fake CLI 验证同一票据只运行一次和保留上限 | studio/api.py、studio/db.py、tests/test_reliability.py |
| §10、§11 任务队列与中断恢复 | 状态转换、心跳、重启分类、只读状态查询和部分本地附件恢复。远程提交途中未返回的凭证和自动下载仍缺失 | studio/worker.py、studio/processes.py、status.ps1 |
| §6、§15 时间线、模拟与导出 | 现有硬切、基础叠化、音轨和字幕仍保留。自动化主要覆盖静音 MP4 闭环 | studio/media.py、tests/browser.spec.js |
| §5.4、§5.5、§14 Phase 7 批量和人物一致性 | 未完成。CLI 能力显示不代表能执行 | docs/KNOWN_LIMITATIONS.md |
| §12 Agent 协作 | 基础上下文导出和镜头 JSON 导入。缺少后端 Patch 差异审核与回滚 | web/model.js、web/Panels.jsx |
| §17.4 真实首镜头 | 未验收。需要实际本机 gflow-cli、账户和用户确认 | docs/GFLOW_INTEGRATION.md |

测试的实际结论和运行编号见 [TEST_REPORT.md](TEST_REPORT.md)。
