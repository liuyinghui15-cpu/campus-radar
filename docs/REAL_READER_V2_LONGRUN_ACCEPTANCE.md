# 真实 reader、V2 OCR 与长期验收协调清单

本清单用于 A 协调 B、C 和覃的真实环境验收。当前 main 为 `1b48b9b`，已包含 #116、#118、#120、#121、#122。#114 保留非合规历史诊断 Draft 状态。各次真实运行按自身 code_commit 记录，当前合并状态与真实验收进度分别追溯。

## 当前结论

| 范围 | 当前状态 | 可以写成已验收的证据 |
| --- | --- | --- |
| `wechat` / `wecom` 自动 reader | 未接入，默认 `AUTO_SOURCE_ADAPTER_UNAVAILABLE`，能力保持 `not_implemented` | 获授权环境中真实 reader 运行记录、读取范围审计和失败状态 |
| B1 企业微信 | 有历史首轮和 24 小时记录；持续读取、增量、重启、断网、限流仍未完成 | 覃管理员 PowerShell、固定企微账号、已确认 `R:` 群范围和脱敏结果 |
| B2 个人微信 | 覃于 2026-12-22 用 main `2cc6e7a` 在授权两群完成 helper 首轮：137 条、3 个数据库 WAL integrity ok、OCR=0；结果已记在本 PR。该 helper 证据不等同于 rows_bridge 或 auto reader 运行 | 产品 `backend/wechat_config.json` 仍指向旧路径，须覃在本机更新；增量、暂停/重启、断网、长测未验收 |
| V2 解码与辅助 OCR | 覃在 main `c06d7ad` 的管理员运行由 B/C 回传，109 decoded、0 unsupported、0 corrupt，checker `ok=true`；OCR 60 ok、49 empty、0 failed；人工 confirmed 28、rejected 32，60 条均保留 needs_review | 本批 109 条的解码验收通过；OCR 按辅助功能记录。11 条逐来源输出的核对已回传，存在事实错误、缺字段和重复来源，独立事项数待匹配；V2 全链继续待完成 |
| Web Push / SMTP | Web Push：A 已回传锁屏、第二设备、离线恢复和真实 404/410 失效订阅通过；`delivery_status=unknown` 保持正确语义。SMTP 真实限流仍未验收 | Web Push 记录见 `frontend/WEB_PUSH_HANDOFF.md`；SMTP 受控测试邮箱的真实限流和退避记录 |

A 已按团队授权完成 #116（066a938）、#121（c49d26d）、#120（8651df9）合并。#120 同步 main 后的唯一手工冲突位于矩阵顶部状态行，由 A 核对；C 的内容批准绑定 ccae324，A 的同步后批准绑定 e922879。三个合并前的 CI 均全绿。集成后本机后端 516 passed、5 subtests，含 1 条 Starlette/httpx 依赖弃用 warning。#122 评估方案已合入 1b48b9b，包含独立角色、一对一匹配和模型重复性控制。

## 2026-12-23｜当前管理员 OCR 与人工复核（B/C 脱敏回传）

- 执行人为覃泽州，代码为 main `c06d7ad`，范围为授权两群的 109 条 mapped 样本。B/C 回传 `decoded=109`、`unsupported=0`、`corrupt=0`、checker `ok=true`。C 此前另核验 44 条 HEVC 输出均为 RGB，5 条双 VPS alpha 输出与第二 VPS 主画面逐字节一致。
- 管理员 OCR 为 `ok=60`、`empty=49`、`failed=0`，对应 `needs_review=60`、`not_applicable=49`。44 条 HEVC 中 42 条 OCR ok，2 条 empty（R-V2-018、R-V2-022）。先前非管理员 failed=109 的运行保留为历史环境诊断，当前统计使用本轮管理员报告。
- 本轮 60 条人工决策为 confirmed 28、rejected 32。其中原 18 条重新核对后为 10/8，新 42 条为 18/24。旧决策没有直接沿用。人工决策作为私密复核记录保存，报告 review_status 继续保持 needs_review，OCR 文本继续标注“本机识别，需人工核对”。
- 5 条 alpha 的人工分项为 R-V2-037 confirmed、R-V2-057 rejected、R-V2-072 confirmed、R-V2-078 rejected、R-V2-084 rejected，共 confirmed 2、rejected 3。
- C 对 60 条 OCR 文本进行下游抽取观察，60/60 status=ok，合计 11 items。confirmed 28 条中有 6 条来源产出 6 items，rejected 32 条中有 5 条来源产出 5 items（R-V2-009、031、059、068、078）。输入仅含 OCR 文本，缺少伴随消息上下文；status=ok 记录处理完成。逐项核对、重复来源及未决事项见下文。
- C 已回传 11 条 OCR 来源输出的逐项核对。下表记录 5 条 rejected-OCR 来源的脱敏发现，全部继续 needs_review。

| sample_id | C 对图片与事项的核对结果 | 当前处理 |
| --- | --- | --- |
| R-V2-009 | 事项主体真实，字数要求存在事实错误，输出为 1,000–500，图片为 1,000–1,500 | 记录事实错误，等待人工修正与再次确认 |
| R-V2-031 | 图片为 speaking test 主题列表，重复 3 次提取分别产生 1/0/0 条事项，C 标记疑似误抽及不稳定 | 保留原始计数回传与重新捕获记录，原三次 raw 缺失；待事项纳入裁决 |
| R-V2-059 | 与图片主体一致，C 暂未发现事实错误 | 保留 OCR rejected 与 needs_review，后续按事项规则独立核对 |
| R-V2-068 | 与图片主体一致，C 暂未发现事实错误 | 保留 OCR rejected 与 needs_review，后续按事项规则独立核对 |
| R-V2-078 | 与图片主体一致，C 暂未发现事实错误 | 保留 OCR rejected 与 needs_review，后续按事项规则独立核对 |

- 6 条 confirmed-OCR 来源输出的核对结果如下。C 暂未发现事实错误或明显误抽，字段完整性和重复来源继续单列处理。

| sample_id | C 对图片与事项的核对结果 | 当前处理 |
| --- | --- | --- |
| R-V2-074 | 图片为四级备考分享会，日期、时间、会议号和二维码可见；输出标题漏“会”，时间和链接留空 | 等待人工补全并确认，保留 needs_review |
| R-V2-088、R-V2-089 | 两张图片尺寸或格式不同，内容为同一聊天文本，均抽出同一分组提醒；暂未发现事实错误 | 记录为同一重复来源组，后续按冻结规则匹配 |
| R-V2-091、R-V2-104 | 图片字节与 OCR 文本相同，均抽出 Unit 1 homework；暂未发现事实错误 | 记录为同一重复来源组；R-V2-059 也是同一幻灯片内容，其 OCR rejected 决策继续保留 |
| R-V2-102 | 群聊答疑通知，地点、名单和相对时间与图片一致，暂未发现事实错误 | 保留 needs_review，后续按事项规则独立核对 |

- 11 items 为本轮逐来源输出条数，存在 088/089、091/104 重复来源。C 回传严格重复分组为 DUP-A（088/089）与 DUP-B（091/104），11 个输出折叠为 9 组。059 与 091/104 保留相同幻灯片内容关联，059 单列。9 组记录重复来源折叠计数，最终有效事项数仍须逐组核对事实错误、字段完整性及纳入规则。
- B/C 已补充 R-V2-031 的同条件重复运行定位。相同代码 c06d7ad、模型、prompt 与输入，temperature=0，未传 seed/top_p，原三次输出为 1/0/0，重新捕获三次为 0/1/1；validation 全部通过，raw 存在空 items 和 general_notice 两种。B 归因为模型输出波动。原三次 raw 缺失，重新捕获 raw 由 C 私密保存；原始序列仅保留回传记录。031 继续 rejected/needs_review，评估记录重复运行、方差、参数和输出 hash。

- A 确认按两个阶段记录。本批解码按图像输出和主画面证据验收；OCR 作为辅助功能，逐字准确率另行评估。32 条 rejected 保留拒绝决策，模型产出事项不改变人工 OCR 结论。OCR 文本继续作为待人工核对材料保存，可信正文准入继续要求独立证据。
- A 接收的是 B/C 脱敏汇总，未访问原图、原始 OCR、私密 CSV 或管理员运行环境。V2 全链、真实 reader 长期/重启/断网/WAL 和 SMTP 限流继续待验收，wechat/wecom 保持 not_implemented。

## 2026-12-22｜授权两群 V2 旧代码运行（C 脱敏回传）

- C 在管理员 PowerShell 使用代码 `2cc6e7a` 运行授权两群 109 条最终 mapped 样本，`key=derived`（仅记录指纹，不记录密钥）；校验器 `--stage key` 为 `ok=true`。结果：65 `decoded`、44 `unsupported_format`、0 `cache_mapping_missing`、0 `corrupt`。该报告早于 #118，不能代表 main `c06d7ad` 的 HEVC 解码效果。
- 65 条 decoded 包含原先 60 条 md5 JPEG、1 条 PNG（`R-V2-039`）及 4 条已验证的 type49/subtype36 小程序卡片缩略图；44 条 wxgf/WXAM 明确为 `unsupported_format`。OCR：`ok=18`、`empty=47`、`not_attempted=44`；review：`needs_review=18`、`not_applicable=91`。
- C 用同一份代码在非管理员 shell 复算，解码结果 0 mismatch。该回传是脱敏运行证据，不包含样本、密钥、原始 OCR 或路径；A 尚未在私有管理员环境独立重跑。
- 4 条 numeric 的 `local_id+create_time` 均精确命中 type49/subtype36 小程序卡片；app XML 图片引用检查通过，4 条 source_id 与存储公式逐条一致，已生成映射，不按文件名猜测。
- 18 条 OCR 已分级：6 条基本可读但有错漏，4 条只有标题或少量文字，8 条明显乱码或不可用；全部标记 `needs_review`，不能作为可信正文直接入库。
- 本节保留旧版本报告。2026-12-23 的管理员 OCR 与重新人工复核已记录在上节；后续验收使用各自绑定的代码版本和样本清单。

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

C 与覃均指覃泽州，以下分别描述技术复核和管理员执行职责，独立人员计数为一人。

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
