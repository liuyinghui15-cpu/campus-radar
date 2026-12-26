# 交接记录：邮箱 / 存储 / API（B 首轮）

## 来信筛选与批量状态的来源摘要（A 实施）

- items 列表、详情、状态响应增量包含 `source_summaries=[{source_id,source_type,sent_at}]`，从关联 sources 读取，正文不随摘要返回；原字段保留。前端按来源发送日期筛选，避免混用事项发生时间、截止时间或个人状态更新时间。
- `.env.example` 的邮箱回看示例由 90 天改为 7 天，本机账户、配置与产品库未修改。批量状态继续复用原逐项 PATCH，服务端处理与 owner 策略沿既有接口。
- B 的 P0 后续为首次同步候选邮件数及范围预览、超过配置阈值的确认、确认后后台调度范围；P1 为有影响预览与一致性备份的旧来源清理。A 负责对应页面，C 复核真实副本与数据边界。

## 2026-12-23｜A 接收管理员 V2/OCR 与下游观察汇总

- 覃使用 main `c06d7ad`，B/C 回传授权两群 109 条 mapped 报告为 decoded 109、unsupported 0、corrupt 0、checker ok；OCR 60 ok、49 empty、0 failed，review 为 60 needs_review、49 not_applicable。
- 60 条均经本轮人工处理，confirmed 28、rejected 32。其中原 18 条重新复核为 10/8，新 42 条为 18/24。5 条 alpha 为 R-V2-037/072 confirmed，057/078/084 rejected。
- C 的 OCR-only 下游观察覆盖 60 条，status=ok 60 条，产出 11 items；confirmed 来源 6 条产出 6 items，rejected 来源 5 条产出 5 items（R-V2-009/031/059/068/078）。逐项核对结果见下文，包含伴随正文的场景继续待验收，32 条人工 rejected 保留。
- C 后续核对 5 条 rejected-OCR items：R-V2-009 字数要求存在事实错误；R-V2-031 原三次为 1/0/0，同条件重新捕获为 0/1/1，validation 全通过，B/C 定位为模型输出波动；原 raw 缺失，重捕获 raw 私密保存。R-V2-059/068/078 与图片主体一致，暂未发现事实错误。5 条全部继续 needs_review，OCR rejected 保留。
- C 已完成另外 6 条 confirmed-OCR 输出核对：074 标题漏字、时间与链接留空，等待人工补全；088/089 为同一聊天文本重复来源；091/104 为同图同 OCR，059 亦为同一幻灯片内容但人工 rejected；102 的地点、名单及相对时间与图一致。6 条暂未发现事实错误或明显误抽，继续 needs_review。11 条为逐来源输出计数，独立事项数等待冻结匹配规则后另算。详细分项见下方验收清单链接。
- A 接受本批解码验收，并按辅助功能记录 OCR。60 条报告继续 needs_review，文本继续标注“本机识别，需人工核对”，可信正文准入要求独立证据。A 仅接收 B/C 脱敏汇总，私密样本与 OCR 文本留在授权本机。
- 本节更新早期等待管理员 OCR 的历史状态。完整分项见 [真实验收清单](../docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md)。V2 全链、reader 长期/重启/断网/WAL 和 SMTP 限流继续待验收，wechat/wecom 保持 not_implemented。

## 2026-12-22｜Muse 可选模型推荐（A 实施）

- `POST /api/assistant/recommend` 追加可选 `ranking_mode=rule|model`。默认走既有规则，模型模式在 `assistant_service` 清洗结果后调用 `recommendation_model.rerank`，只对本次结果重排。
- 每项必须提供自身既有且已逐字验证的引文，理由从所选引文直接摘录。完整 ID 排列、输出字段、理由、跨事项引用和空引文校验任一失败，全部回退规则结果。时间、资格和待核对条件从原规则结果复制。
- 模型配置复用既有 LLM 环境变量。HTTP 客户端新增可选网络超时及响应预算参数，既有调用保持 30 秒默认值，推荐采用 10 秒和 64 KiB。模型错误仅返回固定状态和中文原因。
- 响应追加 `ranking`，可追溯成功或四种回退状态。模型成功时建议和顶层返回引文，页面会再读来源及当前事项核对。
- 用户显式选模型时，前端现在要求返回 `ranking.requested_mode=model`；缺少 ranking 或服务回到 rule 请求模式时停止展示候选并显示错误。选择框列出发送给模型的查询、候选 ID/标题、规则理由、待核对项和已验证引文。
- 验证入口为 `tests/test_recommendation_model.py` 及 `pnpm test:controlled`。模型离线测试包含完整 SQLite dump 对比。真实模型质量、241 条私有基线和规则质量比较继续等待团队证据。
- 原后端验证为 **502 passed、5 subtests passed**。复审修订后的前端 `pnpm check`、`pnpm build` 和 Muse 39 组受控回归通过；真实模型质量、241 条私有基线及规则质量比较继续待团队证据，详细记录见 `frontend/MUSE_HANDOFF.md`。

## 2026-12-21｜微信 V2 图片验收入口（B 记录）

- 新增 `app.wechat_v2` 与 CLI：`python -m app.wechat_local v2-accept --manifest <private.csv> --cache-root <local> --out <deidentified.json> [--scan-image-key] [--wxid]`；`v2-key-scan --sample <private.dat>` 先读取 `%APPDATA%\Tencent\xwechat\net*\kvcomm\key_<code>_*.statistic` 的 code，用 `MD5(str(code)+wxid)[:16]` 只在内存派生并验证；派生失败才回退 `Weixin.exe` 内存扫描；不打印/不落盘，只输出状态/指纹。
- 4.2.1.11 实测修复：V2 AES 段无 PKCS7 padding（跳过 unpad）；AES 与 XOR 之间的固定 16 字节 raw marker 跳过；XOR key 从尾部窗口内所有有效 `FFD9` 对及 PNG IEND 推导（支持 EOI 后 24 字节尾随），无有效尾部显式 `corrupt`；wxgf/WXAM（HEVC）通过 `imageio-ffmpeg` 或本机 `ffmpeg` 从**最后一个 VPS** 提取 HEVC 流并转首帧（双 VPS 容器避免把灰度/空白 alpha 分区当主画面），解码器缺失返回 `unsupported_format` + `HEVC_DECODER_UNAVAILABLE`；解码后用 Pillow `verify()`+`load()` 校验整张图片可读性（仅 magic 命中但读不开按 `corrupt`）；OCR `recognized`→`ok`/`needs_review`、`little-text`→`empty`、unavailable/failed 分别映射；coverage_note 使用实际 key 状态。
- 隐私/绑定：内存扫描回退必须显式 `--authorized-pid`，未提供单进程 `pid_required`、多进程 `ambiguous_process`、未知 PID `process_not_found`；V2 CLI 文件系统错误输出路径无关结构化错误码；manifest flags 统一大小写归一化，空/畸形/重复 cache 路径有回归。
- `v2-accept` 输出 `sample_id/source_id/image_ref_hash/cache_class/decode_status/ocr_status/review_status/source_body_hash/error_code/coverage_note`；无密钥如实 `key_unavailable`，md5 需 XML hash 匹配，数字名在无私有映射时 `cache_mapping_missing`；OCR 不输出 OCR 文本/图片字节/路径/密钥。
- 合成测试 `test_wechat_v2.py` 覆盖 V2 AES-128-ECB+raw+XOR 回环、无 padding、尾部 XOR、statistic code+wxid 派生、错误枚举、内存 key 候选验证、无密钥 manifest、OCR 状态、扫描 NULL BaseAddress/fake kernel32、进程绑定、manifest 大小写标志、空/畸形 manifest、重复 cache 路径和路径无关 CLI 错误；合入当时全量 `pytest -q` → **460 passed, 1 warning, 5 subtests passed**（该数值是历史记录）。
- 真实授权两群 109 条样本的最终 mapped 报告为：65 `decoded`、44 `unsupported_format`、0 `cache_mapping_missing`、0 `corrupt`；同一管理员运行的 OCR 为 `ok=18`、`empty=47`、`not_attempted=44`，`review=needs_review` 18 条、`not_applicable` 91 条。覃已完成 18 条人工决策，结果为 confirmed 10、rejected 8、corrected 0、pending 0，校验汇总 `ready_for_final=true`；OCR 文本仍保持 `needs_review`，不写入可信正文。4 条 numeric 的 `local_id+create_time` 命中 type49/subtype36 小程序卡片，XML 图片引用检查通过，source_id 与存储公式逐条一致。此前未确认群范围的 52 条样本只作诊断记录。`wechat`/`wecom` 保持 `not_implemented`。
- WXGF/WXAM 现已增加 ffmpeg/imageio-ffmpeg 转码代码与注入 runner 回归；双 VPS 容器取最后一个 VPS 分区作为主画面（对应 alpha 样本 R-V2-037/057/072/078/084）。上述 65/44 与 OCR 统计来自旧解码实现；#118 合并后尚未对当前 main 重跑授权 109 条，不能作为当前代码的验收结果。需由覃在授权管理员环境重跑并重新核对 OCR，不能把合成回归写成真实 HEVC/OCR 验收。

## 2026-12-22｜B2 授权两群 reader_helper 首轮（覃管理员，B 记录）

- 管理员 PowerShell、main `2cc6e7a`、12-21 私密当前配置：`status admin=true/ready=true`；audit `files_read=3`、`messages_seen=137`、`errors=0`、`scope_count=2`，三库 `wal_integrity=ok`。
- report：text 79 / app 32 / system 6 / image 7 / unsupported 13，OCR=0；`rows_written=137`，C 复核 137 行、137 个唯一 `external_id`。
- **范围**：B2 当前授权两群，实际使用 12-21 私密当前配置；产品 `backend/wechat_config.json` 仍指向已不存在的旧路径，覃需在本机更新为当前配置路径，不提交到仓库、不在团队群贴出路径。
- **边界**：这是真实 helper 只读首轮，不等同于 rows bridge 入库/增量、暂停/重启、OS 强停、断网重连或 auto reader 长期；当前 main 仍无 auto reader，`wechat`/`wecom` 保持 `not_implemented`。

---

## 2026-12-20｜Helper rows 接入 auto 同步/提取链（B 记录）

- 新增 `app.rows_bridge`：读取覃本机 `reader_helper --rows-out` 的私有 rows 文件，接入现有 `wechat-auto`/`wecom-auto` worker、`sync_runs`、群范围和提取链；不读客户端、不持久化密钥、stdout 只输出计数/状态/错误码。
- 命令：`python -m app.rows_bridge run --source wechat|wecom --rows <private.json> --config <real-config.json> --db <product.db> --allowed-folder ...`；`acceptance` 在临时 DB 依次运行 initial → incremental → pause → restart_recovery → offline → offline_retry。
- 范围/config：B1 仅 `R:`、B2 仅 `@chatroom`；空范围 `SCOPE_REQUIRED`、空/重复/非法 `INVALID_SCOPE`；配置未变不改写，变更需当前 `--revision`，否则 `AUTO_SOURCE_CHANGED`；运行中改配置返回 `SYNC_RUNNING`。
- 测试：`test_rows_bridge.py` 覆盖 B1/B2/空/非法范围、config revision/运行中保护、显式范围报告脱敏、run_once、增量/暂停/重启/断网序列；本修订验证全量 `pytest -q` → **469 passed, 1 warning, 5 subtests passed**。
- 等待/超时：`run` 默认 `--timeout 0` 等待完成；显式 `--timeout N` 返回结构化 `status=timed_out` + `job_id/run_status` 并请求 `stop_auto_sync`，不再把长提取误报成 `SYNC_FAILED`；补 `test_wait_for_run_timeout...` 与 `test_run_once_timeout_requests_stop`。C 在 real.db 私有副本上用 137 条 rows 运行、实际产品库未改；60 秒误报与遗留 running 已修复，真实库仍待修复确认后再跑。
- 重复/恢复：活跃任务重复调用返回 `status=running`、`error.code=SYNC_RUNNING` 和活动 job id；新增 `python -m app.rows_bridge recover --source ... --db ...` 将进程退出后的孤立 running 标为 `failed/SYNC_INTERRUPTED`，只恢复指定来源对应的 `wechat-auto`/`wecom-auto` 任务，不触碰邮箱、网站或另一 reader；CLI 的 `run` 失败/超时以非零码退出。补 `test_run_once_reports_active_run...`、`test_recover_orphaned_run_allows_retry`、跨来源保护和 timed_out CLI 返回码测试；CLI 分支为 `if/elif/else` 并有 run/recover/acceptance 三个 dispatch 回归，修复 run 误入 acceptance 的 `BRIDGE_FAILED`。
- **真实覃 rows 文件当前不在 B 可访问路径，真实 sequence 运行证据待覃执行后补；本工具不能替代管理员 helper 或真实长期验收。** `wechat`/`wecom` 保持 `not_implemented`。

---

## 2026-12-20｜管理员 reader helper（B 记录）

- 新增 `app.reader_helper`：管理员 PowerShell 下的 B1/B2 只读 helper；`status` 只检查管理员/配置，`read` 要求显式 `--allowed-folder`，不写产品数据库、不联网、不持久化密钥；stdout 只返回计数/完整性报告，`--rows-out` 可选私有本机文件。
- B-2 脱敏审计：`read` 输出 `audit`（account_alias_hash、scope_count、scope_hashes、files_read、messages_seen、errors、wal_integrity）；不再输出原始群名/`rooms`，tests 验证 stdout 不含群 folder 和正文；停止/恢复说明见 `docs/READER_HELPER.md`。
- B2/B1 增加 `read_source_rows()` 只读入口；`extract_messages()` 支持 `allowed_folders` 并在读取边界过滤未选群；空范围不读取任何群。B1 只接受 `R:`，B2 只接受 `@chatroom`。
- fail-closed：非管理员 `ADMIN_REQUIRED`、无范围 `SCOPE_REQUIRED`、非法范围 `INVALID_SCOPE`、配置/读取失败结构化错误；helper 不静默提权、不读取客户端或密钥。
- 测试：`test_reader_helper.py` 覆盖管理员/范围/状态只读/输出脱敏/rows-out/CLI fail-closed/输出写入失败；B1/B2 边界测试覆盖显式范围与空范围。全量 `pytest -q` → **429 passed, 1 warning, 5 subtests passed**（以实际执行结果为准）。
- **真实验收仍需覃**：管理员环境、授权账号、B1 固定 `R:` 群/B2 `@chatroom` 群；本轮未在真实客户端运行 helper，也不改变 `wechat`/`wecom=not_implemented`。
---

## 2026-12-20｜真实 helper rows 导入结果（C 执行、B 记录）

- 代码：#110 head `9cbc9ce`；覃授权环境；C 执行，B 未独立复跑。rows 原文保留覃本机。
- 产品库 `campus-radar\backend\data\real.db`（新建）：微信 25 来源→16 事项，succeeded；企微 25 来源→6 事项，succeeded；合计 **50 来源、22 事项**；微信二次重跑 0 新增（幂等）。
- 隔离临时库 acceptance：真实 rows 25 条；pause=`SYNC_CANCELLED`、restart=`SYNC_INTERRUPTED`、offline=`CLIENT_NOT_RUNNING` 且已有来源保留；无模型时提取错误如实报告。
- 仍缺：OS 级强停、OS 级断网/重连、产品 auto reader 长时间运行、真实新 rows/内容变化增量、真实 reader 自动调度；V2 仍需 C 私有样本和账户级密钥。`wechat`/`wecom` 保持 `not_implemented`。
- 详细记录：`docs/REAL_READER_ROWS_IMPORT_20261220.md`。

---

## 2026-12-20｜A Agent 群聊导入编排与文件夹来源

- 新增 `app.agent_tools`，提供 owner 保护的 `/api/agent/wechat/*` 工具层：状态检查、文件/文件夹配置、目录和统计、群选择、确认后同步、同步状态读取。
- `local_sources.read_rows` 继续作为唯一规范化导入入口。`import_path` 兼容单个 `.json`，也支持文件夹中的新增 `.json` 文件，按文件名排序合并。单文件 20 MB、文件夹最多 500 个 JSON、总大小 100 MB、总消息数 20000。
- 文件在读取期间变化、权限不足、无效 UTF-8 JSON、空文件夹、超限、私聊或非法群格式会返回明确错误。重复 `external_id` 和现有 `content_hash` 继续由原有存储/提取流水线去重，新增文件只产生新增来源。
- Agent 群范围接口要求 `{selected_ids, revision}`；保存群范围与 revision 校验/递增在同一事务内完成，并按文件账号隔离，不会清除 `wechat-local` 自动同步范围。同步必须使用群范围保存响应中的新 revision 和 `confirmed=true`；旧 revision、运行中重复任务和服务重启恢复沿用现有 409/`SYNC_INTERRUPTED` 语义。确认之前的状态与目录工具只读，不调用模型或同步。
- 新增 `tests/test_local_sources.py` 文件夹 Agent 流程、重复同步、新文件发现、未确认阻断、群范围 revision 乐观锁、账号隔离、空文件夹和无效 JSON 回归；全量后端回归为 **423 passed、1 warning、5 subtests passed**。真实微信客户端仍未接入，当前仍是用户明确授权的规范化导出文件连接。

## A 协调入口｜真实 reader、V2 OCR 与长期验收

- 真实环境的执行顺序、B/C/覃分工、V2 样本 manifest、管理员 PowerShell 安全边界、长期场景矩阵和证据模板见 [`docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md`](../docs/REAL_READER_V2_LONGRUN_ACCEPTANCE.md)。
- B、C、覃的逐项任务、回传格式和完成闸门见 [`docs/REMAINING_WORK_RUNBOOK.md`](../docs/REMAINING_WORK_RUNBOOK.md)。
- 当前 main `c06d7ad`；#118 已合入，#116、#120、#121 开放，#114 为不合规 Draft、不合并。默认无 reader 时 fail-closed，`wechat`/`wecom` 继续 `not_implemented`。C 在 main `c06d7ad` 对授权两群 109 条 mapped 样本重跑报告：109 decoded、0 unsupported、0 corrupt，checker `ok=true`；44 条 HEVC 输出 RGB，5 条 alpha 样本与第二 VPS 主画面逐字节一致。C 的非管理员 OCR 为 `failed=109`，不是正式 OCR 结果；仍待覃管理员环境运行 OCR 并重新人工核对。旧代码 `2cc6e7a` 的 18/47/44 OCR 统计和 18 条人工决策不适用于新报告。reader 长测、重启、断网和真实 WAL 差异、SMTP 限流仍未验收。Web Push 的锁屏、第二设备、离线恢复及真实 404/410 失效订阅已有 A 回传记录；`delivery_status=unknown` 仍不表示已读。

## 2026-12-21｜A 当前收口状态

> 下列是 2026-12-21 的历史状态；当前状态以本文件顶部协调入口和 README 当前状态为准。

- #109、#110、#111、#112、#113、#115 已合入 main，当前 main 为 `4b4a542`（#111 merge `8707c8d`，#112 merge `2ef152e`）；reader helper、B1/B2 范围保护、rows bridge、脱敏审计、V2 解码和验收入口已进入主干。
- #111 已以 merge `8707c8d` 合入，#112 已以 merge `2ef152e` 合入；#114 已完成复审批准，但因样本群范围未确认而明确作为非合规记录不合并。
- #115 已以 merge commit `e294767` 合入 main；共享契约、V2 文档和 `unsupported_format` 校验器已同步。旧代码的 109 条报告和 OCR 人工决策已在上方标明版本范围。#118 后 C 在 main `c06d7ad` 重跑 109 条 mapped：109 decoded、0 unsupported、0 corrupt，checker `ok=true`；44 条 HEVC 均输出 RGB，5 条 alpha 样本与先前第二 VPS 主画面逐字节一致。C 的 OCR `failed=109` 来自非管理员运行，不算 OCR 验收；覃管理员 OCR 和新结果人工复核待完成，V2 仍未完整验收。
- #113 诊断运行记录：`key_scan=derived`；52 条样本中 10 条 md5 decoded、42 条 numeric mapping_missing；OCR 为 4 ok/6 empty、4 条 needs_review。C 复核发现样本来自未确认授权群，不能作为合规验收证据；`ok` 也不代表人工确认准确。证据文件只在覃私密目录，未进入 Git。需重新取得授权范围内样本后再验收。
- 全新部署说明见 [`docs/FRESH_DEPLOYMENT_CHECKLIST.md`](../docs/FRESH_DEPLOYMENT_CHECKLIST.md)。真实 reader、V2 OCR 和长期场景仍按未验收边界记录。

## 2026-12-22｜Web Push 真实场景收口（A 记录）

- A 回传脱敏结果：第二台真实设备与第一台设备均收到同一条提醒，服务端记录 `submitted` / `delivery_status=unknown`；断网期间创建提醒，网络恢复后收到且无重复；推送服务真实返回 404/410 后订阅变为 `invalid`，后续停止向该订阅发送。
- 这些结果与此前本机锁屏、点击路由、订阅撤销记录合并，Web Push 的锁屏、离线恢复、多设备和失效订阅场景现可记录为真实通过。推送服务接受仍不等于用户已读，`delivery_status=unknown` 保持不变。
- 本结论不改变 `wechat`/`wecom` 状态，也不替代 SMTP 限流、真实 reader 或 V2 OCR 验收。


## 2026-12-18｜auto-sources 阶段 1（B 记录）

- 新增 `auto_source_connections` 表与 `/api/auto-sources`：`wechat-auto`/`wecom-auto` 的配置、目录预读、群范围（复用 `source_groups`/`group_scopes`，账号 `wechat-local`/`wecom-local`）、同步状态、计划、停止/暂停和重启恢复。
- 同步/停止/状态接入现有单任务互斥、`sync_runs`、`run_floor`、`SYNC_CANCELLED` 和启动时 `SYNC_INTERRUPTED` 恢复；`sync_tick` 只调度 `automatic=1` 的 auto 连接。V2 解码/OCR 未实现。
- **真实本机读取器尚未接入**：默认 `read_rows` 返回 `AUTO_SOURCE_ADAPTER_UNAVAILABLE`，启动/目录预读均 fail-closed；测试通过 `set_auto_reader` 注入 fake reader。`wechat`/`wecom` 能力仍为 `not_implemented`，不能因配置了 auto 连接就显示 `ready`。
- B1/B2 均暴露 `access.requires_admin=true`。`readiness` 统一枚举：无 reader=`adapter_unavailable`（fixture=`not_implemented`），reader 存在但需管理员=`needs_admin`，自动关闭=`paused`，运行中=`syncing`，中断恢复=`recovering`，失败=`error`，成功=`connected`；不再返回 `ready`。A 页面据 `readiness/access/group_scope/schedule/run` 展示状态。
- **读取阶段群范围**：`read_rows(..., allowed_folders=...)`；无保存范围传 None（全部授权群），保存后传选中群列表；`_auto_worker` 和目录预读均在 reader 边界传范围，不再先读全量再过滤。无 reader 时 `sync_tick` 跳过 auto 连接；无 reader 保存 `automatic=true` 返回 409，避免周期性失败任务；手动同步仍 fail-closed。
- 测试：`tests/test_auto_sources.py` 覆盖配置/owner/revision、目录与群范围、**读取边界未选群不返回**、手动同步、自动调度、暂停、无 reader 适配器不可用/不自动调度、needs_admin/connected/recovering 状态、缺适配器 fail-closed；合并 main 后全量 `pytest -q` → **417 passed, 1 warning, 5 subtests passed**。接口契约见 #101。
---

## 2026-12-18｜XLSX 邮件附件文本读取（B 记录）

- 新增 `_xlsx_segments`：读取工作表单元格文本，支持 sharedStrings、inlineStr、数值/公式缓存值；位置写为「工作表 <名称>」，单元格以 `A1=值` 保留。无新依赖（标准库 zip/XML）。
- 边界：不计算公式、不处理宏/图表/加密工作簿；日期/时间暂按 Excel 序列号输出，不解析样式格式；shared string 索引必须 `0 <= index < len`，负数/越界索引不引用；展开后 XML 上限 30MB、10000 行、200000 单元格；普通 XLSX 仍受 15MB 附件、180000 字符及整封预算限制；重复后缀（如 `book.xlsx(1)`）与 XLSX MIME 识别覆盖。
- 测试：`tests/test_user_experience.py` 新增 shared string 负数/越界索引、公式缓存值、日期序列号、展开/行/单元格上限、DOCTYPE/ENTITY 拒绝，以及共享字符串/内联字符串/数值单元格测试；全量 `pytest -q` → **412 passed, 1 warning, 5 subtests passed**。旧版 `.xls`、XLSM、压缩包和加密文件仍按不支持/读取失败显示。

---

## 2026-12-18｜B1/B2/SMTP 24h 长测终态（B 记录）

- 起止：SMTP `2026-12-17 00:25 → 12-18 00:25`；B2 `12-17 00:51 → 12-18 00:51`；B1 `12-17 01:16 → 12-18 01:16`。长测代码版本：B1/B2 使用本地 main `1ed6842`（未包含已合入远端的 WAL 代码），SMTP 为 `longrun_smtp.py`。
- **SMTP**：86401.5s；10 条提醒全部 `submitted`，其中 `in_app` 8 条 `delivered`、`email` 2 条 `submitted/unknown`，attempts=1、无 last_error；通知记录 8；每轮 claimed=1/delivered=1/failed=0；`tick_error_types` 为空；SMTP 配置为 true。**2 封真实邮件已由用户确认收到**（此前系统 `delivery_status=unknown`）。
- **B2**：`wechat-longrun.db` 5423 个来源、20 个活跃群；`PRAGMA integrity_check=ok`；唯一 source_id 5423、唯一 content_hash 5396（存在跨群同内容）；全部 `pending`（长测只 sync、未 extract）、failed=0；`sent_at` 范围 `2026-12-14T00:52 → 12-17T23:53`；日志无 ERROR/Exception。B2 真实 OCR 0（V2 未支持）。
- **B1**：`wecom-longrun.db` 175 个来源、14 个活跃群；`integrity_check=ok`；唯一 source_id/hash 175；全部 `pending`（长测只 sync、未 extract）、failed=0；`sent_at` 范围 `2026-12-14T09:09 → 12-17T19:39`；日志无错误。B1 仅 1 条真实 OCR，且 OCR 文本不可读。
- 隔离验证：B2 副本连续两次全新进程 sync 成功、幂等（4153 条/4981 源，第三轮无新增）；无效配置 exit 2 后有效配置恢复成功；提取失败重试/IMAP 失败既有测试 2 passed。长测本身每小时启动全新进程，未出现同步失败或重复入库。
- **仍未验收**：客户端持续读取、真实增量/断网重连、B2 OCR V2、真实 WAL 差异、长期重启/限流全场景。B1/B2 的 `pending` 只表示完成了 24h 同步长测、未做这些来源的提取；不是提取成功/失败结论。SMTP 2 封真实邮件已由用户确认收到，系统 `delivery_status` 仍为 `unknown`。这些边界保持，不写成完成。

---

## 2026-12-17｜B2 图片 OCR：WeChat 4.1 V2 .dat 当前未支持

- C 的只读真实样本核查：一个群 `msg/attach/<群md5>/<月>/Img` 下 52 个缓存文件全部是 **WeChat 4.1 V2 `.dat`**（头 `07 08 56 32 08 07`）；其中 47/52 按单字节 XOR 后尾部为 JPEG `FFD9`；10 个 md5 名、42 个 `数字_时间戳_t.dat`。直接用 `583_1797328306_t.dat` 调 `recognize_path_map` 返回 `image-unreadable/OSError`。
- B 确认当前实现只覆盖旧版单字节 XOR；V2 需要 **AES-128-ECB + 明文段 + XOR 段**，AES 密钥是账户级 16 字节 ASCII（只在微信查看图片时驻留进程内存），且数字文件名映射未实现。V2 头还会被现有 BMP 签名判断误识别，PIL 打不开；因此 **B2 OCR=0 不能只归因于“没有缓存图”**。
- 处理决定：**按 (b) 在验收记录中明确 B2 OCR 当前未支持 V2**，继续标记为未验收，不把仅补缓存当作完成；本轮不修改解码代码。B1 的旧缓存 OCR 不受影响。
- 后续如实现 V2，需要同时补 V2 解码、数字文件名与 XML/消息映射、账户级图片密钥获取与不落盘处理，并用 C 保留的 `583_..._t.dat` 等真实样本复跑；需覃授权环境，不能凭当前代码声称 OCR 通过。
- 按现有 XML md5 路径检索的图片候选命中为 0；这不代表本地没有缓存文件。已确认的 52 个 V2 `.dat` 文件因解码和数字文件名映射不支持而无法 OCR。此前“缓存 0/只缺缓存”的概括已修正。

---

## 2026-12-17｜B2 4376 条全量提取完成 + 11 个 failed 评估（C 环境执行，B 记录）

- 执行：C 环境，等价 `extract_pending_all`（`process_pending(limit=100000)`），耗时 **3744.7s**；产物 DB/`result.json` 只在 C 本地，未进仓库；B 未在本机重跑/独立复核原始数据。
- 结果：**170 succeeded + 4195 not_activity + 11 failed = 4376**；**items_written=171**（1 个来源产生 2 items）；引文 `bad=0`；kinds：`general_notice` 131 / `learning_task` 19 / `campus_affair` 12 / `activity` 9（合计 171）。据此“4376 条全量提取跑完”可标记完成，但**不等于 4376 条全部成功**。
- 11 个 failed 全是 `[链接]` / `[拍一拍]` / `[小程序]` 占位类来源；C 回传的最终明细：
  - **6 条重跑 success / 0 items**，属于模型波动/非确定性，不能当作稳定 adapter 缺陷；
  - **5 条 `action_url is not traceable to source text or links`**，全部因链接 URL 含 `&amp;` HTML 实体；C 的 #83 在校验层统一 `html.unescape` 后比较并存储解码后的 `action_url`，真实重跑这 5 条**全部通过**；
  - 原始全量 run 仍记录为 170 succeeded / 4195 not_activity / 11 failed；重跑结果单独记录，不把原 run 的 failed 数字静默改成成功。
- C 的修复 PR #83（head `46818a0`）已由 B 复审 APPROVE：只改 `app/extraction/**` 校验和事故测试；不放宽不可追溯 URL、不改源正文/哈希、B2 adapter 无需配合。B 在 main `603ffea` 上复跑全量 **327 passed, 1 warning, 5 subtests passed**；C 报的 326 应为 WAL 合并前基线。
- 评估建议（已由 C 落地）：校验层对 `action_url`、源 `links`、`source.body_text` 提取的 URL 统一做 `html.unescape` 后判断可追溯；source body/hash 不变；事故测试覆盖 `&`、`&amp;` 和真正不可追溯 URL 拒绝。B 侧无需修改 B2 adapter。

---

## 2026-12-17｜B2 图片 OCR hash 属性修复 + 旧版候选检索诊断（历史快照）

- 发现 WeChat 4.1 图片 XML 使用 `md5="..."`/`hdmd5="..."` 属性，原代码只匹配 `<md5>...</md5>` 标签，导致 XML md5 候选检索不完整。`wechat_image_candidates` 现同时支持标签和属性形式，并补合成测试。
- 当时的 3901 条消息/43 个会话快照有 218 张图片、216 个解析出的图片 ref，按当时的文件名规则找到的候选为 **0**。该历史结果只表示 XML md5 候选检索命中 0，不表示 attach 下没有缓存文件。后续 V2 样本确认缓存存在，WeChat 4.1 V2 解码和数字文件名映射未实现，当前 OCR 仍未通过，详见本文件顶部 V2 记录。
- 当时测试：`tests/test_wechat_local.py` 9 passed；全量 pytest（fixture）→ **325 passed, 1 warning, 5 subtests passed**。

---

## 2026-12-17｜B2 WAL 标准帧合并（代码 + 合成测试；真实 WeChat WAL 仍未验收）

- `app/wechat_local.py` 的 `decrypt_database` 现在读取稳定的 DB + `-wal` 快照，按标准 SQLite/ SQLCipher4 WAL 头与帧校验和解析，只合并已提交帧，再用相同 SQLCipher4 页密钥解密并做 SQLite `integrity_check`；原库不改、密钥不落盘、临时副本仍清理。新增 `wal_frames`/`wal_checksum`/`stable_encrypted_snapshot` 及 B2 测试。
- 真实客户端曾观察到 message/session WAL 存在当前世代帧；用本分支在管理员 PowerShell 跑真实 B2 sync 成功、3 库 integrity ok。但同一时段 base-only 同步与 WAL 分支得到相同 3736 个来源，**尚未证明真实帧实际改变了数据**；真实 WeChat WAL 兼容性、preallocated/stale 帧语义和与 P2 4376 的差异仍待覃环境逐项验收，不能写成 WAL 已完成。
- 测试：`tests/test_wechat_local.py` 新增 WAL 提交前缀/校验和测试；全量 `pytest -q`（fixture）→ **326 passed, 1 warning, 5 subtests passed**。

---

## 2026-12-16｜B2 微信个人号真实 P2 首轮 + C 抽样提取（覃管理员 PowerShell，B 记录）

- 执行：覃管理员 PowerShell 跑 B2 P2；B 未直接读取真实微信数据。密钥扫描找到 **5 个 Weixin PID、20/20 salt 匹配**。
- 读取结果：**72 个 `@chatroom` 群 / 72h 窗口 4376 条消息**——text 2840、app 626、image 256、system 95、unsupported 559；其中 **placeholder 1536**（app/image/system/unsupported 占位）；**3 个数据库 integrity 全 ok**；活跃来源群 25。
- 图片 OCR：**0 命中**（256 张图片本机无缓存，按占位处理）。
- C 抽样真实 DeepSeek：**50 条 → 1 item / 49 not_activity / 0 failed / 48s / bad_quotes 0**；当时全量 4376 条未跑（后续 2026-12-17 已完成，见顶部新记录）。
- B2 剩余（当时）：真实 OCR（需本机缓存图）、WAL/最新事务、长期/重启/限流、是否跑全量 4376 提取的决定；`wechat` 仍 `not_implemented`，连接/前端/能力仍待 A/C 决定；不要以 50 条抽样代替全量验收。（其中全量提取已于 2026-12-17 完成，见顶部。）

---

## 2026-12-16｜B1 72h 全量 + 真实 OCR 结果（覃管理员 PowerShell，B 记录）

- 执行：覃管理员 PowerShell，隔离验收库 `wecom-verify-72h.db`；B 未直接读取真实数据。
- 72 小时窗口：28 个 `R:` 群、**335 条消息 → 158 个 source（156 文本 + 2 OCR）**；`unsupported=161`、`empty=16` 跳过；4 个数据库 integrity 全 ok。
- 真实 OCR：2 张本机缓存图成功，正文带「海报OCR（本机识别，需人工核对）：…」，`coverage_note` 注明本机未联网；2 条 OCR 源在真实提取中均判 `not_activity`。
- 真实 DeepSeek 提取：**158 源 → 65 items / 93 not_activity / 0 failed / 190s**；引文逐字核对 `bad=0`。
- 观察与注意：
  - 本地 venv 缺 Pillow 会让 OCR 全部 `image-unreadable`；`requirements.txt` 已有 Pillow，但部署/本机必须实际安装。
  - 真实模型同批 156 源两次提取出现 **66 → 65 items** 的非确定性；不把单次数量当稳定契约，需保留运行记录/复核。
- 剩余 B1：长期运行、重启恢复、真实限流；`wecom` 能力/连接/前端仍待 A/C 决定，能力仍 `not_implemented`。
- 顺带修复：`load_config` 改为 `utf-8-sig`（B1/B2），支持带 UTF-8 BOM 的本地配置；补 BOM 回归测试。全量 `pytest -q`（fixture）→ **325 passed, 1 warning, 5 subtests passed**。

---

## 2026-12-16｜B2 微信个人号本地只读 P1（代码 + 合成测试；真实读取未验）

- 覃确认：个人微信全部群会话（`@chatroom`；不是白名单，私聊/其他账号排除）；群正文允许 DeepSeek extraction/assistant；真实环境由覃 Windows+微信登录+管理员 PowerShell 提供；图片沿用本机 Windows.Media.Ocr 并标「本机识别，需人工核对」，语音/文件/卡片占位；统一 SourceMessage→sources；先 CLI；`wechat` 能力/前端等真实验收后 A/C 定；P2 真实首轮等覃，不等 B1 剩余。
- 新增 `app/wechat_local.py`（本地 CLI，仅 `CAMPUS_RADAR_MODE=real`，不后台扫描）：
  - 读取 `wechat_dir` 的 `message/message_0.db`、`contact/contact.db`、`session/session.db`；读取 `SessionTable` 中全部 `@chatroom` 群，排除私聊；`self_wxid` 必须匹配账号目录；消息表 `Msg_<md5(username)>`，按 `create_time` 回看窗口（默认 72h，1–720）。
  - SQLCipher4：`verify_enc_key`（PBKDF2-HMAC-SHA512 + HMAC）、逐页 AES-256-CBC、`integrity_check`；密钥从参考 `wcdb_key_tool_local.py` 的内存扫描 vendored 到 `app/wechat_keytool.py`（截取扫描核心，不执行 passphrase/保存路径；`_save_results` 在调用前替换为 no-op，不写 `all_keys.json`）；解密副本仅临时目录、结束删除；密钥不打印/不落盘/不入库。DSH Python 不可读进程内存，P2 需管理员 PowerShell，不添加 fallback。
  - 正文：Node 22+ zstd 桥（`app/wechat_zstd_bridge.mjs`）解析压缩正文；文本类型 1、应用 49 解析描述；图片仅本机授权缓存命中并 OCR 时入库，标「本机识别，需人工核对」；语音/视频/文件/卡片/表情等占位并写 `coverage_note`；`sent_at` Asia/Shanghai ISO；`external_id=<群>:<local_id>`；统一 `upsert_source_message`，重复幂等、内容变化重置 pending。
  - 配置模板 `backend/wechat_config.example.json`（无群白名单；默认全部群、OCR 所有群）；`.gitignore` 增加 `wechat_config.json`；README 增加 B2 P1 使用说明。
- 参考/许可：`wechat_keytool.py` 来自团队审阅的脱敏 `weixin-todo/work/wcdb_key_tool_local.py`（上游 `TANGandXUE/wcdb-key-tool`）；`wechat_zstd_bridge.mjs` 来自同一参考项目；正式发布保留来源/署名。P2 真实首轮需覃提供管理员环境并实际验证微信版本/密钥扫描/Node 22+。
- 测试：新增 `tests/test_wechat_local.py` 8 项（配置全部群范围/校验、SQLCipher4 页级密钥校验/加密回环、snapshot 临时快照、全部群提取并排除私聊/媒体占位、图片 OCR 候选与「本机识别，需人工核对」标注、SourceMessage 契约/幂等/内容变化/`source_as_mail`、真实模式 sync 注入密钥/账号校验、Node zstd 桥解码）；本机全量 `pytest -q`（fixture）→ **323 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过；CI 见 PR。
- **未验收/边界**：本机未执行真实微信数据库/密钥扫描/真实 OCR/真实 DeepSeek 提取；P2 真实首轮需覃管理员 PowerShell 配合。B2 P1 **未处理 WeChat WAL/最新事务**（参考 `wechat_lib` 也只读解密后的主库）；P2 需核实微信是否已 checkpoint、是否必须回放 WAL，否则可能漏掉最近消息。真实 SQLCipher 数据库兼容性、微信版本/密钥扫描、zstd、OCR 缓存、Node 依赖、原库未变/临时副本清理、密钥不落盘等需真实环境逐项验收；`wechat` 仍 `not_implemented`，未改连接/API/前端；B1 剩余项与 B2 独立。

---

## 2026-12-16｜B1 进程检测：三条 fallback 在 DSH Python 下均无效（停止再加）

- 首轮真实执行发现 `tasklist` 在非管理员 DSH Python 下只看到 `WXWorkWeb.exe`、看不到 `WXWork.exe` 主进程，导致 `find_key` 误报 `WXWork.exe is not running`；管理员 PowerShell 下可读。
- 新增 `wecom_process_ids()`：先尝试 `tasklist` 解析 `WXWork.exe` PID；未找到时回退到 `powershell.exe Get-Process -Name WXWork`；两者都不可用时再尝试直接 `psapi.EnumProcesses` + `QueryFullProcessImageNameW`。三条路径都只做只读进程发现，不改变取密钥/内存读取逻辑。错误提示改为“not visible from this terminal… run from an administrator PowerShell (restricted shells may only show WXWorkWeb)”。
- **C 最终实测更正（2026-12-16）**：`WXWork.exe` PID 71860 实际在跑。
  - DSH pwsh 直接调用 `tasklist`/`powershell` 都能看到 `WXWork`，但经 **Python subprocess** 调 `tasklist` 或 `powershell.exe` 都只见 `WXWorkWeb`；
  - `EnumProcesses` 在 DSH Python 中只返回 38 个 PID，71860 不在其中 → `_enum_wxwork_pids()` 返回空；
  - `OpenProcess(QLI)` 能读到 `WXWork` 映像名、`EnumWindows` 能看到它的窗口，但 `OpenProcess` 的 `VM_READ`/`QUERY_INFORMATION`/`ALL_ACCESS` 全部失败 → 即使拿到 PID 也读不了进程内存；
  - 结论：**三条 fallback 在 DSH shell 均无效，`find_key` 在 DSH shell 不可能跑通；管理员 PowerShell 是唯一可靠路径**。按要求**停止再加 fallback（`psutil` 同理）**，不再声称修复。现有 fallback 代码保留为普通环境兼容/诊断尝试，不代表 DSH 可用。
- 测试：新增 3 项进程发现测试（tasklist 只见 WXWorkWeb 时 PowerShell fallback、tasklist 命中优先/全部缺失返回空、子进程 fallback 全失败后使用 EnumProcesses）+ 3 项边界测试（3h/区间时间窗与 `lookback_hours` 1/720 边界、tasklist 命令异常 fallback/全部命令失败返回空、身份校验失败时不创建真实库/不写入来源）；`tests/test_wecom_local.py` 16 项；合并 main #72 后本机全量 `pytest -q`（fixture）→ **315 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过。
- **边界**：本机 `WXWork.exe` 未运行、shell 非管理员；C 的 DSH Python 实测已证明三条 fallback 均无效。管理员 PowerShell 要求仍保留。真实首轮结果仍是 3d5b1b9 时的记录；本 PR 只保留 fallback 尝试 + 边界测试，不改能力/前端/API。

---

## 2026-12-16｜SMTP 限流/认证错误受控测试（不接触真实邮箱）

- 新增受控测试（`tests/test_email_dispatch.py`）：
  - SMTP 421（"Too many messages"）/450（"Try later"）/535（"Authentication failed"）异常只保存异常类型、不泄露服务器回复/密码；
  - 421 在派发路径进入正常退避：reminder 保持 pending、attempts=1、立即再次 dispatch 不领取。
- 验证：`tests/test_email_dispatch.py` 9 passed；本机全量 `pytest -q`（fixture）→ **309 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过；CI 见 PR。
- **边界**：仅模拟 SMTP 异常，不代表真实校园邮箱限流/锁定策略已验证；真实限流仍应使用独立测试邮箱/受控环境，不能用校园账号反复触发。已成功路径一小时观测仍是此前记录；不改变 capabilities/连接/API/前端。

---

## 2026-12-16｜B1 企业微信真实首轮验收结果（C 配合覃执行，B 记录，共 4 轮）

- 来源：C 配合覃在**管理员 PowerShell** 完成 B1 真实首轮；B 未直接读取真实企微数据，本节按执行方报告记录。
- 轮次与结果：
  1. `sync`：**28 个 `R:` 群**、**3 小时窗口内 6 条消息**、**6 条 protobuf 文本**、**4 个数据库（company/user/session/message）integrity 全部 ok**、**0 跳过**。
  2. 同命令重跑：report 一致、`sources` 仍 6 条、无重复。
  3. `--extract`：`items_written=1`、`failed=0`；库内 1 条 succeeded + 5 条 `not_activity`，items 1 条（`general_notice`「服务器重启维护通知」rev1），notifications 0，引文逐字核对 `bad=0`。
  4. plain sync 再跑：status 保持不重置 pending、items 仍 1、hash 一致（幂等通过）。
- **进程检测发现**：`app/wecom_local.py::find_key` 用 `tasklist` 判断 `WXWork.exe`；在 DSH shell 的非管理员 Python 下只能看到 `WXWorkWeb`、看不到 `WXWork.exe` 主进程，误报 `WXWork.exe is not running`；直接在 PowerShell 运行 `tasklist` 可见，管理员 PowerShell 下 sync 成功。建议后续改用更稳的进程检测/明确要求管理员终端；当前 README B1 节和协议已要求管理员 PowerShell，进程检测改进待做。
- **仍待做/未验收**：真实 OCR（当前关闭）；72 小时全量窗口；长期轮转、重启/失败重试、真实限流等；Windows/企微版本、脱敏账号/企业标识与逐群清单/样本 ID 证据补全。`capabilities.wechat/wecom` 在本记录中仍保持 `not_implemented`，验收后的能力/前端状态更新待 A/C 决定；不在本记录改能力/连接/API/前端。

---

## 2026-12-16｜B1 企业微信本地只读适配器（CLI，首轮代码；真实读取未验）

- 授权口径（覃已确认）：固定大湾区大学企微账号、全部 `R:` 群聊；私聊/智能助手/`O:` 应用不读；群聊原文可进入 DeepSeek 上下文（extraction/assistant）；参考实现许可证沿用待办项目审阅结论。实现没有读取真实企微数据库或取密钥。
- 新增 `app/wecom_local.py`（本地 CLI，仅 `CAMPUS_RADAR_MODE=real`，不接入常驻服务自动扫描）：
  - 只读 `WXWork.exe` 授权账号目录：稳定读取 DB+WAL 副本、校验 WAL 头/帧校验和与已提交边界、SQLCipher 解密、SQLite integrity_check；密钥仅单次同步内存使用、不打印/不落盘/不入库，解密副本使用临时目录并在结束时删除；不写入客户端原目录。
  - 身份/范围：校验账号目录名、`user_table` 本人 corp_id、`external_company_table_v2`/`self_corp_list_table` 企业名；只读 session 中 `R:` 群，`groups_only` 强制 true，支持 `allowed_conversations` 白名单；`lookback_hours` 默认 72。
  - 文本：`message_table/message_small_table/kf_message_tableV1` protobuf 正文解析；非文本/解码失败不入库并在报告计数；`external_id` 用 `s<server_id>` 或 `<table>:<message_id>`；`sent_at` 为 Asia/Shanghai ISO；写入既有 `upsert_source_message`，相同身份幂等、正文变化重置 pending。
  - 图片 OCR：可选 `poster_ocr_conversations`（默认 `*`，空列表关闭）；仅在本机 `Cache/Image` 精确匹配消息中显式 hash 文件，Linux/无 Windows OCR 标记 unavailable，不联网；有 OCR 文本才入库，正文/覆盖说明带「本机识别，需人工核对」。无 OCR 文本的图片/语音/文件/卡片跳过并在 CLI/覆盖说明披露。
  - 新增 `app/wecom_ocr.ps1`（本机 Windows.Media.Ocr 的临时 manifest 包装）；`requirements.txt` 增补 `cryptography`、`Pillow`。配置模板 `backend/wecom_config.example.json`（占位符、enabled=false；真实配置只放本地，不提交）。
  - CLI：`python -m app.wecom_local sync --config <local.json> [--extract]`；`--extract` 才调用 `process_pending` 进入 C；本次没有执行真实客户端同步/真实模型提取。
- 参考来源：团队审阅的脱敏 `weixin-todo`（`wecom_source.py`/`wecom_daily.py`/`poster_ocr.py`）及其中引用的 jiebao776/wxwork-decrypt、99Gaoxiaoqi/wecom-alert-suite；本机未找到 `D:\weixin-todo\work`，以脱敏包审阅为准，未执行参考脚本/未读取真实配置或数据。`D:\weixin-todo\work` 需要的真实账号/版本/管理员环境仍待覃提供。
- 测试：新增 `tests/test_wecom_local.py` 10 项（protobuf 文本/媒体边界、WAL 仅提交帧/校验、合成 SQLCipher 快照不改原库、固定账号/企业身份校验、仅 `R:` 群提取/排除私聊与 O:/白名单、SourceMessage 字段/幂等/内容变化重提/`source_as_mail`、OCR 候选+标注+模拟 enrichment、配置拒绝私聊/disabled、真实模式临时快照完整同步）；本机全量 `pytest -q`（fixture）→ **305 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过；CI 见 PR。
- **未验收/边界**：本机未做真实账号读取/取密钥/真实提取；未验证企业微信客户端版本、真实 WAL、Windows OCR 图片、管理员权限/杀软/风控；`wechat` 仍 `not_implemented`，`wecom` 仍 `not_implemented`（不在本 PR 改 capabilities/connection/API/前端）；真实长期同步、媒体全覆盖、官方 API 授权均未验收。当前 PR 仅本地 CLI + 测试 + 文档。

---

## 2026-12-16｜SMTP/派发一小时连续观测结果（B 执行，隔离 fixture 库）

- 运行窗口约 **20:21:44–21:21:46（3602 秒）**：隔离 fixture 库 + 主仓库 `.env` 的真实 SMTP 配置，每 5 秒调用与后台派发相同的 `dispatch_due`；创建 2 条 email 提醒（20:22:04、21:16:44 到期）和 8 条 `in_app` 提醒（20:26:44–21:20:04 到期），凭据未打印/未入库。
- 终态：**10/10 reminders `submitted`、attempts=1、last_error=null**；2 条 email `delivery_status=unknown`，8 条 `in_app` `delivery_status=delivered`；消息中心 8 条通知；10 个有投递的 tick 均 `claimed=1/delivered=1/failed=0`，`tick_error_types=[]`。
- 真实邮件核对（只读）：`select INBOX` readonly + `BODY.PEEK[HEADER.FIELDS (SUBJECT DATE)]`，`SINCE 16-Dec-2026` 共 4 封，其中主题「事项提醒」2 封，Date 分别为 **20:22:05**、**21:16:55**；只用 readonly/PEEK 读取，未执行移动、删除或标记操作（未额外核对 \Seen 标志）；临时验收库稍后清理。
- 验收边界：这是直接 `dispatch_due` 循环的一小时连续观测，**不是常驻 HTTP server/进程重启/小时级自动调度**；只验证了成功路径（两封真实 SMTP 投递）与站内派发幂等，**未验证真实限流/锁定、失败重试跨小时、客户端离线/重启**。此前“未做小时级派发”的表述由本节更新为“成功路径一小时连续观测通过；限流/长时自动调度仍未验收”。`manual/wechat/wecom` 自动来源、Web Push 真机等仍未验收。

---

## 2026-12-16｜真实模型提取首轮验收状态更正（C 作者执行）

- 当前结论：**真实 website/导出源提取首轮已由 C 用 DeepSeek 在本机执行验证（4/4 通过）；真实长期轮转与泛化仍待验收**。C 对 GBU 公开页面 2 页（`news_details/1625`、`news_details/1606`，只读）+ 合成 wechat/wecom 导出源，经 `fetch_website` / `export_message` → 存储 → 真实 DeepSeek 提取，4/4 通过；期间发现并修复 prompt anchor 规则缺失（PR #65，待审）和 assistant 自然问句匹配（PR #67，待审）。
- 本文件前文若干“本地无 `CAMPUS_RADAR_LLM_*` / 真实 website、导出源模型提取做不了或未做”的描述，仅记录当时 B 的隔离尝试环境，不代表当前验收结论；**不要据此重复配置/重跑 C 已完成的真实提取首轮**。真实长期轮转、泛化、更多真实来源与候选/引文质量仍未验收；`capabilities.wechat/wecom` 仍为 `not_implemented`（#64 仅本地导出导入）。

---

## 2026-12-16｜VAPID 本地密钥生成 CLI（Web Push 配置辅助）

- 分支 `feat/vapid-keygen`，基于 main `460d3d8`；实现协议 #53 中“VAPID 密钥生成/轮换由 B 提供本地脚本或文档步骤”的脚本部分。
- `app/web_push.py` 新增 `generate_vapid_keys()`：使用 `py_vapid`/`cryptography` 生成 P-256 未压缩公钥（65 字节 base64url，87 字符）和原始 32 字节私钥（base64url）；`python -m app.web_push generate --subject mailto:...` 输出三行 `CAMPUS_RADAR_VAPID_*` 环境变量值，私钥只打印到本地终端并提示只写 `backend/.env`、不要提交/共享；不自动修改 `.env`，不暴露在 API/日志。
- 限制：轮换新密钥后旧浏览器订阅需撤销/重新订阅（脚本只生成，不执行轮换）；真实 HTTPS 真机、真实推送服务投递/点击仍未验证；未生成并写入本机 `.env` 的实际密钥（避免在无 A 联调授权时改本地配置）。
- 测试：新增 `tests/test_vapid_keys.py` 3 项（P-256 公钥/私钥格式与派生公钥一致、CLI 输出 env 行及私钥警告、非法 subject 拒绝）；本机全量 `pytest -q`（fixture）→ **292 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过；CI 见 PR。

---

## 2026-12-16｜微信/企业微信本地导出导入（非自动读取）

- 分支 `feat/source-export-import`，基于 main `584c901`（含 #58/#59/#60）。
- `app/sources.py` 新增 `export_message(payload, source_type)` 与 CLI `python -m app.sources import --source-type wechat|wecom FILE`：
  - 输入为消息数组或 `{messages:[...]}`；必填 `container_id`、`external_id`、`body_text`，可选 `channel_label/subject/links/sent_at/received_at/coverage_note`；固定 `account=wechat-local/wecom-local`、`source_type=wechat/wecom`、`folder=container_id`、`external_id` 为稳定消息 ID；未知字段/缺稳定 ID/空正文拒绝。
  - 复用统一存储 `upsert_source_message`：同身份重复导入不新增行，内容哈希变化才重置 `extract_status=pending`；可经 C 的 `process_pending` 提取（测试验证 source_type/data_mode/subject 传入 C）。
  - 这是**用户明确提供的本地导出**导入，不登录/扫码微信、不读取账号/密钥/解密副本/真实会话、不绕过权限；默认 `coverage_note` 明示非自动读取，导出范围与媒体限制需用户填写；`capabilities.wechat/wecom` 仍为 `not_implemented`，不称自动接入。
- 测试：新增 `tests/test_source_export.py` 6 项（wechat/wecom 归一化与默认/校验、缺稳定 ID/正文/未知字段/不支持类型拒绝、CLI 导入与重复幂等/内容变化重提、导出源进入 extraction 契约）；本机全量 `pytest -q`（fixture）→ **289 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过；CI 见 PR。
- **未验证/未做**：真实微信/企业微信授权读取（未实现，需用户授权与范围确认）、真实导出格式（本实现为规范化 JSON 约定）、微信第三方参考实现许可证与图片/语音/附件识别；真实模型对合成 wechat/wecom 导出源的首轮已由 C 用 DeepSeek 验证（4/4，见顶部更正），真实长期泛化/候选仍未验收；SMTP 小时级/限流与 Web Push HTTPS 真机仍未验收。

---

## 2026-12-16｜website 周期调度（公平轮转）

- 分支 `feat/website-schedule`，基于 main `0173511`（含 #58/#59）；实现协议 §3 的 website 周期调度：沿用 `CAMPUS_RADAR_SYNC_SECONDS`，不新增配置项。
- `app/periodic.py::sync_tick`：fixture 模式仍直接跳过；判断 email/website 是否就绪（email 需凭据+lookback/max，website 需 real 模式+URL）；仅有其一就调度该连接；两者都就绪时读取各自最近一次 run 的 `started_at`，选择更早/从未运行的连接，交替执行，避免一个来源长期占满周期；全不满足时保留 `mail_not_configured`/`scan_bounds_not_configured` 旧原因；已有 running 任务全局跳过不受影响；只配置 website（邮箱凭据/边界缺失）仍会调度 website。
- `start_sync` 对 email 保持单参数调用（兼容既有 monkeypatch/单测），对 website 传 `connection_id`；tick 返回结构保持 `{started,job_id}` 不变。
- 测试：`tests/test_periodic.py` 新增 3 项（仅 website 配置启动 website、两者交替选择、fixture 不启动 website）；本机全量 `pytest -q`（fixture）→ **283 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过；CI 见 PR。
- **未验证**：真实 `CAMPUS_RADAR_SYNC_SECONDS` 进程内长时间轮转（本轮只验证 tick 选择逻辑与既有单次调度测试）；website 首轮真实模型提取已由 C 用 DeepSeek 验证（2 个 GBU 公开页面 + 合成导出源，4/4，见顶部更正），长期轮转/泛化未验收；SMTP 小时级/限流、Web Push HTTPS 真机仍未验收。

---

## 2026-12-16｜website 同步、sync_runs.connection_id 与多源连接状态（叠在 #57 上）

- 分支 `feat/multisource-sync`，基于 #57 head `9f6daeb`（含 main `88bce1c`）；实现协议 §3.1/§3.2 的下一步：website 显式同步与多源连接状态，仍不接 wecom/wechat、manual 同步。
- **配置**：`CAMPUS_RADAR_WEBSITE_URLS`（逗号/换行分隔，启动时 `canonical_url` 校验；real 模式 + 至少 1 URL 才 `capabilities.website=ready`，fixture 始终 unavailable）；connection id 固定 `website-public`。
- **同步运行**：`sync_runs` 新增 `connection_id TEXT NOT NULL DEFAULT 'email-primary'`；旧库升级前备份 `.pre-sync-connections-v03.bak`（`source_migration.py`）。`create_run/latest_run/active_run/last_success_at` 支持按连接过滤，旧调用默认全局语义不变。
- **API**：`POST /api/sync` 可选 body `{connection_id}`（默认 `email-primary`；未知 404 `CONNECTION_NOT_FOUND`；fixture 或 website 未配置 URL → 409 `SYNC_DISABLED`；非法字段/类型 422）；响应含 `connection_id`。`GET /api/sync/status` 追加 `connection_id`、支持可选 `?connection_id=`（未知 404）；无查询仍返回最近一次运行（保持旧行为）。`GET /api/connections` 的邮箱状态按 `email-primary` 过滤；real 模式配置 URL 时追加 `website-public`（状态/`last_success_at` 只统计该连接，coverage 含 configured pages 数）；fixture 仍只显示邮箱合成状态。
- **A 复审修正**：`SyncConflict` 携带实际运行 `connection_id`；跨连接冲突响应按实际正在运行的连接返回（请求 website 而 email 在跑 → `connection_id=email-primary`，反之亦然），不再用请求连接冒充；补双向回归测试。
- **website worker**：逐个 URL 抓取，失败页继续其余页面；单页失败但不全失败 → `WEBSITE_PARTIAL_FAILED`（成功页仍入库/提取）；全部失败 → `WEBSITE_FETCH_FAILED`；提取失败 → 既有 `PARTIAL_EXTRACTION_FAILED`；无 URL 不启动；`sources_seen` 为成功入库页数。website 同步仅由显式 API 触发，未加定时调度。
- **测试**：新增 `tests/test_multisource_sync.py` 7 项（连接过滤与 website 状态、website 同步入库/状态、部分与全部抓取失败错误码、请求校验与 fixture 禁用、旧 sync_runs 迁移+备份、跨连接冲突双向回归）；本机全量 `pytest -q`（fixture）→ **277 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过；CI 见 PR。
- **真实端到端尝试（2026-12-16，隔离 real 库，B 侧历史记录）**：对 `https://www.gbu.edu.cn/` 发起 website 同步：抓取/入库成功（1 源、1818 字、synced_at 已写），但当时本机主仓库 `backend/.env` 没有配置 `CAMPUS_RADAR_LLM_BASE_URL/MODEL/API_KEY`，提取按 fail-closed 记为 `extraction model unavailable`，run 为 `failed/PARTIAL_EXTRACTION_FAILED`、`sources_seen=1`、items=0，未产生伪造事项；临时库已删。**随后 C 已用 DeepSeek 在真实模型下完成 website 2 页 + 合成 wechat/wecom 导出源首轮提取（4/4，见顶部更正）**；真实长期轮转/泛化、候选与更大规模引文质量仍未验收。
- **未验证/未做**：website 定时调度、wecom/wechat、manual 同步、真实模型长期轮转/泛化与候选；真实连接切换/重启中断的 website 场景；SMTP 小时级/限流与 Web Push HTTPS 真机仍未验收。

---

## 2026-12-15｜多源统一存储 + website/manual 适配器（对应已冻结协议 #53）

- 分支 `feat/multisource-storage`，最初基于 #55 head `09587dd`，已同步最新 `main=88bce1c`（含 #56 跨来源 golden）；按协议先落 website + manual。
- **存储迁移**：`sources` 重建为通用结构，新增 `source_type/external_id/channel_label/synced_at/coverage_note/content_hash`，唯一键改为 `(source_type, account, folder, external_id)`；首次升级前备份 `.pre-multisource-v03.bak`（`source_migration.py`）。旧邮箱行保留 `source_id`/字段，回填 `source_type=email`、`external_id="<uidvalidity>:<uid>"`、`channel_label="邮箱/<folder>"`；外键 `event_sources` 在迁移中保持（`PRAGMA foreign_keys` 关闭/重开 + `foreign_key_check`）。邮箱 `source_id` 公式不变。
- **写入**：`store.upsert_source_message(...)` 写任意来源，`upsert_source(...)` 作为邮箱封装；内容哈希（subject/sent_at/received_at/body_text/links/channel_label）变化才重置 `extract_status=pending`、清空 extract_error/extracted_at；重复同内容保持已有 extraction 状态；`source_as_mail` 追加 `source_type/external_id/channel_label/synced_at/coverage_note`，`sync.process_pending` 从数据库模式补 `data_mode` 传给 C。
- **适配器**：`app/sources.py`
  - `website`：`python -m app.sources website URL...`（仅 real 模式；fixture 拒绝，避免真实内容冒充 fixture）只读公开 http(s) 页面，不登录/不带 Cookie；可见文本 + 链接，脚本/样式/图片/音视频/附件不识别并写 `coverage_note`；稳定 URL 作 `external_id`、同 URL 重复抓取更新同一来源；单页读取上限 5 MB，超出直接失败不截断；抓取/超时失败抛 `WebsiteFetchError`（仅异常类型，不含正文）。
  - `manual`：`python -m app.sources manual file.json`（数组或 `{messages:[...]}`）本地导入 JSON，强制 `source_type=manual`、`account=manual-local`；`external_id` 可给或按内容哈希稳定生成；未知字段/空正文拒绝；不称自动来源。
- **API/能力**：`GET /api/sources/{id}` 追加新字段与 `data_mode`（旧字段/邮箱字段保留）；`capabilities` 新增 `website`（当前 `unavailable`，尚无已配置连接）与 `wecom`（`not_implemented`），`wechat` 仍 `not_implemented`；`docs/data_contract_v0.2.md` features 列表同步；README 增加多源 CLI/字段说明。
- **验证**：新增 `tests/test_multisource.py` 19 项（旧表迁移+备份+FK、邮箱 ID 兼容、HTML 解析、本地 HTTP 真抓取、手动导入校验/稳定 ID、幂等与仅内容变化重提、邮箱 upsert、来源 API 新字段、capabilities 新键、`process_pending` 传 `source_type/data_mode`、manual CLI；另含 website/manual 适配器输出经 C 的真实校验链路验证：非空 `start_at`/`venue`/`eligibility_text` 均须有同名字段逐字引文，缺任一同名字段引文即拒绝入库）；本机全量 `pytest -q`（fixture）→ **270 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过。CI 见 PR。
- **真实验收（website，隔离 real 库）**：`CAMPUS_RADAR_MODE=real` + 专用 DB 运行 `python -m app.sources website https://www.gbu.edu.cn/` 成功：`source_type=website`、`external_id=https://www.gbu.edu.cn/`、`channel_label=www.gbu.edu.cn`、`subject=大湾区大学`、正文 1818 字符、42 个链接、`synced_at` 为真实读取时间、`extract_status=pending`、`content_hash` 非空；B 当时未在该页做真实模型提取/事项验收，**后续 C 已用 DeepSeek 对 GBU 公开页面 2 页（1625/1606）+ 合成 wechat/wecom 导出源完成首轮 4/4（见顶部更正）**。第二次立即抓取因站点超时失败（`WebsiteFetchError(TimeoutError)`），未入库重复行、现有来源仍只有 1 条——真实重复抓取幂等仅离线单测验证；临时库已删除。
- **未验证/未做**：`POST /api/sync {connection_id}`、`GET /api/connections` 的多源连接状态与 website 配置/定时同步（本批只做 CLI 适配器与存储，协议 §3 的 API 留在下一批）；wecom/wechat 授权调查与自动读取；真实模型长期轮转/泛化及更大规模引文/候选质量；website 的 robots/站点策略人工核实未做；真实来源验收仍需按协议每来源一节记录。**未做**小时级 SMTP/派发与真实限流验收。
- **本轮顺带 SMTP 真实认证失败（单次，隔离 fixture 库）**：复用主仓库 `.env` 凭据但仅在进程内把 `SMTP_PASSWORD` 覆盖为错误值，派发一条 email 提醒 1 次后停止（未继续重试，避免反复错误登录锁定/风控）。结果：`status=pending`、`attempts=1`、`delivery_status=unknown`、`next_attempt_at` 已写入，`last_error="MailSendError: SMTP delivery failed (SMTPAuthenticationError)"`，错误不含密码标记；未验证限流/锁定策略与小时级运行。

---

## 2026-12-15｜Web Push 后端实现（对应已冻结协议 #53）

- 分支 `feat/web-push-backend`，基于 `main` `90f8163`；按 `docs/tasks/B_WebPush订阅与发送协议草案_2026-12-15.md` 实现；协议 #53 已合并冻结（main `673d34b`），A 的前端决策随 #53 合入，B 实现按默认值另需与 A 联调核对。
- 新增 `web_push_subscriptions` 表（首次升级前备份 `.pre-web-push-v03.bak`）：`id/endpoint(UNIQUE)/p256dh/auth/expiration_time/status(active|invalid)/failure_count/last_success_at/last_failure_at/created_at/updated_at`；不存 user_id。
- 配置：`CAMPUS_RADAR_VAPID_PUBLIC_KEY/PRIVATE_KEY/SUBJECT`、`CAMPUS_RADAR_PUSH_TTL_SECONDS`（默认 3600）；`requirements.txt` 增加 `pywebpush>=2.0`（本地已装 2.5.0 验证 import；真实发送仍待 HTTPS+浏览器订阅验收）。`capabilities.web_push`：VAPID 配置完整且依赖可用 → `ready`，否则 `unavailable`（不再是 `not_implemented`）。
- 接口：`GET /api/web-push/config`、`POST/GET /api/web-push/subscriptions`、`DELETE /api/web-push/subscriptions/{id}`（幂等 204）；响应不含 endpoint/p256dh/auth；订阅校验 https、无 userinfo/fragment、base64url keys、expirationTime 数字/null、未知字段 422 `INVALID_PUSH_SUBSCRIPTION`；POST 新 201/重复 200 同 id 并刷新 keys/active/failure_count=0。列表元数据额外包含 `failure_count`（与协议 #53 对齐）。
- 派发：`app/web_push.py` 的 handler 对全部 active 订阅发送，载荷 `{title,body,tag:"reminder-<id>",url:"/#inbox/<item_id>",data:{kind,reminder_id,item_id}}`；推送服务 2xx（至少一个订阅被接受）→ dispatch 记 `submitted`/`delivery_status=unknown`/attempts+1（不写消息中心、不自动标已读）；404/410 → 该订阅 `invalid`；部分失败不重试已成功设备；全部失败复用 `fail_reminder` 退避/5 次 failed，`last_error` 只含异常类型，不泄露 endpoint/keys/服务器正文；订阅结果在 handler 内先 commit，避免 `dispatch_due` 失败回滚丢掉失效标记。
- 主循环：`main.py` 仅当 VAPID 配置完整、`pywebpush` 可用且当前有 active 订阅时才把 `web_push` 加入本 tick 的 handlers；否则 `web_push` 提醒保持 pending、不消耗 attempts。
- 测试：新增 `tests/test_web_push.py` 9 项（配置/依赖/API 隐私与校验/幂等/就绪门槛/载荷与 unknown/部分 404-410 失效/全失败重试终态不泄露/无订阅 handler）；更新 `test_capabilities.py`、`test_reminders_api.py` 的 web_push 期望为 `unavailable`。同步 main `673d34b` 后本机全量 `pytest -q`（fixture）→ **246 passed, 1 warning, 5 subtests passed**；`git diff --check` 通过。
- 未验证：真实 Web Push 投递/浏览器授权/Service Worker/点击路由（需 A 前端 + HTTPS 安全上下文 + 真机）；真实 VAPID 轮换/失效订阅真实 404/410；多设备真实部分成功语义；`pywebpush` 安装由 CI 覆盖（本地已手工安装）；协议 #53 已冻结，A 的前端载荷/展示决策随 #53 合入，B 实现按默认值另需与 A 联调核对。

---
## 2026-12-15｜SMTP 失败重试与短时不间断派发观测（隔离环境）

- 分支 `docs/multisource-webpush-protocols`（纯文档本 PR：本节 + 两份协议草案），基于 `main` `90f8163`（含 #50）。
- **SMTP 失败重试（隔离 fixture 库，真实 `SMTP_SSL` 发送路径；目标为 `127.0.0.1:2525` 关闭端口）**：创建过期 `email` 提醒后连续走 `dispatch_due`——attempts 1..4 保持 `pending` 并写入 `next_attempt_at`，第 5 次后 `status=failed`、`attempts=5`、`next_attempt_at=null`；每轮 `delivery_status=unknown`、`last_error="MailSendError: SMTP delivery failed (ConnectionRefusedError)"`；无通知记录残留（email 渠道不写消息中心）；终态后再派发 `claimed=0`；`last_error` 不含密码/账号标记；凭据未改、未打印，临时库已删。为验证 5 次终止，隔离库内把 `next_attempt_at` 提前（真实退避间隔由现有单元测试验证，未实际等待 1/5/15/60 分钟）。
- **未验证的真实失败类型**：真实 SMTP 认证失败/限流（需要对校园邮箱用错误凭据多次登录，避免触发风控，本轮未做）；成功实发此前已单独验收一次（#44）。
- **短时不间断派发观测（不是小时级长跑）**：隔离 fixture 库 + 真实 uvicorn，`CAMPUS_RADAR_DISPATCH_SECONDS=2`；创建 12 条 `in_app` 提醒（到期时间分布在 20..240 秒）。约 319.5 秒后全部 `submitted`、`delivery_status=delivered`、`attempts=1`、`last_error` 空；消息中心 12 条、12 个唯一 ID；服务日志无异常/无重复领取。该实例日志为 `channels=email,in_app`（`.env` 有 SMTP 配置），但只创建了 `in_app` 提醒，未触发邮件发送。**未验证**：小时级长时间、真实限流/退避、重启中断恢复与高频并发；不能把本次 5 分钟观测当作“长时间运行”已完全验收。
- **协议草案（待 A/C 对齐，未实现）**：
  - `docs/tasks/B_多源接入协议草案_2026-12-15.md`：统一 `sources` 存储（`source_type/external_id/channel_label/synced_at/content_hash/coverage_note`、通用唯一键、邮箱 ID 兼容、迁移备份 `.pre-multisource-v03.bak`）、适配器输入契约、`POST /api/sync {connection_id}`/`connections`/`capabilities`/`sources` 接口、各来源（wecom/wechat/website/manual）的授权边界与验收范围、待确认问题。
  - `docs/tasks/B_WebPush订阅与发送协议草案_2026-12-15.md`：VAPID 配置、`web_push_subscriptions` 表、`GET /api/web-push/config`、`POST/GET/DELETE /api/web-push/subscriptions`、载荷与点击目标、无 active 订阅不领取、部分/全部失败语义、`delivery_status=unknown`、离线与真实验收范围、待确认问题。
- 本 PR 不改代码；验证为上述隔离观测 + 文档审阅；真实多源与 Web Push 仍未验收。

---

## 2026-12-15｜来源变更候选接受/拒绝（独立分支）

- 分支 `feat/change-candidates`，基于 `main` `d63b15d`（含 #43/#44/#45/#47）；接口按 `docs/tasks/B_变更候选接受拒绝_协议草案_2026-12-15.md` 的冻结版实现（该文档在 #46；实现前已按 A/C 对齐意见更新）。
- **候选生成**：`sync.process_pending` 在 `save_items_for_source` 成功后调用 `change_candidates.refresh_candidates_for_source`。候选集 = 通知项 `change_info.related_item_ids` 中存在的 active 项（任意 kind，优先）+ 同 kind active 项，按标准化标题精确匹配 / 起始时间接近 / 最近更新排序，上限 20；传给 C 的字段为 `id/kind/title/category/start_at/end_at/due_at/venue`。调用 C 的 `suggest_item_links`；只收 `update`/`cancellation`，`related_item_ids` 必须 ⊆ 候选集否则丢弃；C 模块不可用/抛错时保留原候选、不把来源标 failed，只写服务端日志（异常类型）。重复同步幂等；已 accepted/rejected 的候选不被覆盖；通知项 revision 变化生成新身份，旧 pending 转 superseded。
- **存储与迁移**：新表 `change_candidates`（确定性 ID 含通知项 revision、变更类型、排序后的目标 ID；`result_json` 保存首次决策响应）；首次加表前备份 `.pre-change-candidates-v03.bak`，已有备份不覆盖；`init_db` 顺序接入。
- **读取**：`items.as_item` 追加 `change_candidate`（id/change_type/related_item_ids/reasons/review_status/status/created_at/decided_at/`acceptable`/`impact_preview`/`impact_token`），`change_info` 保持兼容。`acceptable=true` 仅当 pending、通知项 revision 一致、单一目标、存在、同 kind、目标 active；update 还要求通知项未被任何日程引用。取消的 `impact_preview` 包含 `schedule_ids`（引用目标且未取消的日程）与 `reminder_ids`（pending/failed，日程关联或事项级，按 id 去重）及数量；`impact_token` 为完整对象集合（含候选/通知项 revision/类型/目标 revision/日程与提醒集合）的 SHA-256，不是只比数量。
- **决策接口**：`POST /api/items/{item_id}/change-decision`（body `candidate_id/decision/item_revision/impact_token?`）。单事务 `BEGIN IMMEDIATE`；检查顺序：body 校验 → 候选存在/终态（同决策直接重放首次响应、反向 409 CANDIDATE_ALREADY_DECIDED）→ superseded → item 存在 → revision 一致（409 ITEM_REVISION_STALE）→ reject 可直接拒绝；accept 校验 acceptable（409 CANDIDATE_NOT_ACCEPTABLE）→ 取消接受重算影响，token 不一致返回 409 IMPACT_CHANGED（附新 candidate/impact_preview/impact_token，无副作用）→ 执行副作用并保存结果。说明：候选已终态时**先重放**，因此 update 合并删除通知项后，同一决策重试仍返回首次响应（即使 `/api/items/{notice}` 已是 404）；反向决策 409。错误码：404 ITEM_NOT_FOUND/CANDIDATE_NOT_FOUND、409 CANDIDATE_SUPERSEDED/CANDIDATE_ALREADY_DECIDED/ITEM_REVISION_STALE/CANDIDATE_NOT_ACCEPTABLE/IMPACT_CHANGED、422 INVALID_CHANGE_DECISION。
- **accept update**：内容字段从通知项并入目标（`kind/lifecycle/user_status` 保留目标）；**不复制 evidence（目标 evidence 置空 `[]`）**，`change_info` 清空，`match_info` 重置保守 unknown；内容列确实变化才 `revision+1`，否则不变；activity 更新旧 `events` 投影；可见变化生成 `change` 通知；通知项来源并入目标、`notifications.item_id` 改指目标、通知项 pending/failed 提醒作废、通知项及其 events 删除、其他 pending 候选 superseded；**不自动改/确认日程**；响应 `merged_into=目标`。通知项被日程引用时 accept 返回 409 CANDIDATE_NOT_ACCEPTABLE（FK 安全 + 语义边界）。
- **accept cancellation**：目标 `lifecycle_status=cancelled`、`revision+1`、events 投影同步、生成 `change` 通知（`changes.py` 把 `lifecycle_status` 加入可见字段，标签「进行中/已取消」）；引用目标且未取消的日程全部 cancelled；其 pending/failed 提醒与目标事项级 pending/failed 提醒作废；`submitted/processing`、原通知、目标与通知项的个人状态均保留；通知项本身保留。
- **reject**：只置 `rejected` 并保存空 results，不改事项/日程/提醒/通知；空/多目标或跨 kind 的 pending 候选也可 reject。
- 验证：`cd backend; $env:CAMPUS_RADAR_MODE='fixture'; python -m pytest -q` → **216 passed, 1 warning, 5 subtests passed**（新增 `tests/test_change_candidates.py` 12 项：候选生成/校验/幂等/supersede、真实 C `suggest_item_links` 跨来源接线、sync 触发、取消影响预览与原子执行、同数量替换对象 409、update 合并/不复制 evidence/不自动改日程、通知项被日程引用拒绝但可 reject、内容相同时不升版、404/409/422 校验、acceptable 矩阵、迁移备份）。CI 见 PR。
- **未验证**：真实模型驱动的候选建议（当前用 C 的规则基线 `suggest_item_links`，无真实模型）；真实前端联调（A 尚未接 `/change-decision` 与 `change_candidate`）；多源（微信/企业微信）与真实来源清单；真实 SMTP/IMAP 与本批无关且已单独验收过一次。

---

## 2026-12-15｜SMTP 实发验收（校园企业微信邮箱通道）

- 按 `DEPLOY.md` 第 8 节在隔离 fixture 实例上完成**真实发信**。`backend/.env`（不入库）配置校园企业微信邮箱 SMTP：`smtp.exmail.qq.com:465` + 客户端专用密码（学校域名 MX 为 `mxbiz*.qq.com`，确认为腾讯企业邮），`SMTP_TO` 用同一个测试邮箱。
- 隔离实例：专用临时库（验证后已删除）、`CAMPUS_RADAR_MODE=fixture`、`CAMPUS_RADAR_DISPATCH_SECONDS=15`、`CAMPUS_RADAR_SYNC_SECONDS=0`；启动日志为 `reminder dispatch every 15s channels=email,in_app`。
- `POST /api/reminders`（`item_legacy_fixture-event-001`、`item_revision=1`、`channel=email`、过期 `due_at`）→ 一轮派发后 `status=submitted`、`delivery_status=unknown`、`attempts=1`、`last_error` 为空；收件箱实际收到主题「事项提醒」的邮件，仅 1 封、无重复。
- 结论：**真实 SMTP 实发（认证 + 投递 + 状态记录）通过**。`delivery_status=unknown` 仍正确（SMTP 接受投递 ≠ 收件人已读）；本次只验证了成功路径与单次派发。
- **仍未验证**：真实失败路径（错误凭据/限流重试）、长时间运行与限流、真实邮箱读取（IMAP/TLS）、真实模型、Web Push、多源接入。发送用的是校园企业微信邮箱通道（非个人 QQ 邮箱）；凭据只在 `backend/.env`，未进入仓库或日志。

---

## 2026-12-15｜确认新版本时作废旧版本提醒（独立分支）

- 分支 `fix/stale-reminders-on-revision`，基于 `main` `c32d31f`（含 #36 变更通知）。
- **边界**（A 用临时合成库复现，B 修复）：日程与关联提醒都是 `item_revision=1`，事项升到 2 后，用户 `PATCH /api/schedule/{id}` **只确认 `item_revision=2`、时间不变**。修复前日程写回为 2，但旧提醒仍是 1/`pending`；因为它们未到期、时间也没变，`moved or cancelled` 不触发，旧内容对应的提醒之后仍会被派发。
- **修复**：`update_schedule` 在「仅版本前进」时调用新的 `reminders.cancel_stale_for_schedule(conn, schedule_id, revision)`，把该日程下 `item_revision != 新版本` 且 `pending`/`failed` 的提醒置 `cancelled`；已 `submitted`/`processing` 的不动（无法撤回），刚为**新版本**创建的提醒保留。与日程写入同一 `BEGIN IMMEDIATE` 事务。
- **不变**：只改名称 / 等价时区写法仍保留旧提醒；改期或取消仍撤销该日程所有未发送提醒；重复确认已在日程上的同一版本不改任何提醒；手动 `course`/`personal` 不涉及版本。
- 范围说明：仅处理绑定到该日程（`schedule_id`）的提醒；`schedule_id IS NULL` 的事项级提醒不在本次「确认日程新版本」动作内。
- 回归：新增 `test_confirming_new_revision_cancels_only_stale_pending_reminders`（改名保留全部提醒 → 仅确认新版本：旧版本 pending 取消、新版本 pending 保留、已 submitted 不变 → 再确认同版本不变）；把 `app/personal_time.py` 与 `app/reminders.py` 的修复 stash 掉，该测试必失败。
- 验证：`cd backend; $env:CAMPUS_RADAR_MODE='fixture'; python -m pytest -q` → **203 passed, 1 warning, 5 subtests passed**；CI 见 PR。
- **未验证**：真实邮箱/真实 SMTP 发送；多进程并发写入（当前仍为单进程单锁）。

---

## 2026-12-15｜真实 IMAP 只读读取验收与 reader 导入缺陷修复

- 分支 `fix/imap-policy-import`，基于 `main` `819a9fc`。
- **真实发现并修复的缺陷**：`app/mail/reader.py` 调用 `email.policy.default`，但顶层只有 `import email`，没有导入 `email.policy`。测试环境里 `email.policy` 被其他库先导入，所以 200+ 项测试一直通过；真实同步 worker 第一次解析邮件时抛 `AttributeError: module 'email' has no attribute 'policy'`，被通用兜底记为 `SYNC_FAILED`、`sources_seen=0`。修复为显式 `import email.policy`；新增子进程回归 `test_parse_message_imports_its_own_policy_in_a_fresh_interpreter`（全新解释器里直接解析，旧代码必失败）。
- **真实读取验收**：`backend/.env` 配 `MAIL_IMAP_HOST=imap.exmail.qq.com`、`MAIL_IMAP_PORT=993`、`MAIL_FOLDER=INBOX`、`MAIL_LOOKBACK_DAYS=1`、`MAIL_MAX_MESSAGES=3`（凭据复用客户端专用密码，不入库）。隔离 real 库 + 真实 API：`POST /api/sync` 后 IMAP 登录/TLS 校验通过，`SINCE 14-Dec-2026` 范围内 7 封、按上限读取最近 3 封（UID 140/141/142），`sources_seen=3`。
- **未配置真实模型时的行为**：3 个来源均提取失败（`extraction model unavailable`），整次 run 为 `failed`/`PARTIAL_EXTRACTION_FAILED`、`pending_count=3`、`items=0`、`events=0`——fail-closed，符合预期；真实模型与真实提取**仍未验证**。
- **只读确认**：受控联动——发送合成测试邮件后立即用 `ImapReader.fetch_one`（只读选择 + `BODY.PEEK[]`）读取，读取前后该 UID 的 `\Seen` 均为 `unseen`；未标已读、未移动。期间另一封合成测试邮件被邮箱客户端自己打开而显示已读，非本程序。真实邮箱里留有 2 封合成的「【合成】IMAP 只读读取验收…」邮件（只读验收不删除）。
- 验收用隔离 real 库在验收后已删除，未写入 `data/real.db`。
- 验证：`cd backend; $env:CAMPUS_RADAR_MODE='fixture'; python -m pytest -q` → **204 passed, 1 warning, 5 subtests passed**；CI 见 PR。
- **仍未验证**：真实模型提取、长时间运行与限流、Web Push、多源接入。

---

## 2026-12-14｜B4 第一批：事项变更通知（独立分支）

- 分支 `codex/backend-change-notifications`，基于 `origin/main`，已 rebase 到含 #34/#38 的 `main`；只改 `backend/**`，不动 C 的提取模块。
- **触发**：`save_items_for_source` 发现某事项 `revision` 因来源内容变化而递增时，在同一事务里写一条 `kind=change` 的通知；回滚则该次写入一并消失，不留孤立通知。
- **幂等**：通知 ID 固定为 `ntf_change_<item_id>_r<revision>`，`INSERT OR IGNORE`；同一版本重复同步或重试不会产生第二条。每个新版本各自一条（2、3…）。
- **内容**：只列用户可见字段（标题/类型/分类/相关度/起止/截止/地点/参与条件/链接/摘要/审核状态）的「旧值 → 新值」，最多 4 项并注明总数，摘要等长值按 60 字截断；标题形如「「事项标题」有更新」。只保存摘要，原文仍回页面查看。审核状态用「已整理 / 待核对」：`ready` 只表示 C 的提取与结构校验通过，**不代表**用户或人工已核对，不能写成「已核对」。
- **不通知的情况**：首次入库；内容相同的重复同步；用户状态变化（不升版本）；只有内部字段（`evidence_json`、`review_reasons_json`、`change_info_json`）变化的版本递增——仍升版本但不打扰用户。
- **不改已确认日程**：`schedule_entries` 保留自己的标题与时间，A 用 `schedule.item_revision < items.revision` 判定存在待确认更新。撤销旧提醒/确认后更新行程留到下一批（数据契约「pending update」）。
- **仍存在的身份限制**：事项 ID 沿用 B2 的「来源 + kind + 标题 + 时间」匹配，标题被改写时旧事项会被移除、新事项另建 ID，因此不会出现「标题：A → B」通知；跨来源合并也尚未实现。正文中的「标题」项为同一行被显式改写的未来场景预留。
- 能力标记不变：`notifications` 仍为 `ready`，新增的只是已有消息中心的 `change` 类型。
- 复审修改（A）：`REVIEW_LABELS` 的 `ready` 由「已核对」改为「已整理」；新增 ready ↔ needs_review 转换的措辞回归。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q` → **202 passed, 1 warning, 5 subtests passed**（新增 10 项：首次不通知、重复同步不通知、可见字段变化一条含旧新值、重复同内容仍一条、第二个版本第二条、用户状态不通知、仅内部字段变化不通知且升版本、长值截断与已读、类型重分类、审核状态转换措辞）。
- **未验证**：真实邮箱同步下的变更（需要真实来源）；真实前端展示；取消/删除类变更（当前删除只是移除行，尚未通知）。

---

## 2026-12-14｜同步状态读取竞态修复（独立分支）

- 分支 `fix/sync-status-snapshot`，基于 `main` `727910b`。
- **现象**：main `727910b` 的后端 CI 偶发 `tests/test_sync.py::test_missing_mail_config_is_reported` 失败——运行确实结束为 `failed`，但 `error.code` 是 `SYNC_FAILED` 而非 `MAIL_CONFIG_MISSING`；同代码的 PR 构建与本地重复运行均通过，属概率性时序问题。
- **根因**：`_sync_status_payload` 用两次独立查询拼状态——先 `latest_run` 得到「running」快照，再 `active_run` 判断是否仍在跑。若 worker 的 `finish_run` 恰在这两次读之间提交，第二次查询已无 running 行，于是把刚结束的运行判为 `failed`，而第一次快照里 `error_code` 仍为空，被兜底合成为 `SYNC_FAILED`。写入侧一直是单条 `UPDATE` + 提交，没有问题。
- **修复**：只读一次最新 run，`running` 由该行 `status` 推导，不再用两次查询拼状态。**错误码写入路径未改动**：`MAIL_CONFIG_MISSING`、`IMAP_ERROR`、`PARTIAL_EXTRACTION_FAILED`、`SYNC_INTERRUPTED` 语义保留；`failed` 且无记录原因时仍合成 `SYNC_FAILED`（用于测试里人工制造的无原因失败）。
- 回归：新增 1 项模拟「最新 run 快照为 running、active 查询为空」的提交夹缝；旧代码得到 `failed` + `SYNC_FAILED`，新代码得到 `running`。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q`（CI 同款调用，`CAMPUS_RADAR_MODE=fixture`）→ **192 passed, 1 warning, 5 subtests passed**；CI 见 PR。
- **未验证**：真实邮箱同步（本机无凭据）；多进程部署下的并发启动仍不支持，本修复不改变该前提。

---

## 2026-12-14｜日程确认版本写回（独立分支）

- 分支 `codex/backend-schedule-revision`，基于 `main` `f7b3dd7`，已 rebase 到含 #31/#33 的 `main`。
- `PATCH /api/schedule/{id}` 带 `item_revision` 时，校验通过后**把该版本写入 `schedule_entries.item_revision`**；此前只校验不保存，导致确认后仍显示旧版本、下一次确认被误判过期。
- 未带版本时保持原值，不覆盖。
- 回归：创建 revision=1 → 事项升到 2 → 确认 2 → 接口与列表均返回 2。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **176 passed, 5 subtests passed**。
- **未验证**：真实提醒发送；本轮仅状态与版本一致性。

---

## 2026-12-14｜提醒领取与重试缺陷修复（独立分支）

- 分支 `codex/backend-reminder-claim-fixes`，基于 `main` `f7b3dd7`。
- **未到期不派发**：`claim_due` 增加 `due_ts <= now` 条件；创建 2099 年的提醒在 2099-01-01 不会被领取，到 2099-01-02 才会。
- **失败终止**：`claim_due` 只领取 `pending`；达到 5 次置 `failed` 后不再领取，重试真正停止。
- **失败事务**：投递 handler 写入后抛异常时先回滚该次写入，再调用 `fail_reminder`，不再触发 `cannot start a transaction within a transaction`。
- 回归：未到期不领取、failed 终止、半写回滚后仍进入退避且通知未残留。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **174 passed, 5 subtests passed**。
- **未验证**：真实 SMTP 实发；本轮为离线状态机检查。

---

## 2026-12-14｜本阶段收口（主干 `ce07933`）

**已合入 main 的 B 侧能力**

| 能力 | 入口 |
|---|---|
| 只读邮箱同步 + 提取入库 | `POST /api/sync`、`GET /api/sync/status` |
| 统一事项（活动/任务等） | `GET /api/items`、`PATCH /api/items/{id}/user-status` |
| 日程与个人时间 | `GET/PATCH /api/preferences`、`GET/POST /api/schedule`、`PATCH/DELETE /api/schedule/{id}` |
| 提醒与消息中心 | `POST/GET/DELETE /api/reminders`、`GET /api/notifications`、`PATCH /api/notifications/{id}/read` |
| 提醒派发（站内） | `CAMPUS_RADAR_DISPATCH_SECONDS` |
| 提醒邮件 | `SMTP_*` + 派发循环 |
| 周期同步 | `CAMPUS_RADAR_SYNC_SECONDS` |
| assistant 编排 | `/api/assistant/recommend`、`/api/assistant/chat`（`CAMPUS_RADAR_ASSISTANT` 默认关闭） |
| 部署与回滚 | `backend/DEPLOY.md` |

- 两个后台循环默认关闭；单次失败只记录循环名与异常类型（不含消息正文），不终止循环。
- 状态诚实：无发送器时 `delivery_status=unknown`；SMTP 接受投递不等于已读；失败运行必带 `error`。

**仍未验收（不能用合成测试代替）**

1. 真实邮箱读取（TLS/证书、真实抓取）
2. 真实模型调用（assistant 仍为规则基线）
3. **真实 SMTP 实发**（需授权测试收件人）
4. Web Push、多源接入、断开/删除数据
5. 长时间运行与限流

**验证**：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **170 passed, 5 subtests passed**。
真实 SMTP 实发步骤见本次提交说明与 `DEPLOY.md` 第 7 节。

---

## 2026-12-14｜B3 第二批：日程编辑/取消与旧提醒撤销（已 rebase 到合并后的 main）

- 分支 `codex/backend-schedule-edit`，已 rebase 到含 #20/#23/#25 的 `main` `e99068f`。
- 新增 `PATCH /api/schedule/{id}`：更新 title/start_at/end_at/status（`confirmed`/`tentative`/`cancelled`），字段白名单；区间必须 `start < end`，否则 422。
- 版本确认：带 `item_revision` 时与 `items.revision` 比对，过期 409；引用事项已不存在也 409。
- 改期判断使用**规范化时间戳**：`19:00+08:00` 与 `11:00Z` 视为同一时刻，不会误撤提醒。
- **语义**：`confirmed → tentative` 不撤销提醒（仅确认程度变化）；时间变化或变为 `cancelled` 才撤销。
- **撤销入口已收口**：`_cancel_entry_reminders` 现在调用 `reminders.cancel_for_schedule`，不再保留裸 SQL。
- 新增 `DELETE /api/schedule/{id}`：取消并撤销未发送提醒，204；重复删除仍 204；不存在 404；不删除来源与事项。
- 写入均在 `BEGIN IMMEDIATE` 事务内，异常回滚。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **160 passed, 5 subtests passed**。
- **未验证**：真实邮件投递；本轮只验证日程与提醒记录联动。

---

## 2026-12-13｜B3 第四批：提醒邮件发送（独立分支，基于派发分支）

- 分支 `codex/backend-email-sender`，基于 `codex/backend-reminder-dispatch`。
- 新增 `app/mail/sender.py`：`SMTP_SSL` 隐式 TLS，显式 `create_default_context(SERVER_AUTH)`，强制证书链与主机名校验，不提供关闭开关。
- 配置：`SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD`/`SMTP_FROM`/`SMTP_TO`；缺任一项 `email_ready()` 为假，邮件提醒保持 `pending`，不会被领取。
- 派发：`dispatch_due(handlers=...)` 按渠道分派，只有配置了 transport 才领取 `email`；失败沿用退避，错误只记录异常类型，不含凭据或服务器原文。
- **如实**：SMTP 接受投递不等于收件人已读，邮件成功后 `delivery_status` 仍为 `unknown`（仅站内写入记 `delivered`）。
- 离线测试：用假 `SMTP_SSL` 验证 TLS 上下文（`CERT_REQUIRED`、`check_hostname`）、凭据不入错误、成功/失败状态与重试。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **141 passed, 5 subtests passed**。
- **未验证**：真实 SMTP 登录与实发、授权收件人收信、退信与限流；需要本机配置与授权收件人后单独验收。

---

## 2026-12-13｜B3 第三批：站内提醒派发（独立分支，基于 B3 第一批）

- 分支 `codex/backend-reminder-dispatch`，基于 `codex/backend-b3-reminders`。
- `dispatch_due`：同一事务领取到期提醒，投递 `in_app` 时写入消息中心，通知 ID 固定为 `ntf_<reminder_id>`，重复派发不会产生第二条。
- 只领取 `in_app`；`email`/`web_push` 保持 `pending`，避免因缺少发送器被反复记失败。
- 成功：`status=submitted`、`delivery_status=delivered`（本地写入是可靠回执）、`attempts+1`。
- 失败：走既有退避（1/5/15/60/180 分钟），5 次后 `failed`；错误只记录类型与消息，不含凭据。
- 重启：`processing` 恢复为 `pending`，随后补投一次，测试验证仍只生成一条通知。
- 可选后台循环：`CAMPUS_RADAR_DISPATCH_SECONDS`（默认 0 关闭），线程异常不终止循环，关闭时 join。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **136 passed, 5 subtests passed**；新增 4 项派发回归。
- **未验证**：邮件/Web Push 发送、真实到期时间与长时间运行；循环仅做静态接线与默认关闭验证。

---

## 2026-12-13｜B3 第一批：持久提醒与消息中心（独立分支）

- 分支 `codex/backend-b3-reminders`，基于 `main` `17af0ee`，已 rebase 到 `ca950ec`。
- 新增 `reminders`、`notifications` 表；首次加表前生成 `.pre-reminders-v03.bak`，不覆盖已有备份。
- `POST /api/reminders` 幂等：键为 `item/schedule/item_revision/channel/due_at`，重复提交返回已有记录（200），首次 201；item revision 过期或日程已取消返回 409；不存在返回 422。
- 并发：校验、查重与插入在 `BEGIN IMMEDIATE` 内完成；仍捕获 UNIQUE 冲突并按幂等键回查，返回同一行。32 线程真并发回归验证只落一行且全部返回同一 ID。
- 生命周期：`pending → processing → submitted|failed`，`cancelled` 由 DELETE 设置；`delivery_status` 始终 `unknown`，**没有发送器，不声称已送达**。
- 投递控制：`claim_due` 在 `BEGIN IMMEDIATE` 内领取；失败按 1/5/15/60/180 分钟退避，5 次后 `failed`；重启时 `processing` 回到 `pending` 并记录「结果未知」。
- **迟到回调防护**：`fail_reminder` 只接受 `processing`/`pending`；`cancelled` 原样保留（不撤销用户操作），`submitted` 不改写状态与 `attempts`。状态矩阵有回归。
- 消息中心：`GET /api/notifications`（含 `unread_only`）与 `PATCH /api/notifications/{id}/read`；已读仅由显式操作设置。
- 能力：`notifications` 标 `ready`；`email_push`/`web_push` 仍 `not_implemented`（无发送器）。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **134 passed, 5 subtests passed**。
- **未验证**：邮件/SMTP、Web Push、真实到期投递与送达回执；本轮只验证持久化与状态机。

---

## 2026-12-14｜B3 第五批：周期同步（独立分支）

- 分支 `codex/backend-periodic-sync`，基于 `main` `ca950ec`。
- 新增 `app/periodic.py::sync_tick`：复用 `POST /api/sync` 的 `start_sync`，不另写抓取逻辑。
- 跳过条件（返回 `started=false` 并说明原因，不抛错）：fixture 模式、凭据缺失、扫描范围未配置、已有运行中任务；竞态下对方先启动时按 `already_running` 处理。
- 后台循环：`CAMPUS_RADAR_SYNC_SECONDS`（默认 0 关闭）；单次 tick 异常不会终止循环。
- 不伪造 `last_success_at`：成功时间仍只来自真实完成的 run。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **167 passed, 5 subtests passed**；新增 7 项覆盖各跳过分支、启动、完成后恢复与竞态。
- **未验证**：真实邮箱周期抓取、长时间运行与限流；循环默认关闭。

---

## 2026-12-11｜B2 第五批：assistant 接口骨架与契约测试（独立分支）

- 分支 `codex/backend-assistant-orchestration`，基于 `origin/main` `4526cf6`；只新增 B 侧编排，不修改 C 的 `assistant/**`。
- 新增 `app/assistant_adapter.py`：封装 C 的 `recommend_items`/`answer_question` 与两个异常；模块缺失 → `ASSISTANT_UNAVAILABLE`，请求非法 → `ASSISTANT_INVALID_REQUEST`。
- 新增 `app/assistant_service.py`：候选只取 `lifecycle_status='active'` 的 items（上限 50），`context` 由 B 组装（`now/timezone/preferences/schedule_entries`，表不存在时给安全默认值），chat 只为候选来源加载**完整正文**。
- 返回前二次核对：建议 `item_id` 必须在本次候选内，引文 `source_id` 必须在候选来源内且 `quote` 逐字见于正文；未通过者隐藏并写入 `warnings`，不静默展示。
- 开关 `CAMPUS_RADAR_ASSISTANT`（默认 `off`）：关闭 → `503 ASSISTANT_DISABLED`、能力 `not_implemented`；开启但 `app.assistant` 不可用 → `503 ASSISTANT_UNAVAILABLE`、能力 `unavailable`。C 的 #11（`3de0488`）已合入 `main`；本分支合并主干后即可开启联调，合入前仍默认关闭，真实模块与模型标记为未验证。
- 只读：查询不写 `items`、`events`、`schedule_entries`、`reminders` 或 `user_status`，回归中有前后计数断言。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **84 passed, 5 subtests passed**；新增 7 项覆盖开关、能力状态、候选限定、引文核对、422 与只读性。
- 状态：默认关闭、待审查。已同步 `main` `17af0ee`（含 #7、#11、#15）。
- **引文降级**（2026-12-13）：C 返回的引文若全部未通过 B 的核对，事实答案不再返回，改为明确的证据不足回复并撤销全部建议；部分有效保留答案与有效引文；C 自己的证据不足拒答原样保留。四类场景均有回归。
- **未验证**：真实模型调用；规则基线为 C 的本地实现，不代表模型效果。

---

## 2026-12-11｜PR #15 第二批复审修复

- **整批精确匹配优先**：`_assign_rows` 先为所有 draft 预留 `kind+title+start+due` 完全一致的已有行，再做“同名同时间但改分类”“同 kind+title 但改时间”“仅同名”的弱关联；弱关联只有在候选唯一时才采用，歧义不取第一条。避免前置的改期事项抢走后续未变事项的精确匹配，导致 ID 与个人状态错配。
- **重建投影继承状态**：`_upsert_legacy_event` 新建 events 行时读取该事项当前 `user_status` 写入，`activity→learning_task→activity` 重建后不再回落 `undecided`；更新已有投影仍不改状态。
- 回归新增：同名两事项其一改期并排在最前仍保持 ID 与 completed/interested；重建投影保留 completed。完整后端 **96 passed, 5 subtests passed**。
- 注意：已同步 `main` `94a24b7`（含 #7、#11）；冲突只在能力标记与文档，`items` 与 `schedule` 同时标 `ready`。组合验证见后端 `codex/backend-integration-verify`。

---

## 2026-12-11｜PR #15 复审五点阻塞修复

- **失败不删旧数据**：`save_items_for_source` 先完成 draft 校验；若所有候选都不可用，直接返回 `(0, skipped)` 且不进入写事务，来源标 `failed` 但旧事项保留。真正的 `items=[]` 才清理该来源数据，两者已区分并有回归。
- **换序/插入保持身份**：不再用“来源+序号”生成 ID。改为按 `kind+title+start_at+due_at` 依次匹配该来源已有行，未匹配才用内容哈希新建 ID；重排、前置插入、甚至 activity→learning_task 重新分类都保留同一 `id` 与 `user_status`。
- **旧数据升级不重复**：保存后清理该来源不再是当前候选的旧 event（以及 `item_legacy_<event_id>` 投影），重启迁移只对仍存在的 legacy event 生成投影。
- **/items 与 /events 状态一致**：`set_user_status` 现在对同 ID 的 events 行同步 `user_status`，旧 `item_legacy_` 前缀仍映射回原 event。
- **重新分类撤销投影**：非 `activity` 的保留事项会删除同 ID 的 events 行，旧 `/api/events/{id}` 返回 404。
- 全部写库操作在同一事务内，异常回滚；已确认日程引用的 item 不会被清理。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **94 passed, 5 subtests passed**；另用复审方提供的独立脚本（7 项）在本地临时运行，全部通过后已删除，未提交。
- **未验证**：真实邮箱读取、真实模型调用。合成检查不代表真实接入。

---

## 2026-12-11｜B2 第四批：extract_items 统一事项入库（独立分支）

- 分支 `codex/backend-b2-extract-items`，基于 `origin/main` `4526cf6`；仅改 `backend/**`，不动 C 的 `extraction/**`。
- 新增 `app/item_store.py`：把 C 的 v0.2 draft 写入 `items`。ID 由 `source_id + 序号 + title + start_at` 稳定生成，重复同步更新同一行；`revision` 仅在内容变化时 +1，用户状态变化不增版本。
- `activity` 同时以**相同 ID** 投影到旧 `events`，`/api/events` 继续可用；`migrate_legacy_events` 跳过已有同名 item 的 event，避免重复 `item_legacy_*`。任务类（`learning_task` 等）只进 `items`，不混入旧活动列表。
- `extraction_adapter` 同时接受 v0.2 `{items}` 与旧 v0.1 `{is_activity,events}`；模型不可用/输出不合法仍判失败，不伪造事项。`capabilities.features.items` 改为 `ready`，`schedule` 仍属另一分支，未在本分支声明。
- 回归覆盖：多类型入库、重复同步幂等、仅在内容变化时升版、用户状态保留、删除不再产出的候选、非法 draft 计入失败、未知冲突/资格保持 `unknown`、B↔C 真实校验链路（用 C 的 `set_model_client` 注入离线响应）。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **87 passed, 1 warning, 5 subtests passed**；`compileall` 通过。
- **未验证**：真实邮箱读取、真实模型调用；本分支未包含 `schedule`/preferences（已随 #7 合入 `main`）。邮件发送与持久提醒仍属 B3。

---

## 2026-12-08｜PR #7 复审阻塞修复

- accepted_item 只允许 lifecycle_status=`active` 的活动；cancelled/ended/unknown 均拒绝确认并返回 409，不把取消活动写入 confirmed 日程。
- `BEGIN IMMEDIATE` 先取得 SQLite 写锁，随后在同一个事务中读取 item 的 kind、lifecycle_status、revision 并插入 schedule_entries；错误回滚。并发更新若先完成，则旧 revision 拒绝；确认若先取得锁，版本更新等确认提交后再执行，不存在校验和插入之间被改写的窗口。
- 回归测试覆盖取消状态、legacy 取消投影、并发更新先于校验和并发更新试图插入校验与写入之间。完整后端套件 **66 passed, 1 warning, 3 subtests passed**；本地未验证真实邮箱、真实模型和任何提醒发送。
- 本修复只更新 PR #7 的 B 负责文件；PR #6 的 C 代码不修改、不合并。提醒仍按 B3。

---

## 2026-12-06｜B2 第三批：preferences 与手动个人时间

- 基于 `codex/backend-b2-items` 新建 `codex/backend-b2-personal-time`，保留旧 events、来源、用户状态和 items 版本迁移。
- 新增 `GET/PATCH /api/preferences`：单用户本地偏好、可用日期区间、安静时段、通勤缓冲与 IANA 时区校验。
- 新增 `GET /api/schedule` 和 `POST /api/schedule`：只接受带明确时区且 `start_at < end_at` 的 course/personal/accepted_item。accepted_item 必须引用现有 item 和当前 revision；过期 revision 返回 409。schedule 查询按区间重叠返回。
- 日程记录持久化；fixture 重置和旧活动投影不会删除仍被确认行程引用的事项。首次添加个人时间表前生成 `.pre-personal-time-v02.bak`，不覆盖已有备份。
- `schedule` 能力标记 ready；items 仍为 not_implemented（C 的多类型 `extract_items` 尚未接入 B 同步）。提醒数组明确返回未实现错误，邮件发送和持久提醒仍属 B3。
- 验证：`backend\\.venv\\Scripts\\python.exe -m pytest -q backend\\tests` → **60 passed, 1 warning, 3 subtests passed**；真实邮箱、模型和发送均未验证。

---

## 2026-12-06｜B2 第二批：旧活动投影与 items 查询（独立分支）

- 从已包含 PR #3、#4 的 `origin/main` 新建 `codex/backend-b2-items`；C 的修复由 C 提交，本分支不修改其提取模块。
- 新增 `items`、`item_sources` 表；旧库首次升级前用 SQLite backup API 保存同目录的 `<db>.pre-items-v02.bak`。重复初始化不会覆盖备份；若备份存在但升级未完成则拒绝继续，需要人工检查/恢复。回滚前停服务，将备份恢复到原 DB 路径并保留备份，勿在服务运行时直接复制 WAL 文件。
- 历史及后来写入的旧活动会投影为 `item_legacy_<event_id>`，保留旧 `/api/events`、来源及同步接口；fixture 仍保留原日期和显式演示参照时间。`GET /api/items` 支持 kind/relevance/user_status/q/from/to/include_inactive，详情及 PATCH user-status 已实现；来源内容变动递增事项 revision，用户状态变化不增加来源版本。
- **范围如实**：尚未将 C 的 `extract_items` 接入 B 的同步写库，因此任务/校园事务等尚不会由邮件进入 items；`capabilities.features.items` 仍是 `not_implemented`，避免 A 把局部活动投影视为完整统一事项能力。`schedule`、偏好、发送与持久提醒也尚未完成。真实邮箱和模型调用均未验证。
- 下一步：独立增量接入 `extract_items`、多类型事项去重/版本及旧 activity 投影，再将 items 能力标 ready；随后做个人偏好及时间段。邮件发送和持久提醒仍属 B3。

---

## 2026-12-04｜B2 首批：capabilities 与 connections（待复审）

- 基于合并后的 `main` `b3423f1` 新建 `codex/backend-b2-capabilities-connections`。
  仅修改 `backend/**`；不动 C 的 `extraction/**` 或共享契约。
- `GET /api/capabilities` 返回 v0.2 `{schema_version,data_mode,features}`：旧活动和来源详情
  标 `ready`；items/schedule/recommend/chat/notifications/email_push/web_push/wechat 一律
  `not_implemented`，不因 C 的模块已存在或本机有密码就宣称整体服务可用。
- `GET /api/connections` 只列本机邮箱，不虚构微信或网站：未配置 `not_configured`；
  凭据已填但无成功读取记录 `disconnected`；同步中 `syncing`；最新失败 `error`；
  有限范围成功读取后 `connected`。`last_success_at` 来自真实成功的 sync_runs；
  最近成功但范围内零条消息与失败不同，在 `coverage_note` 明示；不输出账号或密码。
- fixture 模式仅显示 synthetic 演示，连接 `disconnected`、`last_success_at=null`。
  旧 `/api/events`、详情、来源及 sync 接口保持不变。
- 检查：`python -m pytest -q tests` → **50 passed, 1 warning, 3 subtests passed**；
  新增 4 项测试覆盖 fixture、未配置、仅有凭据未验证、同步中/失败/零条成功。
  实际启动 fixture 本地 API：`/api/capabilities` 返回 schema `0.2`、items/email_push
  `not_implemented`、legacy_events `ready`；`/api/connections` 返回单条邮箱
  `disconnected`、`last_success_at=null` 并明示 synthetic；旧 `/api/events` 返回 1 条，
  `demo_reference_at=2026-12-01T00:00:00+08:00`。无真实邮箱/真实模型调用。
- C1 已在 main 合入并通过离线组合测试；C 反馈的截断 URL 和数组 evidence.field
  仍由 C 在其负责目录修复，不属于本 B2 PR；不要把本轮标作真实模型验证。
- 下一批 B2：items 数据迁移/旧 events 投影、preferences 与个人时间/schedule。
  邮件发送与持久提醒归 B3。

---

## 2026-12-04｜B1 复审补丁（v0.2 基线，旧接口保持兼容）

- 分支 `codex/mail-readonly-backend`；合入新版 main 的规划/任务书/契约，不修改共享协议。
- **复现问题**：新版 main 合入后，旧 19 项测试 **15 通过、4 失败**；
  原因是 `2026-12-02` 合成活动被 12 月 4 日的真实当前时间过滤。
- **本次修复**：保持样例原日期，fixture 默认参照 `2026-12-01T00:00:00+08:00`
  （可配置），列表和同步状态明示 `demo_reference_at`；real 模式仍用真正当前时间。
- TLS：`IMAP4_SSL` 显式使用 `ssl.create_default_context(SERVER_AUTH)`，验证证书链与主机名；
  证书错误拒绝登录，未关闭校验。只读 SELECT 与 BODY.PEEK[] 保持不变。
- 数据隔离：默认分别使用 `data/fixture.db`、`data/real.db`；SQLite 内持久记录模式，
  两种模式误用同一 DB 拒绝启动；fixture 导入在真实库上拒绝，原 `campus_radar.db`
  不自动认领或迁移。没有改动真实数据或共享样例日期。
- 重启恢复：单进程启动时把残留的 `running` 作业标为 `failed`/
  `SYNC_INTERRUPTED`，旧来源保留，下一次 POST 可重新启动；**不会自动重试连接邮箱**。
- 额外保护：同步范围必须正整数；模型/IMAP 的任意异常正文不写到可公开查询的状态/日志。
- **本轮实际测试**：`python -m pytest -q tests` → **31 passed, 1 warning**
  （TestClient 的依赖弃用提示）。测试使用模拟 IMAP/提取器；TLS 参数校验为模拟握手。
  另外执行 `CAMPUS_RADAR_MODE=fixture`、`python -m app.fixtures --reset`、
  `uvicorn app.main:app --host 127.0.0.1 --port 8000`：
  `GET /api/events` 返回 1 条（原 `2026-12-02T19:00+08:00`），
  `demo_reference_at=2026-12-01T00:00+08:00`、`last_sync_at=null`；
  来源接口返回完整合成正文；同步状态 idle；不存在活动返回 404；fixture 同步返回 409。
- **尚未实测**：真实邮箱正文读取、真实 IMAP 服务器 TLS 握手、C 实际模型调用。
  不得把 fixture 导入、模拟测试或之前成功的账号认证称为这些步骤已完成。
- **给 A1**：旧 `/api/events`、详情、来源与同步接口保持；fixture 的“未来”
  仅相对于显式 `demo_reference_at`，绝非 12 月 4 日仍真实有效的校园活动。
- **B2 顺序**：capabilities → connections 状态/覆盖 → 带迁移的 items/版本 →
  preferences 与个人时间/schedule；与 C `extract_items` 对接后保留旧 events 投影。
  邮件发送、持久提醒属于 B3，不在 B1 声称已可用。

---

## 2026-12-02｜旧首轮记录（以下保留历史，不代表 B1 新实测）

日期：2026-12-02　分支：`codex/mail-readonly-backend`

## 本轮完成

- IMAP **只读**读取：`SELECT ... readonly` + `BODY.PEEK[]`，默认 `imap.exmail.qq.com:993`；
  解析 MIME、RFC 2047 主题、纯文本/HTML 正文（HTML 兜底转文本）、链接去重。
- 同时保存 `sent_at`（邮件 `Date`，缺失留空）与 `received_at`（IMAP `INTERNALDATE`），不互相替代。
- SQLite 存储：`sources` / `events` / `event_sources` / `sync_runs`；
  来源唯一键 `(account, folder, uidvalidity, uid)` + `source_id` 唯一约束。
- 活动 ID 由 `source_id + 序号 + title + start_at` 生成，同来源重试更新同一条，不重复建活动；
  一来源多活动；提取失败保留 `failed` 状态并可重试。
- 与 C 的适配层：动态导入 `app.extraction.extract_events` 与两个异常类；模块缺失/模型不可用
  记为失败并写明原因，不伪造活动；可用 `set_extractor()` 注入。
- API：`GET /api/events`（q/category/from/to）、`GET /api/events/{id}`、`GET /api/sources/{id}`、
  `POST /api/sync`（202，后台、单飞）、`GET /api/sync/status`；错误统一 `{error:{code,message}}`。
- fixture 模式与 `python -m app.fixtures`：无需凭据即可给 A 联调；不写真实 `last_sync_at`。
- CLI：`python -m app.mail.cli --uid N` 本地核查一封邮件。

## 实际执行的命令与结果

```text
$ python -m pytest -q
19 passed

$ python -m app.fixtures --reset --db data\demo.db
fixture rows imported into data\demo.db

$ uvicorn app.main:app --host 127.0.0.1 --port 8000
[campus-radar] mode=fixture db=demo.db mail_configured=no
[campus-radar] fixture mode: real mailbox sync is disabled

$ curl /api/events
total 1 | [合成开发样例] 校园创意讲座 | 示例教学楼101 | 2026-12-02T19:00:00+08:00
| mode fixture | last_sync None

$ curl /api/sources/fixture-mail-001
subject [合成开发样例] 校园创意讲座 · body 这是合成开发数据…（完整正文返回）

$ curl /api/events/nope      -> 404 {"error":{"code":"EVENT_NOT_FOUND",...}}
$ curl -X POST /api/sync     -> 409 {"error":{"code":"SYNC_DISABLED",...}}
$ curl /api/sync/status      -> {"status":"idle","pending_count":0,...}

$ python -m app.mail.cli --uid 1   （未配置凭据）
config error: missing mail settings: MAIL_ADDRESS, MAIL_PASSWORD, MAIL_LOOKBACK_DAYS, MAIL_MAX_MESSAGES
exit=2
```

## 未进行（如实说明）

- **没有做真实邮箱读取**：本机没有授权账号与专用密码，未登录任何真实邮箱，
  `/api/sync` 的真实 IMAP 路径只用模拟 Reader 做过单测。
- **没有真实模型调用**：C 的 `app.extraction` 尚未合并，`sync` 会把来源记为 failed
  （`EXTRACTION_UNAVAILABLE`/`PARTIAL_EXTRACTION_FAILED`），这是预期行为。
- 附件、图片 OCR、跨邮件同一活动合并未实现。

## 给 A（前端）

- 基址 `http://127.0.0.1:8000`，可直接用 fixture 模式联调：
  `CAMPUS_RADAR_MODE=fixture` + `python -m app.fixtures`。
- `GET /api/events` 返回 `{items,total,last_sync_at,mode}`，**已按开始时间排好序**，前端不要再排。
- 未知开始时间的事件排在已知未来活动之后；显式传 `from/to` 时只返回时间已知的活动。
- `GET /api/sources/{source_id}` 返回完整 `body_text`，用于“查看原文”。
- 真实同步需 B 本机配置；前端只需调用 `POST /api/sync` 与轮询 `GET /api/sync/status`。
- 错误体固定为 `{"error":{"code","message"}}`，可直接展示 `message`。

## 给 C（提取）

- B 调用方式：`app.extraction.extract_events(mail: dict) -> dict`，
  `mail` 形状即 `fixtures/mail.sample.json`（含 `source_id/subject/sent_at/received_at/body_text/links`）。
- 需要导出的异常：`ExtractionUnavailableError`（无模型/网络）、`ExtractionValidationError`（结果不合法）。
- B 会校验 `is_activity` 为布尔、`events` 为数组、二者不矛盾，再入库；不合规即失败并记录。
- `events[]` 中每项至少给 `title`（其余字段缺失会存 `null`）；`start_at` 无时区会被按 `+08:00` 解释。
- 活动 ID、`source_ids`、用户状态由 B 生成，C 不要输出。

## 已知限制与下一步

1. 真实 IMAP 端到端尚未验证；需要 B 在本机配置后运行 `POST /api/sync` 并核对 `sources` 行。
2. 单飞限制是**进程内**的：多进程部署会各跑一份，首轮只监听 127.0.0.1 单进程，可接受。
3. `pending_count` 把 `failed` 也计入（可重试），与“尚未成功提取”一致。
4. 下一轮：跨邮件同活动合并、附件/OCR、兴趣偏好与个人状态接口。
