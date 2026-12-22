# 管理员 reader helper（B1/B2）

> 状态：**helper CLI 与 fail-closed 边界已实现并测试；真实 B1/B2 环境验收仍需覃管理员会话、授权账号和群范围。** 这不是产品自动同步已上线，不改变 `wechat`/`wecom=not_implemented`。

## 用途

在覃授权的 Windows 管理员 PowerShell 中执行 B1/B2 本地只读读取；不写产品数据库、不联网、不在日志/返回中输出密钥，密钥只在内存中使用。该 helper 是阶段 2 管理员读取入口，产品侧自动调度接入需后续单独完成。

## 启动命令

在 `backend/` 目录，使用真实后端 Python 环境（需要 Pillow、pypdf、pypdfium2、Node 22+ 等现有依赖）：

```powershell
# 1) 不读取客户端，只检查管理员会话和配置能否加载
.venv\Scripts\python.exe -m app.reader_helper status `
  --source wechat --config C:\authorized\wechat_config.json

# 2) 先列/确认群范围，再显式传 allowed-folder；--rows-out 只在需要本地桥接时提供
.venv\Scripts\python.exe -m app.reader_helper read `
  --source wechat --config C:\authorized\wechat_config.json `
  --allowed-folder 123456789@chatroom `
  --rows-out C:\authorized-private\wechat-rows.json
```

B1：

```powershell
.venv\Scripts\python.exe -m app.reader_helper status `
  --source wecom --config C:\authorized\wecom_config.json

.venv\Scripts\python.exe -m app.reader_helper read `
  --source wecom --config C:\authorized\wecom_config.json `
  --allowed-folder R:123456789 --allowed-folder R:987654321 `
  --rows-out C:\authorized-private\wecom-rows.json
```

## 权限与范围

- 必须在**管理员 PowerShell**运行；普通后端/DSH Python 不静默提权，也不读取客户端进程内存。
- B1 只接受 `R:` 群；B2 只接受 `@chatroom` 群；私聊、其他账号、`O:` 应用拒绝。
- `read` 必须至少显式传一个 `--allowed-folder`；未传返回 `SCOPE_REQUIRED`，不会退化为“读取全部群”。
- 未选群不进入读取结果；空范围不是“全部”。配置中的 `allowed_conversations`/配置校验仍同时生效。
- 不写产品数据库；临时快照在退出时删除；不持久化密钥或解密副本。
- 只允许本机绝对 `--rows-out` 路径；该文件包含来源正文，仅供本机产品桥接，不能发群、提交仓库或交给无授权的人。**不要把 `--rows-out` 内容贴到团队群/报告；报告只用脱敏统计。**

## 配置与输出

- 配置沿用现有 `wechat_config.json` / `wecom_config.json`：B2 需要 `wechat_dir`、`self_wxid`、`lookback_hours` 等；B1 需要 `account_dir`、`expected_self_id`、`expected_corp_id`、`expected_corp_name`、`groups_only=true`、`allowed_conversations` 等。不要包含密钥。
- `status`：返回 `source`、`requires_admin`、`admin`、`ready`，不读取来源、不调用模型。
- `read`：stdout 只返回 `source`、`audit`、`report`（计数、decode/integrity）、`rows_out`、`rows_written`；不返回正文、原始群名或原始账号。`audit` 含 `account_alias_hash`、`scope_count`、`scope_hashes`、`files_read`、`messages_seen`、`errors`、`wal_integrity`；`--rows-out` 才写本机私有 rows 文件。
- **停止/恢复**：在管理员 PowerShell 按 Ctrl+C 停止；临时快照在退出时删除，不写产品库、不留密钥。重新运行同一条 `read` 即为恢复读取；需要进入产品库时由 `rows_bridge` 使用本地私有 rows 文件，勿手工复制原始 messages。
- 失败码：`ADMIN_REQUIRED`、`SCOPE_REQUIRED`、`INVALID_SCOPE`、`INVALID_SOURCE`、`INVALID_CONFIG`、`INVALID_OUTPUT`、`OUTPUT_WRITE_FAILED`、`KEY_UNAVAILABLE`、`READER_FAILED`；失败时不读取未授权范围、不伪造结果。

## 真实验收清单（需覃）

- [ ] 覃提供已授权 Windows 环境和登录账号，打开对应客户端；
- [ ] B1：固定企微账号、已确认 `R:` 群；B2：本人微信账号、已确认 `@chatroom` 群；
- [ ] 管理员 PowerShell 先跑 `status`，再按已确认群范围跑 `read`；
- [ ] 核对 `messages_seen`/`group_count`/`snapshot_integrity`、未选群不出现、无密钥/原始数据库泄露；
- [ ] 运行结果只回传脱敏统计；`rows-out` 留本机授权路径；
- [ ] 增量/暂停/重启/断网重连按现有 `sync_runs` 状态另行验证，不能用本 helper 单次读取代替；
- [ ] 真实 V2 `.dat` 解码/OCR 仍需 C 的私有样本和账户级密钥，helper 不声称支持。

## 当前测试

- `tests/test_reader_helper.py`：管理员/范围/非法来源/状态只读/输出脱敏/rows-out/CLI fail-closed。
- `tests/test_wechat_local.py`、`tests/test_wecom_local.py`：显式 `allowed_folders` 与空范围过滤。
- 后端全量测试通过（最新以实际执行结果为准）。
