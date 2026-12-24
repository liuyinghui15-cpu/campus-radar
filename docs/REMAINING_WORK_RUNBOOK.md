# BAYMUSE 剩余验收推进书

本文件给 B、C、覃分别使用。当前 main 为 `c06d7ad`，#118 已合入；#116/#120/#121 开放，#114 为非合规 Draft、不合并。`wechat`/`wecom` 继续保持 `not_implemented`。以下任务按当前状态更新；历史首轮、合成测试和旧版本报告不替代当前代码真实验收。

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

### B-1. 当前 PR 与代码工作

1. #121 A 已推修订 head `b511b8a`：`recover --source` 只标记对应 auto connection；`timed_out` 以非零 CLI 退出；跨连接恢复隔离和 CLI 回归已通过。C 请按该 head 复审，A 再按流程处理。
2. #120 A 已把文档同步到 main `c06d7ad`，并将 B2 137 条 helper 首轮记录标明为 `2cc6e7a` 证据；不要把旧 V2 `65/44` 计数写成 #118 解码器的当前结果。
3. 已完成的 #110/#111 范围保护、容量边界和路径脱敏不重复实现；新代码/文档改动仍须通过 CI、精确 head 复审和凭据扫描。

### B-2. 管理员 helper 当前状态与后续

helper 的 fail-closed、显式群范围、脱敏 stdout 和审计字段已在 main。覃报告的首轮 137 条读取（两群、三库 WAL integrity ok、OCR=0）记录在 #120 Draft，待文档修订和复审。产品配置文件的旧路径须由覃只在本机更新，不提交真实路径或配置。

### B-3. 长期、重启、断网和 WAL 验收支持

由覃执行真实操作，B 负责代码观察点、命令、日志字段和结果解释：

- **60 秒自动检查**：确认每轮开始/结束、来源数、重复数、失败数，不产生无 reader 的伪失败任务。
- **增量**：加入新消息或新导出文件，确认新增来源和事项；同 `external_id` 内容哈希变化只更新原来源并触发重提取。
- **暂停**：确认停止请求在安全边界生效，已完成结果保留。
- **重启**：中断任务后服务重启，必须显示 `SYNC_INTERRUPTED`/`recovering`，已完成结果不重复入库。
- **断网重连**：记录断网时间、失败状态、恢复后的明确重试结果；不得把失败伪装为空数据。
- **真实 WAL**：只合并已提交帧，记录 DB/WAL 快照哈希、帧/校验结果、`PRAGMA integrity_check` 和来源差异；原库不变，临时副本清理。

### B-4. V2 OCR 实现配合

1. C 已在 main `c06d7ad` 对 109 条 mapped 样本报告 109 decoded、0 unsupported、0 corrupt，checker `ok=true`；44 条 HEVC 均为 RGB，5 条 alpha 样本与先前第二 VPS 主画面逐字节一致。此为 C 回传的解码证据。
2. C 的非管理员 OCR 为 `failed=109`，不作为 OCR 验收。覃需在授权管理员环境重新运行并回传脱敏 OCR 统计和错误状态。
3. C 复核覃的管理员报告；旧 `2cc6e7a` 的 18 条人工 OCR 决策不得自动套用到新输出。

### B-5. Web Push 与 SMTP

- Web Push：配合 A 检查 API 状态、订阅撤销、失效订阅和 delivery 状态；不把浏览器受控 fixture 写成真机通过。
- SMTP：维护退避、失败和 `delivery_status=unknown` 语义；使用独立测试邮箱验证限流响应和退避，不触发校园账号风控。

**B 的交付物**：新 head、测试输出、helper 命令、脱敏错误/计数报告、已知缺口列表。原始 rows、数据库、密钥不回传。

## 三、C 的推进书：V2 样本、解码/OCR复核和证据审查

这里的 C 指负责样本和技术复核的角色，不等同于覃的管理员执行角色。

### C-1. 当前 V2 授权证据

旧 52 条样本来自未确认群范围，只能保留为非合规诊断。当前可用的是覃授权两群的 109 条 manifest 与私密账户级密钥，均不进入 A/B 工作区、Git 或群聊。C 不需要把样本或密钥重新交接给 A。

### C-2. 复核 V2 解码和 OCR

按以下顺序复核并出具脱敏结论：

1. 按 main `c06d7ad` 复核覃重跑的 109 条报告，重点检查 R-V2-037/057/072/078/084 主画面，不只看 `decode_status`。
2. 复核数字名映射、44 条 WXGF/WXAM 解码/失败枚举和新 OCR 统计。
3. OCR 仍标“本机识别，需人工核对”；新文本需重新人工判断，旧 18 条结果不覆盖新报告。

### C-3. 复核长期 reader 证据

- 检查 B 的代码版本、范围边界、错误状态和测试结果。
- 检查覃的脱敏报告是否包含重启、断网、WAL 完整性、重复数和内容哈希变化。
- 发现范围扩大、原库被写、密钥落盘或证据不足时，标记 `CHANGES_REQUESTED`/`未验收`，不能给 ready 结论。
- 对 #121 和其他 PR 只按当前 head 复审；不把旧 head 的 review 当作当前确认。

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

- #116：A 已推修订 head `b96e12c`；本机 check/build/受控回归通过，等待 GitHub frontend CI 完成和 B 按新 head 复审。
- #120：B2 helper 137 条首轮报告是 main `2cc6e7a` 的真实记录；已要求当前 PR 同步 `c06d7ad` 并将 V2 旧报告和新 #118 代码分开记录。
- #121：A 已推 `b511b8a`，源隔离 recover、超时非零退出和回归已完成；C 按当前 head 复审后再处理。
- 真实 reader：helper 首轮有 137 条报告；覃仍需只在本机更新指向旧路径的产品配置，并执行增量、暂停、重启、断网、长测和 WAL 数据差异验收。
- V2 OCR：C 已在 `c06d7ad` 报告 109/109 decoded、44 条 HEVC RGB、5 条 alpha 输出逐字节一致；C 非管理员 OCR failed=109，不是正式 OCR。覃需管理员重跑 OCR，新输出由 C 复核并重新人工确认。旧 `2cc6e7a` 的 OCR 决策不沿用；52 条未确认群样本仍只作诊断。
- Web Push 真机：A 已回传 HTTPS/锁屏、第二设备、离线恢复和 404/410 失效订阅通过；保留 `submitted`/`delivery_status=unknown`，不重复验收已通过场景，除非出现回归。
- Muse：真实模型质量与 241 条独立真值基线尚未评估，不在独立真值完成前报准确率。
- SMTP 限流、网站来源泛化和完整新用户部署体验仍待验证；部署流程见 `docs/FRESH_DEPLOYMENT_CHECKLIST.md`。不触发校园账号风控。

在这些阻塞解除前，任何人都不得把接口准备、合成测试或一次成功读取写成完整产品验收。
