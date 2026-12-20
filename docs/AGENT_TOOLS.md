# BAYMUSE Agent 本地工具

这些工具是 owner 保护的本机 HTTP 包装层，复用现有群聊文件配置、群目录、群范围、同步和事项提取逻辑。它们面向已经登录 BAYMUSE 本机个人空间的 Agent。当前来源是用户明确选择的规范化 JSON 文件或文件夹，不是微信客户端实时连接。

## 调用顺序

首次使用时，Agent 可以引导用户说“帮我配置微信群聊”，然后按以下顺序调用。

1. `GET /api/agent/wechat/status`
2. 如果 `configured=false`，让用户选择获授权的 JSON 文件或文件夹。
3. `PUT /api/agent/wechat/config`
4. `POST /api/agent/wechat/catalog`
5. 展示 `groups_detail`、`messages_seen`、`messages_in_window`、`messages_outside_window`、`messages_without_time` 和 `files_seen`。
6. `PUT /api/agent/wechat/groups`，正文为 `{ "selected_ids": [...], "revision": <当前版本> }`。
7. 保存群范围会原子校验并提升配置 revision；使用响应中的新 revision 展示选择结果并等待明确确认。
8. 只有收到确认后调用 `POST /api/agent/wechat/sync`，正文为 `{ "confirmed": true, "revision": <群范围保存后的版本> }`。
9. 轮询 `GET /api/agent/wechat/sync-status`，报告 `sources_seen`、`items_written`、失败错误和待人工核对状态。

## 配置示例

```json
{
  "config": {
    "import_path": "C:/Users/example/Documents/wechat-exports",
    "account_alias": "my-authorized-account",
    "lookback_hours": 72
  },
  "automatic": true,
  "interval_seconds": 60,
  "revision": 0,
  "consent": true
}
```

`import_path` 可以是单个 `.json` 文件或文件夹。文件夹只扫描顶层 `.json` 文件，按文件名排序。单文件最大 20 MB，文件夹最多 500 个 JSON、100 MB 总大小和 20000 条消息。文件读取期间发生变化、权限不足、JSON 无效、群会话格式错误或时间范围不合法时，工具返回结构化错误，上一轮已入库数据继续保留。

## 安全和幂等

- 每个工具都要求本机 owner 会话和本机来源请求。
- `catalog` 只读文件并写群目录，不调用模型、不写来源、不启动同步。
- `sync` 没有 `confirmed=true` 时返回 `CONFIRMATION_REQUIRED`。
- 群范围保存必须提交当前 revision，成功后 revision 增加 1；旧 revision 返回 `GROUPS_CHANGED`，旧版本不会启动同步。
- 配置 revision 变化返回 `LOCAL_SOURCE_CHANGED`。
- 运行中重复同步沿用现有单任务冲突保护。
- 重复文件和重复消息沿用稳定 `external_id`、来源唯一键和内容哈希，不产生重复来源或事项。
- 服务重启沿用已保存配置，正在运行的任务按现有 `SYNC_INTERRUPTED` 语义恢复。

模型处理范围仍受用户选择的群聊和既有模型授权说明约束。Agent 不应读取未明确授权的路径、私聊、客户端数据库、解密副本或密钥。
