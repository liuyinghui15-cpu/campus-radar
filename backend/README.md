# Campus Radar 后端（B：邮箱、存储、API）

Python 3.11+ / FastAPI / SQLite。负责邮件只读读取、来源与活动存储、第一轮 API，
以及和 C 的 `app.extraction` 的适配。不包含提取逻辑本身（C 的目录）。

## 安装

```sh
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

## 本机配置

```sh
copy .env.example .env          # Windows
cp .env.example .env            # macOS / Linux
```

`.env` 只留在本机，不提交。邮箱专用密码只填 `MAIL_PASSWORD`，不会写进代码、日志或数据库。

| 变量 | 作用 |
|---|---|
| `CAMPUS_RADAR_MODE` | `real`（默认，可连真实邮箱）或 `fixture`（不连邮箱，只演示） |
| `CAMPUS_RADAR_DB` | SQLite 路径，默认 `data/campus_radar.db` |
| `MAIL_ADDRESS` / `MAIL_PASSWORD` | 授权邮箱账号与**客户端专用密码** |
| `MAIL_FOLDER` | 邮箱文件夹，默认 `INBOX` |
| `MAIL_LOOKBACK_DAYS` / `MAIL_MAX_MESSAGES` | 首次读取的日期范围与数量上限；**缺任一项就拒绝同步**，不会扫描整个邮箱 |

## 启动

```sh
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

只监听本机 `127.0.0.1:8000`，本轮不公开部署私人邮件接口。

## 演示数据（fixture 模式，无需任何凭据）

```sh
python -m app.fixtures            # 导入两份合成样例
python -m app.fixtures --reset    # 先清掉旧的 fixture 行再导入
```

fixture 行标记 `account='fixture'`，`/api/events` 会返回 `mode: "fixture"`，
`last_sync_at` 仍为 `null`——演示数据**不会**写真实的同步成功时间，也不算 C 的提取结果。

## 真实只读读一封邮件（CLI）

```sh
python -m app.mail.cli --uid 42          # 打印主题、发送/接收时间、链接和完整正文
python -m app.mail.cli --uid 42 --json   # 同样的信息，JSON 形式
```

只做 `SELECT ... readonly` 与 `BODY.PEEK[]`，不会标记已读、不会移动或删除邮件。

## API（默认 `http://127.0.0.1:8000`）

| 接口 | 说明 |
|---|---|
| `GET /api/events` | `q`（名称/地点不区分大小写子串）、`category`（精确）、`from`（含）、`to`（不含），返回 `{items,total,last_sync_at,mode}` |
| `GET /api/events/{id}` | 单个活动，未找到 404 |
| `GET /api/sources/{source_id}` | 来源邮件：主题、`sent_at`、`received_at`、**完整** `body_text`、`links` |
| `POST /api/sync` | 202 `{job_id,status}`；后台执行，同一实例不并发启动 |
| `GET /api/sync/status` | `{status,last_success_at,pending_count,error,mode,job_id}` |

错误统一为 `{"error":{"code":"...","message":"..."}}`，非 2xx；不用空数组掩盖异常。
`status` 取 `idle` / `running` / `succeeded` / `failed`；`pending_count` 是按来源统计的
“已入库但尚未成功提取”的数量（含失败待重试）。

排序：默认已知开始时间升序、同时间按 id；未知开始时间的活动排在已知未来活动之后。
显式传 `from`/`to` 时只返回能判断区间的活动（`start_at` 已知的）。

## 接入 C 的提取模块

后端通过 `app.extraction_adapter` 调用 C 的公共入口：

```python
from app.extraction import extract_events, ExtractionUnavailableError, ExtractionValidationError
```

- 模块不存在或没有模型配置 → 来源标记为失败、`status=failed`，并给出原因；
  **不会**伪造活动，也不会在 C 的目录里写替代实现。
- 结果形状不合法（`events` 不是数组、`is_activity` 与 `events` 矛盾等）→ 同样判失败。
- 测试可用 `set_extractor(fn)` 注入假提取器，验证流程而不需要真实模型。

C 合并后，`backend/app/extraction/__init__.py` 出现即可自动生效，无需改本仓库其他代码。

## 测试

```sh
python -m pytest -q
```

覆盖：同来源重复导入不重复建活动、一来源多活动、提取失败与重试、非活动来源、
IMAP 失败状态、缺配置、排序与未知时间、`from`/`to` 边界、404、fixture 模式拒绝同步。
真实邮箱与真实模型**不在单测中**，见 `HANDOFF.md`。

## 已知限制（第一轮）

- 附件与图片 OCR 不支持；只保留 MIME 正文与链接。
- 跨邮件同一活动的合并未实现（留到下一轮）。
- 兴趣偏好、个人报名状态接口属第二轮，本轮不返回虚假保存成功。
- 无真实凭据时不进行真实邮箱读取，见交接记录。
