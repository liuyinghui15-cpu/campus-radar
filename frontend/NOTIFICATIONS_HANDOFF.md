# 消息中心与日程核查交接

2026-12-15 当前：#39/#41/#40 已按对应 head 的队友批准合并（main 90b1183）。本分支保留日程编辑/取消并新增事项详情与消息中心提醒设置/单条取消，详见 [REMINDER_SETTINGS_HANDOFF.md](REMINDER_SETTINGS_HANDOFF.md)。以下待审/只读状态是早前批次。


2026-12-15 整合更新：#39 已获 B 当前 head 批准并合并；#41 已由 A 独立核查、正式批准并合并（main c2f75ce）。#40 合入这份主干后保留消息类型与更新提示；19组消息、17组日程和6组实际合成 HTTP 复测通过，等待整合后新 head 复审。以下较早状态为历史快照。


2026-12-15 后续：A 在独立 `codex/ui-schedule-mutations-v04` 接通明确确认的日程编辑/取消，详见 [SCHEDULE_HANDOFF.md](SCHEDULE_HANDOFF.md)。下面“日程修改/取消仅预览”描述的是 #34 原交付；新批次允许待确认的新 revision 经明确预览确认后更新；未知、顺序异常或事项变更待确认仍拦截，并保留消息中心原有行为。#39 `d7e09cd` 的标签/更新提示仍待 B/C 复审，原分支未修改。

更新：2026-12-14。A：刘颖辉。基于 main `f7b3dd7`，分支 `codex/ui-notifications-schedule-v03`。只修改 frontend，不改变共享契约、后端或 C 模块。原首页、导航层级、字体、摄影信封及深浅主题沿用已确认视觉基线。

## 本批范围

- API 设置子菜单新增“消息中心”（`#settings/notifications`）。读取通知与提醒，未读筛选、关联事项/来源导航、显式标为已读。打开通知不会自动标记已读。
- 能力未开放时禁用；capabilities 与 sync 的模式不一致时拒绝确认。合成服务必须有演示参照时间，数据为空不代表所有真实来源没有消息。
- 通知和提醒独立读取，局部失败保留可用部分。旧快照明确标识待核查。未知状态/渠道保持未知；邮件提交不当作送达、已读。仅站内 `delivery_status=delivered` 表示已写入消息中心。
- 已读写入严格核对返回 ID 与 read_at，防重复操作；4xx 可显式重试，网络/5xx/格式错误仅通过 GET 核查。结果不明确时锁住写入，不盲目重复 PATCH。迟到的未读列表不能覆盖刚确认的已读状态。
- 已保存日程可重新读取偏好、关联事项版本和提醒，再预览改期/取消。明确偏移、合法区间、原/新时间、已确认重叠与提醒后果均可核对；保存/取消按钮仍禁用，实际没有 PATCH/DELETE 日程传输。
- 详情只读显示 `change_info` 的更正/取消候选、关联 ID 和复核理由。格式异常显示待核查，不猜目标、不自动更改安排；候选不能作为普通活动直接确认。
- Muse 的公共引文复核入口也拒绝零引文答案，修复“重新核查来源”绕过首次提交门控的问题；不增加 assistant POST。

## 接口与权限边界

新增传输只有 GET `/notifications`、GET `/reminders`（可带 schedule_id）及 PATCH `/notifications/{id}/read`，后者请求体 `{}`。列表、时间、重复 ID、必需字段均运行时校验；带 schedule_id 查询拒绝返回其他日程的提醒。其余沿用已有 GET 接口。

本批不创建/撤销提醒，不触发派发、同步邮箱、真实模型、SMTP 或 Web Push。A 已向 B 提交的后端边界问题包括：未来提醒过早领取、终止失败重新领取、派发异常事务回滚、改期未持久化当前 item_revision。修复与后端回归属于 B；修复通过复审和 HTTP 验证后再开放前端日程写入。只开放预览不代表后端问题已解决。

## 检查与复现

Node 24、pnpm 10，在 frontend：

```powershell
pnpm install --frozen-lockfile
pnpm check
pnpm test:contracts
pnpm build
pnpm test:controlled
pnpm test:preview
```

新增 `checks/messages-schedule.mjs` 共17组受控浏览器检查，覆盖已读确认/未知结果/迟到响应、独立失败、能力和模式校验、非法响应、安全文本、390px/深浅主题/键盘、日程只读预览、变更候选。统一 runner 当前为9个脚本、143组；fixture 预览保留14组。Muse 原20组扩展了空引文后二次核查的断言。远端 CI 结果查看 PR Checks，不把本机通过当作 CI 已通过。

实际 HTTP 检查使用当前主干后端和全新专用合成数据库；4组通过，含 GET、已读 PATCH 持久化、事项导航、日程/提醒预览前后读取一致。没有调用真实服务。数据库不可重复使用或指向现有库：

```powershell
python checks/seed-messages.py --backend C:\path\to\backend --db C:\test-data\new-messages.db
$env:CAMPUS_RADAR_MODE='fixture'
$env:CAMPUS_RADAR_DB='C:\test-data\new-messages.db'
$env:CAMPUS_RADAR_DISPATCH_SECONDS='0'
$env:CAMPUS_RADAR_SYNC_SECONDS='0'
# 在 backend 中启动 python -m uvicorn app.main:app --port 8770
# 另一个终端在 frontend 中启动下述 API 前端
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8770'
pnpm dev --port 5184
# 前端就绪后，在第三个终端运行
$env:BAYMUSE_MESSAGES_APP_URL='http://127.0.0.1:5184'
node checks/messages-http.mjs
```

脚本拒绝复用数据库，创建两条明确标为合成联调的通知、两条未来提醒及一条安排。HTTP 检查会把其中一条通知标为已读，重跑应另建全新数据库；不重置真实库。服务端两个后台开关始终为0，不能为了检查未来提醒而启动派发。

截图/JSON 位于忽略目录 `checks/artifacts/`。本批不声称重新运行外部原型视觉逐项对照，也不把本地规则助理当作已验证的真实模型。

## 复审关注点与剩余工作

B 请核对通知/提醒字段、已读不确定结果、日程只读门控及上述后端修复进度；C 请核对更正/取消候选和复核理由的展示、未知状态及 Muse 空证据保护。A 后续接通经验证的日程编辑/取消、提醒创建/渠道时间选择、变更确认/拒绝、来源管理与 Web Push 授权界面，均需先有明确且可用的后端接口。

## 2026-12-14 后续增量：消息类型与待确认更新

#34 已获 B/C 对 `5c58ca0` 的正式批准并合并（main `0b08cd8`）。后端读取竞态修复 #38 已合并，合并提交 `8a926c2` 的主干 backend CI SUCCESS；不是只确认 PR 分支检查。本增量使用独立分支 `codex/ui-update-awareness-v03`，不修改原审查 head。

- 通知新增“到点提醒 / 事项变更 / 系统消息 / 其他消息”类型标签。未知类型不推断含义；修复字符串 `constructor`、`__proto__` 命中对象原型而绕过未知状态/渠道兜底的问题。
- 已保存日程在当前事项 revision 高于原确认 revision 时明确显示“事项有待确认更新”，同时说明个人安排与提醒未更新。版本相同不误报；版本倒退或缺失显示待核查。只读核查与预览边界不变。
- `messages-schedule.mjs` 扩展为19组；统一受控入口现在145组。原143组与17组数字为上一批历史。当前消息类型使用已有 kind 字段，不依赖 #36 合入、不改变接口。
- #36 的 B 侧 ready→“已核对”措辞与 #35 的过期 #29 状态已由 A 提交复审意见，修复属于 B。SMTP实发、真实邮箱/模型/Web Push仍未验收。

本增量本机实际检查：19组消息/日程受控浏览器检查、应用与配置TypeScript、生产构建、git diff --check通过。没有重跑实际后端HTTP检查；上文4组属于#34批次的历史结果。本增量远端完整前端检查结果另见PR Checks。
