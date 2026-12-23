# BAYMUSE 微信/企微自动同步与 V2 OCR 产品接口契约（B 提案，待 A/C 确认）

> 状态：**契约草案，未实现、未上线、未验收**。本文件只规定产品侧接口、状态语义和验收入口；不改变当前 `wechat`/`wecom` 的 `not_implemented` 状态，也不宣称 V2 解码/OCR 已完成。

## 1. 与现有 JSON 文件同步的关系

- 现有文件同步保持独立：连接 `wechat-file` / `wecom-file`，能力键 `wechat_import` / `wecom_import`，读取用户提供的规范化 JSON。
- 新增“本机自动读取”连接：`wechat-auto` / `wecom-auto`，使用现有 B2/B1 本机只读适配器；能力键仍使用 `wechat` / `wecom`，只有配置、授权、可执行条件和验收都满足时才可显示为 `ready`。
- 两类来源的 `source_type` 都是 `wechat`/`wecom`；为避免群范围/来源混用，自动读取沿用既有本机账号 `wechat-local` / `wecom-local`，文件导入继续使用 `wechat-file-<alias hash>` / `wecom-file-<alias hash>`。
- 自动读取不联网拉取微信 CDN；只读本机数据库、授权缓存与本地 OCR。B2 `.dat` V2 仍按 4.2 的边界处理。

## 2. 产品侧配置（B 提供后端，A 提供表单）

### 请求/响应模型

连接对象：

```json
{
  "source_type": "wechat",
  "connection_id": "wechat-auto",
  "mode": "auto",
  "config": {},
  "configured": false,
  "supported": true,
  "readiness": "not_configured",
  "account": "wechat-local",
  "automatic": false,
  "interval_seconds": 300,
  "revision": 0,
  "access": {
    "client": "weixin",
    "requires_admin": true,
    "key_scan": "admin_helper_only"
  },
  "group_scope": {"total": 0, "selected": 0, "saved": false},
  "schedule": null,
  "run": null,
  "last_success_at": null
}
```

- `put` 请求（最终形状，与现有 `local-sources` 一致）：

```json
{
  "config": {"wechat_dir": "C:/...", "self_wxid": "...", "lookback_hours": 72,
             "poster_ocr_conversations": ["*"], "node": "node"},
  "automatic": false,
  "interval_seconds": 300,
  "revision": 0,
  "consent": true
}
```

- 响应对象把同一 `config` 原样放在顶层 `config`，`automatic`/`interval_seconds`/`revision` 在对象顶层；不返回密钥。`PUT` 校验保存后返回连接对象。
- `wechat`（B2）配置 `config` 字段：`wechat_dir`（绝对路径）、`self_wxid`、`lookback_hours`、`poster_ocr_conversations`、`node`。
- `wecom`（B1）配置 `config` 字段：`account_dir`（绝对路径）、`expected_self_id`、`expected_corp_id`、`expected_corp_name`、`groups_only`（必须 true）、`allowed_conversations`、`lookback_hours`、`poster_ocr_conversations`。
- 配置中**不出现数据库密钥/图片 AES 密钥/密码**；密钥只在内存中使用，不能写入响应、日志或仓库。
- 保存校验：路径为绝对目录、`consent=true`、`interval_seconds ∈ [60, 86400]`、`revision` 乐观锁；运行中修改配置返回 `409`，不覆盖正在运行的任务。**无 reader 时保存 `automatic=true` 返回 409 `AUTO_SOURCE_ADAPTER_UNAVAILABLE`**；可保存 `automatic=false`，之后再接 reader。
- `requires_admin`：**B1 与 B2 均需管理员辅助进程/管理员 PowerShell**，对齐现有 `ARCHITECTURE.md`、`README.md`、`HANDOFF.md` 与 B2 P2 的管理员 PowerShell 执行记录；产品后端不能静默提权，也不能直接读取 Weixin/WXWork 进程内存。没有 reader 时返回 `adapter_unavailable`；**reader 已存在、但仍需管理员 helper 时才显示 `readiness=needs_admin`**，由覃授权后运行管理员 helper。若未来加入动态探测，必须先有可复现证据和独立测试再改这段契约；未提供前保持 `requires_admin=true`。客户端不可用或密钥不可取得时另返回 `client_unavailable`/`key_unavailable`/`key_scan_denied`。

### 建议 API（B 侧契约）

| 方法/路径 | 作用 |
|---|---|
| `GET /api/auto-sources` | 返回 `wechat-auto`/`wecom-auto` 连接对象数组（A 页面状态用） |
| `PUT /api/auto-sources/{source_type}` | 保存配置（字段见上，含 `revision`、`consent`；返回连接对象） |
| `POST /api/auto-sources/{source_type}/catalog` | 只读预读群目录，注册群 hash/标签；返回群计数与 `access/error` |
| `POST /api/sync` `{connection_id:"wechat-auto"|"wecom-auto"}` | 手动启动一次本机读取/入库/提取 |
| `GET /api/sync/status?connection_id=...` | 返回运行、错误、来源数、事项数、最近成功、plan 与 schedule |
| `POST /api/auto-sources/{source_type}/stop` `{job_id}` | 暂停自动计划并请求停止当前任务；已完成结果保留 |
| `GET/PUT /api/source-groups` | 复用现有群范围选择（按 `source_type+account`） |

- 自动任务调度沿用现有 `periodic`/`active_run` 单任务约束；`sync_runs.connection_id` 使用 `wechat-auto`/`wecom-auto`，`run_floor` 与配置 revision 防止旧成功伪装成新配置成功。
- 运行状态对象（`GET /api/sync/status`）至少包含：`status`（`idle|running|succeeded|failed`）、`job_id`、`connection_id`、`error`（`{code,message}`）、`sources_seen`、`items_written`、`pending_count`、`last_success_at`、`schedule`（`automatic`、`interval_seconds`、`next_check_at`、`revision`）、`access`、`group_scope`。

## 3. 群聊范围

- 自动读取与文件同步都使用现有 `source_groups`/`group_scopes`，键为 `source_type + account`；A 页面复用“选择群聊”页面，不在新自动接口另造第二套范围。
- 自动连接首次目录预读后注册全部授权群；未保存范围时按全部已授权群；保存范围后只处理选中群；新出现的群默认不选中；已有来源和事项不删除。
- B1 只允许 `R:` 群；B2 只允许 `@chatroom` 群；私聊/其他账号在适配器层拒绝，不进入目录/来源。
- 读取器接口固定为 `read_rows(source_type, config, settings, *, allowed_folders=None)`：
  - 无已保存范围时 `allowed_folders=None`（全部授权群）；已保存范围时传**选中群 folder 列表**；空列表表示不读取任何群消息。
  - adapter 必须只返回选中群的来源；worker 只在读取边界之后做完整来源入库，**不先读全量再过滤**。目录预读可返回全部授权群 rooms 供选择，但 `rows` 同样受 `allowed_folders` 限制。

## 4. 调度、暂停、重启、断网语义

### 4.1 自动调度

- 复用现有 `CAMPUS_RADAR_SYNC_SECONDS` 调度节奏与本地来源单任务互斥；每个自动连接有独立 `interval_seconds`，按最近开始时间公平轮转。
- **无 reader 时 `sync_tick` 跳过所有 auto 连接**，不按间隔创建必然失败的任务；无 reader 的手动同步仍可启动但 fail-closed 返回 `AUTO_SOURCE_ADAPTER_UNAVAILABLE`。`automatic=true` 的保存在无 reader 时直接拒绝（见 2）；读取器接入后才允许自动调度。
- `automatic=false` 时只允许手动同步；暂停状态持久化；服务重启后仍保持暂停。
- 自动任务运行期间不能再启动第二个同步；配置修改被拒绝；启动/停止请求需本机 owner 会话。

### 4.2 暂停/停止

- stop 将 `automatic=false`、revision+1，并通知当前本地任务停止；在文件读取/单条来源提取结束后生效。
- 已完成来源和提取结果保留；未完成来源保持 `pending`；取消运行记 `SYNC_CANCELLED`，不伪造成功。
- 进程重启时，未完成的运行按既有恢复逻辑标记 `SYNC_INTERRUPTED`；不自动重复写事项，需下一次调度或手动同步继续。

### 4.3 断网/客户端不可用

- 本机群读取本身不依赖公网；模型提取需要模型服务。B1/B2 客户端未运行、账号不匹配、key 不可取得、数据库/WAL 不可读时，运行失败并记录脱敏错误码：
  `CLIENT_NOT_RUNNING`、`ACCOUNT_MISMATCH`、`KEY_UNAVAILABLE`、`KEY_SCAN_DENIED`、`SOURCE_DB_UNREADABLE`、`V2_KEY_UNAVAILABLE`、`EXTRACTION_UNAVAILABLE`、`PARTIAL_EXTRACTION_FAILED`、`SYNC_CANCELLED`、`SYNC_INTERRUPTED`。
- 临时不可用不删除已有来源/事项；下一次调度或手动同步重试。错误响应不含密钥、正文、真实图片路径；页面显示可操作提示与重试入口。
- 断网重连的真实端到端验收仍需覃环境、真实账号/模型服务和网络切换；契约只定义状态/重试，不能据此写“真实断网重连已通过”。

## 5. A 页面状态与证据展示（前端契约）

- `readiness` 只使用下列枚举：`not_configured`、`not_implemented`、`adapter_unavailable`、`needs_admin`、`client_unavailable`、`paused`、`syncing`、`connected`、`error`、`recovering`。**`ready` 仅用于 capabilities/能力键，不作为 readiness 状态。** 无 reader 时必须是 `adapter_unavailable`（fixture 为 `not_implemented`），不能报 `needs_admin`；只有 reader 已存在且仍需管理员 helper 时才出现 `needs_admin`。

| `readiness`/状态 | 页面含义 | 可用动作 |
|---|---|---|
| `not_configured` | 尚未保存本机配置 | 配置/保存 |
| `not_implemented` | fixture/能力未实现 | 不启动真实读取 |
| `adapter_unavailable` | 当前没有本机读取器（无 reader） | 显示适配器未接入；不能误导成管理员即可用 |
| `needs_admin` | reader 已存在，但 B1/B2 仍需管理员辅助进程/管理员 PowerShell | 查看步骤、授权后重新检测；不伪装成已连接 |
| `client_unavailable` | reader 存在但 Weixin/WXWork 未运行或不可读 | 打开客户端、重新检测 |
| `paused` | 配置已保存、自动计划关闭 | 手动同步、恢复自动；显示最后成功/未完成 |
| `syncing` | 自动/手动同步运行中 | 停止、查看已入库计数；不显示旧成功为当前成功 |
| `connected` | 最近一次运行成功 | 查看来源/事项、调整群范围、暂停 |
| `error` | 最近运行失败，保留错误码/可操作提示 | 重试；不得隐藏旧错误或重复写事项 |
| `recovering` | 重启后发现中断任务（`SYNC_INTERRUPTED`） | 显示待重试；手动/自动恢复 |

- 页面至少显示：连接账号别名/本地客户端、群范围（已选/总数/未保存）、自动计划（开启/暂停、间隔、下次检查）、最近成功时间、最近运行状态/错误、来源数/事项数/待处理数。不得显示密钥、路径正文或真实群名以外的未授权内容。
- 证据展示复用来源详情：`channel_label`、`body_text`、`coverage_note`、OCR 标记、`review_status`、来源 ID/时间；V2 媒体另按 6 节的 `media` 结构显示状态与“需人工核对”，不把图片路径、密钥或未授权内容放进页面/响应。

## 6. V2 OCR 输出契约

### 6.1 状态枚举（B 输出、C/A 共同使用）

- `decode_status`：`decoded`、`unsupported_version`、`unsupported_format`、`cache_missing`、`cache_mapping_missing`、`key_unavailable`、`key_scan_denied`、`truncated`、`size_limit`、`corrupt`、`io_error`。
- WXGF/WXAM（HEVC）：通过 `imageio-ffmpeg` 或本机 `ffmpeg` 解码首帧后按 `decoded` 继续 OCR；多 VPS 分区容器取最后一个 VPS 分区作为主画面（避免把灰度/空白 alpha 分区送 OCR）；解码器缺失返回 `unsupported_format`（`error_code=HEVC_DECODER_UNAVAILABLE`），容器/转码失败返回 `corrupt`。真实转码未执行前不写成 `decoded`。
- `ocr_status`：`ok`、`empty`、`unavailable`、`failed`、`not_attempted`。
- `review_status`：OCR 文本一律 `needs_review`；无可用文本为 `not_applicable`；不得把 OCR 文本写成 `ready`。
- `coverage_note`：明确写入 `WeChat 4.1 V2 .dat` 状态、缓存类别（md5/数字文件名）、映射是否成功和本机 OCR；不写密钥/路径/原始文件名集合。

### 6.2 来源与证据对象

- OCR 成功：`body_text` 保留现有格式 `海报OCR（本机识别，需人工核对）：<text>`；`coverage_note` 带 `本机 OCR`；`review_status=needs_review`，引文仍按来源正文逐字校验。
- V2 未支持/解码失败：`body_text` 保持 `[微信图片消息]` 占位，`coverage_note` 明确“V2 解码/数字文件名映射未支持/未完成”；不得产出虚构 OCR 文本。
- 建议来源详情增加 `media` 数组（只读元数据，不含字节/路径）：

```json
{
  "kind": "image",
  "image_ref_hash": "md5/hdmd5 hash",
  "cache_class": "md5|numeric",
  "decode_status": "decoded|unsupported_version|unsupported_format|...",
  "ocr_status": "ok|empty|...",
  "review_status": "needs_review|not_applicable",
  "coverage_note": "WeChat 4.1 V2 .dat; key in-memory; local OCR"
}
```

- 现有 `sources` 表没有 media 列；具体表结构（如 `source_media`）由 B 实施时提交，不能在不改契约的情况下静默复用 `coverage_note` 以外字段。

## 7. C 的真实验收入口

### 7.1 样本清单（C 准备、B 接收）

C 可在授权本机保留 V2 文件，只把**脱敏清单**交 B/团队；真实样本文件通过授权的本地交接，不进仓库/公开群。清单字段：

| 字段 | 说明 |
|---|---|
| `sample_id` | **必填**；样本 ID（脱敏） |
| `cache_class` | **必填**；`md5` / `numeric` |
| `cache_filename` | **必填（仅私有清单）**；C 本机授权的缓存文件名，不进公开仓库 |
| `expected_decode` | **必填**；完整的 `decode_status` 枚举：`decoded` / `unsupported_version` / `unsupported_format` / `cache_missing` / `cache_mapping_missing` / `key_unavailable` / `key_scan_denied` / `truncated` / `size_limit` / `corrupt` / `io_error` |
| `group_hash` | 可选；当前 C 清单暂无 |
| `source_id` | 可选；同帧 source ID，当前 C 清单暂无 |
| `message_ts` | 可选；消息时间（ISO），当前 C 清单暂无 |
| `xml_ref_hash` | 可选；XML `<md5>/<hdmd5>` 值 |
| `numeric_timestamp` | 可选；数字文件名的时间戳 |
| `notes` | 可选；人工备注 |

**C 现阶段清单（2026-12-18，私有交接）**：共 52 条，10 条 md5 名、42 条数字名；52 条通过 V2 签名，47 条 XOR 后尾部为 JPEG `FFD9`；`group_hash`/`source_id`/`message_ts` 暂缺，账户级密钥暂无。清单和样本只通过私有授权交接，不放入仓库或群。**无密钥阶段 52 条 `expected_decode` 统一填 `key_unavailable`**；取得密钥后按实际探测结果使用上述完整枚举，不由报告方猜测。

### 7.2 样本映射规则（B 提案）

- **md5 类（10 条）**：缓存文件名主体（32 位十六进制）与同群 XML 的 `<md5>`/`<hdmd5>` 做大小写不敏感匹配；两者都有时优先 `hdmd5`。匹配不到或同 hash 多文件时标 `cache_mapping_missing`，不按顺序猜。
- **数字类（42 条）**：文件名形如 `<数字ID>_<时间戳>_t.dat`。该形式本身不包含消息/分组映射，不能凭文件名时间戳或缓存顺序推断 `source_id`；必须由 C/B 的私有映射（`source_id`/`group_hash`/`message_ts` 或单独映射 CSV）确认。未提供映射前全部标 `cache_mapping_missing`。
- **当前验收输出**：`group_hash`/`source_id`/`message_ts` 缺失时输出空值并统计未匹配数，不声明同帧对齐；10 条 md5 可在提供同群 XML 后尝试映射，42 条数字名在映射规则/数据未补齐前保持 `cache_mapping_missing`。
- **密钥与图像**：没有账户级密钥时 52 条均为 `key_unavailable`，不执行解码/OCR；取得密钥后，52 条签名通过但其中 5 条不符合 JPEG 尾部，按实际结果输出 `corrupt`/`io_error` 等，不用期望值覆盖实测。

### 7.3 验收命令/输出（B 提供，待实现）

- 计划入口：`python -m app.wechat_local v2-accept --manifest <private.csv> --cache-root <local> --out <deidentified.json>`；在 C 本机用 B 提供的代码运行，或由覃/B 在授权环境运行。
- 输出只含 `sample_id`、`source_id`、`image_ref_hash`、`cache_class`、`decode_status`、`ocr_status`、`review_status`、`source_body_hash`、`error_code`、`coverage_note`；**不输出密钥、图片字节、原始群名/路径**。如 C 需要核对识别文字，另行以授权本机方式读取，不写入公开报告。
- 验收矩阵：至少覆盖 `decoded+ok`、`decoded+empty`、`unsupported_version`、`unsupported_format`（WXGF/WXAM HEVC）、`key_unavailable`、`key_scan_denied`、`cache_missing`、`cache_mapping_missing`、`truncated/corrupt`、数字文件名映射成功/失败、OCR 需人工核对、重复二次运行幂等、无密钥/无路径泄露。
- **当前 C 已备 52 条私有清单，但 B 尚未取得样本/账户级密钥，因此 6/7 是待实现契约；不能先写 `v2-accept` 通过或把 V2 OCR 设为 ready。** 清单和真实样本只通过私有授权交接；B 获得样本/授权后实施解码和验收。

## 8. 实施顺序与当前阻塞

1. **阶段 0（本文件）**：A/C 确认连接 ID、能力键、页面状态、V2 状态枚举、验收入口；C 在同一周提供样本清单模板和验收矩阵。
2. **阶段 1（B/A）**：B 实现 `auto-sources` 配置/目录/同步/停止/恢复后端与测试；A 接入页面状态；先用注入的 fake 本机读取验证，不伪造真实环境。
3. **阶段 2（B/C）**：获得 C/覃的 V2 样本与授权环境后，B 实现 V2 解码、数字文件名映射、OCR 输出与 `v2-accept`；C 核验契约/引文/覆盖。
4. **阶段 3（B/A/C）**：真实客户端持续读取、暂停/重启、断网/客户端不可用、真实 WAL 和 V2 OCR 验收；未通过前能力保持 `not_implemented`，不写已上线。

当前明确未完成：B1/B2 管理员 helper 产品化、`auto-sources` 后端、V2 解码/数字映射/OCR、真实断网重连、客户端持续读取、真实 WAL；本契约不改变这些状态。
