# 交接记录：邮箱 / 存储 / API（B 首轮）

## 2026-12-11｜B2 第五批：assistant 接口骨架与契约测试（独立分支）

- 分支 `codex/backend-assistant-orchestration`，基于 `origin/main` `4526cf6`；只新增 B 侧编排，不修改 C 的 `assistant/**`。
- 新增 `app/assistant_adapter.py`：封装 C 的 `recommend_items`/`answer_question` 与两个异常；模块缺失 → `ASSISTANT_UNAVAILABLE`，请求非法 → `ASSISTANT_INVALID_REQUEST`。
- 新增 `app/assistant_service.py`：候选只取 `lifecycle_status='active'` 的 items（上限 50），`context` 由 B 组装（`now/timezone/preferences/schedule_entries`，表不存在时给安全默认值），chat 只为候选来源加载**完整正文**。
- 返回前二次核对：建议 `item_id` 必须在本次候选内，引文 `source_id` 必须在候选来源内且 `quote` 逐字见于正文；未通过者隐藏并写入 `warnings`，不静默展示。
- 开关 `CAMPUS_RADAR_ASSISTANT`（默认 `off`）：关闭 → `503 ASSISTANT_DISABLED`、能力 `not_implemented`；开启但 `app.assistant` 不可用 → `503 ASSISTANT_UNAVAILABLE`、能力 `unavailable`。C 的 #11（`3de0488`）已合入 `main`；本分支合并主干后即可开启联调，合入前仍默认关闭，真实模块与模型标记为未验证。
- 只读：查询不写 `items`、`events`、`schedule_entries`、`reminders` 或 `user_status`，回归中有前后计数断言。
- 验证：`backend\.venv\Scripts\python.exe -m pytest -q backend\tests` → **84 passed, 5 subtests passed**；新增 7 项覆盖开关、能力状态、候选限定、引文核对、422 与只读性。
- 状态：默认关闭、已提交待审查。已同步 `main` `94a24b7`（含 #7、#11），本分支保留 `schedule` 与 assistant 开关；组合验证见下一节。
- **未验证**：真实模型调用；规则基线为 C 的本地实现，不代表模型效果。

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
