# 映序 · AI Film Studio

本地运行的影视工作台。项目以《临江仙·晏几道》四镜头为示例，可以在导演台建立创作依赖，在分镜表编辑镜头，再进行关键帧审核、模拟生成、选片和成片导出。

## Windows 启动

使用 PowerShell 打开仓库根目录。准备 PATH 中的 `uv`，启动脚本会用它安装 Python 3.12 并创建项目自己的 `.venv`。已有 `dist/index.html` 时直接复用。首次构建前端或显式重新构建时需要 Node.js 22.12+。模拟生成和导出需要带 libx264 的 FFmpeg 与 FFprobe。需要烧录字幕时还需 FFmpeg 的 subtitles 滤镜。

```powershell
.\doctor.ps1
.\start.ps1
```

打开 [本地工作台](http://127.0.0.1:8000)。启动脚本会核验 `.venv` 的 Python 小版本。如果之前由 `py -3` 创建了 Python 3.14 环境，脚本会将旧环境改名保留，再用 uv 创建 Python 3.12 环境。安装目标明确指向项目的 `.venv\Scripts\python.exe`。当前激活的 Conda 环境可以保持原样。

| 操作 | 命令 |
| --- | --- |
| 使用当前依赖和前端产物快速启动 | `.\start.ps1 -SkipInstall` |
| 强制重建项目虚拟环境，复用现有前端 | `.\start.ps1 -RebuildVenv` |
| 前端源码变更后重建 | `.\start.ps1 -BuildFrontend` |
| 启动但不打开浏览器 | `.\start.ps1 -NoBrowser` |
| 指定端口 | `.\start.ps1 -Port 8010` |
| 查看进程、端口、后台心跳与队列 | `.\status.ps1` |
| 停止 | `.\stop.ps1` |

后端导入或启动失败时，终端会显示报错。若需回看后台进程日志，运行 `Get-Content .\studio.err.log -Encoding UTF8 -Tail 60`。默认端口为 8000。若已被其他程序占用，可用 `-Port 8010` 启动，访问 [8010 上的工作台](http://127.0.0.1:8010)。停止当前工作台仍用 `.\stop.ps1`。启动脚本会在读到自己启动的进程返回的健康检查后才宣布就绪。

项目数据库、用户素材与导出默认保存在 `~/FilmStudio/workspace`。通过 .env 的 STUDIO_ROOT 自定义。升级虚拟环境会保留这些数据。备份前关闭服务，并复制整个素材目录与数据库。

## 第一次制作

1. 打开《临江仙·晏几道》，在导演台选择 S001。
2. 编辑视觉规范、分镜或参考图。上传图片后可将其设为首帧。
3. 点击「模拟生成 · 0 积分」。任务生成可播放的占位镜头。
4. 在底部任务列表进入结果。可继续生成另一个版本，比较、评分后点击「选用并加入时间线」。
5. 在剪辑页调整入点、出点和顺序。需要时导入字幕或添加声音。
6. 在交付页选择「静音」并导出。完成后可下载 MP4、封面和导出清单。

可在影片项目页下载视觉规范、Agent 交接文件和项目 JSON，或审核并导入 Agent 提议的分镜修改。

## 接入本机已有 Flow CLI

1. 将 .env.example 复制为 .env。若识别不到命令，按实际情况填写 GFLOW_BIN。支持从 PATH、用户工具目录和 `D:/AI-Tools/gflow-cli` 常见可执行位置查找。仅有源码时，需提供已经安装的可执行文件路径。
2. 先在「设置」运行只读检测。检查身份、余额、模型、模式和版本。账户或主机的实际能力以本机检查与 Flow 返回为准。
3. 若检测满足，再在 .env 设置 ALLOW_FLOW=1 并重启。填写你已有的 Flow Project ID、总预算和单次积分上限。图生视频须先批准首尾帧。
4. 选择镜头后预检，再在弹窗核对模型、提示词、积分上限和素材，确认提交单镜头。图片使用单独的图片额度。
5. 状态为 needs_reconcile 时，在 Flow 中核对素材和账单，再在队列中登记实际扣费。有 Media ID 且本机 CLI 支持时，可先发起只读媒体核对。若工作台已经保存 CLI 成功凭证，且任务专用目录存在可识别的视频或图片，可以点击「恢复本地素材」。该操作只重新登记本地文件。远程文件可手动下载后导入。

## 开发验证

```powershell
npm.cmd ci
npm.cmd run build
npm.cmd test
.\.venv\Scripts\python.exe -m pytest -q
npx.cmd playwright install chromium
$env:STUDIO_PYTHON = '.venv/Scripts/python.exe'
npm.cmd run e2e
```

端到端测试启动独立临时工作区并关闭 Flow，默认监听 8011，可设置 STUDIO_E2E_PORT。没有 FFmpeg 时，后端 MP4 测试会明确跳过。

依赖按 `package-lock.json` 和 `requirements.lock` 安装。需要更新依赖时，从 `package.json` 和 `requirements.txt` 重新解析锁文件，再运行两平台测试。

## 当前边界

单人 Windows 本地工作台，前端和 API 共享同一个回环端口，默认为 8000。V1 用 React JSX、FastAPI、SQLite 和 FFmpeg。批量 Movie Manifest 执行、人物实体、4K、远程部署及自动视觉评分留待后续。真实 CLI 对接与 Windows 启动尚待在实际机器验收，详见 docs/ENVIRONMENT_REPORT.md。

## 审计与验收

[代码审计](docs/CODE_AUDIT.md) · [规格对照](docs/REQUIREMENTS_TRACEABILITY.md) · [测试报告](docs/TEST_REPORT.md) · [数据库迁移](docs/DATA_MIGRATION.md) · [已知边界](docs/KNOWN_LIMITATIONS.md)
