# Helper rows → 现有 auto 同步/提取链（B 工具）

> 用于把 `app.reader_helper` 在覃本机生成的真实 rows 文件接到 `wechat-auto`/`wecom-auto` 的现有 worker、`sync_runs`、群范围和提取链。**rows 文件留在本机授权路径，包含原始消息正文；不要把 rows 文件、正文或群名发到群/仓库。** 本工具 stdout 只输出计数、状态和错误码。

## 前置

- 覃已用管理员 PowerShell 运行 `app.reader_helper read ... --rows-out <rows.json>`；
- 准备 B1/B2 的现有 config JSON（B2 `wechat_config.json` / B1 `wecom_config.json`，里面没有密钥；helper 只取配置字段）；
- 进程有真实模式后端依赖和模型配置（如需真实提取；没有模型会如实记录提取失败，不会伪造 items）；
- rows 文件、config 和产品 DB 都在覃本机授权环境。

## 命令

### 单轮导入（已有 auto 配置时可省略 `--config`）

```powershell
cd backend
.venv\Scripts\python.exe -m app.rows_bridge run `
  --source wechat --db C:\path\to\real.db `
  --rows C:\authorized-private\wechat-rows.json `
  --config C:\authorized\wechat_config.json `
  --allowed-folder 123456789@chatroom
```

`run` 注册 rows reader 后走现有 `start_sync`/auto worker：来源入库、`external_id` 去重、内容哈希更新、待提取来源提取、`sync_runs` 记录。**不读取客户端、不申请/输出密钥、不打印正文。**

等待/超时：

- `--timeout 0`（默认）等待同步完成，不因固定 60 秒把长提取误报成 `SYNC_FAILED`；
- `--timeout N` 在 N 秒后返回结构化 `status=timed_out`、`job_id`、`run_status`、`timeout_seconds`，并请求 `stop_auto_sync`；不再抛 `rows bridge sync did not finish` 或留下未说明的 running；
- 重复调用遇到运行中任务时返回 `status=running`、`error.code=SYNC_RUNNING` 和活动 `job_id`，不是实际失败；
- 进程退出后若数据库仍遗留 running，先确认没有活跃进程，再执行：
  ```powershell
  .venv\Scripts\python.exe -m app.rows_bridge recover --source wechat --db C:\path\to\real.db
  ```
  它把孤立 running 标为 `failed/SYNC_INTERRUPTED`，之后可重新 `run`；不要在仍有活进程时执行。
- `recover --source wechat|wecom` 只恢复该来源对应的 `wechat-auto`/`wecom-auto` 任务，不会标记邮箱、网站或另一种 reader 的运行任务。`run` 返回 `failed` 或 `timed_out` 时命令以非零退出码结束，便于脚本区分未完成任务。
- 超时后若仍 running，等待安全退出或使用 `recover` 后再重跑，不能并发；产品库运行前先用私有副本验证，避免长提取期间重复提交。

范围/config 边界：

- B1 只接受 `R:` 群，B2 只接受 `@chatroom` 群；空范围返回 `SCOPE_REQUIRED`，空字符串/重复/非法格式返回 `INVALID_SCOPE`；`load_rows`/`run`/`acceptance` 均校验。
- 已存在 auto source config 时，相同配置不会改写；配置变化必须传当前 `--revision`，否则返回 `AUTO_SOURCE_CHANGED`；运行中改配置返回 `SYNC_RUNNING`。
- 示例（配置变更时）：
  ```powershell
  .venv\Scripts\python.exe -m app.rows_bridge run ... --config ... --revision 1
  ```

B1 示例：

```powershell
.venv\Scripts\python.exe -m app.rows_bridge run `
  --source wecom --db C:\path\to\real.db `
  --rows C:\authorized-private\wecom-rows.json `
  --config C:\authorized\wecom_config.json `
  --allowed-folder R:123456789
```

### 增量

覃先重新运行 helper 得到新 rows 文件，再执行同一条 `run` 命令（替换 `--rows`）。现有 auto worker 以稳定 `external_id` 去重，正文变化会走内容哈希更新并进入原有重提取流程；输出 `sources_seen`/`source_count` 和错误码（不含正文）。

### 自动验收序列

```powershell
.venv\Scripts\python.exe -m app.rows_bridge acceptance `
  --source wechat `
  --rows C:\authorized-private\wechat-rows-first.json `
  --next-rows C:\authorized-private\wechat-rows-second.json `
  --config C:\authorized\wechat_config.json `
  --allowed-folder 123456789@chatroom
```

`acceptance` 用隔离临时 DB 和同一 worker 依次执行并输出脱敏 JSON：

1. initial：首轮 rows；
2. incremental：第二轮 rows（可含新消息/内容变化）；
3. pause：慢 reader + `stop_auto_sync`，检查 `SYNC_CANCELLED`、自动计划关闭、已完成结果保留；
4. restart_recovery：通过现有 `recover_interrupted_runs` 检查 `SYNC_INTERRUPTED`；
5. offline：reader 返回 `CLIENT_NOT_RUNNING`，检查已有来源不删除；
6. offline_retry：reader 恢复后显式重试成功。

说明：
- 本命令验证的是**数据库/worker 层的恢复语义**；真正进程级重启、OS 级断网和客户端不可用仍需覃环境按同样顺序复核，不能把临时 DB 的 acceptance 当作真实长期验收。
- `acceptance` 会使用当前配置的真实 extractor；没有模型配置时提取失败会如实出现在报告，不会用合成结果冒充。
- 真实 rows 文件只留在本机；报告不含正文、群名、密钥或数据库。

## 边界

- 本工具不替代管理员 helper；helper 负责管理员读取，bridge 负责 rows 入库/提取。
- 真实 B1/B2 增量、暂停、重启、断网证据仍需覃在管理员环境运行后回传脱敏统计。
- V2 `.dat` 解码/OCR 不在此工具；`wechat`/`wecom` 能力直到完整验收闭环前仍保持 `not_implemented`。
