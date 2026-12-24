# A3 Muse 前端对接交接

## 2026-12-23｜复审意见修订

B 复审后补齐模型实际发送范围提示（查询、候选事项标识和标题、规则理由、待核对项及已验证引文），并要求显式模型请求的响应带有匹配 `requested_mode=model` 的 ranking 元数据。缺失或被服务忽略时拒绝显示候选，给出明确错误。新增受控覆盖；Muse 现为 39 组。

## 2026-12-22｜可选模型推荐与受控验收

本次在 `codex/a-muse-optional-recommend` 实现可选推荐。现有 `assistant.recommend_items` 继续提供规则排序，API 的 `ranking_mode=model` 启用其后的受限模型重排。页面「推荐」模式增加默认关闭的选择框，明确提示将发送查询、候选事项标识和标题、规则理由、待核对项及已验证引文到已配置模型服务。显式请求模型时，前端要求响应带有匹配的 `ranking.requested_mode`；缺失或返回规则模式时拒绝静默展示候选，并显示错误。刷新页面后选择框恢复关闭。

服务端发送查询，以及本次规则结果中候选的 item_id、标题、规则理由、待核对项和已验证引文。输出须是原 ID 集合的完整排列，每项理由必须逐字摘录于该项所选引文。未知/重复 ID、缺项、额外动作或时间字段、跨事项引文、空引文、改写理由、无效 JSON 均回退完整规则结果。原始时间、资格、冲突和待核对原因由服务端保留。成功返回 `ranking.used_mode=model`，失败为 `used_mode=rule`，中文 warnings 说明原因。

前端校验 `ranking` 一致性、逐项理由及引文，再 GET 原文核验逐字内容。候选详情还检查引文归属及当前事项 evidence，过期或错误来源会阻止该模型理由与安排预览。重查来源只执行 GET。推荐调用本身保持只读，用户确认安排继续复用既有流程。

受控回归入口为 `backend/tests/test_recommendation_model.py`、既有两组 assistant 测试和 `frontend/checks/muse.mjs`。API 测试对规则、模型成功、超时、不可用、格式错误及证据不足路径比较完整 SQLite dump，覆盖事项、日程、提醒及其他表。传输回归验证 10 秒网络超时和 64 KiB 预算。

真实模型推荐、241 条私有基线和人工质量比较仍待团队验收。推荐理由采用摘录式解释，语义适用性继续需要人工核对。

本轮验证记录如下。

| 检查 | 结果 |
| --- | --- |
| 后端完整 `pytest -q` | 502 passed、5 subtests passed，1 条既有 Starlette/httpx 弃用警告 |
| `pnpm check`、`pnpm build` | 通过，fixture 与 API 构建均执行 |
| `pnpm test:contracts` | 14 项连接契约及日期/时区检查通过 |
| `pnpm test:controlled` | 16 套受控回归通过，其中 Muse 38 组 |
| `pnpm test:preview` | 串行重跑通过，14 项合成预览检查 |
| `pnpm test:xlsx-sources:http` | 8 组实际 MIME/解析/HTTP/页面受控回归通过 |
| 模型界面截图 | 桌面及 390px 手机截图已检查，手机无横向溢出 |

预览首次执行遇到并行 Vite 进程锁，改为串行检查。XLSX HTTP 首次使用了 fixture 构建，切换 API 构建后重跑通过。截图和检查产物位于忽略目录 `frontend/checks/artifacts/`，测试使用合成输入及 fake-model。

## 2026-12-13｜无引文回复的前端安全降级

API chat 返回空 `citations` 时，前端不再把 `answer` 当作已核实内容展示；页面显示“回复没有提供可核实引文，暂不显示答案”，清空候选建议并保留明确的重试路径。正常带有逐字引文的问答、推荐和来源核查流程不变。该客户端边界用于防止后端旧版本或异常响应泄漏事实性答案；B 仍需在 #16 的后端 `all citations rejected` 路径返回安全的证据不足答案。

新增受控回归覆盖带有恶意答案标记但引文为空的响应；20 组 Muse 检查全部通过。当前只修改 `frontend/**`，不修改 B/C 代码，也不替代 #16 的后端修复。

日期：2026-12-10。分支：`codex/ui-muse-v02`；起点：PR #10 的 `a8ef9d4aa29b70b9a8826605fcb67bc6b90830a6`。只修改 `frontend/**`，不合并其他 PR。

## 本批代码

- `src/assistant.ts`：问答/推荐响应校验，校验数据模式、答案、来源 ID、非空引文、建议事项 ID、时间与待确认信息。建议的时间不得替换事项原文时间。
- `src/api.ts`：按现有 v0.2 契约调用 `POST /assistant/chat` 和 `POST /assistant/recommend`；为来源、详情与能力查询加入可选 AbortSignal。
- `src/preview/muse.js`：API 专用 Muse 控制器，沿用原对话区/输入/右侧建议栏；原 fixture 渲染器保持原样。仅 `features.chat/recommend=ready` 时启用对应功能。
- `src/preview/muse.css`：限定在 `.api-muse` 内的补充样式，继续使用原主题、字体与布局。
- `src/preview/app.js`、`src/App.tsx`：API 路由与生命周期集成，导航离开时停止等待，迟到响应不改写其他页面。
- `checks/muse.mjs`：20组受控合成场景检查；`checks/muse-http.mjs`：3组对隔离B后端的实际HTTP能力门控检查。

## 行为

问答只发送 `{message}`；推荐只发送 `{query,window_start:null,window_end:null,max_results:5}`。聊天界面保留本次页面会话中的记录，但当前契约没有发送历史对话或 conversation_id，不能宣称具备多轮上下文记忆。

返回引文时，在展示答案前逐条读取指定来源，复用 `api.source()` 的严格响应 ID 校验，并检查 quote 是否确实存在于该正文。来源不匹配、无法读取或引文不存在时，答案和当前建议不展示；“重新核查来源”只 GET，不再次调用模型。打开引文时重新读取原文，错误原文不展示、不高亮、不缓存到 Muse。无引文的回复明确标为尚未核实。文字按文本显示，不解释 HTML。

每个建议单独读取对应事项并核对响应 ID。不存在或错误归属的事项不可预览安排；可通过 GET 重试。建议时间与当前事项时间不同则阻止直接预览，要求先核对详情。任务仅有截止时不虚构工作时段；取消/结束/未知状态、缺完整时段时不可直接确认。时间冲突和资格 unknown 继续明确显示。

预览复用 PR #9 的个人时间流程：重新读取当前 Item/revision 和日程 → 用户勾选确认 → POST schedule。409 清除确认并要求刷新后重新勾选。问答、推荐和重新生成本身不保存日程、报名或发送提醒。全局阻止同窗口重复提交；请求失败保留问题，只有明确点击重试才重新 POST。POST 查询等待上限30秒，能力/引文重查上限15秒。

这只能验证来源身份、引文包含关系与事项存在性，不能证明答案或推荐理由在语义上完全被证据支持；仍需 B/C 的验证与真实任务验收。

## 实际验证与环境情况

本轮发现原 `frontend/node_modules` 目录读取会长时间卡住，原目录未删除、重建或替换。为完成验证，将相同前端文件复制至隔离目录，按原 `pnpm-lock.yaml` 使用 `pnpm install --frozen-lockfile --ignore-scripts` 安装依赖，没有修改仓库依赖或锁文件。

隔离目录：`C:/Users/38372/.codex/visualizations/2026/12/03/01a23b6a-c422-7ff0-b4d9-1bee0eb0c5a5/muse-verification`。使用隔离的 Node v24.22.1；验证时71个前端文件的 SHA-256 一致性记录在原仓库忽略路径 `checks/artifacts/muse-source-manifest.json`。隔离目录里有本机 Node 副本和独立依赖，不是提交内容。

| 检查 | 本轮结果 |
| --- | --- |
| 两个 TypeScript 项目 noEmit、tsc -b、Vite生产构建 | 隔离环境实际通过 |
| `checks/muse.mjs` | 20组实际通过，受控合成响应，无真实邮箱或模型调用 |
| `checks/muse-http.mjs` | 3组实际HTTP检查通过：B939c889隔离fixture后端未开放chat/recommend，界面正确禁用；刷新只GET，不向assistant发POST |
| 桌面深浅主题与390px原文截图 | 已补主题切换稳定等待并重新生成，已查看稳定的手机浅色、桌面深色及未开放状态截图 |
| 原个人时间异常 | 本轮12组通过 |
| 原预览交互 | 本轮14组通过 |
| 原来源响应身份 | 本轮16组通过 |
| 原全站视觉对照 | 本轮6页×深浅主题，共12组尺寸、字体、颜色对照通过 |
| `git diff --check` | 通过 |
| 实际 assistant/模型联调 | 尚未完成；B的现有后端未提供assistant路由，不能把受控测试称为真实问答接入 |

20组覆盖：能力独立门控、404/503恢复、精确来源与引文、错误来源/缺引文/来源失败、原文重新读取及来源失效后迟到建议保护、非法引文ID、不带引文、数据模式不一致、建议事项不存在或响应错ID、建议时段不一致、任务/取消/缺时间、服务失败与显式重试、重复点击、导航竞态、HTML安全、当前revision确认与409、非法建议区间、深浅主题/窄屏/键盘。

隔离目录 `checks/artifacts/muse-results.json`、`muse-dark-desktop.png`、`muse-light-desktop.png`、`muse-light-mobile.png` 保存本轮结果。没有把上批通过的检查当作本批重新通过。

## 启动与审查

先前Chrome、Git与shell无响应的问题已恢复；本轮已补齐实际检查。未删除或覆盖旧依赖，也未改动后端、共享契约或其他人的分支。没有发送团队消息或发布正式review，没有合并PR #7–#10。

普通环境按前端README启动；若沿用本机隔离验证目录：

```powershell
# muse-verification/ 内；node.exe仅为本机验证副本，不进入Git
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8012'
.\node.exe node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5175 --strictPort --bypass-lock
# 另一个终端，同目录
.\node.exe checks/muse.mjs
.\node.exe checks/muse-http.mjs
```

两个脚本支持 `BAYMUSE_MUSE_APP_URL`，默认API前端5175。HTTP脚本要求隔离fixture后端的chat/recommend均为not_implemented，只有GET核查，没有写库、同步或发送。隔离B后端8012的源码/数据库启动方式见 `PERSONAL_TIME_HANDOFF.md`。

当前体验入口：5173为原确认版fixture预览，5175为相同源码的API模式，代理隔离fixture后端8012；API中的Muse仍如实显示尚未开放。受控响应只在浏览器检查内拦截，不冒充用户日常页面已获得真实智能服务。5189是原预览视觉基线服务。

本批在独立分支提交，draft PR应以 `codex/ui-connections-v02` 为base，便于仅审查本批差异。依赖顺序为 #7 → #8 → #9 → #10 → Muse，待上游合入后再调整目标分支。请B/C核对响应契约、来源核查、未知状态与确认边界；真实assistant接口就绪后再做实际模型联调。

## 仍待队友与后续批次

B：实现 assistant API 编排并提供准确 capabilities/data_mode、有限候选/来源、取消与失败语义。C：推荐/问答必须只引用给定候选和来源证据，补齐语义验证。本批没有代写后端、调用真实模型或处理真实邮件。

消息中心、持久提醒、个人状态保存、课表导入、日程编辑/取消和来源变更确认仍未在本批实现。PR #7 的正式 GitHub review 也尚未代发。

## 2026-12-14 空引文复核补修

消息中心批次同步修复公共 `verifyCitations` 入口：chat 没有 citations 时立即拒绝核查，不能通过“重新核查来源”显示首次提交已隐藏的原答案或候选。既有20组 Muse 浏览器检查中扩展空引文用例，断言二次核查后标记答案仍不存在、候选为空、assistant POST 没有重复。本批未改变 assistant 契约，仍使用通用证据不足提示；C 自己的零引文拒答如需单独展示，须先对齐明确契约字段，不能按字符串猜测。
