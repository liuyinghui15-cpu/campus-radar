# 交接记录：邮箱 / 存储 / API（B 首轮）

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
