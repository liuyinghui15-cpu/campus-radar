# BAYMUSE 剩余验收推进书

本文件给 B、C、覃分别使用。它把真实 reader、V2 OCR、长期运行、Web Push 真机和 SMTP 限流拆成可执行任务。当前 main 为 `4b4a542`（#109/#110/#111/#112/#113/#115 已合入）；`wechat`/`wecom` 继续保持 `not_implemented`。合成测试、接口准备和历史首轮记录不能替代本文件中的真实验收。

## 一、总规则和完成门槛

### 1. 共同安全边界

- 只读取已经明确授权的账号和群范围：B1 仅固定企微账号的 `R:` 群，B2 仅本人微信账号的 `@chatroom` 群；不读取私聊、其他账号或未选择群。
- 真实客户端数据库只读。先停止会改写数据库的操作并创建本机一致性备份；原库不得被 BAYMUSE 写入。
- 密钥只在授权机器的进程内存中使用，不写入 Git、日志、manifest、rows 文件或团队群。
- 原始消息、解密副本、OCR 原图和 rows 文件只留在覃的授权机器。回传只能是脱敏统计、错误枚举、哈希和审计结论。
- 不猜测密码，不扩大授权，不用校园账号反复触发 SMTP 限流。遇到授权或账号不足时记录 `blocked`，不能填造通过。

### 2. 统一证据格式

每一轮由执行人生成一份私密记录，至少包含：

```text
run_id:
code_commit:
operator:
machine_and_client_version:
authorized_account_scope:
authorized_group_scope:
lookback_window:
started_at / finished_at:
reader_status:
messages_seen / sources_written / items_written:
duplicates / content_hash_changes:
restart_or_network_event:
wal_integrity_result:
ocr_result_and_manual_review_count:
push_devices_and_delivery_observation:
smtp_response_class_and_backoff:
error_codes:
artifacts_location: <private, not Git>
known_gaps:
```

A 只有在代码版本、范围、时间窗口、结果数量、错误状态和原库保护证据齐全后，才会更新验收矩阵。任何一项缺失都保持“未验收”。

### 3. 当前不能改变的状态

- 无真实 reader 时，目录、手动同步和自动计划必须 fail-closed；`AUTO_SOURCE_ADAPTER_UNAVAILABLE` 不能被写成成功。
- `wechat`、`wecom` 能力保持 `not_implemented`，直到真实 reader、增量、暂停、重启、断网和范围审计全部有证据。
- V2 OCR 结果必须带“本机识别，需人工核对”；不能用 0 次命中证明“没有图片缓存”。
- 用户确认前不调用模型、不导入、不创建事项。

## 二、B 的推进书：代码、helper、状态和可重复验收

### B-1. 先收口未合入的变更

**目标**：对已合入的 #110/#111 做真实环境复核，补齐 reader 长期、重启、断网和 WAL 证据；不得把合成回归当作真实验收。

1. #110 补齐 B1 `R:` / B2 `@chatroom` 范围格式校验。
2. 空范围和非法范围返回结构化错误；不能退化成全量读取。
3. auto 配置 revision、运行中重复同步和并发冲突保持 409/fail-closed。
4. #111 删除覃机器的完整 Windows 路径，改用脱敏占位符。
5. 补回归：20 MB 单文件、100 MB 文件夹、20,000 条消息、500 文件、内容哈希变化、重复调用、运行中 409、60 秒自动检查。
6. 推新 head，附测试结果和变更边界，等待 A/C 按新 head 复审；B 不自行合并。

**完成判定**：CI 通过；测试能证明账号隔离、群范围在读取阶段生效、确认后 revision 被锁定；文档不含真实路径、密钥或 rows 内容。

### B-2. 完善管理员 helper 的真实执行包

1. 维护 `reader_helper` 的 `status`/`read` 入口和 `--allowed-folder` 显式范围要求。
2. stdout 只输出计数、完整性和结构化错误；原始消息不进 stdout、日志或 Git。
3. 失败必须分类为 `ADMIN_REQUIRED`、`SCOPE_REQUIRED`、`INVALID_SCOPE`、`OUTPUT_WRITE_FAILED`、客户端不可用或读取错误。
4. 对每次读取输出脱敏审计：账号别名、群范围哈希、文件数量、消息数量、错误数量、WAL 校验结果。
5. 提供覃可复制的 PowerShell 命令和停止/恢复说明；不把管理员检查写成已获得校方审批。

### B-3. 长期、重启、断网和 WAL 验收支持

由覃执行真实操作，B 负责代码观察点、命令、日志字段和结果解释：

- **60 秒自动检查**：确认每轮开始/结束、来源数、重复数、失败数，不产生无 reader 的伪失败任务。
- **增量**：加入新消息或新导出文件，确认新增来源和事项；同 `external_id` 内容哈希变化只更新原来源并触发重提取。
- **暂停**：确认停止请求在安全边界生效，已完成结果保留。
- **重启**：中断任务后服务重启，必须显示 `SYNC_INTERRUPTED`/`recovering`，已完成结果不重复入库。
- **断网重连**：记录断网时间、失败状态、恢复后的明确重试结果；不得把失败伪装为空数据。
- **真实 WAL**：只合并已提交帧，记录 DB/WAL 快照哈希、帧/校验结果、`PRAGMA integrity_check` 和来源差异；原库不变，临时副本清理。

### B-4. V2 OCR 实现配合

1. 在没有真实样本时继续维护合成 V2 头、AES-128-ECB 明文段/XOR 段的离线回环测试。
2. 核对数字文件名、XML md5 和消息附件引用；缺失或歧义必须 fail-closed。
3. 接收 C 的脱敏 manifest 和授权样本，不把账户级密钥写入配置、测试 fixture 或提交。
4. 输出 `success`、`key_unavailable`、`mapping_missing`、`decode_failed`、`ocr_failed` 等明确状态，并附人工核对提示。

### B-5. Web Push 与 SMTP

- Web Push：配合 A 检查 API 状态、订阅撤销、失效订阅和 delivery 状态；不把浏览器受控 fixture 写成真机通过。
- SMTP：维护退避、失败和 `delivery_status=unknown` 语义；使用独立测试邮箱验证限流响应和退避，不触发校园账号风控。

**B 的交付物**：新 head、测试输出、helper 命令、脱敏错误/计数报告、已知缺口列表。原始 rows、数据库、密钥不回传。

## 三、C 的推进书：V2 样本、解码/OCR复核和证据审查

这里的 C 指负责样本和技术复核的角色，不等同于覃的管理员执行角色。

### C-1. 交付 V2 样本清单

1. 通过私密渠道交接 52 条授权样本的脱敏 manifest，不发送原图、解密副本或账户级密钥到 Git/团队群。
2. 每条只记录 `sample_id`、`source_hash`、`account_alias`、`conversation_hash`、`filename_kind`、`authorized_at`。
3. 明确哪些样本允许 OCR、哪些只允许解码验证；注明撤回或过期样本。
4. 确认账户级密钥交接方式、使用机器和销毁时间；密钥不进入 A 的工作区。

### C-2. 复核 V2 解码和 OCR

按以下顺序复核并出具脱敏结论：

1. 合成样本解码回环和错误枚举。
2. 数字文件名 → XML md5 → 消息附件引用的唯一映射。
3. 授权真实样本的图片完整性和 OCR 输出。
4. 每个结果标注“本机识别，需人工核对”。
5. 统计成功、密钥不可用、映射缺失、解码失败和 OCR 失败，不把失败归因成“没有缓存”。

### C-3. 复核长期 reader 证据

- 检查 B 的代码版本、范围边界、错误状态和测试结果。
- 检查覃的脱敏报告是否包含重启、断网、WAL 完整性、重复数和内容哈希变化。
- 发现范围扩大、原库被写、密钥落盘或证据不足时，标记 `CHANGES_REQUESTED`/`未验收`，不能给 ready 结论。
- 对 #110/#111 只按当前 head 复审；不把旧 head 的 review 当作当前确认。

**C 的交付物**：脱敏 manifest、V2 解码/OCR复核表、证据缺口清单和按新 head 的 review。真实样本和密钥留在私密授权环境。

## 四、覃的推进书：管理员环境中的实际执行

覃是实际管理员环境提供者和真实 reader 操作员。覃不负责修改产品代码，也不把原始 rows 文件上传到仓库。

### 覃-1. 执行前准备

1. 使用已确认的 Windows 账号和管理员 PowerShell。
2. B1 只允许固定企微账号的 `R:` 群；B2 只允许本人微信账号的 `@chatroom` 群，排除私聊和其他账号。
3. 记录客户端版本、执行机器脱敏标识、代码 commit、回看时间和授权范围。
4. 停止可能改写客户端数据库的操作，制作本机一致性备份；原库只读。
5. 运行 B 提供的 helper，显式传入 `--allowed-folder`；空范围或非法范围立即停止。

### 覃-2. 真实 reader 和长期场景

按每轮独立 `run_id` 执行：

1. 首轮读取：记录状态、来源数、消息数、跳过数、失败数和范围审计。
2. 增量：新增一条获授权内容或新的导出文件，观察新增来源、去重和内容哈希变化。
3. 暂停：请求暂停，确认安全边界退出且已完成结果保留。
4. 重启：在任务运行中停止服务并重新启动，确认恢复状态和无重复入库。
5. 断网：在可控窗口断开网络，记录失败状态；恢复网络后执行明确重试并记录结果。
6. WAL：记录是否存在 WAL、只合并已提交帧、校验结果和来源差异；不上传 WAL 或解密副本。
7. 每轮结束清理临时解密副本，并确认密钥、原始消息和 rows 文件没有进入日志/Git。

### 覃-3. V2 OCR 实际样本

1. 仅使用 C manifest 中明确授权的样本和账户级密钥。
2. 在本机运行解码/OCR，不复制样本到 A/B 工作区。
3. 返回脱敏统计：样本 ID 哈希、成功/失败枚举、人工核对数量、映射缺失数量。
4. 发现密钥不可用、样本超授权范围或客户端状态异常时停止并报告，不猜密码、不扩大读取范围。

### 覃-4. 回传格式

回传团队群的内容只包括：

```text
run_id / code_commit / 客户端版本:
授权范围哈希:
开始与结束时间:
状态与错误码:
消息/来源/事项计数:
重复与 content_hash 变化:
重启/断网结果:
WAL integrity 结果:
OCR 枚举与人工核对数量:
原库未修改、临时副本已清理、密钥未落盘: yes/no
仍需复核的事项:
```

## 五、A 的协调闸门和推进顺序

A 不替代三人的真实环境权限，负责把结果串成可复审证据：

1. 等 B 推出可复审 helper/代码 head，并确认 CI 通过。
2. 等 C 提供授权 manifest 和复核口径。
3. 由覃在授权机器先做短窗口 reader smoke test，再做增量、暂停、重启、断网和 WAL。
4. B/C 对每轮脱敏报告复核；缺任一证据就回到“未验收”。
5. V2 OCR 先合成回环，再做真实样本；OCR 文本始终带人工核对提示。
6. Web Push 真机和 SMTP 限流单独验收，不能用 reader 结果替代。
7. 只有所有必要证据齐全，A 才更新 README、能力状态和长期矩阵；此前保持 `not_implemented`/`未验收`。

## 六、当前阻塞和下一步

- #110：已按当前 head `011332d` 合入 main，merge commit 为 `90a4f068`。
- #111：已由 merge `8707c8d` 合入 main；覃本机路径已脱敏。#112 随后以 merge `2ef152e` 合入并补齐 reader helper audit 脱敏，当前 main 已继续前进到 `4b4a542`。
- 真实 reader：等待覃管理员 PowerShell、授权账号和确认群范围。
- V2 OCR：109 条授权样本已完成 mapped 解码和 OCR 运行；覃已完成 18 条人工决策并归档，文本继续保持 `needs_review`。当前仍缺 44 条 WXGF/WXAM 解码，52 条未确认群样本只作诊断记录。
- Web Push 真机：A 已完成 HTTPS 浏览器、锁屏、第二设备、离线恢复和 404/410 失效订阅实测；保留 `submitted`/`delivery_status=unknown` 语义，不把它写成已读。后续不重复此项，除非出现回归。
- SMTP 限流：等待独立测试邮箱和安全的服务端限流环境；不触发校园账号风控。

在这些阻塞解除前，任何人都不得把接口准备、合成测试或一次成功读取写成完整产品验收。
