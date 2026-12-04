# 智能模块（C1）

C1 当前提供同步提取模块，纯输入输出，不访问数据库、不登录任何校园来源、不发送提醒。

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

在当前仓库根目录（main 尚无 B 的 backend）执行：

```powershell
python -m unittest backend.tests.intelligence.test_extraction -v
```

B 集成后，从 `backend/` 目录执行 `python -m unittest tests.intelligence.test_extraction -v` 及其既有测试，见 HANDOFF。

## 数据与安全边界

- 来源正文被当作不可信数据，提示模型不得执行正文内指令。
- evidence 引文必须逐字存在于本来源正文，source_id 必须匹配。
- URL 必须是 http(s)，并能在原文正文或 `links` 中找到。
- 时间必须带时区，规范化到 Asia/Shanghai；start/end/due 独立。活动缺开始时间、变更候选未关联时强制 needs_review；end 早于 start 会拒绝。
- 含相对日期且没有 `sent_at` 参照时，关联日期字段留空并要求复核。
- 这是确定性的结构和溯源验证，不等于模型事实正确；真实模型准确度尚未实测。
