# BAYMUSE 全新部署与新用户体验清单

本清单用于在旧本机实例删除后，从当前 main 重新部署并以新用户身份体验。它不包含任何真实账号、密钥、数据库或原始消息。

## 部署前

1. 确认源码 checkout 在当前 main，记录 `git rev-parse HEAD`；当前基线为 `90a4f068`。
2. 确认旧部署目录已删除；不要复制旧 `local.env`、数据库、`wechat_config.json` 或备份到新实例。
3. 创建新的本地部署目录和新的空数据目录。
4. 只在本机忽略文件中填写本人授权的邮箱、模型和 SMTP 配置；不把配置加入 Git。

## 启动和首次体验

```powershell
cd C:\path\to\campus-radar\backend
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8790
```

浏览器打开 `http://127.0.0.1:8790/`，然后按以下顺序：

1. 创建本机个人空间并登录。
2. 打开「设置 → 账户与连接」，确认邮箱、模型和来源能力状态。
3. 先查看「今日」「来信」「日程」「助理」的空状态、失败状态和权限提示。
4. 首次配置微信群聊时对 Agent 说“帮我配置微信群聊”。只选择明确授权的规范化 JSON 文件或文件夹。
5. 核对群目录、时间范围、消息数和文件范围；用户确认前不应调用模型或开始同步。
6. 选择群聊并确认后同步，检查去重、原文引文、失败消息和人工核对提示。
7. 重新打开页面，确认状态和来源配置在服务重启后恢复。

## 受控回归

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
pnpm check
pnpm test:contracts
pnpm test:controlled
```

这些检查使用合成或隔离数据，不能替代真实微信/企微客户端、V2 OCR、长时间同步、锁屏推送或 SMTP 限流验收。

## 体验记录模板

```text
code_commit:
deployment_directory:
data_directory:
account_created_at:
capabilities_snapshot:
first_login_result:
agent_group_flow_result:
manual_sync_result:
restart_recovery_result:
failure_messages_checked:
sources/items_created:
known_unverified_items:
```

真实账号配置、数据库、原始消息、rows 文件和解密副本只保存在本机授权目录，不进入截图、日志、仓库或团队群。
