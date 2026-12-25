# 湾觅 Campus Radar

农夫小组的校园信息与个人日程助理。项目把授权来源中的校园通知整理成可核对的事项，支持日程与提醒，并通过原文引文展示信息依据。

## 项目概览

BAYMUSE 面向需要处理大量校园通知的学生。它把授权邮箱、公开网页、手动消息和用户提供的群聊导出统一成来源记录，再把可核对的通知整理为事项。用户可以查看原文引文、筛选事项、加入个人日程、设置提醒，并在 Muse 中询问带有明确事项名称的问题。

项目的核心流程如下。

```text
授权来源
  → 只读读取与格式归一化
  → SQLite 来源存储、去重与内容哈希
  → 事项提取与逐字段引文校验
  → 事项、版本和变更候选
  → 用户确认
  → 日程、提醒和浏览器推送
```

架构、模块边界和数据流见 [系统架构与实现](docs/ARCHITECTURE.md)。快速演示、真实模式配置和常见问题见 [功能演示与安装教程](docs/DEMO_GUIDE.md)。真实 B1/B2 管理员读取 helper 的命令、权限和 fail-closed 边界见 [管理员 reader helper](docs/READER_HELPER.md)；真实 helper rows 接入现有同步/提取链的命令见 [rows bridge](docs/READER_ROWS_BRIDGE.md)；微信 V2 图片 manifest 验收与内存密钥扫描见 [V2 accept](docs/WECHAT_V2_ACCEPT.md)。

### 合成演示截图

以下图片来自本地 fixture 模式，只包含仓库中的合成数据。它们用于说明页面入口和操作顺序，不代表真实邮箱或群聊内容。

| 首页 | 今日 | Muse |
| --- | --- | --- |
| ![BAYMUSE 首页](docs/screenshots/baymuse-home-fixture.png) | ![BAYMUSE 今日](docs/screenshots/baymuse-today-fixture.png) | ![BAYMUSE Muse](docs/screenshots/baymuse-muse-fixture.png) |

## 主要功能

- **来源接入**：IMAP 邮箱只读同步、公开网站读取、手动 JSON 导入，以及用户明确提供的微信/企业微信规范化导出。企业微信和微信本地只读 CLI 另有真实环境验收记录。
- **附件与证据**：读取 PDF、DOCX、XLSX、文本和常见图片附件，图片可走本机 OCR；XLSX 读取单元格文本，不计算公式/宏，日期/时间暂按 Excel 序列号输出。附件位置、来源 ID、主题或正文逐字引文会保留在事项证据链中。
- **事项工作区**：支持活动、学习任务、教学变更、校园事务和一般通知，保留来源、版本、时间、地点、资格与用户状态。
- **Muse 助理**：默认关闭。开启后可使用规则基线或本机配置的兼容模型服务，答案必须返回可核对引文，匹配不足时拒答。
- **日程与提醒**：用户明确确认后创建或修改日程，提醒通过站内通知、SMTP 或浏览器推送按能力状态发送。
- **群聊选择**：导入文件先建立群目录，用户在设置中选择范围，再同步选中的群聊内容。
- **账户与隐私**：本机个人空间、写入式连接配置、密钥仅保存在本机忽略文件，来源读取和模型处理都按授权范围执行。

功能状态以 `/api/capabilities` 和来源状态为准。微信/企业微信自动授权读取尚未作为已实现能力声明，规范化导入和已记录的本地 CLI 具有各自边界。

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

### 来信范围与批量处理

来信默认按来源发送日期显示最近 7 个上海自然日，可切换最近 30 天、全部、自选日期或日期未知，并按来源类型与个人状态组合筛选。旧服务缺少来源摘要及日期未知的事项在默认视图中保留并显示数量；自选日期只包含日期已知的事项。

勾选事项或“全选当前结果”后，可批量标记已忽略、已关注、已完成。确认页显示本次条数和目标状态，逐条复用状态保存与结果核查。结果分别显示已确认、失败、待核查和未执行数量，支持停止后续处理。更改日期或来源范围会清空选择。此处更新个人处理状态，日程安排继续使用事项详情中的确认流程。

新安装的 `.env.example` 将邮箱回看示例设为 7 天。已有本机 `.env` 由用户按实际需要调整。同步候选数量预览、大批量导入确认和带备份的旧来源清理仍在后续后端工作中。

助手默认关闭。演示 API 助手时，在启动后端前设置 `CAMPUS_RADAR_ASSISTANT=on`。在本机 `backend/.env` 配置 `CAMPUS_RADAR_LLM_BASE_URL`、`CAMPUS_RADAR_LLM_MODEL` 和 `CAMPUS_RADAR_LLM_API_KEY` 后，事项提取和问答会调用配置的真实模型；变量未配置时，提取不可用，问答使用规则基线。推荐默认使用规则排序，在 Muse 切换到「推荐」后，可勾选「使用模型重排」。密钥只保存在本机配置中。

#### 可选模型推荐

页面勾选后，服务端先完成规则排序和时间窗筛选，再将查询及本次最多 20 个推荐候选的 item_id、标题、规则理由、待核对条件及已验证原文引文发送到已配置的模型服务。页面每次最多请求 5 条推荐，刷新页面后开关恢复关闭。使用外部服务前请确认候选引文允许发送给该服务。

模型必须返回同一批候选 ID 的完整排列，推荐理由采用候选自身引文中的逐字摘录。服务端验证 ID、理由及引文，前端再次读取来源并核对事项关联。时间、资格、冲突与待核对条件由确定性逻辑保留，安排和提醒继续通过用户确认流程保存。

`POST /api/assistant/recommend` 接受可选 `ranking_mode`，可取 `rule`（默认）或 `model`。查询最长 500 字，`max_results` 为 1–20。请求示例如下。

```json
{"query":"关注人工智能讲座","window_start":null,"window_end":null,"max_results":5,"ranking_mode":"model"}
```

响应的 `ranking` 包含 `requested_mode`、`used_mode` 和 `status`。状态为 `rule`、`model`、`fallback_unavailable`、`fallback_timeout`、`fallback_invalid_response` 或 `fallback_insufficient_evidence`。模型不可用、超时、格式/引文无效或证据不足时返回完整规则结果及中文原因。模型客户端的网络超时为 10 秒，响应上限 64 KiB，提示词上限 32000 字符，每项最多 3 条、每条最多 600 字符引文。

用户显式选择模型时，页面要求响应明确返回 `requested_mode=model`；缺少排序状态或服务实际按规则请求时，页面显示错误并暂不展示候选，不会静默把规则结果当成模型结果。

离线 fake-model、API 和受控页面回归用于验证调用边界。真实模型推荐质量、241 条私有基线评估及与规则排序的质量对比仍待独立验收。实现与评审入口见 [Muse 交接文档](frontend/MUSE_HANDOFF.md) 和 [推荐验收矩阵](docs/intelligence/MUSE_EVAL_AND_ACCEPTANCE_MATRIX.md)。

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

### Agent 编排群聊导入

部署完成并登录本机个人空间后，Agent 会先检查微信群导出来源。已经配置来源时，它会读取当前文件或文件夹中的规范化 JSON，展示群聊数量、回看时间、消息数量和实际文件范围，随后等待用户选择群聊。只有用户确认后，Agent 才会调用同步接口，执行现有的群目录选择、稳定 `external_id` 去重、内容哈希更新、事项提取和原文引用关联。

首次没有来源时，用户只需对 Agent 说“帮我配置微信群聊”。Agent 会提示选择一个获授权的 JSON 文件或文件夹，校验格式、读取群目录和统计信息，展示选择结果，等待确认后再开始同步。用户也可以继续使用「设置 → 群聊文件同步」页面完成相同配置。

Agent 工具路径为 `GET /api/agent/wechat/status`、`PUT /api/agent/wechat/config`、`POST /api/agent/wechat/catalog`、`PUT /api/agent/wechat/groups`、`POST /api/agent/wechat/sync` 和 `GET /api/agent/wechat/sync-status`。保存群聊选择时提交当前 `revision`；成功后使用响应中的新 `revision`，再在用户明确确认后调用同步工具。接口保留本机 owner 权限检查。详细调用顺序和 JSON 示例见 [`docs/AGENT_TOOLS.md`](docs/AGENT_TOOLS.md)。

文件可以是一个 `.json`，也可以是一个文件夹。文件夹按文件名顺序读取新增 `.json` 文件，单文件上限 20 MB，文件夹最多 500 个 JSON、总大小 100 MB、总消息数 20000。正在写入、权限不足、无效 JSON、群会话格式错误和时间范围无效会返回清晰失败状态。重复文件不会生成重复来源或重复事项，文件内容变化会通过内容哈希触发原有更新流程。自动检查保留现有 60 秒至 86400 秒间隔，服务重启后沿用已保存配置和运行状态。

当前连接仍是用户明确提供的规范化群聊导出文件或文件夹，不是微信客户端实时登录、实时数据库读取或官方微信接口。Agent 只读取用户明确授权的本地路径，模型处理正文前必须完成授权确认。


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
- Web Push 已有本机真实浏览器记录：授权、订阅、系统通知、点击跳转、锁屏、第二设备、离线恢复、真实 404/410 失效订阅和撤销均由 A 回传通过；服务端仍按 `submitted` / `delivery_status=unknown` 记录，不能把推送服务接受写成已读。完整学生试用仍待安排，记录见 [`frontend/WEB_PUSH_HANDOFF.md`](frontend/WEB_PUSH_HANDOFF.md)。
- 真实 reader/helper 有首轮读取记录；自动 reader 仍待产品接入和真实长测、重启、断网恢复及 WAL 数据差异验收。覃在 main `c06d7ad` 的授权两群 109 条管理员报告由 B/C 回传：109 decoded、0 unsupported、0 corrupt；OCR 60 ok、49 empty、0 failed；本轮人工 confirmed 28、rejected 32。A 接受本批解码验收，OCR 按辅助功能保留“本机识别，需人工核对”，60 条均保持 needs_review。C 已回传 OCR-only 下游 11 条逐来源输出的核对，记录事实错误、缺字段及重复来源，独立事项数待匹配，人工 rejected 决策继续保留。V2 全链仍待完成。版本、alpha 分项与统计见[真实验收记录](docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md)。
- `wechat`、`wecom` 功能状态仍为 `not_implemented`。本项目不声称已实现自动授权读取这两类来源。
- Web Push 真机锁屏、双设备、离线恢复和真实 404/410 失效订阅有 A 回传记录，服务端 `delivery_status=unknown` 仍不代表已读。SMTP 单次发送路径及 IMAP 只读、模型提取已有记录；真实 SMTP 限流、网站泛化、完整学生试用仍有待验证项。
- 真实模式需要本地授权账号、配置与外部服务。不得把 `.env`、密钥、真实来源数据、解密副本或数据库放入提交包。

## 成品演示路径

前端默认预览启动后依次打开「今日」「来信」「日程」「助理」和「设置」。默认 fixture 的演示事项是“AI交流讲座”，可以核对地点、逐字引文、日程和提醒。启动隔离 API fixture 后，示例事项使用“校园创意讲座”，问答示例为“校园创意讲座在哪举行”。只问“讲座在哪举行”作为匹配不足的边界场景，规则基线会拒答。API/真实模式下的可用范围以服务返回的 capabilities 与来源状态为准。

## 数据与凭据

只在获授权的账号和测试收件人上运行真实同步或发送。密钥只保存在本地忽略文件 `backend/.env`；本仓库中的 `.env.example` 仅提供空白配置项。提交前请检查整个目录和打包副本，确认没有 `.env`、真实数据库、日志、缓存、解密副本或依赖目录。

## 交接和试用记录

- 后端状态与测试边界：`backend/HANDOFF.md`
- 前端交付与受控检查：`frontend/DELIVERY_HANDOFF.md`
- 真实 reader、V2 OCR 与长期验收协调清单：[`docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md`](docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md)
- 剩余任务分工与推进书：[`docs/REMAINING_WORK_RUNBOOK.md`](docs/REMAINING_WORK_RUNBOOK.md)
- 全新部署与新用户体验清单：[`docs/FRESH_DEPLOYMENT_CHECKLIST.md`](docs/FRESH_DEPLOYMENT_CHECKLIST.md)
- Web Push 实测与限制：`frontend/WEB_PUSH_HANDOFF.md`
- 用户试用清单：`frontend/DELIVERY_TRIAL.md`

### 试用反馈改进

本机首次创建与登录、邮箱和模型配置、群聊选择、邮件附件读取及界面优化的用法与验证记录见 [BAYMUSE 用户试用反馈改进](docs/BAYMUSE_USER_EXPERIENCE.md)。

### 群聊导出文件持续同步

真实模式登录后进入「设置 → 群聊文件同步」，填写本人授权的规范化 JSON 导出文件绝对路径、账号别名与回看范围。保存后可同步一次，或开启定时检查文件更新。自动检查与暂停状态保存在当前实例数据库中，服务重启后继续按已保存状态运行。模型处理所选群正文前需确认授权范围。

文件格式沿用本地导出导入契约，页面提供示例。微信会话使用 `@chatroom`，企业微信使用 `R:`，每条记录须提供稳定 `external_id`、`channel_label`、`body_text`，可提供 `sent_at` 与 `links`。每个文件最多 20 MB、20000 条消息。已知时间按回看范围过滤，未提供时间的来源会显示覆盖限制。首次同步建立群目录，随后在「选择群聊」保存范围。文件同步能力由 `wechat_import`/`wecom_import` 表示。

停止操作暂停后续检查，并让当前任务在文件读取或单条提取结束后退出，已完成结果保留。覆盖范围由用户提供的导出内容决定。微信与企微客户端持续自动读取、微信 V2 图片处理仍按「当前边界」记录，后续继续接入与验收。
