# 后端部署与运行说明（B）

本文件只描述**本机单进程**部署：默认 `127.0.0.1:8000`，单用户，不做公网多用户认证。
真实邮箱、模型与发送尚未验收，任何“已连通”结论都要先按本文最后一节单独核对。

## 1. 环境

- Python 3.11+
- Windows PowerShell 或任意 shell
- 依赖：`backend/requirements.txt`、`backend/requirements-dev.txt`

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

## 2. 配置

复制 `.env.example` 为 `.env`（仅本机，不提交）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `CAMPUS_RADAR_MODE` | `real` | `fixture` 只读合成数据，不连邮箱 |
| `CAMPUS_RADAR_DB` | `data/real.db` / `data/fixture.db` | 两种模式必须分开 |
| `CAMPUS_RADAR_DEMO_NOW` | `2026-12-01T00:00:00+08:00` | 仅 fixture 的演示参照时钟 |
| `MAIL_ADDRESS` / `MAIL_PASSWORD` | 空 | 专用密码只留本机 |
| `MAIL_LOOKBACK_DAYS` / `MAIL_MAX_MESSAGES` | 空 | 缺任一项拒绝批量同步 |
| `CAMPUS_RADAR_DISPATCH_SECONDS` | `0` | 站内提醒派发周期；0 关闭 |
| `CAMPUS_RADAR_SYNC_SECONDS` | `0` | 周期只读同步间隔；0 关闭。fixture、缺凭据或缺范围时自动跳过 |
| `CAMPUS_RADAR_ASSISTANT` | `off` | assistant 总开关；`on` 时若 `app.assistant` 不可用则接口 503、能力 `unavailable` |
| `SMTP_HOST` / `SMTP_PORT` | 空 / `465` | 提醒邮件服务器，隐式 TLS，强制证书与主机名校验 |
| `SMTP_USER` / `SMTP_PASSWORD` | 空 | SMTP 账号与专用密码，只留本机 |
| `SMTP_FROM` / `SMTP_TO` | 空 | 发件人与**授权测试收件人**；缺任一项则邮件提醒保持 `pending` |

提醒与 assistant 的开关默认都是关闭；**没有配置发送器或真实模型时不会假装可用**。
`CAMPUS_RADAR_ASSISTANT=on` 只表示接口开放，规则基线不等于模型效果。

## 3. 启动

```powershell
# 演示（无需凭据）
$env:CAMPUS_RADAR_MODE = 'fixture'
Remove-Item Env:CAMPUS_RADAR_DB -ErrorAction SilentlyContinue
python -m app.fixtures --reset
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 真实只读
$env:CAMPUS_RADAR_MODE = 'real'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

健康检查：`GET /api/healthz`；能力：`GET /api/capabilities`。

## 4. 后台常驻

Windows 用计划任务或 `nssm`/`pm2` 均可，关键是：

- 工作目录设为 `backend/`
- 启动命令 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- 只用**一个**进程；SQLite 与内存中的同步/派发状态都假设单进程
- 若开启 `CAMPUS_RADAR_DISPATCH_SECONDS`，重启后 `processing` 提醒会自动回到 `pending` 再补投
- 若开启 `CAMPUS_RADAR_SYNC_SECONDS`，后台按间隔触发一次只读同步；已有任务运行时该 tick 直接跳过
- 两个循环都在进程内，进程退出即停止；没有外部队列，也不需要额外守护进程

```powershell
# 计划任务示例（管理员）
schtasks /Create /TN "CampusRadar" /SC ONLOGON /TR "C:\path\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000" /RL LIMITED
```

（示例仅说明形态，未在目标机器验证。）

## 5. 数据库与迁移

- 首次升级会生成同目录备份：`.pre-items-v02.bak`、`.pre-personal-time-v02.bak`、`.pre-reminders-v03.bak`
- **备份已存在但升级未完成时，服务拒绝继续**，需人工检查
- 回滚：停服务 → 用备份覆盖原 DB → 保留备份副本 → 确认 `database_mode` 与当前模式一致
- 不要在运行中直接复制 `-wal`/`-shm`；需要热备时用 `sqlite3 .backup`

## 6. CI

`.github/workflows/backend.yml`（独立 PR）在 `backend/**` 变更时跑 `pytest -q` 与 `compileall`，Python 3.11。前端 CI 在 `frontend.yml`，互不改动。

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q
```

## 7. 部署后仍需单独验收

以下项目**不能**用合成测试代替，必须逐项记录：

1. 真实邮箱：TLS 证书与主机名校验、只读抓取、同步范围
2. 真实模型：提取/助理调用的实际输出与失败行为
3. 邮件发送：授权测试收件人实发、失败重试、是否重复
4. Web Push：HTTPS 下的订阅、发送、撤销
5. 长时间运行：派发循环、进程重启后的恢复

未完成的项在交接与 PR 中保持“未验证”，不要写成已通过。

## 8. SMTP 实发验证（授权测试收件人）

**前提**：校园邮箱已开启 SMTP，使用**客户端专用密码**；`SMTP_TO` 必须是自己的测试邮箱，**不要填真实学生地址**。
凭据只写在 `backend/.env`（已被忽略），不要提交，也不要贴到聊天/PR 里。

```ini
SMTP_HOST=smtp.exmail.qq.com
SMTP_PORT=465
SMTP_USER=your-account@example.edu.cn
SMTP_PASSWORD=客户端专用密码
SMTP_FROM=your-account@example.edu.cn
SMTP_TO=your-test-inbox@example.com
```

### 8.1 启动隔离实例

```powershell
cd backend
$env:CAMPUS_RADAR_MODE='fixture'
Remove-Item Env:CAMPUS_RADAR_DB -ErrorAction SilentlyContinue
python -m app.fixtures --db data/smtp-verify.db
$env:CAMPUS_RADAR_DB='data/smtp-verify.db'
$env:CAMPUS_RADAR_DISPATCH_SECONDS='15'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8790
```

启动日志应包含：

```text
[campus-radar] reminder dispatch every 15s channels=email,in_app
```

若 `channels` 里没有 `email`，说明 `SMTP_*` 没配全，邮件提醒会一直保持 `pending`。

### 8.2 触发一封提醒邮件

另开窗口：

```powershell
$body = '{"item_id":"item_legacy_fixture-event-001","item_revision":1,"channel":"email","due_at":"2026-12-01T00:00:00+08:00"}'
Invoke-RestMethod 'http://127.0.0.1:8790/api/reminders' -Method Post `
  -ContentType 'application/json; charset=utf-8' `
  -Body ([Text.Encoding]::UTF8.GetBytes($body))
Start-Sleep -Seconds 20
Invoke-RestMethod 'http://127.0.0.1:8790/api/reminders'
```

`due_at` 必须早于当前时间；未来时间的提醒不会被派发（这是 `claim_due` 的 `due_ts <= now` 约束）。

### 8.3 判定标准

成功：

- 收件箱收到主题为 **「事项提醒」** 的邮件
- 记录为 `status=submitted`、`delivery_status=unknown`、`attempts=1`
- `unknown` 是**正确**结果：SMTP 接受投递不等于收件人已读

失败（例如密码错误）：

- `status=pending`、`attempts=1`、`next_attempt_at` 非空
- `last_error` 形如 `MailSendError: SMTP delivery failed (SMTPAuthenticationError)`
- 不应出现密码或服务器原文

### 8.4 记录方式

在交接记录中写明：是否收到、`status`、`delivery_status`、`last_error` 的异常类型，以及是否重复发送。
**未实际执行时保持“未验证”**，不要用 fixture 或模拟 SMTP 的结果替代。
