# 真实 reader、V2 OCR 与长期验收协调清单

本清单用于 A 协调 B、C 和覃的真实环境验收。当前 main 为 `c06d7ad`（#118 已合入；#116、#120、#121 仍开放）。#114 是样本群范围未确认的非合规诊断记录，保持 Draft、不合并。清单只定义执行顺序和证据格式，不把接口准备、合成测试或历史首轮记录写成当前完成。

## 当前结论

| 范围 | 当前状态 | 可以写成已验收的证据 |
| --- | --- | --- |
| `wechat` / `wecom` 自动 reader | 未接入，默认 `AUTO_SOURCE_ADAPTER_UNAVAILABLE`，能力保持 `not_implemented` | 获授权环境中真实 reader 运行记录、读取范围审计和失败状态 |
| B1 企业微信 | 有历史首轮和 24 小时记录；持续读取、增量、重启、断网、限流仍未完成 | 覃管理员 PowerShell、固定企微账号、已确认 `R:` 群范围和脱敏结果 |
| B2 个人微信 | 覃于 2026-12-22 用 main `2cc6e7a` 在授权两群完成 helper 首轮：137 条、3 个数据库 WAL integrity ok、OCR=0；结果已记在本 PR。该 helper 证据不等同于 rows_bridge 或 auto reader 运行 | 产品 `backend/wechat_config.json` 仍指向旧路径，须覃在本机更新；增量、暂停/重启、断网、长测未验收 |
| V2 OCR | C 在 main `c06d7ad` 对 109 条 mapped 样本重跑：109 decoded、0 unsupported、0 corrupt，checker `ok=true`；44 条 HEVC 输出 RGB，5 条 alpha 样本与先前第二 VPS 主画面逐字节一致。C 非管理员 OCR 为 `failed=109`，不是官方 OCR | 覃需在管理员环境重跑 OCR 并重新人工核对；旧代码 `2cc6e7a` 的 OCR 18/47/44 和人工决策不沿用。reader 长期、重启、断网及真实 WAL 仍未验收 |
| Web Push / SMTP | Web Push：A 已回传锁屏、第二设备、离线恢复和真实 404/410 失效订阅通过；`delivery_status=unknown` 保持正确语义。SMTP 真实限流仍未验收 | Web Push 记录见 `frontend/WEB_PUSH_HANDOFF.md`；SMTP 受控测试邮箱的真实限流和退避记录 |

当前 PR 状态（2026-12-22 检查）：#118 已合入 `c06d7ad`；#116 为 Muse 可选推荐 Draft（A head `b96e12c` 的 CI 已通过，等待 B 按新 head 复审）；#120 为 helper 证据与交接更新 Draft；#121 A 修订 head `b511b8a` 已推送，等待 C 按新 head 复审。#114 保持非合规 Draft、不合并。真实 reader、V2 OCR 和长期场景仍不因 PR 合入而全部完成。

## 2026-12-22｜授权两群 V2 旧代码运行（C 脱敏回传）

- C 在管理员 PowerShell 使用代码 `2cc6e7a` 运行授权两群 109 条最终 mapped 样本，`key=derived`（仅记录指纹，不记录密钥）；校验器 `--stage key` 为 `ok=true`。结果：65 `decoded`、44 `unsupported_format`、0 `cache_mapping_missing`、0 `corrupt`。该报告早于 #118，不能代表 main `c06d7ad` 的 HEVC 解码效果。
- 65 条 decoded 包含原先 60 条 md5 JPEG、1 条 PNG（`R-V2-039`）及 4 条已验证的 type49/subtype36 小程序卡片缩略图；44 条 wxgf/WXAM 明确为 `unsupported_format`。OCR：`ok=18`、`empty=47`、`not_attempted=44`；review：`needs_review=18`、`not_applicable=91`。
- C 用同一份代码在非管理员 shell 复算，解码结果 0 mismatch。该回传是脱敏运行证据，不包含样本、密钥、原始 OCR 或路径；A 尚未在私有管理员环境独立重跑。
- 4 条 numeric 的 `local_id+create_time` 均精确命中 type49/subtype36 小程序卡片；app XML 图片引用检查通过，4 条 source_id 与存储公式逐条一致，已生成映射，不按文件名猜测。
- 18 条 OCR 已分级：6 条基本可读但有错漏，4 条只有标题或少量文字，8 条明显乱码或不可用；全部标记 `needs_review`，不能作为可信正文直接入库。
- **未验收**：C 已报告当前 main 的 109 条 decode 结果及 5 条 alpha 主画面复核通过；其非管理员 OCR 为 `failed=109`，因此 OCR 结果尚未验收。覃需在管理员环境重跑 OCR，新输出重新人工核对，旧 18 条人工决策不沿用；OCR 文本仍须保留 `needs_review`，不得直接写入可信正文。真实 reader 长期/重启/断网/WAL 和 SMTP 限流也未验收。`wechat`/`wecom` 继续保持 `not_implemented`。

## 2026-12-22｜V2 OCR 人工最终确认（覃脱敏汇总）

- 覃对 18 条 OCR 逐条完成决策，`reviewer=覃泽州`，`reviewed_at=2026-12-22`；私密 CSV 已归档，原始 OCR 文本和图片不进入 Git。
- 汇总校验 `ready_for_final=true`：`confirmed=10`（B 级 6、C 级 4）、`rejected=8`（D 级 8）、`corrected=0`、`pending=0`。
- 该决策用于记录人工复核结果，不改变产品来源正文。18 条报告 `review_status` 继续为 `needs_review`，OCR 文本不写入可信正文。

## 2026-12-21｜V2 诊断运行（不计入合规验收）

- 覃在管理员 PowerShell 使用 main `6ac7c186` 运行；C 已用校验器确认 `ok=true`。但 C 复核发现 52 条样本来自未确认的群范围，且取样时 B2 仍按“读取全部群”运行，因此本轮只作为诊断记录，不计入合规验收。证据文件只保留在私密授权目录，仓库不保存原始样本、密钥或 JSON。
- `key_scan=derived`、`candidates=1`；52 条样本中 10 条 md5 `decoded`，42 条 numeric `cache_mapping_missing`。
- 10 条 md5 OCR：`ok=4`、`empty=6`，其中 4 条 `needs_review`；`little-text` 映射为 `empty` 是契约行为，但 `ok` 只表示识别器返回文本，不能代表人工确认准确。
- **当时未完成**：该历史诊断运行不能作为合规证据；后续授权两群正式 mapped 报告和 OCR 人工确认已单独记录在上节。#118 后的主画面/HEVC 状态以本文件当前结论为准；真实 reader 长期/重启/断网/WAL 和 SMTP 限流仍未验收。
- 因此本轮不更新 V2 或来源能力结论；`wechat`/`wecom` 继续保持 `not_implemented`。

## 角色和权限

- **A（刘颖辉）**：协调、检查授权范围、维护证据矩阵和状态；不替代客户端账号授权。
- **B**：提供管理员 helper、读取边界和 fail-closed 路径；不接收或提交密钥。
- **C**：通过私密渠道提供 V2 样本清单和账户级密钥，并复核解码/OCR 输出。
- **覃**：历史记录中的实际管理员环境提供者。使用已授权的 Windows 账号和管理员 PowerShell：B1 为固定企微账号及已确认 `R:` 群，B2 为本人微信账号的 `@chatroom` 群，排除私聊和其他账号。

管理员 PowerShell 只表示读取客户端进程和密钥所需的本机权限，不代表已经获得新的校方审批。任何额外的企业账号或群范围授权必须在记录中明确写出。

## 执行顺序

### 0. 安全和备份

1. 确认执行机器、客户端版本、账号标识、授权群范围和执行人。
2. 停止会改写数据库的操作，创建本机一致性备份；原始客户端数据库不写入。
3. 密钥只在进程内存中使用；不得写入 Git、日志、manifest 或聊天群。
4. 真实消息、解密副本和 OCR 原图只留在获授权环境；回传只用脱敏统计、错误类型和哈希。

### 1. 合成和离线门槛

先完成，不依赖真实账号：

- B1/B2 reader 未注册时，目录、手动同步和自动计划均 fail-closed。
- 选中群范围在 reader 边界生效，未选群不进入来源表。
- 相同 `external_id` 重复同步幂等；内容哈希变化只更新原来源并触发原有重提取流程。
- 运行中重复同步返回 409；暂停后任务在安全边界退出；服务重启显示 `SYNC_INTERRUPTED` 并保留已完成结果。
- 自动检查保持 60 秒及以上配置；没有 reader 时不制造周期性失败任务。

现有合成回归命令：

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
pnpm check
pnpm test:contracts
pnpm test:controlled
```

### 2. B1/B2 真实 reader

覃在管理员 PowerShell 运行 B 提供的 helper。每一轮至少记录：

- `code_commit`、helper 版本、客户端版本和执行时间；
- 账号标识的脱敏值、允许的群范围、回看窗口；
- 读取器状态、来源数、消息数、跳过/失败数量和错误代码；
- `external_id`、`content_hash` 唯一性和重复同步差异；
- 原库未修改、临时解密副本已清理、密钥未落盘；
- 是否读取 WAL、只合并已提交帧的结果及 `PRAGMA integrity_check`。

真实读取失败时保留明确状态（例如 `needs_admin`、`client_unavailable`、`error`、`recovering`），不得回退为成功或空数据。

### 3. V2 OCR

C 通过私密渠道交接 manifest 和账户级密钥。manifest 只记录脱敏标识，例如：

```text
sample_id,source_hash,account_alias,conversation_hash,filename_kind,authorized_at
v2-001,<sha256>,<alias>,<chatroom-sha256>,numeric_timestamp_t,2026-12-xx
```

验收顺序：

1. 合成 V2 头、AES-128-ECB 明文段/XOR 段样本，验证解码回环和错误枚举。
2. 验证数字文件名与 XML md5、消息附件引用的关联；缺失或歧义时 fail-closed。
3. 用授权真实样本验证解码、图片完整性和 OCR；结果正文必须带“本机识别，需人工核对”。
4. 记录成功、不可用、密钥拒绝、映射缺失和 OCR 失败的数量；不能以 0 命中推断“没有缓存”。

### 4. 长期场景矩阵

| 场景 | 最小记录 | 当前状态 |
| --- | --- | --- |
| 60 秒自动检查 | 连续窗口、每轮开始/结束、重复数、失败数 | 合成已覆盖，真实未验收 |
| 新消息/新导出文件 | 新增来源数、同 external_id 内容变化、事项变化 | 合成已覆盖，真实未验收 |
| 暂停 | 停止请求、退出边界、已完成结果保留 | 合成已覆盖，真实未验收 |
| 服务重启 | 中断任务状态、恢复后是否重复入库 | 合成已覆盖，真实未验收 |
| 断网重连 | 断网时间、失败状态、恢复后的明确重试结果 | 未验收 |
| 真实 WAL | DB/WAL 快照、提交帧、校验、来源差异 | 未验收 |
| 网站来源泛化 | 至少多个真实页面、可见文本和失败页 | 未验收 |
| Web Push 真机 | 锁屏、离线、多设备、失效订阅 | A 2026-12-22 回传通过；`delivery_status=unknown`，不代表已读 |
| SMTP 限流 | 受控测试邮箱、服务端限流响应和退避 | 未验收，不触发校园账号风控 |

## 证据回传模板

```text
run_id:
code_commit:
operator: 覃 / B / C
machine_and_client_version:
authorized_account_scope:
authorized_group_scope:
lookback_window:
reader_status:
started_at / finished_at:
files_or_databases_read:
messages_seen / sources_written / items_written:
duplicates / content_hash_changes:
restart_or_network_event:
wal_integrity_result:
ocr_result_and_manual_review_count:
error_codes:
artifacts_location: <private, not Git>
known_gaps:
```

A 只在证据齐全后更新验收结论。真实 reader、V2 OCR、`wechat/wecom` 能力状态和 SMTP 限流仍保持未验收边界；Web Push 当前结论以本文件和前端交接记录中的脱敏真实运行记录为准。
