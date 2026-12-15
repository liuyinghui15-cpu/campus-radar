# BAYMUSE / for GBUer

正式前端直接迁移已确认的 `baymuse-prototype` 预览版本。页面结构、CSS、字体、图片和信封动效均沿用原版；不是根据截图重新设计。

## 启动

环境：Node 24、pnpm 10。检查脚本直接导入可擦除类型的 TypeScript，因此不要用旧 Node 运行合约检查。先读取[当前交付记录](DELIVERY_HANDOFF.md)和[视觉基线](DESIGN_BASELINE.md)；已有页面不从 A1 重建。

在 `frontend/` 执行：

```powershell
pnpm install --frozen-lockfile
pnpm dev
```

打开 <http://127.0.0.1:5173/>。默认品牌首页 `#home`，功能导航为 `#today`、`#inbox`、`#calendar`、`#muse` 和 `#settings`。默认深色，可在右下角选择浅色；已有主题选择继续保留。

## 两种明确的数据模式

默认 `fixture` 保留完整预览体验：S 形摄影信封、今日、Reader 式来信/详情/原文、周历和 Muse。使用固定参照时间 `2026-12-07T08:00:00+08:00` 和四条合成事项，包含任务、未知时间、冲突和待核对信息。页面显示“演示空间”；合成来源、示例课程和摄影配图不是学校真实通知。个人状态、安排和助理均为演示，刷新后重置，不保存或发送任何真实安排、报名、邮件或提醒。

```powershell
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8000'
pnpm dev
```

也可复制 `.env.example` 为本机 `.env.local` 后修改。模式变更需要重启 Vite。

API 模式通过 `/capabilities`、`/items`、`/items/{id}`、`/sources/{id}` 和 `/sync/status`、`POST /sync` 接入事项读取。仅 capabilities 返回 404 时才使用旧 `/events` 兼容链路；items 读取失败和其他非404错误直接显示，不回退旧活动或合成样例。当前主干已包含 v0.2 多类型提取入库和活动兼容投影；实际可用范围仍以当前服务 capabilities 与来源状态为准，不把合成入库通过当作真实邮箱/模型验收。

支持活动、学习任务、教学变更、校园事务、一般通知的读取与分类。保持服务器排序；任务截止与活动开始分别显示；待核对、生命周期、个人状态分别处理。引文按自己的 `source_id` 打开原文，多条来源可分别查看。原文失败有独立重试，不清空有效事项；缺失引文明确提示。

“主来源原文”和“核查引文”是独立操作。API 引文缺失、空白或引用未关联的 `source_id` 时显示来源不明确，不推断第一来源，也不根据正文碰巧含有相同引文来归属。旧 events 即使只有一个来源，缺少引文 ID 也保持未核查；用户仍可主动打开主来源或指定的关联来源。重试保留原先的操作及来源。

每次来源读取还会核对响应的 `source_id` 与请求 ID 完全一致。缺失、类型不符、其他来源 ID 或增加空白的 ID 都按来源错误处理；错误正文、标题和渠道信息不进入显示或缓存。此检查统一覆盖主来源预取、指定来源、引文与重试。

API 模式不展示固定课表、规则助理或本地演示确认。现代 items 视图可以保存关注、忽略、完成和待处理状态，成功后才更新显示；旧 events 兼容视图仍只读。当后端 `features.schedule=ready` 时，开放实际周历、手动课程/个人安排、有效活动的确认保存和个人偏好；未就绪或能力检查失败时明确禁用/报错。后端返回 fixture 时明确显示“API · 合成演示数据”，保持后端给定日期，不改为真实今天。

日程保存需要明确确认，使用当前事项 revision。409 后重新读取且再次确认；已有安排不重复创建，也不直接覆盖旧版本。响应丢失时先查询日程，结果仍不明时不自动重复 POST。偏好保存失败保留编辑内容。消息中心已接入通知/已读与提醒读取；日程编辑/取消仅提供核查与预览，保存仍关闭。提醒创建、报名和课程导入尚未接入。

## 检查

```powershell
pnpm check
pnpm test:contracts
pnpm build
pnpm exec playwright install chromium
pnpm test:controlled
pnpm test:preview
```

`check` 真正检查应用与 Vite 配置两个 TypeScript 项目。React/TypeScript 负责入口和 API 传输；`src/preview/` 的现有 JavaScript 渲染器由 React 生命周期挂载，保留原 DOM 与交互，没有 iframe。后续组件化应在视觉对照通过后逐步进行。

统一入口自动启动随机本机端口的专用前端，按顺序检查后停止该进程，不占用或关闭用户的5173/5175服务。`test:controlled` 运行9组脚本、143组受控API场景；`test:preview` 运行原14组fixture预览。两者都不需要后端、真实账号或模型。浏览器优先采用 `CHROME_PATH`，其次本机标准位置Chrome，其他环境使用已安装的Playwright Chromium。Linux CI安装浏览器时另需 `pnpm exec playwright install --with-deps chromium`。

检查产物在已忽略的 `checks/artifacts/`。`.github/workflows/frontend.yml` 执行锁文件安装、类型/合约/构建和上述浏览器检查；这只覆盖前端合成场景，不替代下文的实际后端HTTP联调或真实来源验收。原版视觉对照依赖另行提供的确认原型，仍为本机专项检查，不在该CI中冒称已执行。

- `checks/preview.mjs`：14 组预览交互，1440px 桌面与 390px 窄屏。
- `checks/visual-parity.mjs`：另行启动原版预览服务（默认 5189），对照 6 个页面 × 深浅主题的布局、字体、颜色，并截图。原版地址可由 `BAYMUSE_PREVIEW_URL` 指定。
- `checks/api-smoke.mjs`：单独启动 API 模式前端（默认 5174）和隔离合成后端后运行；先做实际 HTTP 检查，再明确拦截异常响应与恶意文本，检查错误、兼容、安全显示。
- `checks/items-reader.mjs`：10 组受控 v0.2 响应检查，覆盖五类事项、截止时间、多来源引文、来源失败恢复、快速切换竞态、详情404、无匹配引文和搜索清空。不代表后端已经实现多类型提取或入库。
- `checks/source-provenance.mjs`：13 组来源归属浏览器回归，覆盖旧 events 缺失/空白/null/非法/未关联 ID、items 空白和未关联 ID、合法第二来源、显式主来源与来源重试；使用受控合成响应。
- `checks/source-response-identity.mjs`：16 组响应身份回归，覆盖 items/events 的错误或缺失响应 ID、主来源预取、指定来源和重试；确认不显示/缓存错误内容，匹配 ID 后可恢复。
- `checks/personal-time-http.mjs`：5 组实际 HTTP 联调，需已复审 B2 后端和全新的隔离 fixture 数据库，默认前端5175；覆盖课程、个人时间、偏好持久化、显式活动确认和窄屏。
- `checks/personal-time-errors.mjs`：12 组受控异常检查，含能力门控、409、取消、失败恢复、响应丢失核查、防重复点击和旧安排版本保护。
- `checks/personal-time-dates.mjs`：日期/偏移、DST重复时刻、时区周边界、跨夜拆分、半开区间和并排展示检查。

当前个人时间接入记录见 [PERSONAL_TIME_HANDOFF.md](PERSONAL_TIME_HANDOFF.md)，items 接入记录见 [ITEMS_HANDOFF.md](ITEMS_HANDOFF.md)，此前视觉迁移记录见 [HANDOFF.md](HANDOFF.md)，视觉基线见 [DESIGN_BASELINE.md](DESIGN_BASELINE.md)。

API 设置页的“来源与隐私”（`#settings/sources`）现可独立读取连接状态、覆盖范围和能力说明，日程未就绪时也可访问。刷新状态只查询，不触发读取邮件；读取中每5秒查询，离开后停止。旧状态在查询中或失败后明确标为待核查。断开、删除与凭据编辑尚未开放。详见 [CONNECTIONS_HANDOFF.md](CONNECTIONS_HANDOFF.md)。

- `node checks/connections.mjs`：17组受控来源状态/异常/导航/窄屏检查，包含缺失数据模式和旧快照失效，默认API前端5175。
- `node checks/connections-http.mjs`：4组实际HTTP只读检查，需要隔离fixture后端；不会写库或触发同步。两个脚本均可用 `BAYMUSE_CONNECTION_APP_URL` 指定前端地址。

Muse 的 API 前端对接代码现已加入：只在 `features.chat/recommend=ready` 时启用；来源 ID 和引文核查通过后再展示有引文的答案，建议须读取实际事项，安排沿用明确确认流程。当前主干已包含默认关闭的 assistant 编排接口，实际启用仍以服务能力为准；规则基线联调不代表真实模型已接通。

`node checks/muse.mjs` 是20组受控合成检查；`node checks/muse-http.mjs` 是3组对隔离B后端的实际HTTP能力门控检查，确认助理尚未开放时正确禁用、不发POST。两个脚本可用 `BAYMUSE_MUSE_APP_URL` 指定API前端地址，默认5175。本轮通过源码一致的隔离安装完成类型检查、构建、功能与既有页面回归；结果、依赖与启动见 [MUSE_HANDOFF.md](MUSE_HANDOFF.md)。

个人状态保存、筛选/数量同步和失败恢复详见 [USER_STATUS_HANDOFF.md](USER_STATUS_HANDOFF.md)。响应不确定时先GET核查，不自动重复PATCH；未知状态不当作待处理。个人状态不会创建日程或表示已报名/获学校认可。

- `node checks/user-status.mjs`：18组受控异常与竞态检查，含键盘、状态筛选、错误响应、重复操作和迟到GET。
- `node checks/user-status-http.mjs`：5组实际HTTP检查，只针对独立fixture数据库；验证四种状态持久化、刷新读回、筛选数量、手机和键盘，结束时恢复该合成事项原状态。两个脚本支持 `BAYMUSE_STATUS_APP_URL`，默认前端5175。

API“今日”现可概览已读取事项的开始/截止、已保存安排和明确区间重叠，沿用原页面设计。数据为空、时间未知或日程覆盖不足均如实提示；fixture参照与实际读取时间分别显示，刷新只GET。详情见 [TODAY_HANDOFF.md](TODAY_HANDOFF.md)。

- `node checks/today.mjs`：20组受控读取、日期、局部失败、跨页、个人状态联动与窄屏检查。
- `node checks/today-http.mjs`：3组对隔离fixture后端的实际HTTP只读检查。两个脚本支持 `BAYMUSE_TODAY_APP_URL`，默认5175。

消息中心、已读保存、日程核查与更正候选展示见 [NOTIFICATIONS_HANDOFF.md](NOTIFICATIONS_HANDOFF.md)。`checks/messages-schedule.mjs` 为19组受控浏览器检查；`checks/messages-http.mjs` 为4组隔离 fixture 实际 HTTP 检查，使用 `BAYMUSE_MESSAGES_APP_URL` 指定前端。`checks/seed-messages.py` 仅创建全新专用合成库，不复用现有库；服务端派发和周期同步开关均须为0。

2026-12-15 增加显式确认的日程编辑/取消：提交前重读，响应后核查，不确定结果只查询。事项版本不一致的修改仍只预览，接受/拒绝来源变更及新提醒设置仍未开放。`checks/schedule-mutations.mjs` 为新增17组受控浏览器检查，已加入统一入口；`checks/schedule-http.mjs` 为6组专用合成库实际 HTTP 检查（`BAYMUSE_SCHEDULE_APP_URL`），每次用 `checks/seed-schedule.py` 新建数据库。详情与后端剩余边界见 [SCHEDULE_HANDOFF.md](SCHEDULE_HANDOFF.md)。

2026-12-15：API 事项详情和消息中心增加提醒设置，可明确选择独立事项或同版本日程关联、时间与可用渠道；先预览/确认再保存，单条取消也需确认。任务截止提醒不会创建工作时段，不确定操作只GET核查。邮件与浏览器推送按真实能力保持禁用，安静时段没有自动避让时明确说明。`checks/reminder-settings.mjs` 新增26组并加入统一入口；`checks/reminder-settings-http.mjs` 为6组实际HTTP检查，使用每次新建的 `checks/seed-reminder-settings.py` 专用合成库。详情和复现见 [REMINDER_SETTINGS_HANDOFF.md](REMINDER_SETTINGS_HANDOFF.md)。
