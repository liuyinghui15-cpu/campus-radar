# 数据与接口约定 v0.1

> **历史契约。** 新开发采用 [v0.2](data_contract_v0.2.md)。本文件仅供现有 `codex/mail-readonly-backend` 分支的兼容与迁移参考，不应继续扩展旧接口。迁移期旧 `/api/events` 与 `extract_events()` 仍需保留，详见 v0.2。

状态：开发建议基线，待三人共同确认；不是已实现接口。

## 基本规则

- JSON 使用英文 `snake_case` 字段；不随意混用 `start`、`time`、`startTime`。
- 时间使用带时区的 ISO 8601 字符串，例如 `2026-12-02T19:00:00+08:00`；统一按 `Asia/Shanghai` 处理。
- 未知值为 `null`，附 `review_reasons`，不要填“待定”作为日期，也不要用收件时间冒充活动时间。
- 默认按未来活动的 `start_at` 由近到远排序；时间未知的候选单独标为待确认。
- 实际活动状态、信息核对状态、用户个人选择分开保存。
- 所有 `fixtures/` 示例均为合成数据，不是实际邮件或真实活动。

## B → C：原邮件输入

见 `fixtures/mail.sample.json`。至少包括：

| 字段 | 含义 |
|---|---|
| `source_id` | 后端生成的稳定邮件标识 |
| `subject` | 邮件主题 |
| `sent_at` | 邮件发送时间，用于辅助解释“明天”等相对日期 |
| `received_at` | 接收时间，独立于发送时间 |
| `body_text` | 完整正文，不能只截取摘要 |
| `links` | 从原邮件提取的链接，保留原始目标 |

IMAP 源邮件唯一性按账号、文件夹、UIDVALIDITY、UID 保存；这些底层字段由 B 维护，无需让 C 接触登录凭据。

## C → B：提取结果

建议函数：`extract_events(mail) -> result`，返回：

```json
{
  "schema_version": "0.1",
  "source_id": "fixture-mail-001",
  "is_activity": true,
  "events": [],
  "warnings": []
}
```

一封邮件可能有多个活动，因此使用 `events` 数组。非活动邮件返回 `is_activity: false`。模型不可用、解析失败和“确实没有活动”必须区分，由后端保留处理状态。

每个候选活动至少返回 `title`、`category`、`start_at`、`end_at`、`registration_deadline`、`venue`、`eligibility_text`、`registration_url`、`review_status`、`review_reasons` 和 `evidence`。原文片段放在 `evidence`，不把模型推测写成原文。

## B → A：活动展示对象

见 `fixtures/event.sample.json`。核心字段：

| 字段 | 含义 |
|---|---|
| `id` | 后端生成的稳定活动 ID |
| `title`, `category` | 活动名与类别 |
| `start_at`, `end_at` | 活动开始、结束 |
| `registration_deadline` | 报名截止，与活动开始独立 |
| `venue`, `eligibility_text` | 地点与参加条件 |
| `registration_url` | 原报名入口，无来源则为 null |
| `review_status` | `ready` / `needs_review` |
| `review_reasons` | 待确认原因数组 |
| `lifecycle_status` | `scheduled` / `cancelled` / `ended` / `unknown` |
| `user_status` | `undecided` / `interested` / `ignored` / `registered` |
| `source_ids` | 关联的一封或多封邮件 |
| `evidence` | `{field, quote}` 数组 |
| `match_info` | 匹配理由及 `free` / `conflict` / `unknown` 时间冲突状态 |
| `updated_at` | 最近更新 |

用户报名状态由用户确认，不因打开链接自动改成 `registered`。默认开始时间排序由 B 的接口统一返回，A 按返回顺序展示；C 提供日期与匹配规则。

## 建议接口

| 接口 | 输入/返回约定 |
|---|---|
| `GET /api/events` | 支持 `from`、`to`、`category`、`q`；返回 `{items, total, last_sync_at}`，默认活动开始时间升序 |
| `GET /api/events/{id}` | 返回一个活动对象，找不到返回 404 |
| `GET /api/sources/{source_id}` | 返回该授权来源的主题、日期与完整正文供核查 |
| `GET /api/preferences`、`PATCH /api/preferences` | 兴趣数组与可用时间区间；区间字段为 `start_at`、`end_at` |
| `POST /api/sync` | 启动一次同步，立即返回 202 和 `{job_id, status}` |
| `GET /api/sync/status` | 返回 `{status, last_success_at, pending_count, error}` |
| `PATCH /api/events/{id}/user-status` | 输入 `{user_status}`，返回更新后活动 |

连接/凭据设置由 B 设计后与 A 对齐；首轮可以先用本机后端配置的单账号，前端显示连接状态，避免在多人代码中传递凭据。后续若增加网页连接表单，再单独约定登录接口与部署方式。

错误统一返回：`{"error": {"code": "SYNC_FAILED", "message": "同步失败"}}`。异常返回非 2xx 状态码；不能用空列表伪装同步失败。

## 修改规则

契约、样例和调用代码需要一起改。B 维护接口文档，C 确认提取/匹配字段，A 确认展示需求。共同确认后再升版本；修改字段时记录受影响模块。
