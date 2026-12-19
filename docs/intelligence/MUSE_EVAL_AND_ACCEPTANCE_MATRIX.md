# 补齐验收矩阵与 Muse 推荐/评估规格（C 提案）

> 状态：**C 提案，待 A/B 复审**。本文件只规定 C 侧核验口径与 Muse 评估方案，不改生产代码、不调用模型、不开启 `CAMPUS_RADAR_ASSISTANT`。当前 `wechat`/`wecom` 能力仍为 `not_implemented`；文中所有「完成」均指合成测试层面，真实环境验收按各自边界保留。

对应 2026-12-18 团队补齐清单四项：C 负责 1/2/4 的核验与 3 的推荐/评估主导。本文件给 A/B 一个统一的验收口径，避免逐 PR 重复讨论。

## 一、验收矩阵（C 核验视角）

### 1. 微信/企微自动同步（B 主导，C 核验）

| 验收项 | C 核验方法 | 通过标准 | 当前状态 |
| --- | --- | --- | --- |
| 来源契约 | 抽样核对 `sources` 表与 reader 返回 | `source_type=wechat/wecom`、`account=wechat-local/wecom-local`、稳定 `external_id`、`channel_label`、占位/OCR 标注与 `docs/data_contract_v0.2.md` 一致 | 合成通过（#102）；真实 reader 未接入 |
| 群范围 | 检查 `allowed_folders` 传入与 reader 审计 | 未选群消息数=0；私聊/非 `R:` 群在适配器层拒绝；空列表=不读取 | 合成通过；真实待验 |
| 状态语义 | 按 #101 枚举逐一注入非法/合法状态 | `adapter_unavailable`/`needs_admin`/`paused`/`syncing`/`connected`/`error`/`recovering` 与页面一致；无 reader 不报 `needs_admin` | 合成通过（#102/#103） |
| 重启恢复 | 强停进程→重启→重试 | 中断运行标 `SYNC_INTERRUPTED`；`run_floor` 防旧成功；不重复写事项 | 合成通过（#104 HTTP 联调） |
| 提取结果 | 抽样来源→items 核对 | `pending` 才提取；失败不伪造；引文逐字 `bad_quotes=0` | 待真实 reader |
| 能力键 | `GET /api/capabilities` | `wechat`/`wecom` 保持 `not_implemented` 直到全部验收 | 保持中 |

### 2. 来源与内容识别（B 主导，C 核验）

| 验收项 | C 核验方法 | 通过标准 | 当前状态 |
| --- | --- | --- | --- |
| XLSX 读取 | 单元/HTTP 测试 + 抽样真实附件 | shared/inline/数值/公式缓存值；负索引拒绝；日期按序列号输出；6 状态与整封预算 | 已合入 main（#100）；真实样本抽查属 A 记录 |
| V2 `.dat` 解码 | `v2-accept` + C 私有 52 条清单 | `decode_status` 全枚举如实；无密钥= `key_unavailable`，不猜测 | 未实现；等账户级密钥授权 |
| 数字文件名映射 | 同上 | 无映射标 `cache_mapping_missing`，不按顺序猜 | 未实现 |
| 旧格式边界 | 边界测试 | 旧版 DOC/XLSM/压缩包/加密文件明确不支持或读取失败 | 完成（合成） |
| OCR 标注 | 抽样核对 coverage | 「本机识别，需人工核对」标记保留；needs_review 不降级 | 合成通过 |

### 3. Muse 推荐/评估（C 主导）

见下文二、三节。验收以评估报告为准，不提前宣称质量。

### 4. 长期运行与提醒（B/A 主导，C 核验语义）

| 验收项 | C 核验方法 | 通过标准 | 当前状态 |
| --- | --- | --- | --- |
| 长时间同步 | 真实环境日志 + `sync_runs` 抽查 | 无 Traceback/ERROR；失败轮次有脱敏错误码 | B1/B2 24h sync-only 完成（12-18，各 24 轮）；提取长测未做 |
| 断网/客户端不可用 | 真实断网 + 状态核对 | 脱敏错误码、不删已有来源、恢复后可重试 | 未验收 |
| 真实 WAL | C 只读比对 base-only vs WAL 快照 | 证明真实帧改变数据（而非同数据） | 未验收 |
| Web Push | 真机记录核对 | 锁屏/离线/多设备/失效订阅逐项 | 未验收 |
| SMTP 语义 | 通知记录核对 | `submitted/unknown` ≠ delivered；用户确认收到单独记录（12-18 口径：8 in_app delivered、2 email 用户确认） | 记录完成；真实限流未验收 |
| 变更/版本 | 测试 + API 抽查 | revision 乐观锁；变更候选不自动应用 | 完成（合成） |

## 二、Muse 可选 LLM 推荐规格（C 提案，待 B 接口）

现有契约不变：`recommend_items` 始终规则基线；LLM 只在规则判定唯一候选后用于问答作答。本节是**可选增强**的接口预期，供 B 预留：

- 输入：候选事项集（仅含候选限定内的 items）、用户查询、时间窗。
- 输出：排序结果 + 每条 `{item_id, reason, citations:[{source_id, field, quote}]}`；quote 必须逐字，服务端复检。
- 失败语义：引文校验失败 → 该候选降级为证据不足，不静默丢弃；模型不可用 → 回落规则基线，不伪造排序。
- 边界：推荐永不自动创建日程/提醒；`needs_review` 不因推荐而变 `confirmed`；排序结果不写入数据库，仅展示。

## 三、评估方案（人工标注，不调模型先行）

1. **素材**：241 条同帧二轮标签基线（`campus-radar-C-群消息抽样-20261217` 目录，204 eligible / 34 群范围排除 / 3 覆盖边界）。注意：199 行为 C 二次阅读接受，**非独立双人标注**。
2. **提取/匹配指标**：item 级 precision/recall/F1（按 `expected_item_count`）、kind 与 review_status 一致率、引文逐字率。口径约束：独立二轮真值完成前**不报准确率**，只报「按 B 口径基线的差异计数」（当前：eligible 多报 8 items/3 源、漏 1 item/1 源；群排除行内另 11 items/8 源单列）。
3. **跨来源关联**：4 个 golden 用例 + 人工抽 20 对同帧跨源对，评估 `suggest_item_links` 正确关联率与误链率（0 误链为硬标准）。
4. **LLM 路径评估**：≤100 条小样本人工核对引文逐字率与幻觉计数；先按当前价格估算成本（参考 12-18 估算：全量 6330 条约 ¥15–40，小样本远低于此），经覃确认后再跑。
5. **产出**：评估报告写 `docs/intelligence/`，附差异明细 CSV（无正文/群名）；不覆盖 `same_frame_audit_report.md` 已有结论。

## 四、实施顺序建议

1. A 同步 #103/#104 base 到 main 并合并（C 按新 head 重签）。
2. B 阶段 2 接入真实本机 reader；C 按 §一.1 逐项核验。
3. C 用 241 基线跑提取/匹配评估（§三），产出报告。
4. V2 解码等覃的密钥授权决策（12-18 已议：暂缓）。
