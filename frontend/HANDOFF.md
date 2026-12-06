# A1 前端交接

日期：2026-12-06  
分支：`codex/ui-assistant-v02`  
范围：只修改 `frontend/**`

## 交付内容

`src/types.ts` 定义 v0.2 Item、Source、同步状态的前端形状；`src/data.ts` 使用新版契约的合成事项和来源；`src/api.ts` 负责 fixture/API 选择和旧 events 适配；`src/App.tsx` 与 `src/styles.css` 提供页面与响应式布局。

当前首页保留已确认的信封视觉入口：正面为火漆封口，背面为地址面，两张信封与细绳形成空间层次；鼠标悬停和触屏点击进入信息页。业务信息页采用 Reader 风格的列表/详情/来源检查布局。

## 实际检查

- 已检查项目 git 状态；从 main 创建本分支，未修改队友后端。
- 在 `frontend/` 执行 `pnpm install`，依赖安装成功。
- `pnpm check`：通过（`tsc --noEmit`）。
- `pnpm build`：通过，Vite 产出 `dist/`（18 个模块转换）。
- `pnpm dev -- --host 127.0.0.1`：Vite 在 `http://127.0.0.1:5173/` 启动，`Invoke-WebRequest` 返回 HTTP 200。
- 已检查桌面/窄屏响应式 CSS 与键盘焦点规则；本环境未使用浏览器自动化工具做像素截图或逐项点击回归。
- fixture 模式不需要后端即可运行；API 模式要求本机后端已启动。
- 尚未验证真实邮箱、模型、邮件发送、持久提醒和真实用户数据。

## 下一交接

- B 的 items/capabilities/preferences/schedule 接口稳定后，A2 替换旧 events 适配并接入能力状态。
- C 的推荐/冲突输出进入 A3 的“建议先预览、再确认”交互；未确认建议不能写入日历。
- 组员 PR 的合并与真实连接验证仍由协调流程单独审查，不作为本分支的完成条件。
