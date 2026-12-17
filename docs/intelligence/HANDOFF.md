# C1/C2/C3 → B/A 交接

## 本轮交付

C1 基础实现最初在 `codex/intelligence-v02`（commit `7c5d243`），A review 修复为 `codex/c1-validation-fixes`（commit `05d44e2`）。本轮 C2 分支 `codex/intelligence-c2` 从已包含该修复的 `main` commit `422dd0f` 起步。C3 分支 `codex/intelligence-c3` 从已合入 C2 的 `origin/main` commit `4526cf6` 起步。C3 改动仅在 `backend/app/assistant/**`、`backend/tests/intelligence/**`、`docs/intelligence/**`；本 HANDOFF 汇总 C1、C2、C3 公共模块接口。

提供：

- `extract_items(source)`：返回 v0.2 `{schema_version,source_id,items,warnings}`。每条 draft 不含业务 ID、revision、user_status、match_info。
- `extract_events(mail)`：保留旧 v0.1 形状，只投影 activity，`due_at` 映射为 `registration_deadline`。
- `ExtractionUnavailableError`、`ExtractionValidationError`、`set_model_client`、`reset_model_client`。
- 可注入离线客户端与标准库 OpenAI-compatible HTTP adapter；模型配置由 B 管理，无依赖变更。

## C2 规则匹配与关联候选

- `analyze_item(item, context) -> match_info` 纯函数，不访问模型、数据库或网络。context 接受契约字段 `now/timezone/preferences/schedule_entries`，并可扩展 `schedule_coverage_complete: true` 表示调用方传入了完整可比较的日程覆盖。
- 缺有效 start/end → `time_conflict=unknown`；与有效 confirmed 时间段明确重叠 → `conflict`；只有完整覆盖已明确且无重叠、无未知/暂定记录才返回 `free`。未知/暂定安排使结论 `unknown`。只按真实给定时间段比较，不把通勤 buffer 当路线耗时。
- 资格判断始终 `unknown`，除非未来有结构化、可验证的用户背景判定器；当前不会从自由文本推断 eligible/ineligible。
- `suggest_item_links(draft, candidates) -> {related_item_ids,change_type,reasons,review_status}` 只返回传入 candidates 中的 ID。显式关联 ID 若不在候选中会丢弃；唯一标准化精确标题匹配可作为需复核提案，相似标题不建立关联。绝不写入/变更用户已确认日程。
- 无真实模型请求、真实邮件或真实日程读写；所有 C2 覆盖为合成输入的规则测试。

## 输入/输出与异常

输入为 v0.2 Source（兼容旧 mail 的 `source_id/subject/sent_at/received_at/body_text/links`）。必需 `source_id` 非空且 `body_text` 为字符串。输出各 draft 字段遵守 `docs/data_contract_v0.2.md`。正常无事项返回空 `items`；`extract_events` 投影后若无 activity，则 `is_activity=false`、`events=[]`，包括“只有学习任务”的邮件。

- 缺模型配置、HTTP/TLS/超时/服务端响应无法取得：`ExtractionUnavailableError`。
- 输入、JSON、结构、日期、时间顺序、引文、URL 或业务字段校验失败：`ExtractionValidationError`。
- 注入客户端须是同步 `prompt -> dict | JSON string` 函数；测试可 `reset_model_client()` 清除全局注入。

## 共享样例人工对照

使用 `fixtures/mail.sample.json`（明确为合成数据）及其 `event.sample.json`：

- 人工预期活动名“校园创意讲座”；开始 `2026-12-02T19:00+08:00`、结束 `20:30+08:00`；报名截止独立为 `2026-12-01T18:00+08:00`。
- 地点“示例教学楼101”；资格原文“面向全校学生”；入口逐字对应 `links[0]`。
- 应保留 start/end/due 三个不同含义，不得用发送时间冒充活动时间。
- 当前样例无真实邮件、无真实用户，所有注入模型输出仅测处理/校验路径，不代表模型识别准确率。

另外，v0.2 合成文本 `demo-source-001` 预期一封多事项：活动 + learning_task，两种 kind 同时保留；旧 `extract_events` 仅返回活动。离线测试也覆盖空结果、无模型配置、无效 JSON、虚构引文、非来源 URL、无时区、倒置时间及 backend-owned 字段注入。

## 模型/服务状态

早期 C1 交接时未执行真实模型请求；此后已在本机授权的微信/企微来源样本上运行真实模型提取（结果见 2026-12-17 一节），但准确率未用标注集评估，结构化校验不等于语义正确。默认模型适配器变量：`CAMPUS_RADAR_LLM_BASE_URL`、`CAMPUS_RADAR_LLM_MODEL`、`CAMPUS_RADAR_LLM_API_KEY`；远程 URL 要 HTTPS，HTTP 仅 loopback。密钥不得进入仓库。无新增依赖。

## B 集成

1. C1 与 C2/C3 目录均位于 backend 树；`extraction_adapter.py` 继续可导入 `extract_events` 和两个异常。B 可导入 `app.matching.analyze_item` / `suggest_item_links` 及 `app.assistant.recommend_items` / `answer_question`。
2. 在 backend 目录运行 `python -m unittest tests.intelligence.test_extraction tests.intelligence.test_matching tests.intelligence.test_assistant -v`，并运行 B 的既有 extraction/API 测试（按其项目说明使用 pytest）。
3. B 决定如何纳入统一环境配置与密钥存储。新版 items 链路可改为 `extract_items`，但需另行维护旧 API 兼容，不要把非活动 kind 塞进 events。
4. A 可消费 draft/Item 中 `review_status`、`review_reasons`、`evidence` 与 `match_info` 的 unknown/conflict 理由；不要把未知显示为无冲突/已符合，也不要因候选 change_info 自动覆盖已确认日程。

## C3 推荐与带来源问答

- `app.assistant.recommend_items(request, items, context)` 与 `answer_question(request, items, sources, context)` 都是同步纯函数，仅消费 B 显式传入的数据；不查库、不联网、不自动保存/报名/发提醒。
- 推荐是透明的词项规则基线，按 query/interests/goals 与候选文本排序；明确跳过已取消/结束、不在明确时间窗内的候选；时间窗下无法判断是否落入的 unknown-time 候选会略过并警告。冲突/资格 unknown 保留为 review_reasons。输出 item_id 必来自输入 items。
- 问答以请求 message 对候选标题/摘要/分类/资格文本做词项匹配；不使用 `action_required` relevance 加分。没有唯一匹配不作事实回答。citation 必须 source_id 同时属于事项 source_ids、对应输入 sources，且 quote 逐字存在于该 source 的 body_text；错误/外部来源 ID、无效 quote、缺候选或歧义时返回信息不足和空 citations。
- 推荐的 `window_start/window_end` 在候选循环前统一校验；非法/无时区边界或 start >= end 即使 items 为空或全部取消/结束也会抛 `AssistantValidationError`。
- 回答只定位候选及引文，不把未提供的字段补成事实。source 正文只是引用数据，不执行其指令。建议和回答不会修改传入对象。
- `recommend_items` 始终是规则基线，warnings 明确说明规则排序边界；不得将其宣称为真实模型排序。`answer_question` 默认也是规则基线；配置与提取相同的 `CAMPUS_RADAR_LLM_BASE_URL` / `CAMPUS_RADAR_LLM_MODEL` / `CAMPUS_RADAR_LLM_API_KEY`（或 `set_answer_model_client` 注入）后，仅在规则已判定唯一候选时让模型作答——候选唯一性和引文逐条逐字校验仍由规则负责，校验后没有有效引文就丢弃模型答案并返回证据不足；模型调用失败抛 `AssistantUnavailableError`。
- 更正/取消关联继续调用 `app.matching.suggest_item_links`：只返回传入候选 ID，歧义和重名保持 `needs_review`；不会静默更改/取消已确认 schedule。新增回归覆盖唯一更正候选、取消候选、非候选 ID、多个候选歧义。
- 在 `backend/` 目录执行 8 个模块的离线用例（命令见 README「从 backend 目录运行」）；截至 2026-12-17 共 102 项通过。

## 多来源接入注意（不属于 C1 解密职责）

- 上游邮件/企微适配器应先完成账号与数据范围核验、只读解密，并把**完整且确认为文本**的正文映射为契约 Source 的 `body_text`；稳定来源标识映射到 `source_id`，发布时间映射到 `sent_at`，原始链接映射到 `links`。
- 解码缺失、非文本占位、截断正文不得当作完整证据送入提取；应由 B 保留来源状态/覆盖说明并决定跳过或待核实。本模块不会解密数据库/附件，也不接触账号、凭据或原始数据库。
- 邮件与企微来源可共用同一入口，只由 `source_type` 区分来源类型；接口字段不携带解密密钥或账户敏感路径。

## 限制与待办

- C1/C2/C3 均已合入 main；当前基线以 main 为准，本文件保留早期交付记录。
- 结构化校验不能证明模型对自然语言日期、分类或事实的语义理解正确，必须人工核查真实脱敏授权样本后才可报告准确度。
- 无 sent_at 且证据出现“明天/下周”等相对日期时，日期清空并提示复核；无 sent_at 时明确年月日仍可解析。
- C3 默认是规则基线，可选真实模型问答路径已合入；B 的 `/assistant/recommend`、`/assistant/chat` 编排已接入。C1/C2 已有真实模型与本机授权来源的运行记录，但准确率未评估（真实模型输出有波动），也不等于前端能力、长期运行或 24h 验收已完成。提醒、发送及持久调度不在 C 模块范围。

## 人工预期集第二批（2026-12-14，分支 `codex/intelligence-expectation-batch2`）

- 新增 `backend/tests/intelligence/test_golden_expectations.py` 与两个固定时钟合成 fixture：`supplement_cancellation_ambiguity.json`、`injection_fabricated_evidence.json`。当时（2026-12-14）全套 C 智能离线用例为 69 项；截至 2026-12-17 已扩展为 8 个模块、102 项，C 本机实测通过（命令见 README，统一从 `backend/` 目录运行）。
- 覆盖：唯一同名候选的补充/取消单一关联提案（保持 needs_review）、两个同名候选的取消歧义返回空关联、显式非候选 ID 丢弃、无候选不猜 ID、正文提示注入不被执行且不产生动作承诺、虚构引文/不可追溯 URL/跨来源引用在提取层拒绝、问答层伪造引文丢弃后按信息不足作答、传入 items/sources 不被修改。
- 新固化的已知边界：`action_url` 追溯只证明出处不证明安全；URL 与后续中文文本无空格分隔时追溯 token 不匹配而保守拒绝（fail-closed）。均写入 fixture note，供 A/B 在展示层与安全过滤上分工参考。
- 上述人工预期集全部为离线合成验证，注入模型输出只验证流程，不代表真实模型准确率；当时（2026-12-14）真实模型与真实来源尚未验证，后续状态见 2026-12-17 更新。

## 2026-12-17 更新

- 当前全套 C 离线用例：8 个模块、102 项通过（C 本机实测）。命令统一从 `backend/` 目录运行，见 README「从 backend 目录运行」。
- C3 已合入可选真实模型问答：只有配置 `CAMPUS_RADAR_LLM_*` 或注入答案客户端时才调用模型；模型不参与选候选，引文逐条逐字校验，没有有效引文就丢弃模型答案；`recommend_items` 始终是规则基线。未配置模型时保持确定性规则；`CAMPUS_RADAR_ASSISTANT` 等开关由 B 决定，C 不擅自开启。
- 自然中文问句（PR #67）与 HTML 实体 URL 归一化（#83）已合入；golden 包含多来源同名改期、补充/取消歧义、提示注入与伪造证据、匹配边界、跨来源链路、内容哈希重提取。
- 真实验收记录（区分来源）：B/A 执行并记录、C 复核数字——B1 真实模型 158 条 65 items / 93 not_activity / 0 failed，引文 bad=0；C 在 B2 库副本上独立执行全量 4376 条，170 succeeded / 4195 not_activity / 11 failed，写库 171 items，引文 bad=0；11 条 failed 中 6 条重跑波动、5 条 URL `&amp;` 由 #83 修复后真实重跑通过。C 独立验证的是上述本机运行与合成回归；模型准确率仍未用标注集评估，不能从这些运行推算准确率。
- 这些结果不代表 B1/B2 24h 长测、B2 OCR/WAL、Web Push 边界或 12-19 学生试用已完成；待办与风险见最新 C 交接文件。

## 2026-12-17 群消息、附件与媒体边界（#92 合入后）

- #92 已合入，`main`=`5255dfe`。B 的邮件层新增附件解析/本机 OCR，并把附件文字、文件名、页/段位置和 OCR 标记并入 `body_text`；C 的提取/验证层新增群消息语义提示、精确空媒体占位短路、OCR 强制复核与附件上下文规则。C 模块仍不解析 MIME、不 OCR、不解码微信 `.dat`、不读取数据库。
- **精确媒体占位短路**：仅 wechat/wecom 且 `body_text.strip()` 精确等于 `[微信图片消息]`、`[图片]`、`[语音]`、`[视频]`、`[动画表情]`、`[表情]` 时，直接返回空 `items` + warning，不调用模型。其他文本（含说明的媒体、`[链接]`/`[文件]` 等）仍走模型与严格校验。未配置模型时的 `ExtractionUnavailableError` 规则因此有这一唯一例外。
- **证据与 OCR**：`channel_label`（群名）、`coverage_note`、单独的附件元数据字段不能作为引文；引文必须在 `body_text`/`subject` 中逐字存在（附件文字与 `【附件 …】` 标记在 `body_text` 内，可参与引文）。`body_text` 含「本机识别，需人工核对」或 `coverage_note` 含「本机 OCR 识别」时，所有事项强制 `needs_review` 并补理由。`review_reasons` 中的附件/页码上下文是 prompt 要求，验证层不检查文案，不能当作证据。
- **图片/媒体覆盖**：C 不做图片 OCR、语音转写、视频理解。当前 B2 WeChat 4.1 V2 `.dat` 图片解码/OCR 仍未支持；这类来源只能按上游占位/文本处理，空 items 不能解读为“没有活动”。邮件图片/扫描 PDF OCR 属于 B 的邮件层，依赖本机 Windows OCR；干净部署需安装 `pypdf`/`pypdfium2`（`backend/requirements.txt`），C 的 8 个 intelligence 模块仍只用标准库。
- **真实群抽样**：抽样与漏提/误提核查协议见 `docs/intelligence/GROUP_MESSAGE_SAMPLING.md`（README 已链接）。B 已私发 C 同帧 241 条样本（B2-P2 90、B2-current 90、B1-current 61）及 source-only 快照；C 已完成同帧真实模型提取（B2-P2 12 succeeded/78 not_activity、B2-current 11/79、B1 43/18，0 failed）和首轮人工初筛。B 已确认 5 条 prompt 边界：临时系统/维护不产出、非正式邀请不产出、单条活动附带招募只保留 1 个 activity、无日期/链接的可执行提醒产出 needs_review general_notice、无日期地点的会议要求不产出；内部工作/家教/跑腿群走群范围排除，XML 截断与 OCR 乱码为覆盖边界。完整真值标注仍需二轮，不能据此报准确率。C 的 102 项离线回归与对应 main 的后端全量只代表合成/结构验证。
