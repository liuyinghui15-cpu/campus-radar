# A 浏览器推送交接

已合入主干 81e5ff1。本批使用 #55 的后端接口。

## 设置与提醒入口

设置 → 浏览器推送 → 点击启用。首次由浏览器请求通知权限，之后注册本应用的 Service Worker、取得浏览器订阅并传给后端。订阅列表展示创建时间、状态和连续失败次数。撤销先明确确认，再删除服务端记录，此浏览器的记录同时解除浏览器订阅。

订阅凭据仅通过 POST 传给已有后端接口。页面和 localStorage 仅持久存储服务端订阅 ID。本次保存结果不明时可刷新核查，用户再次点击关联会复用相同浏览器订阅。

提醒设置增加浏览器渠道。能力 ready 且有 active 订阅才可选择，提交前重读订阅状态，仍要求预览和显式确认。推送面向全部 active 设备。现有静默时段语义沿用后端实现范围。

## 通知与路由

沿用 `url=/#inbox/<encoded-id>`、`tag=reminder-<id>` 和 `data.kind/reminder_id/item_id`。Service Worker 展示系统通知。点击先复用同源应用窗口，或打开新窗口。已不存在的事项回消息中心。通知点击仅 GET 核查事项。

## 回归与真实验收

`checks/web-push.mjs` 使用合成响应和模拟 PushManager，实际注册本地 Service Worker，覆盖权限请求时机、拒绝、订阅/撤销、响应丢失后的显式恢复和窄屏。VM 检查通知展示参数、同源点击路由、复用窗口、404 回退。提醒受控回归覆盖新渠道和提交前设备失效。

这些检查覆盖前端流程。HTTPS 真机、真实 VAPID 投递、锁屏/离线、多设备和失效订阅的真实行为须由 A/B 按 [联调与试用清单](DELIVERY_TRIAL.md) 记录。本批不访问实际推送服务。

## 2026-12-17｜桌面浏览器首轮真实联调

- Windows 桌面 Edge 在隔离 fixture 后端完成通知授权和订阅，服务端记录一个 `active` 订阅，VAPID 配置来自本机 `backend/.env`，私钥未进入仓库或日志。
- 测试提醒经真实 Push 服务接受，后端记录 `submitted`、`delivery_status=unknown`、`attempts=1`、无 `last_error`。
- 用户在 Windows 通知中心看到“事项提醒”，点击后成功打开对应 BAYMUSE 事项详情页。
- 随后在设置页确认撤销，浏览器订阅解除，服务端 `GET /api/web-push/subscriptions` 返回 `total=0`。
- 本轮已验证授权、订阅、投递显示、点击路由和撤销。锁屏/离线、多设备和失效订阅仍待记录。

## 2026-12-18｜离线/多设备受控回归扩展

- `checks/web-push.mjs` 增加合成 API 离线后刷新失败、网络恢复后读回多个订阅（含失效订阅）、仅撤销指定设备，以及 Service Worker 离线核查事项失败时仍打开可供稍后重试的事项路径。这些场景已在 2026-12-18 `pnpm test:controlled` 运行通过。
- 该扩展是受控浏览器/本地 Service Worker 回归，不代表锁屏、离线通知送达、多设备真实投递或推送订阅服务恢复已在真机验收。既有 Windows Edge 桌面真实授权、推送和撤销记录见上节。

## 2026-12-22｜A 隔离实例回归（不替代真机验收）

- 使用临时 fixture 数据库和临时 VAPID 密钥启动隔离后端 `127.0.0.1:8791`；密钥只存在进程环境，未写入仓库、数据库或日志。`GET /api/capabilities` 返回 `web_push=ready`，配置接口返回 87 字符公钥。
- 后端 Web Push/能力门槛 targeted pytest：**30 passed**；前端 `pnpm test:controlled` 的 Web Push 组通过，包含 Service Worker 点击路由、离线回退、多个订阅、失效订阅和逐设备撤销。
- 自动化 Chrome 仅能验证安全上下文、通知权限和 Service Worker 注册；其真实 `PushManager.subscribe()` 在推送服务注册阶段未完成，因此本次不记录真实订阅、锁屏显示或 delivery 通过。
- 仍需在真实 Edge/Chrome 窗口授权通知、接收一条真实提醒、点击并锁屏观察；服务端状态应记录 `submitted` / `delivery_status=unknown`，不能写成已读或可靠送达。

## 2026-12-22｜本机真实浏览器联调结果（部分通过）

- 在临时 fixture 后端（临时 VAPID、临时数据库）中，用户使用 Windows 桌面真实浏览器完成通知授权和订阅；服务端收到 1 条 `active` 订阅。endpoint、订阅密钥和 VAPID 私钥均未记录到仓库或交接文本。
- 第一条真实提醒经推送服务接受：`status=submitted`、`attempts=1`、`delivery_status=unknown`、`last_error=null`。用户确认在系统通知中心看到“事项提醒”，点击后回到对应 BAYMUSE 事项页面。
- 第二条提醒在用户锁屏期间由服务端提交成功，服务端仍为 `submitted` / `delivery_status=unknown`；用户未在锁屏界面看到通知，因此**锁屏通知未通过验收**，不能写成锁屏已验证。
- 用户随后在设置页撤销订阅；服务端 `GET /api/web-push/subscriptions` 返回 `total=0`，本机订阅与服务端订阅均已清除。
- 本轮通过：真实授权、订阅、未锁屏系统通知显示、点击路由、订阅撤销。仍未通过或未验收：锁屏通知、浏览器离线后的真实投递恢复、多设备真实投递、推送服务返回 404/410 的真实失效订阅清理。`delivery_status=unknown` 仍是正确语义，不代表已送达或已读。
- 随后尝试用同一台电脑的两个浏览器做双订阅验证时，临时实例只观察到 `total=0` 且没有新的订阅 POST；浏览器很可能保留了上一轮不同 VAPID 的本地订阅。该次没有触发提醒，也不计入多设备或多订阅验收。

## 2026-12-22｜第二轮锁屏复测（本机通过）

- 更换为新的本机 origin `http://127.0.0.1:5174`、后端 `127.0.0.1:8792` 和临时 VAPID，避免复用旧订阅。用户重新授权后，服务端收到 1 条新的 `active` 订阅。
- 用户确认在 Windows 锁屏状态下看到第二条真实提醒；解锁后点击通知回到对应 BAYMUSE 事项页面。服务端记录 `status=submitted`、`attempts=1`、`delivery_status=unknown`、`last_error=null`。
- 用户随后撤销订阅，服务端 `GET /api/web-push/subscriptions` 返回 `total=0`。
- 因此本机锁屏通知、点击路由和撤销本轮通过。该结果只覆盖这台 Windows 设备；离线恢复、多设备真实投递和真实推送服务 404/410 失效清理仍未验收。


