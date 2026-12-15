# 日程编辑与取消接续

2026-12-15 状态更新：#40 的整合 head d938a46 已获 C 正式 APPROVE 并合并（main 90b1183）。本次提醒分支保留该实现，并新增独立的提醒设置与单条取消，见 [REMINDER_SETTINGS_HANDOFF.md](REMINDER_SETTINGS_HANDOFF.md)。下文 Draft/待复审为较早快照；接受事项新版本的前端门控仍保留。

## 2026-12-15 整合更新（优先于下文首次交付）

本分支已合入 main c2f75ce（#39、#41）。合并冲突保留 #39 的类型标签、未知值保护和版本差提示，同时保留本分支编辑/取消流程。B 已批准原 head 7b00c76；整合后的新 head 需复审，保持 Draft。

A 独立复审 #41 后批准并合并；下文“B 仍待处理”的 revision-only 旧提醒问题已由 #41 修复，但前端接受新版本仍门控，未来接通时需另行调整旧版本提醒处置文案与核查。整合后19组消息、17组日程、6组专用合成 HTTP、类型与构建通过；统一入口现为162组（含 #39 的2组），远端以当前 Checks 为准。


2026-12-15，A / 刘颖辉。分支 `codex/ui-schedule-mutations-v04`，基于 main `c32d31f`。只修改 `frontend/**`，沿用 [视觉基线](DESIGN_BASELINE.md)。#39 的 `d7e09cd` 分支保持原样、仍待 B/C 审查；本分支从 main 独立开发，合并前须检查两份 PR 在日程模块的重叠，保留 #39 的消息标签和待确认更新提示。

## 本批行为

- 在既有日程核查弹窗中预览原/新名称、时间、已确认重叠和提醒后果，勾选确认后才提交。修改表单会清除旧预览和确认；保留秒与明确 UTC 偏移，同一时刻的不同偏移写法不当作改期。
- 开放课程、个人安排及关联事项版本一致时的名称/时间修改；取消只影响这项个人安排，不改变事项、来源或个人完成状态。不接通来源更正/取消候选的接受/拒绝，也不创建新提醒。
- 提交前重新读取能力、模式、日程、关联事项和提醒。读取失败、模式不一致、缺失 fixture 参照、处理中/未知提醒、状态已变化时不提交。
- PATCH 响应核对日程 ID、类型、关联事项、版本、状态和提交内容。DELETE 单独处理空 `204`。之后再次 GET 核查实际日程及提醒，核查成功才显示结果并刷新周历。
- 明确的校验拒绝保留草稿、清除确认；409/404 需重新读取。网络、5xx、错误响应身份或格式等不确定结果只 GET 核查，不自动重发 PATCH/DELETE；关闭再打开弹窗也保留本次页面中的核查锁。整页重新载入会清除页面内记录，重新操作仍从服务端读取最新状态，不提供一键重发旧请求。
- 改期/取消后仍有 pending/failed/processing/未知提醒，不能显示整体核查成功。已提交消息不能撤回；即便本次读取没有待发提醒，也不声称从未发送、已送达或已读。GET 日程按现有协议不返回 cancelled 行，取消结果的措辞为“已不在有效日程中”。

## B 侧仍待处理的边界

A 对 main `c32d31f` 使用临时合成数据库独立复现：创建 revision=1 的日程及其提醒 → items.revision 改为 2 → 仅 PATCH `item_revision=2`，时间不变 → 日程为 2，旧提醒仍为 revision=1 / pending。`update_schedule` 目前仅在时间变化或取消时撤销提醒。B 的 HANDOFF 也将更新确认后的旧提醒处置留到后续批次。

前端现在允许将待确认的新事项 revision 与日程修改一起明确确认并写回；版本未知、顺序异常、事项变更待确认或来源不匹配仍阻止提交。后端 #41 在同一事务撤销旧版本 pending/failed 提醒。A 没有修改后端、C 模块或共享协议。

现有日程协议没有日程自身的条件写入版本；提交前重读可发现已发生的变化，不能消除重读与写入之间另一客户端修改的竞态。提醒也可能在重读后被领取，已处理中/已提交消息无法撤回。本批保守阻止已读到的 processing，提交后按实际提醒状态核查；不宣称服务端提供原子比较更新或绝对一次发送。

## 验证与运行

已独立通过：主干相关后端 36 项检查（个人时间、日程版本、领取/重试、提醒 API）；完整受控入口10个脚本/160组，含新增17组；fixture预览14组；专用合成库的6组实际 HTTP 检查；应用/配置 TypeScript、14项 Node 合约、日期时区边界、生产构建。后端检查有一条 Starlette/httpx 弃用警告。远端结果以当前 PR Checks 为准。

新增 `checks/schedule-mutations.mjs` 已加入统一受控入口。相对 main 共10个脚本、160组；#39 尚未进入 main 的2组不包含在这个数字内。

实际 HTTP 联调每次使用全新数据库，不能重复使用旧库或真实库。仓库根目录（需已安装后端依赖的 Python）：

```powershell
python frontend/checks/seed-schedule.py --backend backend --db C:\test-data\new-schedule.db
$env:CAMPUS_RADAR_MODE='fixture'
$env:CAMPUS_RADAR_DB='C:\test-data\new-schedule.db'
$env:CAMPUS_RADAR_DISPATCH_SECONDS='0'
$env:CAMPUS_RADAR_SYNC_SECONDS='0'
# 在 backend/ 启动 python -m uvicorn app.main:app --port 8770
# 另一个终端，在 frontend/：
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8770'
pnpm dev --port 5184
# 第三个终端，在 frontend/：
$env:BAYMUSE_SCHEDULE_APP_URL='http://127.0.0.1:5184/'
node checks/schedule-http.mjs
```

脚本先验证 fixture 模式、3条专用标题日程和2条 pending 提醒，然后通过界面执行3次 PATCH、2次 DELETE；验证持久化、提醒处置、刷新和原事项保持。结果/截图写入忽略的 `checks/artifacts/`。所有输入合成；没有同步邮箱、调用模型、启动派发、SMTP 实发或 Web Push。真实服务和完整学生试用仍未验收。
