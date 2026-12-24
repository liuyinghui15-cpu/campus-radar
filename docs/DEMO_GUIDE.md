# BAYMUSE 功能演示与安装教程

这份教程适合第一次下载项目的人。先用 fixture 模式体验页面，再决定是否配置个人邮箱或其他授权来源。

## 快速体验

环境要求为 Node.js 24 或更高版本、pnpm 10 或更高版本。fixture 模式只使用仓库中的合成数据。

```powershell
git clone https://github.com/liuyinghui15-cpu/campus-radar.git
cd campus-radar/frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开 <http://127.0.0.1:5173/>，依次查看「今日」「来信」「日程」「助理」和「设置」。这种前端预览不访问个人邮箱、微信或浏览器推送服务。

如果要体验隔离 API 后端，在第二个 PowerShell 中执行：

```powershell
cd campus-radar/backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
$env:CAMPUS_RADAR_MODE='fixture'
python -m app.fixtures --reset
$env:CAMPUS_RADAR_ASSISTANT='on'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

前端终端改用 API 模式：

```powershell
cd campus-radar/frontend
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8000'
pnpm dev
```

### 推荐演示顺序

1. 只启动前端默认预览时，在「今日」打开“AI交流讲座”，查看地点、时间和来源引文。
2. 在「来信」打开原文，确认事项字段可以回到具体来源。
3. 在「日程」创建一个个人时间段，再查看事项冲突。
4. 在「助理」提问“AI交流讲座在哪举行”。回答应带逐字引文。
5. 再问“讲座在哪举行”。这个问题缺少事项名称，规则基线会拒答，页面会显示证据不足。

6. 在「设置」查看来源状态、能力状态和群聊文件同步入口。

启动上面的隔离 API fixture 后，页面使用后端合成数据，演示事项改为“校园创意讲座”。此时可以问“校园创意讲座在哪举行”。

## 个人模式

个人模式只在本人已授权的服务上运行。先安装依赖并复制环境模板：

```powershell
cd campus-radar/backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

设置 `CAMPUS_RADAR_MODE=real`，填写邮箱地址、客户端专用密码、同步范围和模型配置。模型配置使用 `CAMPUS_RADAR_LLM_BASE_URL`、`CAMPUS_RADAR_LLM_MODEL`、`CAMPUS_RADAR_LLM_API_KEY`。密码和密钥只写入本机 `backend/.env`，不要放进 Git 或截图。

启动后端：

```powershell
$env:CAMPUS_RADAR_MODE='real'
$env:CAMPUS_RADAR_ASSISTANT='on'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个终端明确构建 API 前端：

```powershell
cd campus-radar/frontend
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8000'
pnpm install --frozen-lockfile
pnpm build
pnpm dev
```

首次打开页面时创建本机个人空间，进入「设置 → 账户与连接」，填写本人授权的邮箱和模型服务配置。保存后先验证连接，再手动同步。附件解析需要 `pypdfium2`、Pillow 等后端依赖。当前支持范围和失败原因会在来源详情中显示。

## 群聊文件同步

当前可用的群聊文件入口读取用户明确提供的规范化 JSON 文件或文件夹。首次使用时可以直接对 Agent 说“帮我配置微信群聊”，也可以进入「设置 → 群聊文件同步」。Agent 或页面会先检查来源、读取群目录、统计群数、时间范围和消息数，用户选择群聊并明确确认后才开始同步。

Agent 工具复用现有 owner API：`GET /api/agent/wechat/status`、`PUT /api/agent/wechat/config`、`POST /api/agent/wechat/catalog`、`PUT /api/agent/wechat/groups`、`POST /api/agent/wechat/sync`、`GET /api/agent/wechat/sync-status`。群聊选择提交当前 `revision` 并在保存时提升版本；同步使用保存响应中的新 `revision` 和 `confirmed=true`，重复调用、任务运行中和版本变化会保持原有冲突保护。

文件夹按文件名顺序发现新增 `.json` 文件。单文件最大 20 MB，文件夹最多 500 个 JSON、100 MB 总大小和 20000 条消息。重复 `external_id`、相同内容哈希和重复文件不会产生重复来源或事项。文件正在写入、权限不足或格式错误会保留上一轮成功结果并返回明确错误。每 60 秒以上的自动检查仍由原有周期任务负责。

每条消息至少提供 `container_id`、`external_id` 和 `body_text`，并建议填写 `channel_label`、`sent_at`、`links` 和 `coverage_note`。微信会话使用 `@chatroom`，企业微信会话使用 `R:`。单个文件最大 20 MB、20000 条消息。用户提供的导出文件不会被项目自动扩展成客户端实时读取。

## 浏览器推送

浏览器推送需要本机 VAPID 配置和安全上下文。先在后端生成或填写 VAPID 配置，再用 HTTPS 或本机安全地址打开页面，进入「设置 → 推送」，点击启用并允许通知。成功信号包括订阅状态、系统通知显示、点击跳回事项和撤销后订阅状态变化。

真实浏览器已有授权、订阅、通知点击和撤销记录；A 另回传锁屏、第二设备、离线恢复及真实 404/410 失效订阅通过。服务端 `submitted/unknown` 只表示推送服务接受，不表示用户已读。浏览器权限被拒绝时，先在浏览器站点设置中恢复通知权限，再刷新页面。记录见 `frontend/WEB_PUSH_HANDOFF.md`。

## 常见问题

### 页面显示合成数据

检查 `VITE_DATA_MODE` 和 `VITE_API_URL`，修改后重启 Vite。API 模式可以在浏览器网络面板看到 `/api/account/status` 或 `/api/capabilities` 请求。

### 助理返回 503

确认后端启动前设置了 `CAMPUS_RADAR_ASSISTANT=on`。如果使用真实模型，再检查三个 `CAMPUS_RADAR_LLM_*` 变量。规则基线不需要外部模型，但仍要求后端能力已开启。

### 邮箱验证失败

使用邮箱服务商提供的客户端专用密码，检查文件夹和扫描范围，保存后重新执行连接验证。同步是只读操作，邮件 flags 不应被修改。

### 附件没有内容

查看附件状态和读取限制。损坏、超大或旧版 DOC、压缩包以及加密/含宏的 XLSX 会明确标记；普通 XLSX 读取工作表单元格文本，不计算公式或宏，日期/时间暂按 Excel 序列号输出。扫描图片依赖本机 OCR，识别文本需要人工核对。

### 群聊目录为空

检查 JSON 路径、`container_id`、消息稳定 ID 和账号范围。第一次同步只建立目录，选择群聊后才会处理所选消息。

### 推送没有出现

检查 `/api/capabilities` 是否为 `web_push=ready`，确认浏览器通知权限和 HTTPS。系统提交状态不等于用户已经阅读通知。

## 检查与安全

```powershell
cd backend
python -m pytest -q
cd ..\frontend
pnpm check
pnpm test:contracts
pnpm build
pnpm test:controlled
```

源码包不应包含 `.env`、真实数据库、真实消息、解密副本、日志、`.venv` 或 `node_modules`。完整验证结果见 [`INSTALLATION_VERIFICATION_2026-12-18.md`](INSTALLATION_VERIFICATION_2026-12-18.md)。
