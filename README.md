# BAYMUSE(campus-radar)

**面向校园信息处理的本地部署助理。** BAYMUSE 将授权来源中的通知整理成可核对的事项，帮助用户管理日程与提醒，并保留每条事项对应的来源和原文引文。

[![backend](https://github.com/liuyinghui15-cpu/campus-radar/actions/workflows/backend.yml/badge.svg?branch=main)](https://github.com/liuyinghui15-cpu/campus-radar/actions/workflows/backend.yml)
[![Frontend checks](https://github.com/liuyinghui15-cpu/campus-radar/actions/workflows/frontend.yml/badge.svg?branch=main)](https://github.com/liuyinghui15-cpu/campus-radar/actions/workflows/frontend.yml)

项目早期由刘颖辉、许梓峰和覃泽州共同开发。刘颖辉负责前端体验、产品流程与集成，许梓峰负责后端来源接入与服务，覃泽州负责智能模块与评估。小组阶段结束后，后续开发与维护由刘颖辉个人负责。

## 快速体验

最快可以用仓库自带的合成数据查看前端，不需要配置邮箱、微信或模型服务。

需要 Node.js 24+ 和 pnpm 10+。

```powershell
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开 <http://127.0.0.1:5173/>。这个模式只使用仓库内的合成演示数据，不访问个人来源或推送服务。

想体验带本地 API 的隔离演示，可按[功能演示与安装教程](docs/DEMO_GUIDE.md)启动 fixture 后端。个人真实部署请看[本机部署](#本机个人部署)。

## 界面预览

前端与交互设计由刘颖辉负责，围绕来信核对、事项安排和来源追溯组织页面。界面支持浅色与深色主题，并针对窄屏和键盘操作做了适配。

以下截图来自本地 fixture 模式，只包含合成数据。它们展示首页、今日概览和 Muse 助理，不代表真实邮箱或群聊内容。

| 首页 | 今日 | Muse |
| --- | --- | --- |
| ![BAYMUSE 首页合成演示](docs/screenshots/baymuse-home-fixture.png) | ![BAYMUSE 今日合成演示](docs/screenshots/baymuse-today-fixture.png) | ![BAYMUSE Muse 合成演示](docs/screenshots/baymuse-muse-fixture.png) |

## 功能概览

| 模块 | 能力 | 使用边界 |
| --- | --- | --- |
| 来源 | IMAP 邮箱只读同步、公开网页读取、手动消息，以及用户提供的群聊规范化导出 | 每种来源按各自配置与授权范围运行 |
| 来信与事项 | 日期和来源筛选、个人状态、来源详情、附件和逐字段原文引文 | 证据不足或核验失败时显示待核对状态 |
| Muse | 事项问答和候选推荐，支持规则基线与可选模型重排 | 默认关闭模型；模型推荐只读，不会替用户安排日程或发送提醒 |
| 日程与提醒 | 个人日程、提醒设置、站内通知、SMTP 和 Web Push | 创建或修改日程仍需用户确认；推送提交状态不代表已读 |
| 群聊 | 规范化微信或企业微信 JSON 导入、群目录和群范围选择 | 微信和企业微信自动 reader 当前仍为 `not_implemented` |
| 隐私 | 本机个人空间、SQLite 数据库和本地配置 | 使用外部模型服务前需确认相应候选内容可以发送给该服务 |

### 微信群聊接入状态

当前产品可导入用户明确提供的规范化群聊文件或文件夹。仓库也包含微信和企业微信本机 reader/helper 的 CLI 实验代码及相关首轮记录，helper 还没有接入为产品内的自动 reader。后续主要接入方向已确定为本机只读 reader，产品集成和真实环境验收尚未完成。详见[reader helper 说明](docs/READER_HELPER.md)、[rows bridge 说明](docs/READER_ROWS_BRIDGE.md)和[长期验收记录](docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md)。

## 架构与实现

```mermaid
flowchart LR
  A[授权邮箱、网页、手动消息、群聊导出] --> B[只读读取与格式归一化]
  B --> C[FastAPI 服务]
  C --> D[(SQLite 来源与个人状态)]
  D --> E[事项提取与引文校验]
  E --> F[React + TypeScript 前端]
  F --> G[用户核对来源并确认写操作]
  G --> H[个人日程与提醒]
```

后端负责来源同步、规范化、去重、内容变更检测和 API。事项抽取使用已配置的模型服务，抽取结果经过结构及引文校验后进入事项工作区。前端读取事项及其来源，用户可以回看原文，日程与提醒操作继续经过现有确认流程。

主要实现组件如下。

- 前端使用 React、TypeScript 和 Vite。
- 后端使用 Python、FastAPI 和 SQLite。
- 来源记录按稳定身份去重，内容变化会触发重新提取。
- Muse 默认使用规则路径。用户可以显式开启模型问答或推荐重排，失败时按能力状态回退或提示。
- 自动 reader、模型评估、真实样本试跑和真机验证分别记录，不互相替代。

模块边界和完整数据流见[系统架构与实现](docs/ARCHITECTURE.md)。

## 本机个人部署

需要 Python 3.11+、Node.js 24+ 和 pnpm 10+。以下步骤启动本机真实模式，后续再由用户添加本人授权的来源配置。

在一个 PowerShell 窗口启动后端。

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:CAMPUS_RADAR_MODE='real'
$env:CAMPUS_RADAR_DISPATCH_SECONDS='5'
$env:CAMPUS_RADAR_SYNC_SECONDS='300'
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个窗口启动前端。

```powershell
cd frontend
pnpm install --frozen-lockfile
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8000'
pnpm dev
```

打开 <http://127.0.0.1:5173/>，创建或登录本机个人空间，再进入「设置 → 账户与连接」配置本人授权的来源。邮箱、模型、SMTP、Web Push 和群聊导入的详细步骤见[功能演示与安装教程](docs/DEMO_GUIDE.md)和[后端配置说明](backend/README.md)。

应用数据保存在本安装目录的 `backend/data/`。升级前停止服务，并备份本机配置和数据目录。首次部署、升级副本和附件验证记录见[安装与附件验证记录](docs/INSTALLATION_VERIFICATION_2026-12-18.md)。

## 群聊文件同步

规范化群聊导入目前支持选择单个 JSON 文件或文件夹。微信群会话标识使用 `@chatroom`，企业微信群使用 `R:`。每条消息需要稳定的 `external_id`、`channel_label` 和 `body_text`，可提供 `sent_at`、`received_at` 与 `links`。单文件最多 20 MB，文件夹最多 500 个 JSON、总大小 100 MB、总消息数 20000。

首次读取建立群目录，用户选择范围后再同步。已知发送时间按回看范围筛选，缺失时间的来源会保留并显示覆盖限制。稳定 ID 与内容哈希用于去重和更新。模型处理群聊正文前需确认授权范围。Agent 工具调用顺序见 [`docs/AGENT_TOOLS.md`](docs/AGENT_TOOLS.md)。

## Muse 与模型

助手默认关闭。规则路径可用于问答和推荐基线。用户配置兼容模型服务后，事项提取可调用该服务，Muse 也可在用户显式开启时进行问答或候选重排。模型推荐只在规则筛选出的候选内工作，候选证据会被校验，模型不可用或响应不合规时返回明确状态。

使用外部模型服务前，请确认来源正文和候选引文允许发送给该服务。模型只辅助整理、解释和排序，不直接安排日程或发送提醒。模型接口、回退和评估边界见 [Muse 交接文档](frontend/MUSE_HANDOFF.md)与[推荐验收矩阵](docs/intelligence/MUSE_EVAL_AND_ACCEPTANCE_MATRIX.md)。

## 当前状态与验收边界

- 微信和企业微信规范化导入与本机 CLI/helper 属于不同能力。自动 reader 尚未作为产品能力声明，状态为 `not_implemented`。
- V2 图像批次已完成解码验收。OCR 返回文本仍需人工核对，V2 全链尚未完成验收。
- Muse 探索性提取校准已有复算记录。正式 204 条提取评估仍缺独立第二标注，推荐排序质量对照尚未完成。
- Web Push 有本机浏览器与跨设备记录。服务端 `submitted` 或 `delivery_status=unknown` 表示提交状态，不能据此判断已读。SMTP 限流和跨时段重试仍待实测。
- 代码合入、合成回归、真实样本、真机与长期运行验收分别记录。能力状态以 `/api/capabilities` 和来源状态为准。

详见[真实 reader 与 V2 验收记录](docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md)、[Muse 评估计划](docs/intelligence/MUSE_241_INDEPENDENT_EVAL_PLAN.md)、[Muse 验收矩阵](docs/intelligence/MUSE_EVAL_AND_ACCEPTANCE_MATRIX.md)和[Web Push 交接文档](frontend/WEB_PUSH_HANDOFF.md)。

## 开发检查

后端测试需要先在 `backend/` 安装 `requirements-dev.txt`。

```powershell
cd backend
python -m pytest -q
cd ..\frontend
pnpm check
pnpm test:contracts
pnpm build
pnpm test:controlled
```

完整浏览器回归首次运行前安装 Chromium。

```powershell
cd frontend
pnpm exec playwright install chromium
```

CI 状态以 GitHub 主干最新提交为准。合成浏览器回归不会访问真实账户、消息、模型或发送服务。

## 项目文档

- [功能演示与安装教程](docs/DEMO_GUIDE.md)
- [系统架构与实现](docs/ARCHITECTURE.md)
- [新部署检查清单](docs/FRESH_DEPLOYMENT_CHECKLIST.md)
- [前端交付与受控检查](frontend/DELIVERY_HANDOFF.md)
- [后端状态与测试边界](backend/HANDOFF.md)
- [真实 reader、V2 OCR 与长期验收](docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md)
- [Muse 241 条独立评估计划](docs/intelligence/MUSE_241_INDEPENDENT_EVAL_PLAN.md)
- [用户试用反馈改进记录](docs/BAYMUSE_USER_EXPERIENCE.md)

不要将 `.env`、密钥、真实来源数据、解密副本或本机数据库提交到仓库。
