# 数据与接口约定 v0.2

日期：2026-12-03。状态：新版开发基线，不代表接口已经实现。基于 [项目方案](project_plan_v0.2.md)；迁移参考 [v0.1](data_contract_v0.1.md)。实例见 [合成样例](fixtures_v0.2.md)。

## 1. 通用规则

- JSON 英文 `snake_case`，日期使用带时区 ISO 8601，统一 Asia/Shanghai。未知值 null，不能拿收到消息时间替代活动/截止时间。
- ID、所属用户、来源唯一键、revision 由 B 维护；模型只能引用已提供 ID，不生成系统 ID 或假来源。
- 用户状态、信息核对状态、事项生命周期、同步状态分别保存。每次响应说明数据模式，fixture 不冒充真实。
- 错误为非 2xx + `{"error":{"code":"...","message":"..."}}`，不以空列表掩盖异常。未实现用 501 `NOT_IMPLEMENTED`；依赖不可用用 503。冲突用 409，格式错误 422，未找到 404。
- 首版单用户、本机单进程，默认 localhost；公开多用户部署前补认证和隔离。本文不是账号授权设计。


### Agent 群聊导入工具

真实模式 owner 会话可使用 `/api/agent/wechat/*` 包装层编排现有 `local_sources`、`source_groups` 和 `sync` 流程。状态和目录读取不会调用模型或启动同步。

- `GET /api/agent/wechat/status` 返回是否已配置、来源 revision、当前群选择和文件/文件夹消息统计。
- `PUT /api/agent/wechat/config` 保存 `{config:{import_path,account_alias,lookback_hours},automatic,interval_seconds,revision,consent:true}`。`import_path` 兼容单个 `.json` 或文件夹。
- `POST /api/agent/wechat/catalog` 只读取并更新群目录，返回文件数、消息数、时间范围统计和群详情。
- `PUT /api/agent/wechat/groups` 保存 `{selected_ids:[...],revision:<当前版本>}`；只更新当前文件账号的微信来源群范围，并在同一事务中把配置 revision 增加 1，返回新的 `revision`。
- `POST /api/agent/wechat/sync` 必须提交群范围保存后返回的 `{confirmed:true,revision:<当前版本>}`，否则不启动同步；旧 revision 返回 409。
- `GET /api/agent/wechat/sync-status` 返回现有 `wechat-file` 任务的真实状态。

文件夹按文件名顺序发现 `.json` 文件。每个文件最多 20 MB，文件夹最多 500 个文件、100 MB 总大小和 20000 条消息。文件在读取期间变化、权限不足、格式错误和范围错误会失败并保留上一轮已入库结果。稳定 `external_id`、来源唯一键和内容哈希继续由现有存储逻辑处理重复导入和更新。

## 2. 统一来源 Source（B → C / B → A）

| 字段 | 含义 |
|---|---|
| source_id | 稳定来源 ID |
| source_type | email / wechat / wecom / website / manual |
| external_id | 适配器内稳定标识，不含凭据 |
| channel_label | 用户能理解的邮箱/群/网站名称；真实值不进 fixtures |
| subject | 标题，无标题消息可为空字符串 |
| sent_at, received_at | 原消息发布时间与接收时间，未知 null |
| body_text | 完整可读正文，不只摘要、不任意截断 |
| links | 字符串 URL 数组，原始目标 |
| synced_at | 真正成功读取该来源的时间；fixture 为 null |
| data_mode | fixture / real |

email 唯一键继续使用 account + folder + UIDVALIDITY + UID。其他来源使用 adapter/account_scope/channel/external_id 等稳定组合；重复同步不得新建同一来源。群内同文本不同消息不必然视为同来源。

`GET /api/sources/{id}` 兼容旧 subject/sent_at/received_at/body_text/links/source_id 字段，可附加上述字段，不泄露配置或凭据。图片/语音/附件尚未支持时，标注覆盖限制，不将占位符当作已识别内容。

## 3. 校园事项 Item（B → A）

| 字段 | 含义与枚举 |
|---|---|
| id, revision, updated_at | 稳定 ID，正整数版本，更新时间 |
| kind | activity / learning_task / teaching_change / campus_affair / general_notice |
| relevance | action_required / opportunity / informational / unknown |
| title, summary, category | 名称、摘要、分类；未知描述可为空字符串 |
| start_at, end_at, due_at | 事项开始、结束、截止，各自独立，未知 null |
| venue, eligibility_text, action_url | 地点、条件原文、有效入口，未知 null |
| lifecycle_status | active / cancelled / ended / unknown |
| review_status, review_reasons | ready / needs_review，以及原因数组 |
| user_status | undecided / interested / ignored / completed |
| source_ids | 关联来源 ID 数组 |
| source_summaries | 可选来源摘要数组 `{source_id,source_type,sent_at}`，与 source_ids 关联；sent_at 为来源发送时间，未知 null。用于来信日期及来源类型筛选，摘要不含正文。旧服务缺省时按未知来源处理 |
| evidence | `{source_id,field,quote}` 数组，quote 必须在对应来源原文存在 |
| change_info | null 或 `{change_type, related_item_ids, reasons}`；change_type=update/cancellation，只是关联候选 |
| match_info | `{time_conflict,eligibility_status,reasons}`；冲突 free/conflict/unknown，资格 eligible/ineligible/unknown |

用户 completed 是用户操作，不代表学校已认可提交。interested 不是已报名。cancelled 只在可靠来源明确且关联确认后使用。active 不代表仍可报名，截止状态由 due_at 单独判断。

时间不确定不判 free；缺个人资格资料不判 eligible。不同类型的默认展示：活动按开始时间升序、任务按截止升序，未知时间排末并提示；取消/已结束由筛选明确查看。推荐规则不得只因已到截止就把事项从待办彻底隐藏。

## 4. C 的公共函数（同步 Python 函数）

### 提取

`app.extraction.__init__` 导出：

```python
def extract_items(source: dict) -> dict: ...
def extract_events(mail: dict) -> dict: ...  # 迁移兼容
class ExtractionUnavailableError(Exception): ...
class ExtractionValidationError(Exception): ...
```

`extract_items` 输出：

```json
{"schema_version":"0.2","source_id":"source-001","items":[],"warnings":[]}
```

每个提取 draft 包含 Item 中 kind/relevance/title/summary/category/start_at/end_at/due_at/venue/eligibility_text/action_url/review_status/review_reasons/evidence/change_info；不输出系统 id/revision/user_status/match_info。B 验证后生成业务字段。

general_notice 是正常事项，非内容或无有效事项可以 items=[]；模型/解析失败必须抛异常，不能伪装空结果。`extract_events(mail)` 将旧输入规范化，调用同一逻辑，只映射 activity 到 v0.1 events；due_at 映射 registration_deadline。其他 kind 不混入旧 events，不因此声称整个邮件没有有效任务。兼容函数输出 v0.1 `{schema_version,source_id,is_activity,events,warnings}`。

### 分析、推荐与问答

`app.matching.__init__` 导出：

```python
def analyze_item(item: dict, context: dict) -> dict: ...
def suggest_item_links(draft: dict, candidates: list[dict]) -> dict: ...
```

context 为 `{now,timezone,preferences,schedule_entries}`。analyze_item 输出 Item 的 match_info 形状；区间重叠和未知规则应可不调用模型运行。

suggest_item_links 输出 `{related_item_ids:[],change_type,reasons:[],review_status}`，change_type=duplicate/supplement/update/cancellation/unknown。只引用输入 candidates 的 ID；没有候选不得猜系统 ID，extract_items 阶段的 related_item_ids 可为空，由此阶段补充待确认关联。

`app.assistant.__init__` 导出：

```python
def recommend_items(request: dict, items: list[dict], context: dict) -> dict: ...
def answer_question(request: dict, items: list[dict], sources: list[dict], context: dict) -> dict: ...
class AssistantUnavailableError(Exception): ...
class AssistantValidationError(Exception): ...
```

recommend request：`{query,window_start,window_end,max_results}`；window 可空，max_results 正整数上限由 B 限定。输出 `{suggestions:[{item_id,reason,proposed_start_at,proposed_end_at,review_reasons}],warnings}`。只引用候选 ID，不自动保存。无明确结束时间不随意承诺能按时返回。

可选推荐增强接受 `ranking_mode=rule|model`（省略时为 `rule`），query 最长 500 字、max_results 为 1–20。响应追加 `ranking:{requested_mode,used_mode,status}`，status 为 `rule|model|fallback_unavailable|fallback_timeout|fallback_invalid_response|fallback_insufficient_evidence`。模型成功时，每条建议追加 `citations:[{source_id,quote}]`，响应另含汇总 `citations` 供页面逐条读取原文。模型必须返回本次规则结果 ID 的完整排列，reason 必须等于该项一个已验证 quote，建议时间与 review_reasons 来自原规则结果。任一校验失败，整个请求回退完整规则结果及原因。

chat request：`{message}`。输出 `{answer,citations:[{source_id,quote}],suggestions:[],warnings}`；答案依据不足明确说明。对话不直接修改日历、状态或发外部消息；需要动作时由 A 展示建议并调用明确确认接口。

B 负责取候选与有限来源、查数据、后台执行、调用并验证；C 不查库、不登录邮箱、不发送推送。模型配置缺失/不可用和输出错误区分报告。

## 5. 个人背景与 Schedule

Preferences：`{interests:[],goals:[],background_text:"",available_intervals:[],quiet_hours:{enabled:false,start:"22:00",end:"08:00"},commute_buffer_minutes:15,timezone:"Asia/Shanghai"}`。

available_intervals 每项为明确日期 `{start_at,end_at}`，start < end。跨夜 quiet_hours 按时区解释；非紧急推送延后，用户明确设置的临近提醒可按单条设置决定，不静默丢弃。

ScheduleEntry：`{id,item_id,item_revision,entry_type,title,start_at,end_at,status,review_reasons,updated_at}`。

- entry_type=course/personal/accepted_item；status=confirmed/tentative/cancelled。
- 课程与个人时间段先要求有效起止日期。重复课表由 B 导入后展开为具体区间并经用户核对，单双周/学期起点不明确时不得当确定事实。
- accepted_item 必须带实际 item_id 和当前 revision；POST 是用户确认动作。教学变更不自动变成“参加活动”。
- 截止任务可只设截止提醒，不强制虚构一个工作时段；若安排工作时间，用户确认预计时长。
- 来源变更生成通知与 pending update，不静默改已确认时间。确认新 revision 后更新行程、作废旧提醒，并记录变更。

## 6. 提醒与通知

Notification：`{id,kind,item_id,title,body,created_at,read_at}`，kind=reminder/change/digest/system。只保存必要摘要，原文通过授权页面查看。

Reminder：`{id,item_id,schedule_id,item_revision,channel,due_at,status,delivery_status,last_error}`。

channel=in_app/email/web_push；status=pending/processing/submitted/failed/cancelled；delivery_status=unknown/delivered（仅有可靠回执时）。read_at 仅用户明确读操作，不根据发送成功推断。

幂等键至少含用户/事项或行程/版本/渠道/计划时间。重启后从持久化记录恢复。网络超时可能已发出，记为不确定并采用受控重试，不能声称绝对一次送达。改期确认后旧提醒必须取消。批量发送需防并发领取与重复调度。

## 7. API 路线与返回

全部 `/api`，主机默认 127.0.0.1:8000，前端 127.0.0.1:5173 代理。下列按里程碑实现，不能假装已经上线。

| 接口 | 约定 | 阶段 |
|---|---|---|
| GET /capabilities | `{schema_version:"0.2",data_mode,features:{items,schedule,recommend,chat,notifications,email_push,web_push,wechat,wecom,website}}`；各 feature=ready/not_implemented/unavailable | M2；建议 B 尽早提供 |
| GET /connections | `{items:[{id,source_type,label,status,last_success_at,coverage_note}]}`；status=not_configured/connected/syncing/error/disconnected | M2，先本机配置来源 |
| POST /sync | 保留旧 202 `{job_id,status}`，可以追加 connection_id，不自动扫描所有未知来源 | M1-M4 |
| GET /sync/status | 保留旧 status/last_success_at/pending_count/error/mode/job_id | M1-M4 |
| GET /items | query kind/relevance/user_status/q/from/to/include_inactive；返回 `{items,total,last_sync_at,data_mode}` | M2 |
| GET /items/{id} | 单个 Item | M2 |
| PATCH /items/{id}/user-status | `{user_status}` → 更新后的 Item | M2 |
| GET /sources/{id} | Source，旧字段保留 | M1-M2 |
| GET/PATCH /preferences | GET 完整 preferences，PATCH 部分字段并返回完整对象 | M2 |
| GET /schedule | from/to 查区间，返回 `{items}` | M2 |
| POST /schedule | 提交 entry_type/title/start_at/end_at；accepted_item 另带 item_id/item_revision；可带 reminders 数组 `{channel,due_at}`，事务保存并返回 `{entry,reminders}` | M2，提醒 M3 |
| PATCH /schedule/{id} | 部分更新，含预期 item_revision；确认变更时验证当前事项版本，过期 409 | M3-M4 |
| DELETE /schedule/{id} | 取消行程及其未发送提醒，204；不删除来源 | M3 |
| POST /assistant/recommend | recommend request → C 输出形状加 `{data_mode}` | M3 |
| POST /assistant/chat | chat request → C 输出形状加 `{data_mode}` | M3 |
| GET /notifications | `{items,total}`，支持 unread_only | M3 |
| PATCH /notifications/{id}/read | 空对象或 `{read:true}`，返回更新通知 | M3 |
| GET /reminders | `{items}`，支持 item_id/schedule_id/status | M3 |
| POST /reminders | `{item_id,schedule_id,item_revision,channel,due_at}`，schedule_id 可空，返回 Reminder | M3 |
| DELETE /reminders/{id} | 取消未发送提醒，204 | M3 |

列表时间过滤：from 含、to 不含。活动/教学安排优先 start_at；无 start 的任务/事务使用 due_at；一般通知用来源发布时间。无筛选时未知时间排末；显式时间窗只返回能判断区间的事项，未知时间可通过无日期筛选的待确认视图查看。q 搜索标题/摘要/地点，不默认暴露所有原文。

提醒/偏好接口不返回凭据。删除用户数据、断开连接、导入文件和 Web Push 订阅接口在 M4/M5 设计前由 A/B 另附协议；A 不自行猜 URL。未实现的入口禁用，privacy 页面如实说明现有删除范围。

## 8. v0.1 兼容与升级顺序

1. 保留现有 B 分支的 GET events、详情、sources、sync。A1 可写局部 legacy 适配器，但保留真实模式和状态，不能 API 失败后偷偷切回 fixture。
2. C1 先交付 extract_events 兼容封装；B 后续改 extraction_adapter 调用 extract_items。不得因 C 新版入口让已有测试全部断开。
3. B2 添加 items 与 capabilities，再让 A2 切换。缺 capabilities 时只启用已验证的旧活动页面；其他能力显示未就绪。
4. 旧 events 作为 activity 投影保留，新增任务不可丢弃，也不可错误塞进 events。
5. B 写迁移前备份和回滚说明，并用合成/测试数据库验证；不在真实数据库上无提示重建。
6. 模块完成后契约、样例和调用方同时更新，不自行重命名共享字段。旧接口退役另行确认，不能本轮直接删除。


## 本机群聊导出文件连接

- `GET /api/local-sources` 返回两个来源的 `source_type`、`connection_id`、`configured`、`config`、`automatic`、`interval_seconds`、`revision`、`updated_at` 和 `supported`。需本机 owner 登录。
- `PUT /api/local-sources/{wechat|wecom}` 接收 `{config:{import_path,account_alias,lookback_hours},automatic,interval_seconds,revision,consent:true}`。回看 1 至 720 小时，间隔 60 至 86400 秒。配置保存后 revision 增加，读取任务运行时返回 `409 SYNC_RUNNING`，旧 revision 返回 `409 LOCAL_SOURCE_CHANGED`。当前配置以保存后的新任务核验连接状态。
- `POST /api/sync` 支持 `connection_id=wechat-file|wecom-file`。返回 running 与实际 job_id/connection_id，跨来源冲突沿用原协议，跟踪实际运行来源。
- `GET /api/sync/status` 追加 `sources_seen`、`items_written`，既有 status/job_id/connection_id/error 保留。导出文件查询仅返回当前配置保存后的任务及成功时间。`wechat-file`/`wecom-file` 查询另含 `schedule:{automatic,interval_seconds,revision,next_check_at}`；任务运行中或自动检查暂停时 `next_check_at` 为 null。尚无同步任务时该时间取当前时间加 5 秒，有任务时依据最近任务开始时间和检查间隔计算。共享的单任务调度可能使实际启动更晚。
- `POST /api/local-sources/{wechat|wecom}/stop` 接收 `{job_id:当前任务ID或null}`。先核对当前任务，变化返回 `409 SYNC_CHANGED`。返回 `{automatic:false,job_id,stopping}`。自动检查暂停被持久保存，当前操作完成后协作式停止，终态为 failed、`error.code=SYNC_CANCELLED`。
- `LOCAL_SOURCE_READ_FAILED` 表示导出文件路径、权限、结构或内容检查失败，响应省略文件路径及消息内容。提取部分失败沿用 `PARTIAL_EXTRACTION_FAILED`。配置和停止请求先校验本机来源与会话，fixture 禁止真实文件同步。
- `wechat_import`/`wecom_import` 表示文件同步服务配置状态。`wechat`/`wecom` 继续表达客户端自动接入状态。

- `POST /api/local-sources/{wechat|wecom}/catalog` 读取当前配置文件并建立群目录，返回 `{source_type,groups,data_mode,messages_seen,messages_in_window,messages_outside_window,messages_without_time,messages_duplicate}`。窗口内计数去重并包含缺少发送时间的保留消息，范围外计数包含过期与未来消息，三类之和为文件总消息数。缺少时间的数量是窗口内计数的子集。该操作只写群目录；文件内容整体校验通过且配置 revision 未变化后才提交，期间配置变化返回 `409 LOCAL_SOURCE_CHANGED`。
- 来源 `content_hash` 纳入 `coverage_note`，覆盖说明变化会重置提取状态；旧哈希对应的内容及覆盖说明相同时原地升级并保留既有提取状态、错误与时间。OCR 复核继续沿用 C 的正文/覆盖说明标记规则。
