# BAYMUSE 系统架构与实现

本文说明当前代码的主要模块、数据流和边界。它用于帮助新的使用者理解代码结构，也用于把演示结果与真实来源验收区分开。

## 分层结构

```mermaid
flowchart LR
    A[React/Vite 前端\nBAYMUSE 视觉与页面] --> B[FastAPI API\n账户、来源、事项、日程、提醒]
    B --> C[来源适配器\nIMAP / website / manual / local import]
    B --> D[SQLite\n来源、事项、版本、日程、通知]
    B --> E[提取与校验\n规则基线 / 可选模型 / 引文校验]
    B --> F[派发器\n站内 / SMTP / Web Push]
    C --> D
    D --> E
    E --> D
```

前端采用 React、TypeScript、Vite，并保留已确认的 BAYMUSE 预览布局、摄影素材、字体、深浅主题和页面导航。`frontend/src/preview/` 负责原版渲染器和视觉结构，API 模式通过同一页面读取后端数据。前端不会把合成数据静默当成真实来源。

后端采用 FastAPI、Python 和 SQLite。`backend/app/main.py` 组合 API 与后台周期任务，`api.py` 承担 HTTP 路由，`db.py` 负责连接和迁移，`store.py`、`sources.py`、`items.py`、`reminders.py` 分别处理持久化边界。运行时默认只监听本机地址，真实模式必须由使用者提供本地授权配置。

## 来源到事项的数据流

1. 来源适配器以统一消息契约产出 `source_type`、稳定 `external_id`、`body_text`、链接、时间、渠道和覆盖说明。
2. 存储层使用来源身份和内容哈希去重。内容发生变化时把来源重新标为待提取，并保留历史事项版本。
3. 提取层先判断候选和分类，再为非空字段要求同名逐字引文。主题、正文和附件文本的可引用范围由输入契约决定。
4. 校验失败时拒绝写入不可靠字段，或者把来源留在可重试状态。模型调用失败不会伪造成功结果。
5. 事项变更会生成版本和变更候选。用户确认前只展示影响预览，提交前会重读当前 revision。请求结果不明时只查询，不自动重复写操作。
6. 日程和提醒使用事项版本与幂等键。已提交或处理中记录保留其状态，撤销只影响仍可取消的记录。

## 来源适配器

| 来源 | 入口 | 当前边界 |
| --- | --- | --- |
| 邮箱 | `app.mail`、`POST /api/sync` | IMAP 只读读取，支持正文和声明支持的附件。客户端专用密码只在本机配置。 |
| Agent 群聊编排 | `app.agent_tools`、`/api/agent/wechat/*` | owner 保护的本地工具包装层，复用 `local_sources`、`source_groups`、`sync` 和现有提取流水线。确认前只读状态/目录，确认后才触发同步。 |
| 公开网站 | `app.sources website`、`website-public` | 只读公开 HTTP 页面，按 URL 去重。支持显式同步，也可按 `CAMPUS_RADAR_SYNC_SECONDS` 周期调度。 |
| 手动消息 | `app.sources manual` | 读取规范化 JSON，不连接外部服务。 |
| 微信/企业微信导出 | `app.sources import --source-type ...` | 用户提供本地 JSON，先发现群目录，再选择群范围。不是自动读取。 |
| 企业微信本地 CLI | `app.wecom_local` | 真实环境需管理员 PowerShell、固定账号和授权群范围。密钥只在内存使用。 |
| 微信本地 CLI | `app.wechat_local` | 真实环境需管理员 PowerShell。WeChat 4.1 V2 `.dat` 图片解码和真实 WAL 差异仍未验收。 |

`capabilities` 区分 `ready`、`unavailable` 和 `not_implemented`。前端根据能力状态显示入口，避免把未配置或未验收功能伪装成可用。

## 提取、助理与证据

提取和 Muse 共享来源证据约束。`CAMPUS_RADAR_ASSISTANT=on` 才会开放助理 API。模型配置完整时，提取和问答可以调用 `CAMPUS_RADAR_LLM_BASE_URL`、`CAMPUS_RADAR_LLM_MODEL` 和 `CAMPUS_RADAR_LLM_API_KEY` 指定的兼容服务。没有模型配置时，提取不可用，助理可以使用规则基线。

校园事项问答只从候选事项及其来源回答。服务端会再次检查每条引文的来源 ID 和逐字内容，没有有效引文时回答会变成证据不足。课程和个人安排问答会先对用户已保存的日程做确定性匹配，并直接读取排定时间，在回复中标记“来自用户手动录入日程”。这类回复使用单独的日程记录标识，不伪装成邮件或群聊引文。推荐和问答不会直接创建或改动日程与提醒，用户必须在页面上明确确认。

推荐 API 默认调用 `assistant.recommend_items` 规则基线。显式请求 `ranking_mode=model` 时，`assistant_service` 将清洗后的本次结果交给 `recommendation_model`，并读取这些候选自身的来源进行逐字核验。模型仅返回完整 ID 排列及摘录式理由，候选时间和待核对条件来自规则输出。任一输出无效、服务不可用、超时或证据不足时，服务端回退完整规则结果，并返回 `ranking` 和说明。模型请求复用提取层的 HTTP 客户端，采用独立的 10 秒网络超时及 64 KiB 响应预算。

## 派发与持久化

提醒进入数据库后由派发循环领取。未来到期的提醒不会提前发送。失败按退避时间重试，达到上限进入终态。SMTP 接受投递不等于收件人已读，因此系统状态会保留 `submitted` 或 `unknown`。Web Push 订阅只返回必要元数据，endpoint 和密钥不进入响应或日志。

SQLite 数据库保存来源、来源组、事项、revision、日程、提醒、通知、同步任务和推送订阅。升级前会创建一致性备份，初始化可重复执行。真实数据库、`.env`、解密副本和日志不应进入源码包。

## 当前已验证与待验证

- 全新依赖安装、后端测试、intelligence 测试、前端类型/契约/构建及受控浏览器回归均有记录。
- 真实邮箱附件抽查覆盖文本 PDF、扫描 PDF、DOCX、图片和此前失败的大图片。
- Web Push 已完成首轮桌面授权、订阅、通知显示、点击和撤销记录。
- 客户端持续读取、断网重连、微信 V2 OCR、真实 WAL 差异、推送锁屏/离线/多设备和完整学生试用仍按交接记录推进。

完整安装和验收数据见 [`docs/INSTALLATION_VERIFICATION_2026-12-18.md`](INSTALLATION_VERIFICATION_2026-12-18.md)。
