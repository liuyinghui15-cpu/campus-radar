# 智能模块（C1/C2）

C1 提供同步事项提取；C2 提供确定性时间/资格分析与关联候选。均为纯输入输出，不访问数据库、不登录任何校园来源、不发送提醒。C2 不依赖模型。

## 环境与配置

- Python 3.11+。
- 代码与离线测试只使用 Python 标准库，不需新增依赖。
- 未配置模型时，调用会明确抛 `ExtractionUnavailableError`，不会伪造空结果。
- 可用 `set_model_client(callable)` 注入同步函数，接受 prompt 并返回 JSON 字符串或 Python dict，适合离线测试与后续统一模型服务适配。
- 默认适配器支持 OpenAI-compatible Chat Completions，需由 B 在统一后端配置中管理：
  - `CAMPUS_RADAR_LLM_BASE_URL`：服务 base URL；远端必须 HTTPS，本机 loopback 可 HTTP。可填写服务 base URL 或完整 `/chat/completions` 地址。
  - `CAMPUS_RADAR_LLM_MODEL`：模型名。
  - `CAMPUS_RADAR_LLM_API_KEY`：密钥。仅放本地环境/密钥管理，不提交仓库。
- 新增依赖：无。环境变量由 B 决定是否纳入统一 `.env.example`/配置，不在本轮修改共享配置。

## C2 规则匹配 API

```python
from app.matching import analyze_item, suggest_item_links

match_info = analyze_item(item, context)
link_proposal = suggest_item_links(draft, candidates)
```

`analyze_item` 返回 Item 的 `match_info` 形状：`time_conflict` 为 `free/conflict/unknown`，`eligibility_status` 为 `eligible/ineligible/unknown`，并附 `reasons`。实现保守：缺明确开始/结束时间始终 `unknown`；只有与有效 `confirmed` 区间明确重叠才报 `conflict`；没有重叠时，只有调用方明确传 `schedule_coverage_complete=True` 才可报 `free`。该布尔值是契约 context 的扩展提示，意为传入的 `schedule_entries` 已覆盖需要比较的全部安排。暂定/格式错误/未知状态的安排覆盖会让结论保持 `unknown`。资格判断当前一律保守为 `unknown`，自由文本背景不足以自动证明符合或不符合。`commute_buffer_minutes` 仅作为用户偏好提示，不当作真实路线时间。

`suggest_item_links` 返回 `{related_item_ids,change_type,reasons,review_status}`。它只输出由 B 提供、唯一匹配的候选 ID（或 draft 显式指定且候选集中存在的 ID）；相似标题只给提示，不建立链接。候选关联仍是待人工核对提案，不会修改已确认日程。

## API

```python
from app.extraction import (
    extract_items, extract_events,
    ExtractionUnavailableError, ExtractionValidationError,
)

result = extract_items(source)  # v0.2: schema_version/source_id/items/warnings
legacy = extract_events(mail)   # v0.1: schema_version/source_id/is_activity/events/warnings
```

可注入模型客户端：

```python
from app.extraction import set_model_client, reset_model_client
set_model_client(lambda prompt: '{"items": [], "warnings": []}')
try:
    result = extract_items(source)
finally:
    reset_model_client()
```

`extract_events` 复用完全相同的提取与校验逻辑，只将 `kind == "activity"` 映射到 v0.1 `events`；学习任务等不混入旧活动列表。系统业务 ID、revision、用户状态、来源写库均由 B 生成。

## 从 backend 目录运行

从仓库根目录运行全套 C1/C2 智能离线用例：

```powershell
python -m unittest backend.tests.intelligence.test_extraction backend.tests.intelligence.test_matching -v
```

也可进入 `backend/` 目录运行：

```powershell
python -m unittest tests.intelligence.test_extraction tests.intelligence.test_matching -v
```

再按 B 的开发依赖运行 `python -m pytest -q`。

## 数据与安全边界

- 来源正文被当作不可信数据，提示模型不得执行正文内指令。
- evidence 引文必须逐字存在于本来源正文，source_id 必须匹配。
- URL 必须是 http(s)，并能在原文正文或 `links` 中找到。
- 时间必须带时区，规范化到 Asia/Shanghai；start/end/due 独立。活动缺开始时间、变更候选未关联时强制 needs_review；end 早于 start 会拒绝。
- 含相对日期且没有 `sent_at` 参照时，关联日期字段留空并要求复核。
- 这是确定性的结构和溯源验证，不等于模型事实正确；真实模型准确度尚未实测。
