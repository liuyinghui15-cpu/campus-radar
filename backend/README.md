# Campus Radar 后端（B：邮箱、存储、API）

Python 3.11+ / FastAPI / SQLite。负责邮件只读读取、来源与活动存储、第一轮 API，
以及和 C 的 `app.extraction` 的适配。不包含提取逻辑本身（C 的目录）。

部署、后台常驻、迁移回滚与部署后验收清单见 [DEPLOY.md](DEPLOY.md)。

## 安装

```sh
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

## 本机配置

```sh
copy .env.example .env          # Windows
cp .env.example .env            # macOS / Linux
```

`.env` 只留在本机，不提交。邮箱专用密码只填 `MAIL_PASSWORD`，不会写进代码、日志或数据库。

| 变量 | 作用 |
|---|---|
| `CAMPUS_RADAR_MODE` | `real`（默认，可连真实邮箱）或 `fixture`（不连邮箱，只演示） |
| `CAMPUS_RADAR_DB` | SQLite 路径；默认 real 为 `data/real.db`、fixture 为 `data/fixture.db`；设为旧 `data/campus_radar.db` 会拒绝启动 |
| `CAMPUS_RADAR_DEMO_NOW` | 仅 fixture 使用，默认 `2026-12-01T00:00:00+08:00`；固定演示参照时钟，不修改旧样例日期。真实模式始终采用实际当前时间 |
| `MAIL_ADDRESS` / `MAIL_PASSWORD` | 授权邮箱账号与**客户端专用密码** |
| `MAIL_FOLDER` | 邮箱文件夹，默认 `INBOX` |
| `MAIL_LOOKBACK_DAYS` / `MAIL_MAX_MESSAGES` | 同步范围与数量均需正整数；缺任一项就拒绝批量同步。只读一封指定 UID 只需本机账号/密码 |
| `CAMPUS_RADAR_SYNC_SECONDS` | 周期同步间隔（秒），默认 `0` 关闭；仅 real 模式且账号与范围齐全时才会真正触发 |

## 启动

```sh
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

只监听本机 `127.0.0.1:8000`，本轮不公开部署私人邮件接口。

## 演示数据（fixture 模式，无需任何凭据）

```sh
python -m app.fixtures            # 导入两份合成样例
python -m app.fixtures --reset    # 先清掉旧的 fixture 行再导入
```

fixture 行标记 `account='fixture'`，`/api/events` 会返回 `mode: "fixture"` 与
`demo_reference_at: "2026-12-01T00:00:00+08:00"`（可按配置修改），
`last_sync_at` 仍为 `null`。旧样例的 `2026-12-02` 活动日期保持原样；演示筛选
**仅**相对于注明的固定参照时钟。真实模式只用当前实际时间。
演示数据**不会**写真实同步成功时间，也不算 C 的提取结果。
fixture/real 默认使用不同数据库；数据库内也有模式标记，误把同一个文件指定给另一模式会拒绝启动。
既有 `data/campus_radar.db` 可能含混合数据，先备份人工核对；本轮不自动迁移或删除旧库。

## 多源接入（website / manual / wechat·wecom 本地导出，CLI）

冻结协议见 `docs/tasks/B_多源接入协议草案_2026-12-15.md`；当前已落统一来源存储 + website / manual / 用户提供导出的 wechat·wecom 本地导入适配器（尚未实现自动登录/读取）：

```sh
# 真实模式：只读公开页面，稳定 URL 作为 external_id，重复抓取更新同一来源
CAMPUS_RADAR_MODE=real CAMPUS_RADAR_DB=data/real.db python -m app.sources website https://example.edu/notice

# fixture/real：本地手动导入 JSON（用于合成/联调，不称自动来源）
CAMPUS_RADAR_MODE=fixture CAMPUS_RADAR_DB=data/manual.db python -m app.sources manual manual.json

# fixture/real：用户提供本地导出 JSON，按来源类型导入微信/企业微信（非自动读取）
CAMPUS_RADAR_MODE=fixture CAMPUS_RADAR_DB=data/export.db python -m app.sources import --source-type wechat wechat-export.json
CAMPUS_RADAR_MODE=fixture CAMPUS_RADAR_DB=data/export.db python -m app.sources import --source-type wecom wecom-export.json
```

- `website` 只读公开 http(s) 页面，不登录、不绕过验证；只提取可见文本与链接，脚本/样式/图片/附件不识别并写入 `coverage_note`；单页读取上限 5 MB，超出直接失败不截断。fixture 模式拒绝 website 抓取（避免真实内容冒充 fixture）。
- **website 配置与同步**：在本地环境变量 `CAMPUS_RADAR_WEBSITE_URLS` 配置逗号/换行分隔的公开 URL（启动时解析并校验；修改需重启）；连接 ID 固定 `website-public`。`POST /api/sync` body 可为 `{"connection_id":"website-public"}`（省略 body 仍为邮箱 `email-primary`）；成功/部分/全部抓取失败分别记为 `succeeded`、`WEBSITE_PARTIAL_FAILED`、`WEBSITE_FETCH_FAILED`，提取失败沿用 `PARTIAL_EXTRACTION_FAILED`；运行记录 `sync_runs.connection_id`，旧库升级前备份 `.pre-sync-connections-v03.bak`。`GET /api/connections` 在 real 模式配置了 URL 时追加 `website-public`，其状态与 `last_success_at` 只统计该连接；`GET /api/sync/status` 支持可选 `connection_id` 查询（无查询保持最近一次运行的全局语义，并返回运行所属 `connection_id`）。website 同步目前只由显式 API 触发，未加定时调度；`manual` 只做本地导入、不参与 sync。
- `manual` 输入为消息数组或 `{messages:[...]}`，字段 `subject/body_text/links/sent_at/received_at/external_id/channel_label/coverage_note`；未给 `external_id` 时按内容哈希生成稳定 ID；只写本地 DB。
- `import --source-type wechat|wecom` 输入为消息数组或 `{messages:[...]}`；**必填** `container_id`（群/会话稳定 ID）、`external_id`（消息稳定 ID）、`body_text`，可选 `channel_label/subject/links/sent_at/received_at/coverage_note`；固定 `account=wechat-local/wecom-local`、`source_type=wechat/wecom`，同 `(container_id, external_id)` 重复导入不新增行，内容哈希变化才重置 pending。它只处理**用户明确提供的本地导出**，不登录微信/企业微信、不扫码、不读取会话/密钥、不绕过权限；导出范围与图片/语音/附件限制由用户通过 `coverage_note` 说明；`capabilities.wechat`/`wecom` 仍为 `not_implemented`，不能把本命令称为自动接入或已完成真实来源验收。
- 旧 `sources` 表首次升级自动重建（新列 `source_type/external_id/channel_label/synced_at/coverage_note/content_hash`，通用唯一键），迁移前备份 `.pre-multisource-v03.bak`；旧邮箱 `source_id` 公式不变，迁移后 `external_id="<uidvalidity>:<uid>"`。`upsert_source(...)` 继续作为邮箱封装；`upsert_source_message(...)` 写任意来源，内容哈希变化才把 `extract_status` 重置为 pending。
- 传给 C 的 source 现在带 `source_type/data_mode/channel_label/external_id/synced_at/coverage_note`；`process_pending` 从数据库模式补 `data_mode`。
- `capabilities.website` 在 real 模式配置了至少一个 URL 时为 `ready`，否则 `unavailable`（fixture 始终 `unavailable`）；`wecom`、`wechat` 仍为 `not_implemented`。`/api/sources/{id}` 追加新字段并保留旧字段。

## 企业微信本地只读适配器（B1，CLI，仅真实模式）

B1 在“多源本地导出”之外新增**本机企业微信只读**入口。它是本地 CLI，不由常驻 Web 服务自动扫描客户端；读取固定授权账号的本地数据库快照，不读私聊/智能助手/O: 应用会话，密钥只在内存使用、不持久化、不进入来源/日志/仓库，解密副本放在临时目录并在同步结束时删除。

```sh
# 复制 backend/wecom_config.example.json 到本地 gitignored 路径并按实际账号填写；
# 保持企业微信登录，以管理员权限打开 PowerShell：
cd backend
$env:CAMPUS_RADAR_MODE='real'
$env:CAMPUS_RADAR_DB='data/real.db'
python -m app.wecom_local sync --config C:\path\to\wecom_config.json
# 可选：同步后立即调用现有 process_pending 进入 C 提取
python -m app.wecom_local sync --config C:\path\to\wecom_config.json --extract
```

- CLI 的 `--extract` 默认最多处理 100000 个 pending 来源（`--extract-limit` 可调；Python `process_pending` 默认仍是 200）。这是手动步骤，不会自动接入常驻同步；B1 的 158 条和 B2 的 4376 条都可一次覆盖。
- 配置固定 `account_dir`、`expected_self_id`、`expected_corp_id`、`expected_corp_name`；`groups_only` 必须为 `true`，`allowed_conversations` 为空表示该账号全部 `R:` 群，非空时只读列出的 `R:` 群；`lookback_hours` 默认 72，范围 1–720。`poster_ocr_conversations` 为空关闭图片 OCR，`["*"]` 表示允许的 `R:` 群；OCR 只调用本机 Windows.Media.Ocr（`app/wecom_ocr.ps1`），不联网取图。
- 来源契约：`source_type=wecom`、`account=wecom-local`、`folder=群会话 ID`、`external_id=消息稳定 ID`（服务端 ID 或表名+消息 ID）、`channel_label=群名`、`subject=""`、`body_text=文本正文`；图片消息只有在本机 OCR 有文字时入库，正文带「本机识别，需人工核对」标注；图片/语音/文件/卡片等无法识别的消息跳过并在 CLI 的统计中计数，`coverage_note` 明示媒体限制、回看窗口和密钥不落盘。重复同步由统一存储幂等去重，内容变化才重置 pending。
- 授权口径（2026-12-16 覃确认）：固定大湾区大学账号、全部 `R:` 群；私聊、智能助手、`O:` 应用不读；群聊原文可进入 DeepSeek 上下文用于提取/assistant。参考实现许可证沿用待办项目审阅结论；算法来源见 `app/wecom_local.py` 文档注释。
- **管理员终端注意（三条 fallback 在 DSH Python 下均无效，停止再加 fallback）**：进程检测尝试 `tasklist`、PowerShell `Get-Process`、直接 `EnumProcesses` 三级 fallback，但 C 实测 DSH Python 中：`tasklist`/`powershell.exe` 子进程只见 `WXWorkWeb`；`EnumProcesses` 只返回 38 个 PID、不含实际运行的 `WXWork.exe`；即使 `OpenProcess(QLI)` 能读映像名，`VM_READ`/`QUERY_INFORMATION`/`ALL_ACCESS` 也都失败，读不了进程内存。因此 **DSH shell 不可能跑通 `find_key`，管理员 PowerShell 是唯一可靠路径**；按要求不再增加 fallback（`psutil` 同理），现有 fallback 仅作普通环境兼容/诊断保留，不代表 DSH 可用。
- **真实首轮与后续验收**：2026-12-16 C 配合覃在管理员 PowerShell 完成 4 轮真实首轮验收：① `sync` 28 个 `R:` 群、3h 窗口 6 条消息、6 条 protobuf 文本、4 库 integrity ok、0 跳过；② 重跑 report 一致、sources 仍 6 无重复；③ `--extract` items_written=1、failed=0、1 succeeded+5 not_activity、1 条 general_notice「服务器重启维护通知」rev1、notifications 0、引文 bad=0；④ plain sync 再跑 status 不重置、items 仍 1、hash 一致。之后覃管理员 PowerShell 完成 **72h + OCR**：72h 28 群、335 条→158 源（156 文本+2 OCR，unsupported 161、empty 16 跳过，4 库 integrity ok）；2 张缓存图 OCR 成功，正文「海报OCR（本机识别，需人工核对）：…」；真实 DeepSeek 158 源→65 items/93 not_activity/0 failed/190s、引文 bad=0，2 条 OCR 源均 not_activity。B 未直接读取真实数据。注意：本地 venv 必须安装 requirements 中的 Pillow，否则 OCR 全部 image-unreadable；同批 156 源两次真实提取出现 66→65 items 非确定性。剩余：长期/重启/限流、版本与账号/群清单证据补全；`capabilities.wecom` 仍为 `not_implemented`，`wechat` 仍未实现，验收后的能力/前端状态更新待 A/C 决定，不声称官方 API 自动接入。
- **B1 24h 长测终态（2026-12-18）**：175 个来源、14 个活跃群；`integrity_check=ok`、failed=0、全部 `pending`；`sent_at` 范围 `2026-12-14T09:09 → 12-17T19:39`；日志无错误；仅 1 条真实 OCR 且文本不可读。长测使用本地 main `1ed6842`。

## 微信个人号本地只读适配器（B2 P1，CLI，仅真实模式）

B2 P1 新增 `app/wechat_local.py`：读取**本人授权微信账号的全部群聊（`@chatroom`）**，私聊/其他账号不读；不读真实数据，P2 真实首轮等覃管理员 PowerShell 配合。密钥不落盘、解密副本临时隔离；微信密钥扫描复用参考 `wcdb_key_tool_local.py` 的内存扫描（已 vendored 为 `app/wechat_keytool.py`，仅内存、禁止保存 key/passphrase），管理员 PowerShell 是唯一可行路径。

```powershell
# 复制 backend/wechat_config.example.json 到本地 gitignored 路径并填写真实值
cd backend
$env:CAMPUS_RADAR_MODE='real'
$env:CAMPUS_RADAR_DB='data/wechat-real.db'
python -m app.wechat_local sync --config C:\path\to\wechat_config.json
# 可选：同步后走现有 process_pending -> C 提取
python -m app.wechat_local sync --config C:\path\to\wechat_config.json --extract
```

- CLI 的 `--extract` 默认最多处理 100000 个 pending 来源（`--extract-limit` 可调；Python `process_pending` 默认仍是 200）；B2 的 4376 条全量提取不会停在 200，但属于手动步骤，不会自动接入常驻同步。
- 配置：`wechat_dir`（`xwechat_files/<wxid>/db_storage`）、`self_wxid`、`lookback_hours`（默认 72，1–720）、`poster_ocr_conversations`（默认 `["*"]` 所有群；空关闭）、`node`（Node 22+，用于解码 zstd 正文）。**B2 配置没有 `allowed_conversations` 群白名单字段**；当前授权范围由 helper / rows bridge 每次显式传入的 `--allowed-folder`，或产品 auto source 已保存的群范围决定（当前为两个授权群）。不能因配置缺少字段就退化为“读取全部群”；旧的“按覃确认读取全部群”说法不再适用于当前两群范围。直接运行 `wechat_local sync` 的旧全量行为不作为当前两群授权依据；私聊/其他账号排除；`self_wxid` 必须匹配账号目录名。
- SQLCipher4 解密：`verify_enc_key`、逐页 AES-256-CBC 解密、临时副本 SQLite `integrity_check`；原库不改；解密输出只在临时目录并在同步结束删除。密钥扫描失败时拒绝运行，不能再靠 DSH Python fallback。当前还读取稳定 DB + `-wal` 快照，校验标准 WAL 头/帧校验和，只合并已提交帧后再解密；合成测试覆盖提交前缀/坏校验和，真实 WeChat WAL（preallocated/stale 帧、与 P2 数据差）仍待覃环境验收，不能写成已完成。
- 来源契约：`source_type=wechat`、`account=wechat-local`、`folder=群 @chatroom`、`external_id=<群>:<local_id>`、`channel_label=群名`、`subject=""`、`body_text=文本/占位/OCR`；文本类型 1 解析，`49` 应用消息解析为描述/占位，图片 XML 同时支持 `<md5>`/`<hdmd5>` 标签及 `md5="..."`/`hdmd5="..."` 属性；图片在本机授权缓存命中并通过 Windows.Media.Ocr 时写入「本机识别，需人工核对」，未命中/OCR 失败为占位；语音/视频/表情/文件/卡片等为明确占位并写入 `coverage_note`；`sent_at` 用 Asia/Shanghai ISO；重复同步幂等，正文变化才重置 pending。
- **B2 24h 长测终态（2026-12-18）**：5423 个来源、20 个活跃群；`integrity_check=ok`、failed=0、全部 `pending`；唯一 source_id 5423、唯一 content_hash 5396（存在跨群同内容）；`sent_at` 范围 `2026-12-14T00:52 → 12-17T23:53`；日志无错误；真实 OCR 0（V2 未支持）。长测使用本地 main `1ed6842`。
- 参考实现/许可：`wechat_keytool.py` 从团队审阅的脱敏 `weixin-todo` 的 `wcdb_key_tool_local.py` 截取（上游 `TANGandXUE/wcdb-key-tool`），只用于内存取密钥；`wechat_zstd_bridge.mjs` 来自同一参考项目；正式发布保留来源/署名。Node 22+ 与 Pillow 是运行/OCR 依赖；`wechat_config.json` 已加入 `.gitignore`。
- **B2 OCR 当前明确未支持 WeChat 4.1 V2 图片缓存**：C 的真实样本显示 V2 `.dat` 头为 `07 08 56 32 08 07`，需 AES-128-ECB + 明文 + XOR（账户级 16 字节密钥），现有旧版单字节 XOR 解码和数字文件名映射都不支持；`recognize_path_map` 返回 `image-unreadable/OSError`。因此 OCR=0 不能只归因于“没有缓存图”，B2 OCR 继续按未验收；后续实现需真实样本和授权环境。
- **真实 P2 首轮（2026-12-16，覃管理员 PowerShell；B 记录）**：密钥扫描 5 个 Weixin PID、20/20 salt 匹配；72 个 `@chatroom` 群、72h 4376 条消息（text 2840、app 626、image 256、system 95、unsupported 559；placeholder 1536）；3 库 integrity ok；活跃来源群 25；图片 OCR **0 命中**（按 XML md5 路径的候选命中 0；后续确认存在但当前不支持解码的 WeChat 4.1 V2 `.dat` 缓存，按占位）。C 抽样 50 条真实 DeepSeek：1 item / 49 not_activity / 0 failed / 48s / bad_quotes 0（当时全量未跑；2026-12-17 全量结果见下）。**完整提取结果（2026-12-17，C 环境）**：4376 条全量提取已跑完（等价 `process_pending(limit=100000)`，3744.7s）：170 succeeded + 4195 not_activity + 11 failed；items_written=171（1 源 2 items）、引文 bad=0；kinds 131/19/12/9。11 failed 全是 `[链接]/[拍一拍]/[小程序]`；其中 6 条重跑 success/0 items（模型波动），5 条为 `action_url` 与含 `&amp;` 的源 URL 不可追溯，C #83 校验层归一化后真实重跑 5 条全部通过；原始全量 run 的 170/4195/11 记录保留，重跑结果单独记录。详细评估见 HANDOFF 顶部，`action_url` 校验/HTML 实体归一化由 C 在 `app/extraction/**` 处理。**未验收**：真实 OCR（WeChat 4.1 V2 `.dat` 当前未支持；按 XML md5 检索候选命中 0，但本机已确认存在 V2 缓存文件）、WAL/最新事务（标准帧代码已补，真实 WeChat 兼容性仍待验收）、长期/重启/限流；`wechat` 仍 `not_implemented`，连接/前端待 A/C 决定。

## 真实只读读一封邮件（CLI）

```sh
python -m app.mail.cli --uid 42          # 打印主题、发送/接收时间、链接和完整正文
python -m app.mail.cli --uid 42 --json   # 同样的信息，JSON 形式
```

只做 `SELECT ... readonly` 与 `BODY.PEEK[]`，不会标记已读、不会移动或删除邮件。
使用 `ssl.create_default_context()` 的系统可信根进行证书链和主机名验证；
证书出错会拒绝连接，不设置 `CERT_NONE` 或关闭主机名校验。本轮仅用模拟连接测试，
**没有实际读取真实邮箱或验证真实服务器证书**。

真实同步在进程重启后会将上次遗留的 `running` 标记为 `failed` / `SYNC_INTERRUPTED`；
已入库未成功提取的来源保留待重试。手动再调用 `POST /api/sync` 可启动新任务，
不会因为旧任务永久占用；这一恢复基于单进程本机运行。

周期同步：设置 `CAMPUS_RADAR_SYNC_SECONDS>0` 后，后台线程按间隔调用与 `POST /api/sync` 相同的入口。
每次 tick 先判断：fixture 模式、已有运行中的任务，任一成立就**跳过且不报错**；在邮箱与 website 都已配置时，选择最近一次运行开始时间更早的连接（从未运行者优先），两者交替执行，不会互相饿死；只配置其中一个时调度该连接。邮箱凭据或扫描范围缺失时，若 website 已配置仍会调度 website；都没有可调度来源时沿用 `mail_not_configured`/`scan_bounds_not_configured`。竞态下另一个调用已启动时也按 `already_running` 处理。单次失败不会终止循环，也不会伪造成功时间。fixture 模式始终不抓取真实邮箱或 website。

## API（默认 `http://127.0.0.1:8000`）

| 接口 | 说明 |
|---|---|
| `GET /api/items` / `GET /api/items/{id}` | v0.2 事项查询：活动、学习任务等已可由 `extract_items` 入库；列表支持 `kind`、`relevance`、`user_status`、`q`、`from`、`to`、`include_inactive`；每条追加 `change_candidate`（候选类型/目标/状态、`acceptable`、取消的只读 `impact_preview` 与 `impact_token`），`change_info` 保持兼容 |
| `PATCH /api/items/{id}/user-status` | `{user_status}`，允许 undecided/interested/ignored/completed；旧活动同步更新旧状态，来源 revision 不因用户操作变化 |
| `POST /api/items/{id}/change-decision` | `{candidate_id,decision,item_revision,impact_token?}` → `{candidate,results}`；accept update 合并进唯一同 kind 目标并删除通知项（返回 `merged_into`），不复制 evidence、不自动确认日程；accept cancellation 原子取消目标/关联日程/pending-failed 提醒（保留 submitted/processing、原通知与个人状态）；同决策重放返回首次响应，过期 revision/反向决策 409，取消的影响快照变化 409 `IMPACT_CHANGED` 并返回新预览 |
| `GET/PATCH /api/preferences` | 读取/部分更新单用户偏好；校验时区、可用日期区间、安静时段和通勤缓冲 |
| `GET /api/schedule` | 按 `from`/`to`（含区间重叠）查询手动课程、个人时间和已确认事项 |
| `POST /api/schedule` | 创建带明确起止时间的 `course`/`personal`/`accepted_item`；accepted_item 校验当前 item revision；B2 不接收 reminders |
| `PATCH /api/schedule/{id}` | 部分更新 `title`/`start_at`/`end_at`/`status`，可带 `item_revision`；校验当前事项版本并在成功后**写回该版本**，过期或事项不存在 409；改期或取消会撤销该日程未发送的提醒；仅确认新 `item_revision`（时间不变）时作废该日程**旧版本**的未发送提醒，新版本提醒与已提交/处理中的记录保留 |
| `DELETE /api/schedule/{id}` | 取消日程并撤销未发送提醒，204；重复删除仍 204；不存在 404；不删除来源与事项 |
| `POST /api/reminders` | `{item_id,schedule_id?,item_revision,channel,due_at}`；同键重复提交返回已有记录（200），首次 201；revision 过期或日程已取消 409 |
| `GET /api/reminders` | 支持 `item_id`、`schedule_id`、`status`；返回 `{items}` |
| `DELETE /api/reminders/{id}` | 取消未发送提醒 204；已提交或已取消 409；不存在 404 |
| `GET /api/notifications` | `{items,total}`，支持 `unread_only`；`kind` 为 `reminder` 或 `change` |
| `PATCH /api/notifications/{id}/read` | 标记已读并返回通知；不存在 404 |
| `GET /api/web-push/config` | VAPID 配置完整且推送依赖可用时返回 `{public_key}`；否则 503 `PUSH_NOT_CONFIGURED`；不返回私钥 |
| `POST /api/web-push/subscriptions` | 浏览器 PushSubscription 形状 `{endpoint,expirationTime,keys:{p256dh,auth}}`；新 endpoint 201、重复 200 并更新 keys，返回 `{subscription}`；响应不含 endpoint/keys |
| `GET /api/web-push/subscriptions` | `{items,total}` 仅元数据（id/status/failure_count/时间戳），不含 endpoint/keys |
| `DELETE /api/web-push/subscriptions/{id}` | 204 幂等（不存在也 204）；删除后同 endpoint 再提交会新建记录 |
| `GET /api/events` | `q`（名称/地点不区分大小写子串）、`category`（精确）、`from`（含）、`to`（不含），返回 `{items,total,last_sync_at,mode,demo_reference_at}` |
| `GET /api/events/{id}` | 单个活动，未找到 404 |
| `GET /api/sources/{source_id}` | 来源：旧字段（主题、`sent_at`、`received_at`、**完整** `body_text`、`links`）保留，追加 `source_type/external_id/channel_label/synced_at/coverage_note/data_mode` |
| `POST /api/sync` | 202 `{job_id,status,connection_id}`；可选 body `{connection_id}`（默认 `email-primary`，website 为 `website-public`）；后台执行，同一实例不并发启动；fixture 返回 409 `SYNC_DISABLED`，未知连接 404 `CONNECTION_NOT_FOUND` |
| `GET /api/sync/status` | `{status,last_success_at,pending_count,error,mode,demo_reference_at,job_id,connection_id}`；可选 `?connection_id=`（按连接过滤，未知 404），无查询返回最近一次运行 |
| `GET /api/capabilities` | `{schema_version:"0.2",data_mode,features}`：`items`、手动 `schedule`、`notifications`、旧活动/来源为 `ready`；`web_push` 在 VAPID 配置完整且 `pywebpush` 可用时为 `ready`，否则 `unavailable`；`website` 在 real 模式配置了 `CAMPUS_RADAR_WEBSITE_URLS` 时为 `ready`，否则 `unavailable`；`wecom`、`wechat` 为 `not_implemented`；recommend、chat、email_push 为 `not_implemented` |
| `GET /api/connections` | `{items:[{id,source_type,label,status,last_success_at,coverage_note}],data_mode}`；real 模式配置 website URL 时追加 `website-public`，不虚构未配置的微信/网站；fixture 仍只报邮箱合成状态 |
| `POST /api/assistant/recommend` | `{query,window_start?,window_end?,max_results?}` → `{data_mode,suggestions,warnings}`；仅使用本地 `items` 候选，不写入任何表 |
| `POST /api/assistant/chat` | `{message}` → `{data_mode,answer,citations,suggestions,warnings}`；引文需属于候选 `source_ids` 且逐字见于来源正文**或主题** |

assistant 接口默认关闭（`CAMPUS_RADAR_ASSISTANT=off`）：关闭时返回 `503 ASSISTANT_DISABLED`，capabilities 的 `recommend`/`chat` 为 `not_implemented`。开启后若 `app.assistant` 不可用，返回 `503 ASSISTANT_UNAVAILABLE` 且能力为 `unavailable`；C 的规则基线（#11 `3de0488`）已在 `main`，合并本分支后即可开启。B 会在返回前再次核对：建议只能引用本次候选 ID，引文必须属于候选来源且逐字出现在该来源正文或主题，否则隐藏并写入 `warnings`。**若 C 给出的引文全部未通过核对，事实答案不再返回**，改为明确的证据不足回复并撤销全部操作建议；C 自己给出的证据不足拒答原样保留。部分引文有效时保留答案与有效引文。查询本身不保存日程、提醒或用户状态。当前实现是 C 的本地规则基线，不是模型结论。

提醒只做持久化：`delivery_status` 在无发送器时为 `unknown`。幂等键为 `item/schedule/revision/channel/due_at`；**只有 `due_at` 已到且不在退避窗口内**的提醒才会被领取，未来提醒不会被提前派发；失败按 1/5/15/60/180 分钟退避，5 次后置 `failed` 并**不再领取**；投递中途抛异常会回滚该次写入再进入退避；重启时 `processing` 回到 `pending` 并保留「结果未知」语义。邮件发送成功后仍为 `unknown`（SMTP 接受 ≠ 已读）。

Web Push（协议草案见 `docs/tasks/B_WebPush订阅与发送协议草案_2026-12-15.md`）：订阅存 `web_push_subscriptions`（首次加表前备份 `.pre-web-push-v03.bak`；endpoint UNIQUE，存 p256dh/auth，不日志不回显）。VAPID 配置为 `CAMPUS_RADAR_VAPID_PUBLIC_KEY` / `CAMPUS_RADAR_VAPID_PRIVATE_KEY` / `CAMPUS_RADAR_VAPID_SUBJECT`（私钥只进本地 `backend/.env`），TTL 为 `CAMPUS_RADAR_PUSH_TTL_SECONDS`（默认 3600），发送依赖 `pywebpush`。本地生成密钥：`cd backend && python -m app.web_push generate --subject mailto:you@example.invalid`（输出三行 env 值；私钥只应写入本地 `backend/.env`，不提交/不共享；轮换后旧浏览器订阅需撤销并重新订阅；脚本不会自动改 `.env`）。派发循环只有在 VAPID 配置完整、依赖可用**且存在 active 订阅**时才注册 `web_push` handler；否则 `web_push` 提醒保持 pending、不消耗 attempts。载荷 `{title,body,tag:"reminder-<id>",url:"/#inbox/<item_id>",data:{kind:"reminder",reminder_id,item_id}}`；成功仅表示推送服务接受，提醒记 `submitted`、`delivery_status=unknown`，不写消息中心、不自动标已读；推送服务 404/410 把订阅置 `invalid`；部分设备成功仍记 submitted（不重试以免重复推送）；全部失败按既有退避并在 5 次后 failed，错误只写异常类型、不含 endpoint/密钥/服务器响应。

变更通知：来源内容变化使 `items.revision` 递增时，在同一事务里写一条 `kind=change` 消息中心记录（ID 为 `ntf_change_<item_id>_r<revision>`，重复读取或重试不会生成第二条）。正文只列用户可见字段（标题、类型、时间、地点、参与条件、链接、摘要、审核状态、生命周期状态）的「旧值 → 新值」，最多 4 项，摘要按 60 字截断；仅内部字段（证据引文、复核理由、变更候选）变化时仍升版本但**不**通知，避免同一事实的重复提取刷屏。已确认日程不会被静默改写：`schedule_entries` 保留自己的标题与时间，A 可用 `schedule.item_revision < items.revision` 判断存在待确认的更新；确认新版本时作废旧版本未发送提醒已实现，自动改写行程标题/时间与「待确认更新」闭环仍属下一批。

变更候选：同步在 `save_items_for_source` 后为来源内事项调用 C 的 `suggest_item_links(draft, candidates)`（候选集：显式 ID 优先 + 同 kind active，按标题精确匹配/时间接近/最近更新排序，上限 20，传 8 个字段；输出 ID 必须 ⊆ 候选集，只收 update/cancellation；C 不可用/失败不改已有候选、不把来源标 failed，只写服务端日志）。候选存 `change_candidates`（确定性 ID 含通知项 revision；pending→accepted/rejected/superseded；已决策不被重同步覆盖），首次加表前备份 `.pre-change-candidates-v03.bak`。`GET` 的 `change_candidate.acceptable` 要求单一、同 kind、active 目标（update 还要求通知项未被日程引用）；取消的 `impact_preview` 列出将取消的日程与 pending/failed 提醒（日程关联 + 事项级，提醒按 id 去重），`impact_token` 绑定完整对象集合（非仅数量）。决策接口在单个 `BEGIN IMMEDIATE` 事务内按固定顺序检查、先处理重放；取消接受时重算影响，不一致返回 409 `IMPACT_CHANGED` 与新预览且无副作用；update 接受不复制 evidence（目标 evidence 清空、来源保留）、合并来源与通知指向目标并删除通知项；cancellation 接受只作废 pending/failed 提醒、保留 submitted/processing，事项级提醒仅在 cancellation 作废；reject 只改候选状态。详见 `docs/tasks/B_变更候选接受拒绝_协议草案_2026-12-15.md`。

B2 第四批把 C 的 `extract_items` 接入同步：活动、学习任务等统一进入 `items`，活动同时以**相同 ID** 投影到旧 `events`，因此 `/api/events` 继续可用且不会产生重复的 `item_legacy_*`。事项 ID 由来源与候选序号稳定生成，重复同步更新同一行；`revision` 只在来源内容变化时递增，用户状态变化不会改版本。旧数据库第一次加表前自动生成同目录 `.pre-items-v02.bak`，SQLite backup API 包含已提交的 WAL 数据；备份已存在但迁移未完成时拒绝覆盖。回滚须先停服务，检查备份后将其恢复为原 DB 路径，保留备份并确认模式；不要在运行中直接复制 WAL 文件。preferences、schedule 属另一分支，B3 才做邮件发送和持久提醒。邮箱账号与专用密码绝不进入连接状态响应。
在 real 模式，只有设置凭据不等于连接已验证：未同步为 `disconnected`；
配置缺失为 `not_configured`，正在同步为 `syncing`，最近同步失败为 `error`，
成功且范围明确的同步才报告 `connected`。当读取范围内确实没有消息，会在
`coverage_note` 明确说明；fixture 模式一律是未连接真实邮箱。

错误统一为 `{"error":{"code":"...","message":"..."}}`，非 2xx；不用空数组掩盖异常。
`status` 取 `idle` / `running` / `succeeded` / `failed`；`pending_count` 是按来源统计的
“已入库但尚未成功提取”的数量（含失败待重试）。

排序：默认已知开始时间升序、同时间按 id；未知开始时间的活动排在已知未来活动之后。
显式传 `from`/`to` 时只返回能判断区间的活动（`start_at` 已知的）。

## 接入 C 的提取模块

后端通过 `app.extraction_adapter` 调用 C 的公共入口：

```python
from app.extraction import extract_items, ExtractionUnavailableError, ExtractionValidationError
```

- v0.2 结果 `{schema_version:"0.2", items:[...]}` 写入 `items`；`activity` 另外投影到旧 `events`。
- 旧 v0.1 结果 `{is_activity, events}` 仍被接受，供旧调用方与回归测试使用。
- 模块不存在或没有模型配置 → 来源标记为失败、`status=failed`，并给出原因；
  **不会**伪造事项，也不会在 C 的目录里写替代实现。
- 结果形状不合法（`items` 不是数组、条目不是对象等）→ 同样判失败。
- 测试可用 `set_extractor(fn)` 注入假提取器；也可用 C 的 `set_model_client(fn)` 走真实校验后入库。

C 合并后，`backend/app/extraction/__init__.py` 出现即可自动生效，无需改本仓库其他代码。

## 测试

```sh
python -m pytest -q
```

覆盖：同来源重复导入不重复建活动、一来源多活动、提取失败与重试、非活动来源、
IMAP 失败状态、缺配置、排序与未知时间、`from`/`to` 边界、404、fixture 模式拒绝同步，
以及 B1 的证书与主机名校验、模式隔离、固定演示时钟、重启恢复和异常脱敏。
真实邮箱与真实模型**不在单测中**，见 `HANDOFF.md`。

## B1 演示命令（PowerShell）

```powershell
cd backend
$env:CAMPUS_RADAR_MODE = 'fixture'
# 若之前在 real 模式设置了数据库路径，先移除覆盖，使其使用 data/fixture.db
Remove-Item Env:CAMPUS_RADAR_DB -ErrorAction SilentlyContinue
python -m app.fixtures --reset
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`GET http://127.0.0.1:8000/api/events` 的响应必须同时有
`mode: fixture`、`demo_reference_at: 2026-12-01T00:00:00+08:00`、
`last_sync_at: null` 和未改日期的合成活动。

## B2 后续增量计划（尚未实现）

1. `/api/capabilities` 与 `/api/connections` 已在 B2 首批实现；已验证范围见
   `HANDOFF.md`。不把配置了凭据或 C 模块存在误报为真实模型/邮箱联通。
2. 备份并迁移数据库，增加 Item 及版本，与 C 的 `extract_items` 接入；
   `events` 仍作为 activity 投影，不把学习任务塞进旧活动接口。
3. 按 v0.2 契约增加 items、preferences、schedule 与明确日期区间导入；
   需要 A/C 对齐接口及样例，不在首批 B2 返回假成功。

## 已知限制（第一轮）

- 附件与图片 OCR 不支持；只保留 MIME 正文与链接。
- 跨邮件同一活动的合并未实现（留到下一轮）。
- 兴趣偏好、个人报名状态接口属第二轮，本轮不返回虚假保存成功。
- 无真实凭据时不进行真实邮箱读取，见交接记录。
