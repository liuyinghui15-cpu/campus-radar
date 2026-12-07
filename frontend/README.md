# BAYMUSE / for GBUer

正式前端直接迁移已确认的 `baymuse-prototype` 预览版本。页面结构、CSS、字体、图片和信封动效均沿用原版；不是根据截图重新设计。

## 启动

在 `frontend/` 执行：

```powershell
pnpm install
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

API 模式当前通过 `/capabilities`、旧 `/events`、`/events/{id}`、`/sources/{id}` 和 `/sync/status`、`POST /sync` 读取可验证能力。仅 capabilities 返回 404 时允许兼容旧接口，其他错误直接显示；接口失败不回退合成样例。API 模式不展示固定课表、规则助理或本地演示确认；其个人状态和安排按钮不可保存。后端返回 fixture 时明确显示“API · 合成演示数据”，保持后端给定日期，不改为真实今天。

## 检查

```powershell
pnpm check
pnpm build
node checks/preview.mjs
```

`check` 真正检查应用与 Vite 配置两个 TypeScript 项目。React/TypeScript 负责入口和 API 传输；`src/preview/` 的现有 JavaScript 渲染器由 React 生命周期挂载，保留原 DOM 与交互，没有 iframe。后续组件化应在视觉对照通过后逐步进行。

浏览器检查使用 Playwright 和本机 Chrome，可用 `CHROME_PATH` 指定浏览器路径。安装 Playwright 浏览器后也可调整检查脚本的启动配置。检查产物在已忽略的 `checks/artifacts/`。

- `checks/preview.mjs`：14 组预览交互，1440px 桌面与 390px 窄屏。
- `checks/visual-parity.mjs`：另行启动原版预览服务（默认 5189），对照 6 个页面 × 深浅主题的布局、字体、颜色，并截图。原版地址可由 `BAYMUSE_PREVIEW_URL` 指定。
- `checks/api-smoke.mjs`：单独启动 API 模式前端（默认 5174）和隔离合成后端后运行；先做实际 HTTP 检查，再明确拦截异常响应与恶意文本，检查错误、兼容、安全显示。

本轮实际结果与范围见 [HANDOFF.md](HANDOFF.md)，视觉基线见 [DESIGN_BASELINE.md](DESIGN_BASELINE.md)。
