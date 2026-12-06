import type { Item, Source, SyncStatus } from './types'

export const DEMO_REFERENCE = '2026-12-07T08:00:00+08:00'

export const demoSource: Source = {
  source_id: 'demo-source-001', source_type: 'email', channel_label: '合成校园通知',
  subject: '[合成] AI交流与材料提交', sent_at: '2026-12-07T07:00:00+08:00', received_at: '2026-12-07T07:01:00+08:00',
  body_text: '本条为合成开发数据。AI交流讲座于2026年12月9日19:00至20:00在示例教学楼101举行，面向全校学生。报名截止为2026年12月8日18:00，入口：https://example.invalid/demo-lecture。另外，示例课程的项目简介须在2026年12月11日17:00前提交。',
  links: ['https://example.invalid/demo-lecture'], synced_at: null, data_mode: 'fixture',
}

export const demoItems: Item[] = [
  {
    id: 'demo-item-lecture-001', revision: 1, updated_at: DEMO_REFERENCE, kind: 'activity', relevance: 'opportunity',
    title: '[合成] AI交流讲座', summary: '合成活动，用于时间、来源和推荐验证。', category: '讲座',
    start_at: '2026-12-09T19:00:00+08:00', end_at: '2026-12-09T20:00:00+08:00', due_at: '2026-12-08T18:00:00+08:00',
    venue: '示例教学楼 101', eligibility_text: '面向全校学生', action_url: 'https://example.invalid/demo-lecture', lifecycle_status: 'active', review_status: 'ready', review_reasons: [], user_status: 'undecided', source_ids: ['demo-source-001'],
    evidence: [{ source_id: 'demo-source-001', field: 'start_at', quote: '2026年12月9日19:00至20:00' }, { source_id: 'demo-source-001', field: 'due_at', quote: '报名截止为2026年12月8日18:00' }, { source_id: 'demo-source-001', field: 'eligibility_text', quote: '面向全校学生' }],
    match_info: { time_conflict: 'conflict', eligibility_status: 'unknown', reasons: ['与示例课程时间重叠', '未提供完整用户资格背景'] },
  },
  {
    id: 'demo-item-task-001', revision: 1, updated_at: DEMO_REFERENCE, kind: 'learning_task', relevance: 'action_required',
    title: '[合成] 提交项目简介', summary: '示例课程的材料提交任务，具体课程对象需要用户确认。', category: '课程任务',
    start_at: null, end_at: null, due_at: '2026-12-11T17:00:00+08:00', venue: null, eligibility_text: '示例课程', action_url: null, lifecycle_status: 'unknown', review_status: 'needs_review', review_reasons: ['尚未确认用户是否修读示例课程', '原文未提供提交入口'], user_status: 'undecided', source_ids: ['demo-source-001'],
    evidence: [{ source_id: 'demo-source-001', field: 'due_at', quote: '示例课程的项目简介须在2026年12月11日17:00前提交' }],
    match_info: { time_conflict: 'unknown', eligibility_status: 'unknown', reasons: ['没有明确的开始时间'] },
  },
  {
    id: 'demo-item-change-001', revision: 1, updated_at: DEMO_REFERENCE, kind: 'teaching_change', relevance: 'informational',
    title: '[合成] 课程教室调整', summary: '课堂地点更新，保留来源核查入口。', category: '教学安排', start_at: '2026-12-10T14:00:00+08:00', end_at: '2026-12-10T16:00:00+08:00', due_at: null, venue: '示例教学楼 202', eligibility_text: null, action_url: null, lifecycle_status: 'active', review_status: 'ready', review_reasons: [], user_status: 'undecided', source_ids: ['demo-source-001'], evidence: [{ source_id: 'demo-source-001', field: 'venue', quote: '示例教学楼 202' }],
    match_info: { time_conflict: 'free', eligibility_status: 'unknown', reasons: [] },
  },
]

export const demoSync: SyncStatus = { status: 'idle', last_success_at: null, pending_count: 0, error: null, mode: 'fixture', demo_reference_at: DEMO_REFERENCE, job_id: null }
