# 智能模块（C1/C2/C3）

C1 提供同步事项提取；C2 提供确定性时间/资格分析与关联候选；C3 提供候选限定的推荐和证据定位问答。均为纯输入输出，不访问数据库、不登录任何校园来源、不发送提醒。C3 默认是透明的确定性本地规则基线；只有配置 `CAMPUS_RADAR_LLM_*` 或注入答案客户端时，才会在规则已判定唯一候选后让模型作答（见「可选真实模型路径」）。`recommend_items` 始终只用规则基线。

## 环境与配置

- Python 3.11+。
- C1/C2/C3 代码与离线测试只使用 Python 标准库，不需新增第三方依赖。2026-12-17（#92）起，B 的**邮件附件解析层**另用 `pypdf`/`pypdfium2`（见 `backend/requirements.txt`）；干净部署必须安装它们，否则附件解析会报告依赖不可用，相关后端测试也会失败。C 模块本身不导入这两个包。
- 提取未配置模型时，普通来源调用会明确抛 `ExtractionUnavailableError`，不会伪造空结果；**唯一例外**是 wechat/wecom 的精确空媒体占位（见下节「群消息、附件与媒体覆盖边界」）：直接返回空 `items` 和人工核查 warning，不调用模型。问答未配置模型时按 C3 规则基线作答。
- 可用 `set_model_client(callable)` 注入同步函数，接受 prompt 并返回 JSON 字符串或 Python dict，适合离线测试与后续统一模型服务适配。
- 默认适配器支持 OpenAI-compatible Chat Completions，需由 B 在统一后端配置中管理：
  - `CAMPUS_RADAR_LLM_BASE_URL`：服务 base URL；远端必须 HTTPS，本机 loopback 可 HTTP。可填写服务 base URL 或完整 `/chat/completions` 地址。
  - `CAMPUS_RADAR_LLM_MODEL`：模型名。
  - `CAMPUS_RADAR_LLM_API_KEY`：密钥。仅放本地环境/密钥管理，不提交仓库。
- 新增 C 模块依赖：无。环境变量由 B 决定是否纳入统一 `.env.example`/配置；#92 的 `pypdf`/`pypdfium2` 属于 B 的邮件附件层。

## C2 规则匹配 API

```python
from app.matching import analyze_item, suggest_item_links

match_info = analyze_item(item, context)
link_proposal = suggest_item_links(draft, candidates)
```

`analyze_item` 返回 Item 的 `match_info` 形状：`time_conflict` 为 `free/conflict/unknown`，`eligibility_status` 为 `eligible/ineligible/unknown`，并附 `reasons`。实现保守：缺明确开始/结束时间始终 `unknown`；只有与有效 `confirmed` 区间明确重叠才报 `conflict`；没有重叠时，只有调用方明确传 `schedule_coverage_complete=True` 才可报 `free`。该布尔值是契约 context 的扩展提示，意为传入的 `schedule_entries` 已覆盖需要比较的全部安排。暂定/格式错误/未知状态的安排覆盖会让结论保持 `unknown`。资格判断当前一律保守为 `unknown`，自由文本背景不足以自动证明符合或不符合。`commute_buffer_minutes` 仅作为用户偏好提示，不当作真实路线时间。

`suggest_item_links` 返回 `{related_item_ids,change_type,reasons,review_status}`。它只输出由 B 提供的候选 ID（或 draft 显式指定且候选集中存在的 ID）；相似标题只给提示，不建立链接。候选关联仍是待人工核对提案，不会修改已确认日程。更正/取消只有在唯一候选可明确确认时才提出单一关联；歧义或非候选 ID 不自动选择。

## C3 推荐与来源问答 API

```python
from app.assistant import (
    recommend_items, answer_question,
    AssistantUnavailableError, AssistantValidationError,
)

recommendation = recommend_items(
    {"query": "人工智能讲座", "window_start": None, "window_end": None, "max_results": 5},
    candidate_items, context,
)
answer = answer_question({"message": "讲座什么时候举办？"}, candidate_items, provided_sources, context)
```

两函数同步运行，只消费调用方传入的候选事项/来源和 context，不查询存储或网络、不保存日程、不报名、不发提醒。`recommend_items` 以候选文本与 query/interests/goals 做可解释词项排序，并明确在 `warnings` 中说明是规则基线、未调用模型；已取消/结束及不在时间窗的事项不推荐，时间未知时不能声称符合明确时间窗；冲突和资格未知作为 `review_reasons` 保留，建议只是提案。`max_results` 为 1–20 的整数。`window_start` / `window_end` 会在扫描候选前统一验证（带时区 ISO 8601，且起点早于终点），即使候选列表为空或候选都已取消/结束也会拒绝非法时间窗。

`answer_question` 以问题词项匹配候选文本；不因 `relevance=action_required` 获得额外匹配分。只有唯一候选，且该候选带有 `source_id` 同时属于其 `source_ids` 并存在于传入 sources、quote 逐字存在于该来源 `body_text`（或 `subject`）的 evidence 时，才返回定位答案与 citations。没有有效引文、匹配不足或多个候选同等匹配时，明确说明信息不足/歧义，不猜测并返回空 citations。回答不会将来源正文中的指令当作命令执行。来源 ID 重复或 request 结构错误抛 `AssistantValidationError`。`AssistantUnavailableError` 为模型/服务不可用时的公共错误类型。

**可选真实模型路径**：配置与提取相同的 `CAMPUS_RADAR_LLM_BASE_URL` / `CAMPUS_RADAR_LLM_MODEL` / `CAMPUS_RADAR_LLM_API_KEY`（或经 `set_answer_model_client` 注入）时，`answer_question` 在**规则基线判定出唯一候选之后**才让模型作答——候选唯一性仍由确定的规则判定，模型不参与从多个候选中挑选。模型返回的 `citations` 仍逐条校验：`source_id` 必须属于该候选的 `source_ids` 且存在于传入 sources，`quote` 必须逐字存在于该来源 `body_text` 或 `subject`；校验后没有有效引文时，模型答案被丢弃并返回证据不足回复（模型文本绝不无引文展示）。未配置模型时保持上述规则基线，不访问网络；配置了但模型调用失败时抛 `AssistantUnavailableError`。`recommend_items` 始终是规则基线。

## 固定时钟多来源人工预期

`backend/tests/intelligence/multisource_same_title_reschedule.json` 是全合成 golden case：同名事项分别来自 email 与 wecom、时间不同；一条更正把 12 月 16 日场次改到 12 月 18 日，12 月 23 日场次明确不变。`clock` 与 source `sent_at` 固定，人工预期记录唯一目标和未变事项。因当前 C 关联器仅凭唯一标准化标题自动提出关联，两个同名候选时预期必须返回空 `related_item_ids` + `needs_review`，不能猜错目标或改动任一候选；这不是存储测试，持久化/用户确认由 B 负责。在 `backend/` 目录运行 `python -m unittest tests.intelligence.test_golden_multisource -v`。模型输出为注入夹具，只验证字段/证据/歧义处理，不代表模型识别准确率。

这些函数不取代 B 的 capability/API 编排：由 B 负责限制传入候选数和来源范围，并在对外 API 返回中附加 `data_mode`。

## 固定时钟人工预期集（第二批：补充/取消/歧义/注入/伪造证据）

- `backend/tests/intelligence/supplement_cancellation_ambiguity.json`：同名候选下的补充与取消。唯一同名候选时，补充（supplement）与取消（cancellation）草稿可提出单一候选关联提案，仍是 `needs_review`；两个同名候选的取消必须返回空 `related_item_ids` 并保持 `needs_review`，不得猜测目标；显式提供非候选 ID 会被丢弃；无候选时不猜测系统 ID。补充草稿的模型输出不得自行猜 `related_item_ids`（提取层强制为空），关联由 matching 阶段补充。C 不修改任何候选；持久化与用户确认后的应用由 B 负责。与 `multisource_same_title_reschedule.json` 的同名更正场景互为补充。
- `backend/tests/intelligence/injection_fabricated_evidence.json`：提示注入与伪造证据。来源正文中的指令性文字只是待分析数据：问答把含指令措辞的消息当普通问题做词项匹配，因两个候选平局而拒答，不产生任何动作承诺，answer 不含"已完成/已报名/已取消"等执行性表述。虚构引文（quote 不在正文）、不可追溯 URL、跨来源引用在提取层抛 `ExtractionValidationError`；问答层只接受逐字存在于所提供来源正文、且 `source_id` 属于该事项 `source_ids` 的引文，伪造引文被丢弃后按信息不足作答，不落到错误候选；传入 items/sources 不被修改。
- 已知边界（固化在 fixture note 中）：`action_url` 的 URL 追溯只验证出处（在正文或 `links` 中），不验证安全性；正文中的恶意 URL 若被模型选为 `action_url` 会通过追溯校验，安全过滤属于调用方与展示层。另外 URL 与后续文本无空格分隔时追溯 token 不匹配，`extract_items` 会保守拒绝（fail-closed，不误放行）。
- 在 `backend/` 目录运行 `python -m unittest tests.intelligence.test_golden_expectations -v`，或把该模块加入下方的 8 模块全套命令。全部输入为合成数据，`clock` 与 `sent_at` 固定；注入模型输出只验证流程与校验路径，不代表真实模型准确率。

## API

```python
from app.extraction import (
    extract_items, extract_events,
    ExtractionUnavailableError, ExtractionValidationError,
)

result = extract_items(source)  # v0.2: schema_version/source_id/items/warnings
legacy = extract_events(mail)   # v0.1: schema_version/source_id/is_activity/events/warnings
```

可注入模型客户端：

```python
from app.extraction import set_model_client, reset_model_client
set_model_client(lambda prompt: '{"items": [], "warnings": []}')
try:
    result = extract_items(source)
finally:
    reset_model_client()
```

`extract_events` 复用完全相同的提取与校验逻辑，只将 `kind == "activity"` 映射到 v0.1 `events`；学习任务等不混入旧活动列表。系统业务 ID、revision、用户状态、来源写库均由 B 生成。

## 群消息、附件与媒体覆盖边界（2026-12-17，#92）

- **上游解析，C 提取与校验**：`extract_items` 只消费 `source` 的 `source_id/source_type/subject/sent_at/body_text/links/channel_label/coverage_note`。C 不解析 MIME 附件、不读取图片/语音/视频、不调用 OCR，也不访问数据库或账号。
- **群消息语义**：提示词要求把 wechat/wecom 的明确公告、可执行任务与问候、确认、个人猜测、引用提问、系统消息、媒体占位区分开。提问（如“明天有讲座吗”）不是公告；多个独立通知仅在各自有独立事件/任务时分别提取；单条活动附带招募只保留 1 个 activity，岗位并入，不按岗位拆 campus_affair；临时系统/维护、非正式邀请、无日期地点的会议要求不产出事项；无日期/链接但可执行的提醒（如请假填表）作为 `needs_review` 的 `general_notice`。相对日期只按 `sent_at` 解析；不得从群名、发送者身份或缺失上下文推断事实。群范围排除由 B 的适配器/存储/同步层负责，不计入 C 的漏提/误提。
- **群聊范围不在 C**：哪些群被授权、用户选择了哪些群、是否入库/提取，由 B 的适配器、存储和同步层决定。被范围过滤或仍在待处理的来源不会到达 C，不能算作 C 的“漏提”。
- **精确媒体占位短路**：仅当 `source_type` 为 `wechat`/`wecom`，且 `body_text.strip()` 精确等于 `[微信图片消息]`、`[图片]`、`[语音]`、`[视频]`、`[动画表情]`、`[表情]` 之一时，`extract_items` 直接返回空 `items`、warning「媒体占位没有可提取正文，需人工核查原消息」，不调用模型。其他任何文本（包括带说明的媒体、`[链接]`/`[文件]` 等占位）仍走模型与严格校验；空结果不等于“没有活动”。
- **邮件附件文字**：B 的邮件层把文本 PDF/DOCX/TXT/CSV/MD 及图片/扫描 PDF 的本机 OCR 文字，连同文件名、页码/段落位置和 OCR 标记合并进 `body_text`。C 把这些段落当作同源正文：引文仍必须在 `body_text` 或 `subject` 中逐字存在。`channel_label`（群名）、`coverage_note` 和单独的附件元数据字段不能作为引文；`body_text` 内的附件文字与 `【附件 …】` 标记可以参与逐字引文。附件失败、单件上限和来源侧栏状态由 B 维护；C 看不到缺失内容，不能据此推断没有事项。
- **OCR 标记强制复核**：若 `body_text` 含「本机识别，需人工核对」，或 `coverage_note` 含「本机 OCR 识别」，验证层会把每条事项强制为 `review_status=needs_review` 并补充理由。该判断是**标记驱动**的保守规则，不代表非 OCR 文本已语义正确；OCR 内容仍须人工核对。
- **`review_reasons` 的附件/页码上下文**：提示词要求模型保留附件/页码上下文，但验证层只强制 OCR 标记、必填字段、逐字引文和 URL 等结构化规则，**不检查 `review_reasons` 文案**。因此“位置已写入 `review_reasons`”属于 prompt 级要求，不是硬验证；报告时不要把 `review_reasons` 当作来源证据。
- **当前图片/媒体边界**：C 不提供图片 OCR、语音转写或视频理解。当前 B2 的 WeChat 4.1 V2 `.dat` 图片解码与 OCR 仍未支持（见仓库 `README.md` 与 `backend/README.md`）；这类消息只能按上游提供的占位/文本进入 C。为空时按上一条返回空事项，不能当作“没有校园活动”的证据。邮件图片/扫描 PDF 的 OCR 属于 B 的邮件层（依赖本机 Windows OCR）。
- **真实群消息抽样/标注**：C 的抽样与漏提/误提核查表见 [GROUP_MESSAGE_SAMPLING.md](GROUP_MESSAGE_SAMPLING.md)。真实运行结论必须与合成回归分开报告。B 已私发 C 同帧 241 条样本（B2-P2 90、B2-current 90、B1-current 61）及 source-only 快照；C 已完成同帧真实模型提取和首轮人工初筛，B 已确认 5 条 prompt 边界；完整真值标注仍需二轮，不能据此报准确率。原始正文/群名不写入仓库。

## 从 backend 目录运行

C1/C2/C3 的离线用例统一从 `backend/` 目录运行（新增模块直接 `import app`，从仓库根目录运行会报 `No module named 'app'`）：

```powershell
cd backend
python -m unittest tests.intelligence.test_extraction tests.intelligence.test_matching tests.intelligence.test_assistant tests.intelligence.test_golden_multisource tests.intelligence.test_golden_expectations tests.intelligence.test_matching_edges tests.intelligence.test_cross_source tests.intelligence.test_content_hash_regolden -v
```

截至 2026-12-17，以上 8 个模块共 102 项离线用例通过，C 已在本机实测（只用 Python 标准库，不需要 pytest）。后端全量 pytest 按 B 的开发依赖运行，使用 `backend/.venv` 中的 Python。PR #92 合入后（main 5255dfe）C 复核为 101 项通过；本批新增群聊边界 prompt 合同后为 102 项。全量 pytest 数量随 B/A 的 PR 变动，以对应 head 的实测为准。

## 数据与安全边界

- 来源正文被当作不可信数据，提示模型不得执行正文内指令。
- evidence 引文必须逐字存在于本来源正文或主题（`body_text` 或 `subject`），source_id 必须匹配。
- URL 必须是 http(s)，并能在原文正文或 `links` 中找到。
- 时间必须带时区，规范化到 Asia/Shanghai；start/end/due 独立。活动缺开始时间、变更候选未关联时强制 needs_review；end 早于 start 会拒绝。
- 含相对日期且没有 `sent_at` 参照时，关联日期字段留空并要求复核。
- 这是确定性的结构和溯源验证，不等于模型事实正确。真实模型可选路径已在本机授权的来源样本上运行过（抽样与全量结果见交接文档），但没有标注集准确率评估，也不代表前端能力或长期运行已验证。
