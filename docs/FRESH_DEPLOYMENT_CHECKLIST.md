# BAYMUSE 全新部署与新用户检查清单

本清单用于空白工作目录的新安装。它说明如何启动本机单用户版本，不代表真实邮箱、模型、V2 或 reader 长期验收已完成。版本状态以安装时 GitHub `main` 和 `/api/capabilities` 为准。

## 1. 环境和源码

- Windows PowerShell、Python 3.11+、Node.js 24+、pnpm 10+。
- 从仓库克隆；确认切换到 `main`，记录 `git rev-parse --short HEAD`。
- 不要把 `.env`、数据库、私人导出、rows、解码图片或真实 OCR 文本放进项目提交。

```powershell
git clone https://github.com/liuyinghui15-cpu/campus-radar.git
cd campus-radar
```

## 2. 启动本机后端

```powershell
cd backend
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

编辑本机 `backend/.env`：保留 `CAMPUS_RADAR_MODE=real`，将 `CAMPUS_RADAR_ASSISTANT=on` 以启用规则助理；只有本人授权并确实要使用时才填写邮箱或模型配置。所有密码和 API 密钥只保存在本机忽略文件。默认数据库为 `backend/data/real.db`；不要将它覆盖到别的实例或提交。

启动：

```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000/api/healthz`；确认服务返回健康状态。能力状态以 `http://127.0.0.1:8000/api/capabilities` 为准。

## 3. 启动 API 前端

在另一 PowerShell 窗口：

```powershell
cd campus-radar/frontend
pnpm install --frozen-lockfile
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8000'
pnpm dev
```

打开 `http://127.0.0.1:5173/`。先创建本机个人空间并登录，检查今日、来信、日程、助理和设置页面。开发服务器仅供本机体验；正式发布需按目标环境单独配置构建和静态文件托管。

## 4. 首次使用来源

- 不配置邮箱也可以先体验已有页面和规则助理。使用邮箱时，只填本人授权的账户和范围；先验证只读连接，再同步。
- 群聊导入使用用户明确授权的规范化 JSON 文件或文件夹。对 Agent 说“帮我配置微信群聊”，或进入「设置 → 群聊文件同步」；检查目录和统计，选择群聊并确认后才开始同步。
- 来源范围由用户明确授权和选择决定。`wechat`/`wecom` 自动 reader 仍为 `not_implemented`；当前不能描述成直接登录微信客户端或实时读客户端数据库。
- 文件重复导入由稳定消息 ID 和内容哈希去重；文件更新会按同步状态重新处理。失败保留明确状态，检查界面提示后重试。

## 5. 可选能力和边界

- Muse 默认规则排序。若页面提供模型重排选项，先确认候选标题、规则理由、待核对项和引文将发送给所配置模型服务；模型推荐质量仍需独立评估。
- Web Push 需要安全上下文和本机 VAPID 配置；真实浏览器记录与服务端投递语义见 [`frontend/WEB_PUSH_HANDOFF.md`](../frontend/WEB_PUSH_HANDOFF.md)。`submitted/unknown` 不等于已读。
- SMTP 限流、reader 长时间/断网/真实 WAL 和 V2 新代码真实样本仍须按 [`docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md`](REAL_READER_V2_LONGRUN_ACCEPTANCE.md) 记录，不能由首次启动或合成测试代替。

## 6. 完成记录

完成新用户体验后，只记录所用 commit、操作系统/浏览器、成功页面、能力状态和可复现错误。不要记录密码、密钥、个人邮箱、群名、原始消息或私人文件路径。首次部署检查通过本身不等于全项目真实场景验收完成。

详细演示及故障处理见 [`docs/DEMO_GUIDE.md`](DEMO_GUIDE.md)，后端运行、迁移和安全边界见 [`backend/DEPLOY.md`](../backend/DEPLOY.md)。
