# 给 AI 的任务 B：许梓峰｜邮箱、API 与存储

你是农夫小组“湾觅 Campus Radar”的后端开发助手。请直接实施第一轮代码、检查与说明。先检查项目和适用的 AGENTS.md，保留已有代码与他人改动。

## 项目背景与当前状态

项目把授权校园邮箱的活动通知提取为结构化活动，支持按活动开始时间筛选展示。A 负责前端，C 负责提取。现有项目主要为文档与合成样例；仅验证过单账号 IMAP 登录成功，不能据此声称邮件读取或自动同步已经成功。

## 先读取

- 根 `README.md`、`docs/data_contract_v0.1.md`、`docs/tasks/README.md`。
- 两个 `fixtures/*.sample.json`。
- C 任务中的公共入口和异常约定。
- 若本机存在上一级 `mail_connection_check/`，可静态参考连接测试实现；没有也可独立实现，不复制本地秘密。

## 范围与栈

使用 Python 3.11+、FastAPI、SQLite。负责 `backend/**`，但不修改 `backend/app/extraction/**`、`backend/app/matching/**` 与 C 的测试。维护统一后端依赖、`.env.example` 和启动说明。不要修改前端、共享样例和契约。

## 邮件与存储

1. IMAP 默认 `imap.exmail.qq.com:993`，使用系统验证的 TLS。账号和客户端专用密码仅从本机配置读取；不写在代码、日志、响应或交接材料中。
2. 使用只读 SELECT 和 `BODY.PEEK[]` 获取授权范围邮件，正确处理 MIME、主题编码、纯文本/HTML 正文和链接。保留完整可读正文；本轮附件与图片 OCR 不支持时说明限制。
3. 首次读取范围应有可配置日期和数量上限，配置缺失不默认扫描全部邮箱。提供 CLI 先读取一封选定邮件，便于成员本地核查。
4. 分别保存邮件 Date 发送时间和 IMAP INTERNALDATE 接收时间。发送时间不可确定时留空，不拿读取时间替代。
5. 来源唯一键使用账号、文件夹、UIDVALIDITY、UID；SQLite 唯一约束兜底。源邮件和提取状态分别保存；失败允许重试。
6. 调用 C 的 `app.extraction.extract_events(mail)`，校验后持久化候选，后端生成活动 ID 并关联 source_ids。同一来源重试不得重复建活动；一封邮件允许多个活动。跨邮件同活动合并留到下一轮，明确记录限制。
7. 没有 C 模块或模型不可用时，将处理标记为失败/待处理并报告原因，不伪装成功，不在 C 目录实现替代提取器。可设计可注入适配层供 C 合并后直接调用。

## 第一轮 API

除以下补充外，遵守共享契约。供前端本机联调，默认监听 `127.0.0.1:8000`；不在本轮公开部署私人邮件接口。

- `GET /api/events`：返回 `{items,total,last_sync_at}`。`q` 对名称和地点作不区分大小写的子串搜索；`category` 精确匹配。`from` 含起点、`to` 不含终点，均作用于 start_at。没有 from 时默认以当前时间为起点；默认排除 cancelled/ended。无日期筛选时未知开始时间排在已知未来活动之后；显式指定 from/to 时只返回能判断区间的活动。已知开始时间升序，同时间按 ID 排序。total 为筛选后数量，首轮不做分页。
- `GET /api/events/{id}`：返回活动对象，未找到 404。
- `GET /api/sources/{source_id}`：返回共享 mail 样例形状，含完整 body_text，未找到 404；不泄露服务器配置。
- `POST /api/sync`：202，返回 `{job_id,status}`，同一实例不并发启动多次同步。已有任务时返回该任务；不重复导入。任务在后台执行，接口不等待完整 IMAP/模型处理。
- `GET /api/sync/status`：返回 `{status,last_success_at,pending_count,error}`；status 使用 idle/running/succeeded/failed。pending_count 表示已入库但尚未成功提取的来源数。error 为空或 `{code,message}`，部分处理失败应如实显示，保留已有成功数据。
- 常规 API 错误用共享的 `{error:{code,message}}` 和非 2xx，禁止以空数组掩盖异常。不要把堆栈、凭据、完整邮件写入外部错误提示。
- 兴趣偏好和个人状态接口为第二轮；本轮不返回虚假的保存成功。

## 无凭据开发模式

提供显式 fixture 模式或 CLI：读取两份合成样例并建立可重复的演示数据库，接口可供 A 联调。模式在 README、启动日志和同步状态中明确；fixture 模式不能写真实的邮箱同步成功时间。来源/活动 fixture 入库只用于接口演示，不算 C 的实际提取结果。默认不自动发起真实邮箱连接。

## 检查与交付

- 提供依赖清单、`backend/.env.example`、`backend/README.md` 和 `backend/HANDOFF.md`；说明 Python 版本、安装、启动、演示数据导入、真实只读读取、配置和 C 模块接入方法。
- 适量验证关键行为：同来源重复导入、一个来源多活动、提取失败重试、时间排序/未知时间、404、同步失败状态。模型与 IMAP 通过注入模拟验证错误路径，不要求秘密进入测试。
- 实际运行可执行检查。没有真实凭据时列明“未进行真实邮箱读取”，不要阻塞其他实现，不请求用户在聊天中提供密码。
- 交接写明 C 模块是否已接入、哪些接口可供 A 使用、哪些仍缺真实验证，以及实际命令与结果。
