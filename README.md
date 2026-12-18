# 湾觅 Campus Radar

农夫小组的校园信息与个人日程助理。项目把授权来源中的校园通知整理成可核对的事项，支持日程与提醒，并通过原文引文展示信息依据。

## 运行

### 前端合成演示

需要 Node.js 24+ 与 pnpm 10+。

```powershell
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开 <http://127.0.0.1:5173/>。默认使用本地合成演示数据，不访问个人邮箱、微信或推送服务。

### 隔离后端演示

需要 Python 3.11+。

```powershell
cd backend
$env:CAMPUS_RADAR_MODE='fixture'
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m app.fixtures --reset
$env:CAMPUS_RADAR_ASSISTANT='on'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

另开终端启动 API 前端：

```powershell
cd frontend
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8000'
pnpm dev
```

浏览器打开 <http://127.0.0.1:5173/>。这是 fixture 隔离环境，仅使用仓库中的合成样例。

助手默认关闭。演示 API 助手时，在启动后端前设置 `CAMPUS_RADAR_ASSISTANT=on`。在本机 `backend/.env` 配置 `CAMPUS_RADAR_LLM_BASE_URL`、`CAMPUS_RADAR_LLM_MODEL` 和 `CAMPUS_RADAR_LLM_API_KEY` 后，事项提取和问答会调用配置的真实模型；变量未配置时，提取不可用，问答使用规则基线。推荐始终使用规则基线。不要把真实密钥复制进提交目录。

### 本机个人使用

在下载的源码目录中打开 PowerShell，安装后端并启动真实模式。

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:CAMPUS_RADAR_MODE='real'
$env:CAMPUS_RADAR_DISPATCH_SECONDS='5'
$env:CAMPUS_RADAR_SYNC_SECONDS='300'
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个 PowerShell 中，按上方「API 前端」命令启动前端。打开 <http://127.0.0.1:5173/>，首次创建本机个人空间，然后进入「设置 → 账户与连接」填写本人授权的邮箱与模型服务配置。邮箱密码填写客户端专用密码，保存后分别验证连接，再在来源页同步。Muse 开关在模型设置中保存。邮件提醒另需配置 SMTP 和本人收件地址。

部署生产前端时，在 `frontend/` 中明确设置 API 模式后构建。`dist/` 需由本机服务托管，并将同源 `/api` 请求交给后端。

```powershell
$env:VITE_DATA_MODE='api'
pnpm build
```

构建后打开页面，首次个人使用会出现创建空间或登录入口；后端为 fixture 模式时页面会标明 API 合成演示数据。可通过浏览器网络面板确认页面请求了 `/api/account/status`。

上述启动命令每 5 秒检查到期提醒，邮箱与网站按 300 秒间隔参与调度。首次配置完成前，未就绪的渠道按能力状态显示。群聊文件同步需另填规范化 JSON 路径，并在「选择群聊」保存授权范围。浏览器推送需本机 VAPID 配置及浏览器授权，配置步骤见 `backend/README.md`。

数据保存在本安装目录的 `backend/data/real.db`，账户文件在同目录，连接配置默认写入 `backend/.env`。服务重启后重新登录。升级源码前先停止服务并备份本地配置和数据目录，在新目录的副本上核对来源、日程和提醒。旧 events 数据库会在迁移前生成 SQLite 一致性备份；既有备份需要人工核对后再恢复操作。

2026-12-18 的全新依赖安装、升级副本与真实附件抽查结果见 [安装与附件验证记录](docs/INSTALLATION_VERIFICATION_2026-12-18.md)。

## 检查

```powershell
cd backend
python -m pytest -q
cd ..\frontend
pnpm check
pnpm test:contracts
pnpm build
pnpm test:controlled
```

前端浏览器回归首次运行前执行 `pnpm exec playwright install chromium`。CI 状态以 GitHub 主干最新提交为准。

## 当前边界

- 当前主干以 GitHub 最新 main 为准。
- Web Push 在隔离 fixture 实例完成过 Windows Edge 授权、订阅、通知显示、点击跳转和撤销。该记录不代表 B 的 real 后端或锁屏/离线、多设备、失效订阅场景已验收。
- B1 企业微信与 B2 微信真实读取已有首轮运行记录。完整长测、重启/限流和真实 WAL 差异仍按交接记录标为待验收。B2 OCR 当前未支持 WeChat 4.1 V2 `.dat` 图片解码与数字文件名映射，样本缓存存在，不能将 0 次 OCR 命中只归因为缺少缓存。
- `wechat`、`wecom` 功能状态仍为 `not_implemented`。本项目不声称已实现自动授权读取这两类来源。
- SMTP 单次发送路径及 IMAP 只读、模型提取已有记录。真实 SMTP 长时间/限流、网站泛化、完整学生试用仍有待验证项。
- 真实模式需要本地授权账号、配置与外部服务。不得把 `.env`、密钥、真实来源数据、解密副本或数据库放入提交包。

## 成品演示路径

前端启动后依次打开「今日」「来信」「日程」「助理」和「设置」。演示合成任务：打开“校园创意讲座”，核对地点并查看逐字引文，再检查日程和提醒。助手正常问答可问“校园创意讲座在哪举行”；只问“讲座在哪举行”作为匹配不足的边界场景，规则基线会拒答。API/真实模式下的可用范围以服务返回的 capabilities 与来源状态为准。

## 数据与凭据

只在获授权的账号和测试收件人上运行真实同步或发送。密钥只保存在本地忽略文件 `backend/.env`；本仓库中的 `.env.example` 仅提供空白配置项。提交前请检查整个目录和打包副本，确认没有 `.env`、真实数据库、日志、缓存、解密副本或依赖目录。

## 交接和试用记录

- 后端状态与测试边界：`backend/HANDOFF.md`
- 前端交付与受控检查：`frontend/DELIVERY_HANDOFF.md`
- Web Push 实测与限制：`frontend/WEB_PUSH_HANDOFF.md`
- 用户试用清单：`frontend/DELIVERY_TRIAL.md`

### 试用反馈改进

本机首次创建与登录、邮箱和模型配置、群聊选择、邮件附件读取及界面优化的用法与验证记录见 [BAYMUSE 用户试用反馈改进](docs/BAYMUSE_USER_EXPERIENCE.md)。

### 群聊导出文件持续同步

真实模式登录后进入「设置 → 群聊文件同步」，填写本人授权的规范化 JSON 导出文件绝对路径、账号别名与回看范围。保存后可同步一次，或开启定时检查文件更新。自动检查与暂停状态保存在当前实例数据库中，服务重启后继续按已保存状态运行。模型处理所选群正文前需确认授权范围。

文件格式沿用本地导出导入契约，页面提供示例。微信会话使用 `@chatroom`，企业微信使用 `R:`，每条记录须提供稳定 `external_id`、`channel_label`、`body_text`，可提供 `sent_at` 与 `links`。每个文件最多 20 MB、20000 条消息。已知时间按回看范围过滤，未提供时间的来源会显示覆盖限制。首次同步建立群目录，随后在「选择群聊」保存范围。文件同步能力由 `wechat_import`/`wecom_import` 表示。

停止操作暂停后续检查，并让当前任务在文件读取或单条提取结束后退出，已完成结果保留。覆盖范围由用户提供的导出内容决定。微信与企微客户端持续自动读取、微信 V2 图片处理仍按「当前边界」记录，后续继续接入与验收。
