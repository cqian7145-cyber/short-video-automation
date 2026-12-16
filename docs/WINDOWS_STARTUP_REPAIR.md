# Windows 启动修复与验收

用户提供的日志显示 Vite 已构建成功，旧 `.venv` 使用 Python 3.14，后端在导入 Pydantic 时抛出 `_eval_type() got an unexpected keyword argument 'prefer_fwd_module'`。旧启动脚本使用 `py -3`，也没有校验已存在虚拟环境的 Python 版本。

## 修复范围

| 文件 | 改动 |
| --- | --- |
| .python-version、requirements.txt | 固定支持 Python 3.12；明确 Pydantic 版本下限 |
| start.ps1 | 以 uv 创建和验证项目虚拟环境，保留旧环境，先检查导入，复用现有 dist |
| stop.ps1、scripts/studio-process.ps1 | 用进程启动时间验证 PID 归属，清理启动失败的进程树，回收无效记录 |
| studio/preflight.py、studio/api.py | 单独核验 Python、FastAPI、Pydantic 和 Studio 导入；健康检查返回实例标识和实际服务进程号，启动脚本验证响应归属 |
| scripts/doctor.ps1、README.md、.gitignore | 可见的版本诊断、启动说明、排除备份目录和互斥文件 |
| .github/workflows/ci.yml | Windows 端从旧 3.14 虚拟环境迁移的启动验收，验证 API、前端和 PID 清理 |

## 验收状态

| 项目 | 结果 |
| --- | --- |
| 用户电脑的 Vite 生产构建 | 用户日志确认成功 |
| 用户电脑的 Python 3.14 与 Pydantic 错误 | 用户提供了版本和错误信息 |
| 本次修改的发布验证 | GitHub 提交可核对 |
| 用户电脑上的 uv 安装、重建、启动与导入 | 等待 Windows 工作区执行器恢复后运行 |
| 托管 Windows 与 Linux | 启动、两个平台的 Pytest、Vitest 和浏览器用例通过。详见 [测试报告](TEST_REPORT.md) |
| 真实 Flow 登录、余额、模型、单镜头生成 | 待验收。Windows CI 关闭 Flow |

更完整的功能验收依赖本地 FFmpeg、FFprobe 和实际的 gflow-cli 版本。付费生成必须由用户在工作台审核确认。

## 对照建设规格

| 环节 | 仓库现状 |
| --- | --- |
| 项目、视觉规范、分镜、画布 | 基础功能与本地持久化已实现，待桌面实测 |
| 资产、选片、时间线、导出 | 核心路径已实现，待 Mock 到 MP4 验收 |
| 单镜头 Flow 与费用保护 | 只读诊断、确认、预算及核对状态已有实现，兼容性需本机验证 |
| Movie 批量、人物实体、自动费用核对 | 当前未交付 |
| Phase 8 增强功能 | 保留在后续计划 |
