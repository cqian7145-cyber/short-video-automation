# V1.1 测试报告

被测应用和 CI 提交为 `29c07c332f21d303558f220740b0dcec32a4139a`。用户电脑上的 Windows 执行器仍无法启动，因此本报告区分 GitHub 托管 Windows 和用户本机。[完整 CI 日志](https://github.com/cqian7145-cyber/short-video-automation/actions/runs/49869019687)

| 验收项 | 结果 | 证据 |
| --- | --- | --- |
| Linux 前端生产构建 | 通过 | Vite 构建日志 |
| 前端 Vitest | 4 通过 | Linux verify |
| Linux Pytest | 16 通过 | 含真实 FFmpeg/FFprobe 的静音 MP4 探测 |
| Playwright | 1 通过 | 镜头修改持久化、模拟任务、选片、时间线与 MP4 |
| Windows PowerShell 5.1 | 启动成功 | 3.14 环境备份并切到 3.12，导入检查、8010 API 与首页、状态检查、PID 清理 |
| Windows Pytest | 16 通过，未跳过媒体测试 | Windows startup |
| 用户本机 Windows、真实 gflow CLI、真实扣费 | 未验收 | 本机执行器不可用，测试没有提交任何付费任务 |

## 回归覆盖

- 相同预检票据并发确认，只启动一次 Fake CLI。
- CLI 返回金额后退出失败，保存 Media ID 和金额线索，保留上限；人工登记账单后按实际值计入预算。
- 只读状态查询不自动结算。缺少明确 Profile、必要帮助标记或合法 Media ID 时不调用核对命令。
- 有完成凭证的本地素材可恢复；不存在的原镜头不能生成悬空素材引用。
- Worker 线程失效时健康状态为失败，阻止新的后台提交。
- v1 到 v2 保持历史项目与任务 ID、保留未知费用上限；跨进程 Flow 锁、有界超时和异常响应均有用例。
- Windows 与 Linux 分别从锁定依赖安装。未在用户电脑上重新构建或写入数据库。
