# v0.2 合成开发样例

全部为虚构开发数据，不对应学校真实活动、课程或个人。时间参照固定为 `2026-12-07T08:00:00+08:00`，测试应注入这个 now，不能冒充真实同步。若需要 JSON 文件，由模块负责人在自己的目录中从本文提取，并注明合成。

## Source：一条消息包含活动和任务

```json
{
  "source_id": "demo-source-001",
  "source_type": "email",
  "external_id": "synthetic-mail-001",
  "channel_label": "合成校园通知",
  "subject": "[合成] AI交流与材料提交",
  "sent_at": "2026-12-07T07:00:00+08:00",
  "received_at": "2026-12-07T07:01:00+08:00",
  "body_text": "本条为合成开发数据。AI交流讲座于2026年12月9日19:00至20:00在示例教学楼101举行，面向全校学生。报名截止为2026年12月8日18:00，入口：https://example.invalid/demo-lecture。另外，示例课程的项目简介须在2026年12月11日17:00前提交。",
  "links": ["https://example.invalid/demo-lecture"],
  "synced_at": null,
  "data_mode": "fixture"
}
```

## 提取 Draft：没有系统业务 ID

```json
{
  "schema_version": "0.2",
  "source_id": "demo-source-001",
  "items": [
    {
      "kind": "activity",
      "relevance": "opportunity",
      "title": "[合成] AI交流讲座",
      "summary": "合成活动，用于时间、来源和推荐验证。",
      "category": "讲座",
      "start_at": "2026-12-09T19:00:00+08:00",
      "end_at": "2026-12-09T20:00:00+08:00",
      "due_at": "2026-12-08T18:00:00+08:00",
      "venue": "示例教学楼101",
      "eligibility_text": "面向全校学生",
      "action_url": "https://example.invalid/demo-lecture",
      "review_status": "ready",
      "review_reasons": [],
      "evidence": [
        {"source_id":"demo-source-001","field":"start_at","quote":"2026年12月9日19:00至20:00"},
        {"source_id":"demo-source-001","field":"due_at","quote":"报名截止为2026年12月8日18:00"},
        {"source_id":"demo-source-001","field":"eligibility_text","quote":"面向全校学生"}
      ],
      "change_info": null
    },
    {
      "kind": "learning_task",
      "relevance": "action_required",
      "title": "[合成] 提交项目简介",
      "summary": "示例课程的材料提交任务，具体课程对象需要用户确认。",
      "category": "课程任务",
      "start_at": null,
      "end_at": null,
      "due_at": "2026-12-11T17:00:00+08:00",
      "venue": null,
      "eligibility_text": "示例课程",
      "action_url": null,
      "review_status": "needs_review",
      "review_reasons": ["尚未确认用户是否修读示例课程", "原文未提供提交入口"],
      "evidence": [
        {"source_id":"demo-source-001","field":"due_at","quote":"示例课程的项目简介须在2026年12月11日17:00前提交"}
      ],
      "change_info": null
    }
  ],
  "warnings": []
}
```

## 后端输出 Item：为第一个 Draft 补充业务字段

这里列出的字段与第一个 Draft 合并即为完整 Item。A 的样例构造器应实际合并，不能在真实 API 模式靠前端随意补缺字段。

```json
{
  "id": "demo-item-lecture-001",
  "revision": 1,
  "updated_at": "2026-12-07T08:00:00+08:00",
  "lifecycle_status": "active",
  "user_status": "undecided",
  "source_ids": ["demo-source-001"],
  "match_info": {
    "time_conflict": "conflict",
    "eligibility_status": "unknown",
    "reasons": ["与示例课程时间重叠", "未提供完整用户资格背景"]
  }
}
```

## 用户背景与一条课表记录

```json
{
  "now": "2026-12-07T08:00:00+08:00",
  "timezone": "Asia/Shanghai",
  "preferences": {
    "interests": ["人工智能"],
    "goals": ["了解校园学术活动"],
    "background_text": "",
    "available_intervals": [],
    "quiet_hours": {"enabled":true,"start":"22:00","end":"08:00"},
    "commute_buffer_minutes": 15,
    "timezone": "Asia/Shanghai"
  },
  "schedule_entries": [
    {
      "id":"demo-course-001",
      "item_id":null,
      "item_revision":null,
      "entry_type":"course",
      "title":"[合成] 示例课程",
      "start_at":"2026-12-09T18:30:00+08:00",
      "end_at":"2026-12-09T20:30:00+08:00",
      "status":"confirmed",
      "review_reasons":[],
      "updated_at":"2026-12-07T08:00:00+08:00"
    }
  ]
}
```

## 更正来源：只生成关联候选

```json
{
  "source_id":"demo-source-002",
  "source_type":"manual",
  "external_id":"synthetic-update-001",
  "channel_label":"合成更正通知",
  "subject":"[合成] AI交流讲座改期",
  "sent_at":"2026-12-08T10:00:00+08:00",
  "received_at":"2026-12-08T10:01:00+08:00",
  "body_text":"合成更正：原定12月9日的AI交流讲座改为2026年12月10日19:00至20:00，地点不变。其他报名要求未在本条说明。",
  "links":[],
  "synced_at":null,
  "data_mode":"fixture"
}
```

预期：识别更新、提出关联原讲座的候选，保留新时间证据。不能从本条推断延长报名截止，也不能直接改用户已确认行程或声称已处理通勤问题。

## 各模块补充的样本清单

| 样本 | 应有结果 |
|---|---|
| 非事项闲聊 | 正常空结果，不是模型失败 |
| 一封多事项 | 分别输出活动与任务，不丢后者 |
| 缺开始/结束时间 | needs_review 或冲突 unknown |
| “明天”但无发送时间 | 不能按处理当天猜日期 |
| 非白名单/虚构链接与引文 | 校验失败或去除并提示 |
| 取消与同名活动 | 关联候选待核对，不能批量取消 |
| 截止时间不同于开始 | 分开保存和显示 |
| 模型不可用/格式错误 | 与正常空结果区分 |
| 提醒重复领取/重启 | 可恢复、防重复，发送不确定不伪报送达 |
| 真实 API 失败 | 显示错误，不偷偷返回样例 |
