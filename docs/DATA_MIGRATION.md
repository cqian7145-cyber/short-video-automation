# 数据迁移

本次将 SQLite 的 `user_version` 从 1 提升到 2，先获取工作区锁，再在写事务中创建 `credit_ledger` 并回填旧的 Flow 视频任务。不会重写现有项目、镜头、素材路径和时间线，旧任务 ID 不变。

| 旧任务状态 | 账本处理 |
| --- | --- |
| queued、checking | 保留原确认上限作为预留 |
| running、stopping、needs_reconcile、accounted、succeeded | 保留上限，材料待核对。CLI 载明的金额仍为线索 |
| failed、cancelled、cleared | 沿用原有释放行为，不推定真实扣费 |
| 人工登记并确认账单 | 以核对后的金额占用预算，另存依据和结算时间 |

升级前请关闭工作台，再备份整个 STUDIO_ROOT。请使用同一份素材、数据库和日志目录备份核对历史。如果必须回滚到只支持 v1 的版本，应恢复升级前的完整工作区备份。新版程序不会静默降级或使用比其支持的版本更新的数据库。
