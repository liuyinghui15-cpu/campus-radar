# C1 → B/A 交接

## 本轮交付

分支：`codex/intelligence-v02`（从 `main` 的 `eca26b4` 开始）。实现范围仅在任务授权的 `backend/app/extraction/**`、`backend/tests/intelligence/**`、`docs/intelligence/**`。

提供：

- `extract_items(source)`：返回 v0.2 `{schema_version,source_id,items,warnings}`。每条 draft 不含业务 ID、revision、user_status、match_info。
- `extract_events(mail)`：保留旧 v0.1 形状，只投影 activity，`due_at` 映射为 `registration_deadline`。
- `ExtractionUnavailableError`、`ExtractionValidationError`、`set_model_client`、`reset_model_client`。
- 可注入离线客户端与标准库 OpenAI-compatible HTTP adapter；模型配置由 B 管理，无依赖变更。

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

截至本交接，未执行真实模型请求，未使用任何真实邮件或密钥。默认模型适配器变量：`CAMPUS_RADAR_LLM_BASE_URL`、`CAMPUS_RADAR_LLM_MODEL`、`CAMPUS_RADAR_LLM_API_KEY`；远程 URL 要 HTTPS，HTTP 仅 loopback。密钥不得进入仓库。无新增依赖。

## B 集成

1. 将 `backend/app/extraction/` 放入 B 的 backend 工作树；不改 `extraction_adapter.py`，它可继续导入 `extract_events` 和两个异常。
2. 在 backend 目录运行 `python -m unittest tests.intelligence.test_extraction -v`，并运行 B 的既有 extraction/API 测试（按其项目说明使用 pytest）。
3. B 决定如何纳入统一环境配置与密钥存储。新版 items 链路可改为 `extract_items`，但需另行维护旧 API 兼容，不要把非活动 kind 塞进 events。
4. A 可消费 draft 中 `review_status`、`review_reasons`、`evidence` 和待确认字段；不要把未验证的 draft 显示为已报名/已符合。

## 多来源接入注意（不属于 C1 解密职责）

- 上游邮件/企微适配器应先完成账号与数据范围核验、只读解密，并把**完整且确认为文本**的正文映射为契约 Source 的 `body_text`；稳定来源标识映射到 `source_id`，发布时间映射到 `sent_at`，原始链接映射到 `links`。
- 解码缺失、非文本占位、截断正文不得当作完整证据送入提取；应由 B 保留来源状态/覆盖说明并决定跳过或待核实。本模块不会解密数据库/附件，也不接触账号、凭据或原始数据库。
- 邮件与企微来源可共用同一入口，只由 `source_type` 区分来源类型；接口字段不携带解密密钥或账户敏感路径。

## 限制与待办

- 现有 GitHub `main` 在本轮开始时只有文档和 `fixtures/`，没有 `backend/` 目录；B 后端存在于独立远端 `codex/mail-readonly-backend`（commit `480de1b`）。本轮分支从 main 独立创建，需与 B 协调集成基线；避免直接合入/重写 B 的工作。
- 结构化校验不能证明模型对自然语言日期、分类或事实的语义理解正确，必须人工核查真实脱敏授权样本后才可报告准确度。
- 无 sent_at 且证据出现“明天/下周”等相对日期时，日期清空并提示复核；无 sent_at 时明确年月日仍可解析。
- 此提交只完成 C1（提取入口和验证），没有实现 C2 matching、C3 assistant 或跨消息关联。
