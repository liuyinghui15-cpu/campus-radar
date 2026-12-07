# A2 第一段：来信 → 详情 → 原文

日期：2026-12-07。分支：`codex/ui-items-read-v02`。

以已确认的视觉提交 `971b610` 为起点，合并已审查主干 `6e7c8cb`，然后只开发 `frontend/**`。合并主干带入 B 已合并的 items 实现，未修改其后端源码，未合并仍待修复的个人时间或 C2 PR。

## 实现

- `src/api.ts`：v0.2 Item 读取/校验/显示适配，保留 revision、kind、summary、due_at、review_status、lifecycle_status、user_status 和引文来源。API 失败不切换样例；仅 capabilities 缺失404时兼容旧 events。
- `src/preview/app.js`：API 模式读取事项列表和独立详情；保留原版 DOM 类名与样式。任务截止独立显示，未知时间/资格不判为可行，用户状态只读。来源错误在来源栏重试，不抹掉事项。引文按 `source_id` 定位；不存在的引文不高亮。对迟到的详情/来源响应做版本保护。
- `checks/api-smoke.mjs`：调整为实际 items 链路。
- `checks/items-reader.mjs`：受控响应的多类型和异常边界检查。

未改动任何 CSS、字体、图片、导航或信封布局。fixture 模式继续使用用户认可的四条原预览内容。

## 实测与边界

- `pnpm check`、`pnpm build`：通过。
- 原版预览交互：14 组通过，桌面1440px与窄屏390px。
- 原预览视觉对照：6页 × 深浅主题，12组关键几何尺寸、字体和颜色一致。
- API 冒烟：8组通过。首先使用真实本机 HTTP 和隔离 fixture 数据库读通 items、详情、来源与搜索；其余错误/恶意文本场景明确使用拦截响应。
- items 阅读：10组受控合成响应检查通过，覆盖五种 kind、服务端顺序、任务截止、多来源引文、来源错误恢复、迟到响应、详情404、无匹配引文、清除搜索和窄屏往返。

检查截图/JSON 位于忽略的 `checks/artifacts/`。后端 fixture 数据库为单独的 `items-api-fixture.db`，参照日期沿用后端的2026-12-01，原样例事项日期2026-12-02未改成今天。固定预览参照日仍为2026-12-07。两种日期来自不同明确的数据模式，未混用。

## 后端当前限制

主干的 items 读取已存在，但 capabilities.items 仍为 not_implemented，因为实际入库仍是旧活动投影。本轮只验证已经存在的读取接口，页面提示当前来源覆盖限制；多类型测试属于前端契约测试，不是后端提取/入库成功证据。

未接入个人状态保存、preferences、schedule、C2 分析、真实邮箱、真实模型、邮件发送或持久提醒。安排按钮继续禁用；打开原入口不改变报名状态。

## 本机入口

- 默认预览：`http://127.0.0.1:5173/#home`，保持 fixture 设计预览。
- API 检查：`http://127.0.0.1:5174/#inbox`，`VITE_DATA_MODE=api`，`VITE_API_URL=http://127.0.0.1:8011`，连接隔离合成后端。

后续先复审 B 个人时间与 C2 修复，再逐项接日程预览和服务端确认。按 [设计基线](DESIGN_BASELINE.md) 继续，不重新设计界面。
