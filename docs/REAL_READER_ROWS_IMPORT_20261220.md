# 真实 helper rows 导入验收记录（2026-12-20，C 执行、B 记录）

> 本次运行由 C 在覃授权环境执行；B 未独立复跑。代码为 #110 head `9cbc9ce` + 主仓库 venv / 主仓库 `.env` 模型配置；不打印/不保存密钥，rows 原文只留在覃本机。

## 结果

### 产品库真实导入

数据库：`C:\Users\qzezh\Desktop\作业\vibe coding\Group\campus-radar\backend\data\real.db`（data 目录本次新建）

| 来源 | 结果 |
|---|---|
| 微信（B2） | 25 来源 → 16 事项，`succeeded`；二次重跑 0 新增（幂等） |
| 企业微信（B1） | 25 来源 → 6 事项，`succeeded` |
| 合计 | **50 来源、22 事项** |

- 走现有 `wechat-auto`/`wecom-auto` worker、`sync_runs`、来源唯一键、内容哈希和提取链；
- 真实 rows 通过 `rows_bridge` 导入，未改覃代码或手写数据库；
- 第二次重跑 `0 新增` 证明稳定 `external_id` 的幂等重复导入。

### 隔离临时库 acceptance

- 真实 rows 25 条入库；
- `pause` → `SYNC_CANCELLED`；
- `restart` → `SYNC_INTERRUPTED`；
- `offline` → `CLIENT_NOT_RUNNING`，已有来源保留；
- 该临时库没有模型配置，提取错误如实报告，未用合成结果冒充。

## 本次证明了什么

- 覃本机管理员 helper 生成的真实 B1/B2 rows 能接入现有 auto 同步/提取链；
- 产品库的 50 来源、22 事项与幂等重跑结果；
- 隔离库中 pause/restart/offline 的 worker 状态和已有来源保留语义。

## 仍未验收 / 不能写成已完成

- **进程级强停**：本次 restart 使用现有 `recover_interrupted_runs` 数据库恢复路径，不是 OS 强杀进程；需真实强停后恢复记录；
- **OS 级断网/重连**：本次 offline 是 reader/worker 错误模拟，不是实际网络适配器断开；需真实断网后重试；
- **长时间运行**：没有完成产品 auto reader 的 60 秒/长期连续运行；此前 24h 是旧 CLI sync-only，不等同于本次自动同步链；
- **真实新消息增量**：第二次重跑是幂等（0 新增）；真正新 rows/内容变化后的增量仍需第二轮真实导出；
- **真实 reader 的产品直接自动调度**：本次是 rows bridge，不是客户端端到端自动 reader；`wechat`/`wecom` 能力仍为 `not_implemented`；
- **V2 `.dat`/OCR**：仍需 C 的 52 条私有样本和账户级密钥；本次不涉及；
- 真实 WAL、Web Push 锁屏/离线/多设备、真实 SMTP 限流等仍保持未验收。

## 证据边界

- rows 原文、正文、群名、config 密钥/数据库均未进入本记录或仓库；
- 本记录只保留脱敏计数、状态、错误码和执行信息；
- A 协调验收，B 记录；在进程强停、OS 断网、长时间运行和真实新消息增量补齐前，不更新 `wechat`/`wecom` 能力状态。
