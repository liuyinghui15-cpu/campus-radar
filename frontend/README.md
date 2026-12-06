# BAYMUSE 前端

React + Vite + TypeScript 的 A1 前端，负责信息列表、详情、来源核查、同步状态和导航骨架。页面沿用已确认的 BAYMUSE 视觉方向：冷白背景、炭黑文字、低饱和蓝色信封、克制排版与明显留白。

## 启动

在 `frontend/` 中执行：

```powershell
pnpm install
pnpm dev
```

打开 <http://127.0.0.1:5173/>。生产检查：

```powershell
pnpm check
pnpm build
```

## 数据模式

默认是 `fixture`：

```powershell
$env:VITE_DATA_MODE='fixture'; pnpm dev
```

页面会持续显示“合成演示数据”和固定参照时间 `2026-12-07T08:00:00+08:00`。这不是邮箱读取或真实同步结果。

切换 API：

```powershell
$env:VITE_DATA_MODE='api'; $env:VITE_API_URL='http://127.0.0.1:8000'; pnpm dev
```

Vite 默认把 `/api` 代理到 `127.0.0.1:8000`。API 模式使用旧链路 `events`、`events/{id}`、`sources/{id}`、`sync` 和 `sync/status`；请求失败会显示错误，不会偷偷切回 fixture。

## A1 已实现

- 今日品牌首页：BAYMUSE / for GBUer、信封入口、移动端入口。
- 今日、信息、日历、助理、设置导航；未实现页面明确标记。
- 信息搜索、类别筛选、加载、空结果、错误和同步中状态。
- 事项详情：分类、时间/截止、地点、资格、待核对原因、合法 http(s) 外部入口。
- 来源核查：正文纯文本显示、证据摘录、来源时间与渠道。
- fixture/API 显式模式和独立 API 适配层。

日历、助理、偏好、确认与提醒属于后续 A2/A3；没有在前端伪造成功。
