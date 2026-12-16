# A 来源与连接状态交接

## 2026-12-16｜多源连接逐项同步（待审）

- 基于 main `584c901`（含 #58/#59/#60），只改前端。来源页继续沿用已确认的 BAYMUSE 设置布局；不增加新的来源接入或连接管理能力。
- 逐连接展示服务端返回的来源标签、状态、最近成功读取时间与覆盖说明。现阶段仅真实模式下的邮箱和 website 开放手动同步；fixture、其他来源类型、读取失败/未知连接状态不开放写操作。
- `disconnected` 且从未成功读取的已配置邮箱/website 显示“待首次同步”并允许用户启动；未配置、fixture、unknown 与不支持的来源类型仍不可触发同步。
- 同步调用 `POST /api/sync {connection_id}`，冲突时按响应里的实际 `connection_id` 跟踪已有任务；用 `GET /api/sync/status?connection_id=` 核查状态与 job 身份。完成后刷新连接快照。
- POST 结果不确定时只 GET 核查，不自动重发；读取失败或 job/连接身份不匹配时明确显示待核查。轮询只针对已确认的 job，离开来源页后停止。
- `checks/connection-sync.mjs` 覆盖首次同步、跨连接冲突跟踪、不确定 POST 仅 GET 核查且不重发、重复核查互斥与离开页面停止轮询；已加入 `test:controlled` runner。真实 website 的模型提取及完整多源试用仍按后端 HANDOFF 标为未验收。

## 2026-12-11｜PR #10 的 C 侧阻塞修复

`connections.data_mode` 现在是必需的 fixture/real，不再接受缺失值，也不从 capabilities 推断来源模式。首次读取缺模式时不显示来源行；刷新缺模式时已有快照标为待核查，用户可在有效响应恢复后重新确认状态。界面布局和样式不变。

新增标准库 Node 合约回归 `checks/connections-contract.mjs`（Node 24，14项），浏览器 `connections.mjs` 扩展为17组：覆盖 capabilities 为fixture/real但来源缺模式、有效响应恢复、旧connected快照失效。旧非法字段用例均显式给有效模式，避免被模式检查提前挡住而失去原覆盖。

本批已实际通过：14项Node合约回归、17组受控浏览器检查、4组隔离fixture后端实际HTTP检查、两个TypeScript项目noEmit、生产构建与git diff --check。浏览器覆盖深浅主题及390px，HTTP检查只GET、不写库/同步/发送。本段不代替真实来源验收。修复将按依赖传递到#12/#13/#14，保持所有PR未合并。

日期：2026-12-09。分支：`codex/ui-connections-v02`；基于个人时间 PR #9 的 `1931d22`。只修改 `frontend/**`。

## 本批功能

- API 设置页开放“个人偏好 / 外观与体验 / 来源与隐私”导航。入口 `#settings/sources`。个人时间未开放、读取失败或旧 capabilities 404 时，来源页仍可访问；切换分类保留未保存的偏好编辑。
- 独立读取既有 `GET /api/connections` 和 `GET /api/capabilities`，不改变 items/events 的兼容传输选择，不新增或猜测后台接口。
- 区分未配置、已连接、读取中、读取出错、已断开；新枚举按未知展示。逐个展示实际返回的来源、最近成功读取时间、覆盖限制。无来源与没有新消息不混淆。
- fixture 明确标记合成演示，不当作真实连接。来源与能力接口数据模式不一致时标为待核查。接口失败、404、格式无效分别报错，不回退样例。
- 刷新只执行 GET，不触发邮件同步。读取中每5秒刷新，完成、失败或离开来源页后停止；迟到响应不覆盖其他页面。刷新期间与失败后，保留的旧状态明确标为“当前状态待核查（上次：…）”。
- 能力说明独立报错，不因一个接口失败丢弃另一个有效快照。显示状态查询时间，明确区别于邮件同步时间。未知能力不显示可用；服务提供能力不表示真实账号/发送已验证。
- 来源标题和覆盖说明按纯文本处理。断开、删除、凭据编辑等未提供协议的操作保持未开放。

沿用原设置页网格、导航字号、字体与深浅主题。原预览 CSS、首页信封与其他 fixture 页面未改。API 个人时间表单仅把原静态分类改为链接，并避免异步响应覆盖来源页。

## 代码

- `src/connections.ts`：来源与能力快照校验；拒绝无效数组、重复 ID、无时区/无效日期、非法状态类型和数据模式。
- `src/api.ts`：独立的 `connections()`、`capabilitySnapshot()` 只读方法。
- `src/preview/connection-settings.js`、`.css`：API 来源页、导航、刷新/轮询与局部样式。
- `src/preview/app.js`、`personal-time.js`、`src/App.tsx`：路由、生命周期与设置分类集成。

## 已实际执行

| 检查 | 结果与范围 |
| --- | --- |
| `pnpm check`、`pnpm build`、`git diff --check` | 通过 |
| `node checks/connections.mjs` | 14组受控检查通过，包括五种状态、未知状态、时间、能力独立失败、404、空列表、旧连接快照、非法响应、数据模式冲突、HTML安全、轮询退出、迟到响应、深浅主题/390px/键盘 |
| `node checks/connections-http.mjs` | 4组实际 HTTP 检查通过；对隔离 B939c889 fixture 后端读取来源/能力、刷新、偏好草稿跨页保留、桌面和窄屏。全程仅GET，无写库/同步/发送 |
| `node checks/personal-time-errors.mjs` | 原12组个人时间异常检查通过 |
| `node checks/preview.mjs` | 原14组预览交互通过 |
| `node checks/source-response-identity.mjs` | 原16组来源响应身份检查通过 |
| `node checks/visual-parity.mjs` | 原6页×深浅主题，共12组尺寸/字体/颜色对照通过 |

截图与 JSON 结果在忽略的 `checks/artifacts/`。已人工查看实际 HTTP 的桌面深色和390px浅色截图。

## 复现与审查

沿用 `PERSONAL_TIME_HANDOFF.md` 的前端5175、隔离 fixture 后端8012：

```powershell
# frontend/
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8012'
pnpm exec vite --host 127.0.0.1 --port 5175 --strictPort --bypass-lock
node checks/connections.mjs
node checks/connections-http.mjs
```

可用 `BAYMUSE_CONNECTION_APP_URL` 为两个新检查指定其他 API 前端地址。HTTP 检查会先确认 fixture 模式，不写库；受控检查拦截响应，不代表真实接入。原始预览视觉对照要求另在5189启动已确认的原型目录。

本批基于 PR #9，审查差异应以 `codex/ui-personal-time-v02` 为 base，避免把 #8/#9 的内容重复算作本批。没有合并 #7/#8/#9，也没有替 B/C 修改代码或发送消息。待上游 PR 审查合入后再调整依赖分支。

真实邮箱/模型/提醒、Muse 接入、个人状态写入、变更确认、文件课表导入和日程编辑/取消仍未完成。本批来源状态只按服务端报告展示，不独立证明来源读取成功。
