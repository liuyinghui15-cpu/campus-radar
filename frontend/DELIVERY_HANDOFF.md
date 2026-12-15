# A 当前交付与接续入口

## 2026-12-15 当前收口与提醒设置

#39（B 审 d7e09cd）、#41（A 审 50abcf8）、#40（C 审整合 head d938a46）均已合并。main 为90b1183；#41 主干 backend CI SUCCESS，#40 当前 head 前端 CI SUCCESS，合并后的主干前端 CI 另查。A 未自行批准自己的 PR。

本分支 codex/ui-reminder-controls-v04 已合入 main 90b1183，同时保留日程编辑/取消与提醒设置。新增事项详情/消息中心入口、独立截止或显式日程关联、时间/渠道、预览确认、单条取消、仅GET核查不确定结果，只修改 frontend。提醒新增26组受控、6组实际合成HTTP、类型/合约/日期、fixture及API生产构建通过；合入 #40 前的完整171组已通过，合入后的62组受影响场景及6组新库HTTP再次通过。组合后的统一入口为11脚本/188组，当前实际检查与边界见 [REMINDER_SETTINGS_HANDOFF.md](REMINDER_SETTINGS_HANDOFF.md)，完整结果以当前 Checks 为准。

以下同日较早状态均为历史；真实服务和完整试用仍未验收。


## 2026-12-15 后续整合

#39 已获 B 对 d7e09cd 正式批准并合并（e12b925）；A 独立复审 B 的 #41，完整后端203项/5 subtests及3组追加边界核查通过，正式批准后合并（当前 main c2f75ce）。#40 已获 B 对原 head 7b00c76 批准；本次合入 main，解决日程与 README 冲突，保留 #39 的消息类型/待确认更新提示。整合后的19组消息、17组日程、6组实际合成 HTTP、类型与构建通过；完整统一入口为10脚本/162组，远端以新 head Checks 为准。#40 新 head 需队友复审，继续 Draft。

#41 修复仅确认新事项版本时撤销旧版本待发提醒，前端接受新版本入口仍未开放。本批不替 B/C 实现业务，不声称真实服务已验收。以下同日首次快照保留为历史。


## 2026-12-15 接续状态（优先于历史快照）

实时核对远端 main 为 `c32d31f`，其 backend CI SUCCESS；原项目本地 main 已从 `f7b3dd7` 安全快进至该版本。#34/#35/#36/#38 已合并；#39 head `d7e09cd` 前端 CI SUCCESS，仍 Draft、无正式 review，不合并、不自行批准。

独立分支 `codex/ui-schedule-mutations-v04` 基于 main，新增显式确认的日程编辑/取消与结果核查，只改 frontend。事项版本更新待确认时，现可通过日程预览与明确确认写入最新 revision；未知、版本顺序异常、事项变更待确认或来源不匹配仍阻止提交。后端 #41 在同事务处置旧版本 pending/failed 提醒；接口和剩余竞态见 [SCHEDULE_HANDOFF.md](SCHEDULE_HANDOFF.md)。

新增17组受控浏览器检查、6组专用合成库实际 HTTP 联调通过；完整受控入口10个脚本/160组、fixture预览14组、主干相关后端36项、类型/合约/日期/构建通过。远端结果以当前 PR Checks 为准。#39 原分支/head 未修改，本分支合并前须协调日程模块重叠，不能因新 PR 覆盖它的提示。真实邮箱/模型/SMTP/Web Push 与完整用户试用仍未验收。

当前补充：2026-12-14。负责人：刘颖辉。此文件汇总当前前端；各模块HANDOFF保留各批次历史，不把旧批次的剩余事项直接当作当前状态。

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
