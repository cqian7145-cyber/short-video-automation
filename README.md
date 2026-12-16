# 映序 · AI Film Studio

本地运行的影视工作台。项目以《临江仙·晏几道》四镜头为示例，可以在导演台建立创作依赖，在分镜表编辑镜头，再进行关键帧审核、模拟生成、选片和成片导出。

## Windows 启动

准备 Python 3.11+、Node.js 22.12+，以及 PATH 中的 FFmpeg 和 FFprobe。若 FFmpeg 放在其他位置，可通过 .env 配置其绝对路径。请使用带 libx264 的 FFmpeg 构建。如需烧录字幕，FFmpeg 还需提供 subtitles 滤镜。

```powershell
.\doctor.ps1
.\start.ps1
```

启动脚本首次安装项目依赖并构建界面，然后打开 [本地工作台](http://127.0.0.1:8000)。下次无需重装时可以用 `.\start.ps1 -SkipInstall`。关闭工作台服务使用 `.\stop.ps1`。启动失败时查看 studio.err.log。

项目数据库、用户素材与导出默认保存在 `~/FilmStudio/workspace`。通过 .env 的 STUDIO_ROOT 自定义。备份前关闭服务，并复制整个素材目录与数据库。不要把素材目录加入 Git。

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
5. 状态为 needs_reconcile 时，在 Flow 中核对素材和账单，然后在队列中选择解除锁定的方式。已生成结果也可手动下载后导入。

## 开发验证

```powershell
npm.cmd run build
npm.cmd test
.\.venv\Scripts\python.exe -m pytest -q
npx.cmd playwright install chromium
$env:STUDIO_PYTHON = '.venv/Scripts/python.exe'
npm.cmd run e2e
```

端到端测试启动独立临时工作区并关闭 Flow。先停止常驻工作台以释放 8000 端口。没有 FFmpeg 时，后端 MP4 测试会明确跳过。

## 当前边界

单人 Windows 本地工作台，统一从 127.0.0.1:8000 提供前端和 API。V1 用 React JSX、FastAPI、SQLite 和 FFmpeg。批量 Movie Manifest 执行、人物实体、4K、远程部署及自动视觉评分留待后续。真实 CLI 对接与 Windows 启动尚待在实际机器验收，详见 docs/ENVIRONMENT_REPORT.md。
