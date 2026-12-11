# A2 个人事项状态与键盘交接

日期：2026-12-11。分支：`codex/ui-user-status-v02`，起点为 PR #12 的 `6fa32b2b3503e1eb8016b1e2e6a0c51d3575a41e`。只改 `frontend/**`，沿用确认版设计，不改共享契约、B/C代码或数据库结构。

## 已交付

- API来信详情可保存待处理、关注、忽略、完成四种个人状态，PATCH成功后再更新详情、当前列表、筛选和侧栏数量；刷新从服务端读回。关注不代表报名，完成不代表学校认可提交，不修改事项生命周期、来源版本、日程或提醒。
- 使用既有 `PATCH /api/items/{id}/user-status`，只发送 `{user_status}`。核对返回事项ID与所选状态，拒绝错归属、非法或不一致响应。详情GET也先核对请求与响应ID，错误事项的内容不展示。
- 现代items读取正常且状态有效时启用。B当前 `features.items=not_implemented` 表示多类型入库尚未接通，已有items读/状态写接口可验证使用；不因此宣称多类型提取已就绪。旧capabilities404/events兼容视图只读，501明确标为未开放，其他接口失败不回退fixture。
- 保存中保留旧的已读取状态和计数，禁用该事项重复提交。每个事项独立管理请求；A事项保存晚到时，不会修改B事项的选中状态或覆盖其他页面。
- 已确认的状态移出当前筛选时，列表、数量与详情一起更新；还有匹配事项就移动到下一项，没有匹配项则清空详情并返回列表。键盘焦点保持可用，URL与选中事项同步。
- 404/409/422等明确失败保留旧状态与原选择，提供明确重试。断网、超时、5xx或不可信响应先GET核查；核查到目标状态才更新，不能确认则保持不确定并禁用再次保存，提供GET核查入口。不自动重复PATCH。
- 为列表/详情GET记录请求时的状态序号，避免保存前启动的旧GET在保存成功后把新状态覆盖。未知个人状态不伪装成待处理，可重新读取恢复。
- 小范围键盘修复：跳到内容只聚焦当前正文，不再把路由切回首页；检查了原生状态选择、重试、原文打开/Escape关闭、筛选后的焦点及390px返回列表。

## 文件

- `src/user-status.ts`：四种状态、每事项请求状态、读写屏障、响应丢失核查与重试。
- `src/api.ts`：既有状态PATCH、严格响应校验、详情身份校验。
- `src/preview/app.js`：原详情状态控件接入、计数/筛选/路由、焦点与键盘集成。
- `src/preview/user-status.css`、`src/App.tsx`：仅API反馈样式，复用原字体/主题。
- `checks/user-status.mjs`、`checks/user-status-http.mjs`：本批实际检查。

原fixture演示保留刷新重置的行为，不假装保存到后端。原设计CSS、信封/图片、字体、导航布局保持原样。

## 实际检查

使用与源码一致的本机隔离前端目录，复用原锁文件安装的依赖，不更新仓库依赖。隔离目录沿用 `MUSE_HANDOFF.md` 的 `muse-verification`，同步时校验文件SHA-256。直接执行两个TypeScript项目noEmit、tsc -b与Vite build，等价于现有check/build脚本的检查步骤。

| 检查 | 本轮结果 |
| --- | --- |
| TypeScript应用/配置检查、生产构建、git diff --check | 通过 |
| `user-status.mjs` | 18组通过；包含modern/legacy、失败恢复、错误ID/状态、未确定结果、不同事项并发、迟到详情/列表、筛选清空/切换、键盘与390px |
| `user-status-http.mjs` | 5组实际HTTP通过；四种状态保存/刷新、版本/来源不变、计数/筛选、键盘、手机、日程不变 |
| 既有来源响应身份 | 16组通过 |
| 既有Muse受控检查 | 20组通过 |
| 既有个人时间异常 | 12组通过 |
| 原预览交互 | 14组通过 |
| 原预览视觉对照 | 6页×深浅主题，共12组尺寸、字体、颜色对照通过 |

已查看实际HTTP手机浅色及受控失败桌面深色截图。检查产物在隔离目录 `checks/artifacts/user-status-*.json`、`user-status-*.png`。受控异常不代表真实网络、邮箱、模型或发送测试。

实际HTTP使用B的已审查 `939c889` 隔离源码、新建的专用fixture数据库，后端8013；没有重置或写入原preview库、真实数据库。HTTP脚本先检查fixture模式和fixture事项ID，结束时恢复该合成事项的原个人状态。

## 复现与预览

正常前端环境：

```powershell
# frontend/
$env:VITE_DATA_MODE='api'
$env:VITE_API_URL='http://127.0.0.1:8013'
pnpm exec vite --host 127.0.0.1 --port 5175 --strictPort --bypass-lock
# 另一个终端
node checks/user-status.mjs
node checks/user-status-http.mjs
```

两个新脚本支持 `BAYMUSE_STATUS_APP_URL`。前端5175代理到本轮独立后端8013；打开 `http://127.0.0.1:5175/#inbox`，选择事项右上角个人状态后刷新核查。保持API合成标识与后端固定日期，不把过期样例改成真实今天。

本机隔离后端在 `frontend/checks/artifacts/personal-time-backend/backend/`。使用已有 `backend-venv/Scripts/python.exe`，`CAMPUS_RADAR_MODE=fixture`，为 `CAMPUS_RADAR_DB` 指定**新的专用路径**后执行 `python -m app.fixtures`，再启动 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8013`。不要针对已有个人库执行fixture导入或reset。

本轮数据库：`C:/Users/38372/.codex/visualizations/2026/12/03/01a23b6a-c422-7ff0-b4d9-1bee0eb0c5a5/user-status-20261211-01.db`，仅本轮新建合成数据。5173保留原fixture预览，5189是原设计对照服务。隔离源码、数据库、Node副本与截图均不进入PR。

## 审查与边界

本批draft PR以 `codex/ui-muse-v02` 为base，只包含个人状态与上述键盘修复，避免把前序PR重复计入审查。没有自动合并自己的PR或代发团队消息。请B核对现代items投影和状态接口语义，C核对个人状态与来源/生命周期的区分。

当前接口不带状态版本或条件更新，多个客户端同时改变同一事项时按服务端写入顺序生效；前端不承诺跨设备并发锁。核查只能报告GET时读取到的当前状态，不声称某次丢失响应必然保存成功。以后请求若新增幂等/版本字段，再由B维护契约并同步调用方。

真实邮箱、真实模型、邮件发送、持久提醒与学校报名/提交结果均未由本批验证。用户当前不需要提供凭据；下一步只需安排队友审查本批PR，按已有依赖顺序协调合入。
