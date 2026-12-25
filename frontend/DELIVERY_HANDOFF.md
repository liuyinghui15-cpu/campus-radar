# A 当前交付与接续入口

## 2026-12-20｜A Agent 群聊导入体验

- README、`docs/DEMO_GUIDE.md` 和 `docs/ARCHITECTURE.md` 已增加 Agent 编排流程。首次使用只需说“帮我配置微信群聊”，已配置来源时 Agent 自动检查文件/文件夹、群目录、时间范围和消息数量，选择群聊并确认后才调用同步。
- 页面继续保留原有「群聊文件同步」入口，路径字段现在明确支持单个 JSON 或 JSON 文件夹。生产导入和周期任务仍由后端 `local_sources`/`source_groups`/`sync` 负责。
- 当前实现只读取规范化导出文件，不声称实时登录微信或读取微信数据库。真实客户端、真实导出连接器和校方授权仍是独立待验收项。
- Agent 保存群聊选择时提交当前配置 revision；后端按文件账号原子保存群范围并递增 revision，确认后的同步只能使用新 revision。旧 revision 返回 409，自动同步的 `wechat-local` 群范围保持隔离。


## 2026-12-18｜main 同步与 PR 复审状态

- #101、#102 已合入 `main`，当前 main 为 `2c53dfa`。
- #103 已同步 main，当前 head 为 `d33784e`。#104 已对齐更新后的 #103，当前 head 为 `a19d775c`。C 已被请求按新 head 重签。
- #104 的 XLSX HTTP CI 和前端 CI 在上一 head 均通过，新的合并 head 需再次以 GitHub Checks 为准。两条 PR 保持 Draft，待 C 重签后由团队决定转为 ready 并合并。
- #105 的 Muse 验收矩阵由 A 提交 `CHANGES_REQUESTED`。待修订内容包括合成与真实验收状态拆分、LLM 不得绕过确定性约束，以及引文失败时与当前 fail-closed 行为一致的降级状态。

## 2026-12-18｜A 补齐 XLSX 实际解析到来源展示的回归

- 在现有 Draft PR #104 上追加 `checks/serve-xlsx-sources.py` 与 `checks/xlsx-sources-http.mjs`。本轮直接调用 #100 已合入的 MIME/XLSX 解析、来源持久化与 `/api/sources/{id}`，再通过构建后的页面打开附件来源。输入为内存生成的 MIME/XLSX，事项草稿为合成夹具，运行于新临时数据库及明确的 fixture Settings。
- **8 组 HTTP/浏览器回归通过**。6 类实际解析结果逐一与数据库、HTTP 元数据及来源页核对，包括 `parsed`、`parse_failed`、`no_readable_text`、`mail_text_limit`、`text_limit`、`too_large`。另核查双主题、390px 展开内容、键盘打开/关闭，以及页面请求全部为 GET、事项/日程/提醒读取前后一致。
- 正常工作簿覆盖共享富文本、内联文本、两个工作表、同名附件的独立 ID、`.xlsx(1)` 文件名、MIME/大小、原始日期序号 `46000`、公式缓存值 `42`、无缓存公式留空，以及文件名/工作表/单元格内 HTML 字符的文本展示。来源正文 SHA-256 与解析结果一致，预算外及失败来源的引文保持核查失败。
- 大小与字符预算用生产默认值生成边界数据，覆盖超过 15 MB、超过 180,000 字符，以及前一个 TXT 附件占用整封邮件预算后 XLSX 被排除。临时数据库、样本和 manifest 位于系统临时目录，结果 JSON 位于已忽略的 `checks/artifacts/xlsx-sources-http-results.json`。
- 本机 API 模式构建、类型检查、14 项契约与日期/DST 检查通过。后端附件/XLSX 定向复跑为 **14 passed、15 deselected、1 warning**，warning 为现有 Starlette 测试依赖弃用提示。新增 `xlsx_sources_http` CI 作业执行真实解析/HTTP/页面链路，前端及邮件解析、来源存储/API 相关变更会触发该工作流。

```powershell
cd frontend
$env:VITE_DATA_MODE = 'api'
pnpm build
pnpm test:xlsx-sources:http
```

默认使用本 checkout 的 backend 与 venv，也支持已有 `BAYMUSE_HTTP_BACKEND` / `BAYMUSE_HTTP_PYTHON`。测试服务明确屏蔽 dotenv 自动载入，使用随机 loopback 端口，fixture Settings 的同步/发送循环为 0。获授权真实邮件样本的人工验收仍待配合。

## 2026-12-18｜A 自动来源 HTTP 联调与 XLSX 引文回归

- A 为刘颖辉。本轮分支 `codex/a-auto-sync-http-xlsx` 以 #103 `50083fd` 为基础，复用 #102 `0a4de39` 的真实后端路由。main 核实为 `30096cd`，#100 已合入。#101 `8fe006c`、#102 `0a4de39` 均已有 A/C 对相同 head 的批准，仍待 B 按团队安排合并。#103 保持 Draft，B/C 对 `50083fd` 的新 head 复审待完成。
- 新增 `checks/auto-sources-http.mjs` 与 `checks/serve-auto-sources.py`。构建后的原页面通过随机 loopback 端口访问 FastAPI，同进程挂载静态页面。每轮新建临时数据库及合成 owner，明确注入 Settings 并屏蔽 dotenv 自动载入，使用合成 reader/extractor 与读取范围审计记录。
- 真实 HTTP 联调 **8 组通过**，覆盖 owner 401、微信/企微配置和 adapter unavailable、目录与实际群选择页、空范围 `[]`、选中群传入 reader、稳定外部 ID 重复同步去重、自动计划开启和暂停、配置竞争 409、运行任务停止、强制结束测试进程后的 `SYNC_INTERRUPTED` 恢复与重新登录、合成客户端错误、浏览器离线后 GET 核查及明确重试。两项能力始终核实为 `not_implemented`。这轮只验证短时同步与合成客户端，真实 WAL、长时间运行及客户端断网重连待验收。
- 扩展来源面板回归，核查 XLSX 工作表、单元格、原始日期序号 `46000`、公式缓存结果 `42`、整封邮件字符预算状态及相邻 OCR 的“本机识别，需人工核对”。Muse 新增两组 XLSX 引文回归，正文可核实才展示回复，预算外正文的引文保持核查失败。Muse 当前 **32 组通过**，来源阅读 **12 组通过**。这些浏览器附件数据为合成响应，XLSX 实际解析由 #100/#102 的后端测试覆盖。
- #102 后端隔离全量复跑 **417 passed、1 warning、5 subtests passed**。warning 为 Starlette 测试客户端依赖弃用提示。前端 **16 套受控回归全部通过**，`pnpm test:preview`、`pnpm check`、API 模式 `pnpm build`、`pnpm test:contracts`（14 项及日期/DST 检查）均通过。新增 HTTP 联调在最终脚本上复跑通过。
- `git diff --check` 通过。已对本轮 6 个变更/新增文件扫描私钥、GitHub token、模型 key、长 Bearer token 等模式，发现 0 项。HTTP owner 使用专门的合成密码，临时数据库和审计输出均位于 Git 忽略范围。
- 工作区已与 #104 当前 head `a19d775c` 对齐，#103 的同步合并 head 为 `d33784e`。检查时本机 `8790` 端口未监听，部署目录仍有历史状态记录，本轮验收使用独立临时实例。部署真实实例前须完成一致性备份并核查真实账号配置。
- V2 的 52 条私有样本与账户级密钥仍待私密授权交接。真实 V2 解码/OCR、长期同步、Web Push 锁屏/离线/多设备真机、真实 SMTP 限流的验收记录待环境配合。

### 复跑 HTTP 联调

先安装现有前后端依赖并构建 API 模式页面，后端需包含 #102。PowerShell 可使用以下命令，路径按本机 checkout 调整。

```powershell
cd frontend
$env:VITE_DATA_MODE = 'api'
pnpm build
$env:BAYMUSE_HTTP_BACKEND = 'C:\path\to\pr102\backend'
$env:BAYMUSE_HTTP_PYTHON = 'C:\path\to\backend\.venv\Scripts\python.exe'
pnpm test:auto-sources:http
```

默认使用本 checkout 的 backend 与其 venv。结果写入已忽略的 `checks/artifacts/auto-sources-http-results.json`，其中记录临时数据库和合成 reader 审计路径。结束或失败均清理本轮测试进程，Windows 同时结束 venv 的子解释器。`pnpm test:controlled` 和 `pnpm test:preview` 顺序运行，避免 Vite 对相同项目的进程锁冲突。

## PR #101/#102 重签与 #103 readiness 修正

- A 已按 #101 `8fe006c`、#102 `0a4de39` 完成重新复审并提交 `APPROVED`。模板使用纯合成文件名；worker/catalog 将已保存群范围传给 reader，空列表表示不读取群消息；无 reader 时拒绝开启自动计划，调度器跳过 auto 连接。#102 隔离全量测试为 **417 passed、1 warning、5 subtests passed**，C 对相同 head 的批准和 CI success 均已核实。按团队安排由 B 合并 #101/#102。
- #103 移除 `key_unavailable`、`key_scan_denied` 两个契约外 readiness 标签；V2 解码状态仍须按 `decode_status` 契约处理。新增微信/企微各两种非法 readiness 的浏览器回归，检查操作禁用、只 GET 核查和合法状态恢复。
- 本轮后端隔离测试已通过；前端本机依赖读取及 Git 工作区核查发生卡顿，改用 GitHub 提交接口发布 #103 修复并以新 head CI 验证。下方 16 套通过记录属于前一版；本轮新 head 的检查结论以 GitHub Checks 为准。本机分支需在 Git 恢复后与远端对齐。
- V2 的 52 条私有样本及账户级密钥尚待私密授权交接，真实解码、OCR 与客户端端到端验收待完成。#103 等依赖合入及新 head 复审后再推进合并。

## 2026-12-18｜B 自动来源阶段 1 前端接入（A 记录，待 C 复审）

- 基于 `main` `5000998` 接入 B #101/#102 契约的 `#settings/auto-sync` 页面，沿用现有设置布局与主题。展示微信/企微配置、明确授权、账号/群范围/回看时间、自动计划、管理员要求、最近运行、最近成功时间与待提取来源数。
- `readiness` 按契约逐项显示 `not_configured`、`not_implemented`、`adapter_unavailable`、`needs_admin`、`client_unavailable`、`paused`、`syncing`、`connected`、`error`、`recovering`。只有读取器状态允许时才开放目录读取、单次同步与自动计划；adapter unavailable 时保存的配置明确显示不会读取客户端或启动同步。
- 使用 `/api/auto-sources`、`/api/sync/status?connection_id=wechat-auto|wecom-auto`、现有 `/api/source-groups` 选择页、`POST /api/sync` 与 `POST /api/auto-sources/{source_type}/stop`。配置/任务 revision、connection/job 身份和状态响应均校验。同步失败不会自动重发，需用户明确重试。V2 `.dat` 继续提示未支持与 OCR 人工核对。
- 新增 `checks/auto-sources.mjs` 合成浏览器回归并加入 `test:controlled`，覆盖本机适配器不可用、显式授权、只读器可用时群范围、准确暂停任务、重启恢复状态、断网核查失败与恢复、明确手动重试和 390px 布局。另扩充 Web Push 受控检查，覆盖离线时通知点击仍可到事项重试、多设备/失效订阅展示、单设备撤销与 API 离线后的状态恢复。
- 这些检查只用合成 API/本地 Service Worker，不能替代微信/企微真实客户端、账号/密钥、断网重连或 Web Push 锁屏/离线真机验收。`wechat`/`wecom` 能力仍由服务端维持 `not_implemented`。
- 团队复审：A 已批准并合入 #100（merge `30096cd`）；C 对该 head 的批准与 CI success 已确认。A 对 #101 提交 `CHANGES_REQUESTED`，原因是公开模板使用了真实交接记录中的缓存文件名。A 对 #102 提交 `CHANGES_REQUESTED`，要求在读取边界施加群范围并避免 adapter unavailable 的自动计划制造周期失败。B 修正后需按新 head 复审；#101/#102 均未合并。
- 验证：`pnpm test:controlled` 全部 16 套通过；`pnpm check`、`pnpm build`、`pnpm test:contracts`（14 项 + 日期/DST 场景）通过。新增检查使用合成 API/本地 Service Worker；没有真实 WeChat/WXWork 读取、账户/密钥或 V2 OCR。A 的分支 `codex/baymuse-auto-sync-frontend` 已推送，Draft PR #103 面向 `main`，head `5095ec7`；B/C 已收到 #103 审查请求。#101/#102 的新审查请求因 GitHub HTTPS 连接重置未能确认送达，现有正式 review 状态以 PR 页面为准。

---

## 2026-12-17 A 最终前端回归

- 基于主干 `1ed6842` 的前端 `pnpm check`、`pnpm build` 通过。
- `pnpm test:controlled` 13 套受控回归全部通过，覆盖事项读取、来源身份、个人时间、来源连接同步、Muse、用户状态、今日、消息/日程、日程变更、提醒和 Web Push。
- 回归使用合成响应和隔离前端环境，不代表 HTTPS/VAPID 真机、真实微信/企业微信长期运行或学生试用已通过。
## 2026-12-16 当前主干收口

- 当前主干为 81e5ff1。#61/#62/#63 多源同步、标题引文和 Web Push 前端，#64 本地导出导入，#65/#67 提取与 assistant 修复，#68 验收状态更正，#69 SMTP 一小时成功路径记录，#66 VAPID CLI、#70/#71 B1 企业微信首轮与进程边界，#72 SMTP 受控错误测试，#73 B2 调研、#75 B2 P1 个人微信适配器和 #76 B1 72 小时/OCR记录均已合并。
- 前端已覆盖来源状态和逐连接同步、标题/正文逐字引文、Web Push 订阅管理与提醒渠道。当前开放 PR 是本交接文档 PR #74 和 B2 P2 真实读取记录 PR #77。
- B1 72 小时/OCR 首轮已完成并记录在 #76。B2 P2 已完成真实首轮读取记录：72 个个人微信群、72 小时、4376 条消息、25 个活跃来源群，抽样提取 50 条得到 1 item/49 not_activity/0 failed，引文 bad=0。仍需 B2 全量提取、真实 OCR、WAL、长期/重启/限流和能力/前端状态决定。授权口径为本人账号全部群会话（@chatroom），排除私聊和其他账号，正文可进入 DeepSeek。wechat/wecom 能力继续保持 not_implemented。
- 文档中的旧主干号和历史批次待办保留作历史记录。判断当前状态以本节、backend HANDOFF 和 GitHub 为准。

## 2026-12-16 A 当前收口

- #61 多源逐连接同步、#62 标题逐字引文、#63 Web Push 前端均已获 B/C 双批准。合并状态以 GitHub 主干为准。
- Web Push 前端包含权限、订阅/撤销、提醒渠道和通知点击路由。真实 HTTPS/VAPID 真机联调及完整学生试用仍待执行。

## 2026-12-16 主干与验收更新

- 主干 `584c901` 已包含变更候选接受/拒绝（#49）、真实模型接入（#51/#52/#54）、Web Push 后端（#55）、多源存储、网站同步/周期调度（#57/#58/#60）和跨来源、内容变更 golden（#56/#59）。逐连接前端同步见 #61，合并状态以 GitHub 为准。
- 实际验证已有 SMTP 单次实发、真实 IMAP/TLS 只读、真实模型运行合成提取/问答场景、真实网站抓取和入库。真实网站模型提取、网站长期轮转、SMTP 小时级和限流、Web Push HTTPS 真机、多源剩余适配和学生完整试用待验证或接入。
- 本批来信和 Muse 已按后端契约逐字核对与高亮来源标题或正文，两处都有合成浏览器回归。旧批次记录保留作历史。

## 2026-12-15 当前主干与验收状态

main 为 `8b1257e`；#42、#43、#44、#45 均已合并。#43 接通了待确认事项新 revision 的日程确认：预览和明确确认后写回新版本，GET 核查要求读到该 revision，旧版本 pending/failed 提醒按 #41 后端事务语义作废。

外部验收更新：SMTP 实发成功路径已通过一次（作者隔离 fixture 实例执行并记录；`submitted` / `delivery_status=unknown` / `attempts=1`，收件 1 封且无重复）。真实 IMAP/TLS 只读读取已通过一次（作者执行并记录，读 3 封，BODY.PEEK 前后 flags 未变；未配置模型时 `PARTIAL_EXTRACTION_FAILED`、items=0）。SMTP 接受不代表已送达或已读；IMAP 读取成功不代表模型提取成功。

仍未验收：SMTP 失败重试与长时间派发、真实模型与证据核查、Web Push、多源接入、完整学生试用。来源变更候选的接受/拒绝是下一项大缺口，需先依照 B/C 确认的后端接口与状态语义接通。

以下较早批次保留为历史记录，当前合并与验收状态以本节为准。

## 2026-12-15 后续整合

#39 已获 B 对 d7e09cd 正式批准并合并（e12b925）；A 独立复审 B 的 #41，完整后端203项/5 subtests及3组追加边界核查通过，正式批准后合并（当前 main c2f75ce）。#40 已获 B 对原 head 7b00c76 批准；本次合入 main，解决日程与 README 冲突，保留 #39 的消息类型/待确认更新提示。整合后的19组消息、17组日程、6组实际合成 HTTP、类型与构建通过；完整统一入口为10脚本/162组，远端以新 head Checks 为准。#40 新 head 需队友复审，继续 Draft。

#41 修复仅确认新事项版本时撤销旧版本待发提醒，前端接受新版本入口仍未开放。本批不替 B/C 实现业务，不声称真实服务已验收。以下同日首次快照保留为历史。


## 2026-12-15 接续状态（优先于历史快照）

实时核对远端 main 为 `c32d31f`，其 backend CI SUCCESS；原项目本地 main 已从 `f7b3dd7` 安全快进至该版本。#34/#35/#36/#38 已合并；#39 head `d7e09cd` 前端 CI SUCCESS，仍 Draft、无正式 review，不合并、不自行批准。

独立分支 `codex/ui-schedule-mutations-v04` 基于 main，新增显式确认的日程编辑/取消与结果核查，只改 frontend。事项版本更新待确认时，现可通过日程预览与明确确认写入最新 revision；未知、版本顺序异常、事项变更待确认或来源不匹配仍阻止提交。后端 #41 在同事务处置旧版本 pending/failed 提醒；接口和剩余竞态见 [SCHEDULE_HANDOFF.md](SCHEDULE_HANDOFF.md)。

新增17组受控浏览器检查、6组专用合成库实际 HTTP 联调通过；完整受控入口10个脚本/160组、fixture预览14组、主干相关后端36项、类型/合约/日期/构建通过。远端结果以当前 PR Checks 为准。#39 原分支/head 未修改，本分支合并前须协调日程模块重叠，不能因新 PR 覆盖它的提示。真实邮箱/模型/SMTP/Web Push 与完整用户试用仍未验收。

当前补充：2026-12-14。负责人：刘颖辉。此文件汇总当前前端；各模块HANDOFF保留各批次历史，不把旧批次的剩余事项直接当作当前状态。

## 2026-12-15 接续状态（优先于下面历史快照）

远端 `main` 已到 `7a9be713`：#43/#44/#45/#46/#48 已合并；#46 协议与 #48 后端实现均获 A/B/C 按当前 head 批准。#44 SMTP 单次成功路径、#45 IMAP/TLS 只读读取各通过一次（均为作者执行并留有记录）。仍未验收：SMTP 失败重试与长时间派发、真实模型与证据核查、Web Push、多源接入及完整学生试用。

A 的来源变更候选前端正在 `codex/ui-change-candidate-decisions-v01` 接入：读取并校验 `change_candidate`、update/cancellation/reject 显式预览确认、取消影响快照展示、提交前重读、409 后重新核对，以及不确定结果的手动核查/同决策幂等重放。当前实现尚待 B/C 复审和 PR CI；不得视为已合入或已验收。接受 update 后依 `merged_into` 打开目标事项；不会自动改动已确认日程。

C 计划在 #48 合并后补第一层 golden 期望文件；第二层场景待接线后在本地运行。A 不代做 C 的 golden，也不代做 B/C 业务实现。

## 2026-12-14 接续状态（优先于下面历史快照）

本批基于 main `f7b3dd7`，前期前端 PR 与 backend assistant/提醒/派发/日程编辑等已进入主干。下面 12-11 的 PR/head/待办表是历史记录，不能据此判断当前是否合并；最新 GitHub 状态应实时查询。

当前 A 分支 `codex/ui-notifications-schedule-v03` 新增消息中心实际读取与显式已读保存、已保存日程核查及改期/取消预览、更正/取消候选只读展示；修复 Muse 空引文后二次核查绕过门控。仅 frontend 改动，沿用原视觉基线。详细接口、运行方式与责任边界见 [NOTIFICATIONS_HANDOFF.md](NOTIFICATIONS_HANDOFF.md)。

本批新增17组受控检查及4组专用合成后端实际 HTTP 检查；统一受控入口扩为9个脚本/143组。日程修改/取消已接入受控 PATCH/DELETE；待确认的新事项 revision 可经明确预览确认后写回，版本未知或顺序异常仍拦截。真实邮箱/模型/SMTP/Web Push 与完整用户试用仍未验收，不能用本批合成检查替代。

## 2026-12-11 历史版本与范围

- 核对时远端main为`4526cf6`，尚无前端目录。前端成果在开放PR，未合并不等于已在主干交付。
- 最新业务依赖分支为`codex/ui-today-v02`，本次同步修复后head为`f6ea3f0`。
- 本批交付分支`codex/ui-delivery-readiness-v02`基于它，添加前端CI、统一合成检查入口、当前文档。涉及`.github/workflows/frontend.yml`和协作入口文档，仅A的工程交付职责；没有修改`backend/**`、C模块、共享数据契约或队友任务书。
- 按[视觉基线](DESIGN_BASELINE.md)保留首页/导航/字体/颜色/信封与已有页面。不要从旧A1或旧预览重做设计。

## 已交付到分支的前端

| PR | 当前head | 内容/状态 |
| --- | --- | --- |
| #8 | b006dbf | 事项、原文和严格引文来源；C对当前head正式批准，已转Ready |
| #9 | 1931d22 | 偏好、手动时间、活动显式确认、409与不确定保存恢复；C正式批准，已转Ready |
| #10 | 52d1a4a | 来源/覆盖与能力状态；修复C指出的缺失data_mode，等待复审，仍Draft |
| #12 | 13ef2e6 | Muse前端适配，已继承#10修复；需按新head复核，仍Draft |
| #13 | d8c10b9 | 个人状态真实保存和异常/竞态处理，已继承修复；需按新head复核，仍Draft |
| #14 | f6ea3f0 | 今日概览，已继承修复；需按新head复核，仍Draft |

以上为日期快照，GitHub为最新状态依据。#10→#12→#13→#14本次只传递同一个前端模式校验修复，没有改队友分支，没有强推或合并PR。#8/#9转Ready不等于已授权立即合并。

## 本批实际检查

- #10：14项Node合约回归、17组受控来源状态浏览器检查、4组隔离fixture后端实际HTTP检查、类型检查和构建通过。
- 最新完整前端：统一入口的8个受控API浏览器脚本共126组通过；Node合约14项、日期/时区边界脚本、应用/配置TypeScript检查和生产构建通过。
- fixture预览通过统一入口独立运行，原14组交互全部通过；随机端口与可配置浏览器的复现方式已实际使用。
- 原视觉CSS、排版、图片与生产渲染器未修改。本批不把历史视觉对照或实际HTTP检查当作本批重新执行；新入口的预览检查覆盖原14组交互。
- 新增GitHub workflow的远端执行结果须查看PR Checks/Actions；本地通过不等于GitHub已经运行或通过。
- 首次Linux CI暴露items-reader末尾手机场景复用前一个故意无效引文场景的竞态；已在手机场景重新载入文档并等待正确引文，保留原断言，不增加固定sleep或跳过检查。修复后该10组脚本本地通过，远端结果继续跟踪。

所有用例为合成输入。受控API浏览器检查拦截响应，不调用真实后端、模型、消息或发送。#10实际HTTP只读取专用fixture后端，不同步邮箱或写入数据库。

## 从仓库复现

Node24、pnpm10，进入`frontend/`：

```powershell
pnpm install --frozen-lockfile
pnpm check
pnpm test:contracts
pnpm build
pnpm exec playwright install chromium
pnpm test:controlled
pnpm test:preview
```

Linux首次安装浏览器依赖可用`pnpm exec playwright install --with-deps chromium`。已有浏览器可设置`CHROME_PATH`。统一runner自行选本机随机端口、启动Vite、顺序执行脚本并结束自己的进程；不依赖本人的外置Node路径、原型目录或既有5173/5175服务。各脚本原来的手动入口仍保留。

检查输出写入忽略目录`checks/artifacts/`，包括runner汇总、各脚本JSON和截图。GitHub上传的同名产物只包含这些合成检查结果。

实际HTTP联调另需B准备与对应PR版本匹配的专用fixture数据库/API，按各模块HANDOFF运行`*-http.mjs`；不要重置真实库。原版12组视觉对照仍需外部确认原型服务，属于单独本地专项检查，不由CI声称通过。

## 审查记录与队友边界

- B #7 `939c889`已有A正式APPROVE，未合并。
- C #11 `3de0488`已有A正式APPROVE：[review](https://github.com/liuyinghui15-cpu/campus-radar/pull/11#pullrequestreview-6296146801)。范围是离线规则/候选/引文模块，不表示assistant API或真实模型已接通。
- B #15已更新到`c9de75a`。原五项边界复测通过，A独立运行后端94 passed/5 subtests、原独立7 passed；追加两项失败：同名改期的弱匹配抢占后续精确匹配，及activity→task→activity后新建旧投影重置个人状态。已正式[REQUEST_CHANGES](https://github.com/liuyinghui15-cpu/campus-radar/pull/15#pullrequestreview-6296190210)。修复归B，A没有修改后端代码。
- 本批期间发现B新开#16 `6efe703`：assistant编排接口，默认关闭，尚未由本批A审查或联调。不再记为“全仓库没有代码”，也不把PR作者的检查当作A独立验证。其描述中“C的#11两处待修”已过时，需B按当前批准版本更新并做组合验证。

## A 仍需完成的功能

1. 处理#10及下游复审反馈，获批后再按团队约定协调合并、检查依赖分支base/diff。
2. B实际assistant API就绪后完成真实HTTP联调；当前仅是前端适配与保守禁用。
3. 课表文件导入预览/确认、日程编辑/取消、服务端幂等协议适配，均先等B明确接口。
4. 消息中心/已读、渠道时间选择、任务独立截止提醒与通知反馈。
5. 消费change_info、差异比较和接受/拒绝，处理409；不把候选取消当作已取消，不自动改已确认安排。
6. 来源选择/断开/删除和实际模型数据范围说明，先与B对齐协议。
7. Web Push/PWA授权、撤销、点击定位、拒绝恢复和设备检查。
8. 最终组合版本的桌面/手机/键盘/真实任务试用与修复。

B负责后端编排/调度/发送/来源/迁移/后端CI；C负责智能模块与固定时钟多来源人工预期集。A不会替他们实现。完整版进度仍是粗估约45%，不能从PR数量或离线通过数推算准确率/完成率。





# 来信数量控制与批量个人状态（A 实施）

- 日期、来源类型、全选当前筛选结果及批量个人状态由 `preview/inbox-tools.js` 接入既有来信页面，复用 `UserStatusStore` 的状态保存与重读屏障。全选仅针对当前已读筛选结果，批量操作逐项提交，部分失败单列，网络结果未知先核查；支持停止后续处理。
- 默认最近 7 个上海自然日，使用可选 `source_summaries` 的来源发送时间。多来源事项只要同一来源同时满足来源类型与日期即可入选。未知日期在默认近期视图保留，自选日期排除未知日期；旧接口缺省摘要保持可查看。
- 单条个人状态、来源引文、主题、详情与移动端沿用原页面。批量确认仅更新个人状态；安排与提醒继续通过既有显式确认流程。
- B 后续负责邮箱首次同步范围/候选数量预览、阈值确认与后台调度约束，以及旧来源清理的影响预览、一致性备份、owner 检查和进行中任务保护。A 在后端提供接口与回归后接页面，C 复核范围及真实副本记录。
- 清理影响需要覆盖共享来源、多来源事项、关联日程/提醒和重试。确认 token 应绑定预览范围及版本，来源变化后重新预览。此轮未增加清理入口，已有真实库由执行者保管。
- 本轮验证通过后端 pytest 516 passed + 5 subtests、前端 check/contracts/build、完整 test:controlled 与 test:preview。新增筛选、批量确认、部分失败、停止和待核查场景纳入 user-status 受控回归，独立运行共 24 组通过，390px 页面已检查。使用合成数据，真实邮箱批量处理仍待副本验收。

