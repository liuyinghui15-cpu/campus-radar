/** v0.2 API transport, with explicit M1 read compatibility when capabilities is absent. */
import { validateEntry, validatePreferences } from './personal-time'
import type { Preferences, ScheduleEntry, ScheduleRequest } from './personal-time'
import { validateConnections, validateCapabilitySnapshot } from './connections'
import { validateAssistantReply } from './assistant'
import { isUserStatus } from './user-status'
import type { UserStatus } from './user-status'
import { validateNotification, validateNotifications, validateReminders, validateReminder } from './notifications'
import { validatePushKey, validatePushDevice, validatePushDevices } from './web-push'
import { matchesReminder } from './reminder-settings'
import type { ReminderRequest } from './reminder-settings'
import { matchesScheduleChange } from './schedule-review'
import type { ScheduleChange } from './schedule-review'
export const apiMode = import.meta.env.VITE_DATA_MODE === 'api'

export interface PreviewItem {
  id: string; kind: string; category: string; title: string; subtitle: string
  source: string; date: string; time: string | null; start: string | null; end: string | null
  due: string | null; venue: string | null; eligibility: string | null
  review: string[]; summary: string; evidence: { field: string; quote: string; source_id?: string | null; apiField?: string }[]
  conflict: boolean; stamp: string; lifecycle?: string; userStatus?: string
  actionUrl?: string | null; revision?: number | null; updatedAt?: string | null
  sourceIds?: string[]; rawKind?: string; reviewStatus?: string; relevance?: string
  sourceSummaries?: { source_id: string; source_type: string; sent_at: string | null }[]
  timeConflict?: string; eligibilityStatus?: string; dueAt?: string | null; matchReasons?: string[]
  changeCandidate?: { change_type: 'update' | 'cancellation'; related_item_ids: string[]; reasons: string[] } | null
  changeDecisionCandidate?: ChangeDecisionCandidate | null
  changeWarning?: boolean
}
export type ChangeDecision = 'accept' | 'reject'
export type ChangeCandidateStatus = 'pending' | 'accepted' | 'rejected' | 'superseded'
export interface ChangeImpactPreview {
  schedule_ids: string[]; schedule_count: number; reminder_ids: string[]; reminder_count: number
}
export interface ChangeDecisionCandidate {
  id: string; change_type: 'update' | 'cancellation'; related_item_ids: string[]; reasons: string[]
  review_status: string; status: ChangeCandidateStatus; created_at: string; decided_at: string | null
  acceptable: boolean; impact_preview: ChangeImpactPreview | null; impact_token: string | null
}
export interface ChangeDecisionResult {
  candidate: ChangeDecisionCandidate
  results: {
    merged_into: string | null; target_item_ids: string[]; schedule_ids_cancelled: string[]
    reminder_ids_cancelled: string[]; notification_id: string | null
  }
}
export interface PreviewSource {
  label: string; type: string; subject: string; sent: string; body: string
  attachments?: { id: string; name: string; mime: string; size: number; status: string; segments: { location: string; method: string; text: string }[]; unreadable_locations?: string[] }[]
}
export interface SyncSnapshot {
  status: string; mode: string; demo_reference_at: string | null
  last_success_at: string | null; error: { code: string; message: string } | null
  job_id?: string | null; connection_id?: string
}
interface LegacyEvent {
  id: string; title: string; category?: string | null
  start_at: string | null; end_at: string | null; registration_deadline: string | null
  venue: string | null; eligibility_text: string | null; registration_url: string | null
  review_status?: string; review_reasons: string[]; lifecycle_status: string; user_status: string
  source_ids: string[]; evidence: { field: string; quote: string; source_id?: string | null }[]
  match_info?: { time_conflict?: string }; updated_at?: string; revision?: number
}
interface SourcePayload {
  source_id: string; subject: string; sent_at: string | null; body_text: string
  source_type?: string; channel_label?: string
  attachments?: PreviewSource['attachments']
}

export interface ItemPayload {
  source_summaries?: { source_id: string; source_type: string; sent_at: string | null }[]
  id: string; revision: number; updated_at: string
  kind: 'activity' | 'learning_task' | 'teaching_change' | 'campus_affair' | 'general_notice'
  relevance: string; title: string; summary: string; category: string | null
  start_at: string | null; end_at: string | null; due_at: string | null
  venue: string | null; eligibility_text: string | null; action_url: string | null
  lifecycle_status: string; review_status: string; review_reasons: string[]; user_status: string
  source_ids: string[]; evidence: { source_id: string; field: string; quote: string }[]
  match_info: { time_conflict?: string; eligibility_status?: string; reasons?: string[] }
  change_info?: unknown
  change_candidate?: unknown
}
let readEndpoint: 'items' | 'events' = 'items'
export function currentReadEndpoint() { return readEndpoint }

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly payload?: unknown) { super(message) }
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, { ...init, headers: { Accept: 'application/json', ...init?.headers } })
  const payload = await response.json().catch(() => null)
  if (response.status === 401) window.dispatchEvent(new Event('baymuse-login-required'))
  if (!response.ok) throw new ApiError(payload?.error?.message || payload?.detail?.error?.message || `请求失败（${response.status}）`, response.status, payload)
  if (payload === null) throw new ApiError('后端未返回有效 JSON', response.status)
  return payload as T
}
function date(value: string | null) {
  if (!value) return '时间待公布'
  return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', weekday: 'short' }).format(new Date(value))
}
function clock(value: string) {
  return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value))
}
function sourceView(source: SourcePayload): PreviewSource {
  if (typeof source.body_text !== 'string' || typeof source.subject !== 'string') throw new ApiError('来源正文响应格式无效', 502)
  const sourceTypes: Record<string, string> = { email: '邮箱', wechat: '微信', wecom: '企业微信', website: '网站', manual: '手动录入' }
  return { label: source.channel_label || '来源通知', type: sourceTypes[source.source_type || 'email'] || '未知来源', subject: source.subject,
    sent: source.sent_at ? `${date(source.sent_at)} ${clock(source.sent_at)}` : '发送时间未知', body: source.body_text,
    attachments: Array.isArray(source.attachments) ? source.attachments : [] }
}
function itemView(event: LegacyEvent): PreviewItem {
  if (!event.id || !Array.isArray(event.source_ids) || !Array.isArray(event.review_reasons) || !Array.isArray(event.evidence)) {
    throw new ApiError('事项响应缺少必需字段，无法安全展示', 502)
  }
  return {
    id: event.id, kind: '活动', category: event.category || '未分类', title: event.title, subtitle: '',
    sourceIds: event.source_ids, rawKind: 'activity', reviewStatus: event.review_status || 'unknown',
    timeConflict: event.match_info?.time_conflict || 'unknown', eligibilityStatus: 'unknown',
    source: event.source_ids[0] || '', date: date(event.start_at),
    time: event.start_at ? `${clock(event.start_at)}${event.end_at ? ' — ' + clock(event.end_at) : ' · 结束时间未知'}` : null,
    start: event.start_at, end: event.end_at, dueAt: event.registration_deadline,
    due: event.registration_deadline ? `${date(event.registration_deadline)} ${clock(event.registration_deadline)}` : null,
    venue: event.venue, eligibility: event.eligibility_text, actionUrl: event.registration_url,
    review: event.review_reasons, summary: '', evidence: event.evidence,
    conflict: event.match_info?.time_conflict === 'conflict', stamp: '', lifecycle: event.lifecycle_status,
    userStatus: event.user_status, revision: event.revision ?? null, updatedAt: event.updated_at ?? null,
  }
}

const fieldLabels: Record<string, string> = { start_at: '开始时间', end_at: '结束时间', due_at: '截止时间', registration_deadline: '报名截止', registration_url: '原文入口', venue: '地点', eligibility_text: '适用条件', action_url: '原文入口', title: '标题', summary: '摘要' }
function itemV02(item: ItemPayload): PreviewItem {
  if (item.source_summaries !== undefined && (!Array.isArray(item.source_summaries) ||
      item.source_summaries.some(source => !source || typeof source.source_id !== 'string' ||
        !Array.isArray(item.source_ids) || !item.source_ids.includes(source.source_id) ||
        typeof source.source_type !== 'string' ||
        (source.sent_at !== null && (typeof source.sent_at !== 'string' || !Number.isFinite(Date.parse(source.sent_at))))))) {
    throw new ApiError('事项来源摘要格式或关联无效', 502)
  }
  const kinds: Record<string, string> = { activity: '活动', learning_task: '任务', teaching_change: '通知', campus_affair: '通知', general_notice: '通知' }
  if (typeof item.id !== 'string' || typeof item.title !== 'string' || !kinds[item.kind] ||
      !Number.isInteger(item.revision) || item.revision < 1 || typeof item.summary !== 'string' ||
      !Array.isArray(item.source_ids) || !item.source_ids.every(id => typeof id === 'string') ||
      !Array.isArray(item.review_reasons) || !item.review_reasons.every(reason => typeof reason === 'string') ||
      !Array.isArray(item.evidence) || !item.evidence.every(e => typeof e.source_id === 'string' && typeof e.field === 'string' && typeof e.quote === 'string')) {
    throw new ApiError('事项响应缺少有效的版本、类别或来源字段', 502)
  }
  const displayAt = item.kind === 'learning_task' ? item.due_at : item.start_at || item.due_at
  const change=item.change_info
  const changeValid=change!==null&&typeof change==='object'&&!Array.isArray(change)&&
    ['update','cancellation'].includes((change as Record<string,unknown>).change_type as string)&&
    Array.isArray((change as Record<string,unknown>).related_item_ids)&&
    ((change as Record<string,unknown>).related_item_ids as unknown[]).every(id=>typeof id==='string'&&Boolean(id.trim())&&id===id.trim())&&
    Array.isArray((change as Record<string,unknown>).reasons)&&
    ((change as Record<string,unknown>).reasons as unknown[]).every(reason=>typeof reason==='string')
  const decision=item.change_candidate
  const decisionCandidate=validateChangeDecisionCandidate(decision)
  return {
    id: item.id, revision: item.revision, updatedAt: item.updated_at, rawKind: item.kind,
    kind: kinds[item.kind], category: item.category || '未分类', title: item.title, subtitle: '', summary: item.summary,
    source: item.source_ids[0] || '', sourceIds: item.source_ids,
    sourceSummaries: item.source_summaries,
    start: item.start_at, end: item.end_at, dueAt: item.due_at, date: date(displayAt),
    time: item.start_at ? `${clock(item.start_at)}${item.end_at ? ' — ' + clock(item.end_at) : ' · 结束时间未知'}` : null,
    due: item.due_at ? `${date(item.due_at)} ${clock(item.due_at)}` : null,
    venue: item.venue, eligibility: item.eligibility_text, actionUrl: item.action_url,
    lifecycle: item.lifecycle_status, reviewStatus: item.review_status, userStatus: item.user_status,
    relevance: item.relevance, review: item.review_reasons,
    evidence: item.evidence.map(e => ({ ...e, apiField: e.field, field: fieldLabels[e.field] || '原文依据' })),
    timeConflict: item.match_info?.time_conflict || 'unknown', eligibilityStatus: item.match_info?.eligibility_status || 'unknown',
    matchReasons: Array.isArray(item.match_info?.reasons) ? item.match_info.reasons.filter(reason => typeof reason === 'string') : [],
    conflict: item.match_info?.time_conflict === 'conflict', stamp: '',
    changeCandidate:changeValid?change as NonNullable<PreviewItem['changeCandidate']>:null,
    changeDecisionCandidate:decisionCandidate,
    changeWarning:(change!==undefined&&change!==null&&!changeValid)||(decision!==undefined&&decision!==null&&!decisionCandidate),
  }
}

function stringIds(value: unknown): value is string[] {
  return Array.isArray(value)&&value.every(id=>typeof id==='string'&&Boolean(id.trim())&&id===id.trim())
}
function validateChangeDecisionCandidate(value: unknown): ChangeDecisionCandidate | null {
  if(value===null||value===undefined)return null
  if(typeof value!=='object'||Array.isArray(value))return null
  const c=value as Record<string,unknown>,impact=c.impact_preview
  if(typeof c.id!=='string'||!c.id.trim()||!['update','cancellation'].includes(String(c.change_type))||
    !stringIds(c.related_item_ids)||!Array.isArray(c.reasons)||!c.reasons.every(reason=>typeof reason==='string')||
    typeof c.review_status!=='string'||!['pending','accepted','rejected','superseded'].includes(String(c.status))||
    typeof c.created_at!=='string'||!(typeof c.decided_at==='string'||c.decided_at===null)||typeof c.acceptable!=='boolean'||
    !(typeof c.impact_token==='string'||c.impact_token===null))return null
  let impactPreview:ChangeImpactPreview|null=null
  if(impact!==null){
    if(typeof impact!=='object'||Array.isArray(impact))return null
    const p=impact as Record<string,unknown>
    if(!stringIds(p.schedule_ids)||!stringIds(p.reminder_ids)||!Number.isSafeInteger(p.schedule_count)||
      !Number.isSafeInteger(p.reminder_count)||p.schedule_count!==p.schedule_ids.length||p.reminder_count!==p.reminder_ids.length)return null
    impactPreview={schedule_ids:p.schedule_ids,schedule_count:p.schedule_count as number,reminder_ids:p.reminder_ids,
      reminder_count:p.reminder_count as number}
  }
  if(c.acceptable&&c.change_type==='cancellation'&&(!impactPreview||typeof c.impact_token!=='string'))return null
  if(c.change_type==='update'&&(impactPreview||c.impact_token!==null))return null
  return {id:c.id,change_type:c.change_type as ChangeDecisionCandidate['change_type'],related_item_ids:c.related_item_ids,
    reasons:c.reasons as string[],review_status:c.review_status,status:c.status as ChangeCandidateStatus,
    created_at:c.created_at,decided_at:c.decided_at as string|null,acceptable:c.acceptable,
    impact_preview:impactPreview,impact_token:c.impact_token as string|null}
}
function validateChangeDecisionResult(value: unknown, candidateId: string, decision: ChangeDecision): ChangeDecisionResult {
  if(typeof value!=='object'||value===null||Array.isArray(value))throw new ApiError('变更决策响应格式无效，需要核查结果',502)
  const payload=value as Record<string,unknown>,candidate=validateChangeDecisionCandidate(payload.candidate),results=payload.results
  if(!candidate||candidate.id!==candidateId||candidate.status!==(decision==='accept'?'accepted':'rejected')||
    typeof results!=='object'||results===null||Array.isArray(results))throw new ApiError('变更决策响应与请求不一致，需要核查结果',502)
  const r=results as Record<string,unknown>
  if(!(typeof r.merged_into==='string'||r.merged_into===null)||!stringIds(r.target_item_ids)||
    !stringIds(r.schedule_ids_cancelled)||!stringIds(r.reminder_ids_cancelled)||
    !(typeof r.notification_id==='string'||r.notification_id===null)||
    (r.merged_into!==null&&!r.target_item_ids.includes(r.merged_into)))throw new ApiError('变更决策结果字段无效，需要核查结果',502)
  return {candidate,results:{merged_into:r.merged_into,target_item_ids:r.target_item_ids,
    schedule_ids_cancelled:r.schedule_ids_cancelled,reminder_ids_cancelled:r.reminder_ids_cancelled,
    notification_id:r.notification_id}}
}

export const api = {
  async itemReminders(itemId: string,signal?: AbortSignal) {
    const items=validateReminders(await request<unknown>('/reminders?'+new URLSearchParams({item_id:itemId}),{signal}))
    if(items.some(item=>item.item_id!==itemId))throw new ApiError('提醒响应不属于所选事项',502)
    return items
  },
  async createReminder(value: ReminderRequest) {
    const reminder=validateReminder(await request<unknown>('/reminders',{method:'POST',signal:AbortSignal.timeout(30000),
      headers:{'Content-Type':'application/json'},body:JSON.stringify(value)}))
    if(!matchesReminder(reminder,value))throw new ApiError('提醒响应与所选设置不一致，请核查结果',502)
    return reminder
  },
  async cancelReminder(id: string) {
    const response=await fetch(`/api/reminders/${encodeURIComponent(id)}`,{method:'DELETE',signal:AbortSignal.timeout(30000),headers:{Accept:'application/json'}})
    if(response.status===204)return
    const payload=await response.json().catch(()=>null)
    if(!response.ok)throw new ApiError(payload?.error?.message||payload?.detail?.error?.message||`请求失败（${response.status}）`,response.status)
    throw new ApiError('取消提醒未返回预期的204，请核查结果',502)
  },
  async notifications(signal?: AbortSignal) {
    return validateNotifications(await request<unknown>('/notifications',{signal}))
  },
  async markNotificationRead(id: string) {
    const value=validateNotification(await request<unknown>(`/notifications/${encodeURIComponent(id)}/read`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:'{}'}))
    if(value.id!==id||value.read_at===null)throw new ApiError('已读响应与请求消息不一致，结果需要核查',502)
    return value
  },
  async reminders(scheduleId?: string,signal?: AbortSignal) {
    const query=scheduleId?'?'+new URLSearchParams({schedule_id:scheduleId}):''
    const items=validateReminders(await request<unknown>('/reminders'+query,{signal}))
    if(scheduleId&&items.some(item=>item.schedule_id!==scheduleId))throw new ApiError('提醒响应不属于所选日程',502)
    return items
  },
  async saveUserStatus(id: string, userStatus: UserStatus, signal?: AbortSignal) {
    if (readEndpoint !== 'items') throw new ApiError('旧活动视图尚未开放个人状态保存', 501)
    if (!isUserStatus(userStatus)) throw new ApiError('个人状态无效', 422)
    const item = await request<ItemPayload>(`/items/${encodeURIComponent(id)}/user-status`, {
      method: 'PATCH', signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_status: userStatus }),
    })
    if (item.id !== id || item.user_status !== userStatus) throw new ApiError('状态响应与请求事项或所选状态不一致', 502)
    return itemV02(item)
  },
  async assistantChat(message: string, signal?: AbortSignal) {
    return validateAssistantReply(await request<unknown>('/assistant/chat', { method: 'POST', signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message }) }), 'chat')
  },
  async assistantRecommend(query: string, signal?: AbortSignal, rankingMode: 'rule' | 'model' = 'rule') {
    return validateAssistantReply(await request<unknown>('/assistant/recommend', { method: 'POST', signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query, window_start: null, window_end: null, max_results: 5, ...(rankingMode === 'model' ? { ranking_mode: 'model' } : {}) }) }), 'recommend', rankingMode)
  },
  async connections() { return validateConnections(await request<unknown>('/connections')) },
  // This read does not change the items/events compatibility transport.
  async capabilitySnapshot(signal?: AbortSignal) { return validateCapabilitySnapshot(await request<unknown>('/capabilities', { signal })) },
  async webPushKey() { return validatePushKey(await request<unknown>('/web-push/config')) },
  async pushDevices(signal?: AbortSignal) { return validatePushDevices(await request<unknown>('/web-push/subscriptions', { signal })) },
  async savePushDevice(subscription: PushSubscription) {
    const { endpoint, expirationTime, keys } = subscription.toJSON()
    if (!endpoint || !keys?.p256dh || !keys.auth) throw new Error('浏览器返回的订阅资料不完整')
    const result = await request<{subscription?: unknown}>('/web-push/subscriptions', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ endpoint, expirationTime: expirationTime ?? null, keys: { p256dh: keys.p256dh, auth: keys.auth } }),
    })
    return validatePushDevice(result.subscription)
  },
  async removePushDevice(id: string) {
    const response = await fetch(`/api/web-push/subscriptions/${encodeURIComponent(id)}`, { method: 'DELETE' })
    if (response.status !== 204) throw new ApiError('无法确认订阅已撤销', response.status)
  },
  async capabilities(signal?: AbortSignal) {
    try {
      const capabilities = await request<{ data_mode: string; features: Record<string, string> }>('/capabilities', { signal })
      if (!capabilities.features || typeof capabilities.features !== 'object') throw new ApiError('能力状态响应格式无效', 502)
      readEndpoint = 'items'
      if (capabilities.features.items === 'unavailable') throw new ApiError('事项读取能力暂不可用', 503)
      return capabilities
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) { readEndpoint = 'events'; return null }
      throw error
    }
  },
  async list(query: string, signal?: AbortSignal) {
    const response = await request<{ items: (LegacyEvent | ItemPayload)[]; mode?: string; data_mode?: string; demo_reference_at?: string }>(`/${readEndpoint}?${new URLSearchParams(query ? { q: query } : {})}`, { signal })
    if (!Array.isArray(response.items)) throw new ApiError('列表响应缺少 items 数组', 502)
    // Preserve backend ordering. Source errors must not destroy a valid item list.
    const items = response.items.map(item => readEndpoint === 'items' ? itemV02(item as ItemPayload) : itemView(item as LegacyEvent))
    const sources: Record<string, PreviewSource> = { '': { label: '来源缺失', type: '未知', subject: '未提供来源', sent: '发送时间未知', body: '此事项未提供可读取的来源原文。' } }
    for (const item of items) for (const id of item.sourceIds || []) sources[id] = { label: '来源待载入', type: '未知', subject: '', sent: '发送时间未知', body: '' }
    return { items, sources, mode: response.data_mode || response.mode, reference: response.demo_reference_at || null }
  },
  async detail(id: string, signal?: AbortSignal) {
    if (readEndpoint === 'items') {
      const item = await request<ItemPayload>(`/items/${encodeURIComponent(id)}`, { signal })
      if (item.id !== id) throw new ApiError('事项响应与请求 ID 不一致', 502)
      return itemV02(item)
    }
    const event = await request<LegacyEvent>(`/events/${encodeURIComponent(id)}`, { signal })
    if (event.id !== id) throw new ApiError('事项响应与请求 ID 不一致', 502)
    return itemView(event)
  },
  async decideChange(itemId: string, itemRevision: number, candidate: ChangeDecisionCandidate, decision: ChangeDecision) {
    if(readEndpoint!=='items')throw new ApiError('当前事项接口不支持变更决策',501)
    if(!Number.isInteger(itemRevision)||itemRevision<1)throw new ApiError('事项版本未知，无法提交变更决策',409)
    const body={candidate_id:candidate.id,decision,item_revision:itemRevision,
      ...(decision==='accept'&&candidate.change_type==='cancellation'?{impact_token:candidate.impact_token}: {})}
    return validateChangeDecisionResult(await request<unknown>(`/items/${encodeURIComponent(itemId)}/change-decision`,{
      method:'POST',signal:AbortSignal.timeout(30000),headers:{'Content-Type':'application/json'},body:JSON.stringify(body),
    }),candidate.id,decision)
  },
  async source(id: string, signal?: AbortSignal) {
    const source = await request<SourcePayload>(`/sources/${encodeURIComponent(id)}`, { signal })
    // Validate identity before adapting, displaying or caching any source fields.
    if (source.source_id !== id) throw new ApiError('来源响应与请求 ID 不一致，无法展示原文', 502)
    return sourceView(source)
  },
  syncStatus(signal?: AbortSignal, connectionId?: string) {
    const query = connectionId ? `?${new URLSearchParams({ connection_id: connectionId })}` : ''
    return request<SyncSnapshot>(`/sync/status${query}`, { signal })
  },
  sync(connectionId?: string) {
    return request<{ job_id: string; status: string; connection_id?: string }>('/sync', {
      method: 'POST',
      ...(connectionId ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ connection_id: connectionId }) } : {}),
    })
  },
  async preferences(signal?: AbortSignal) { return validatePreferences(await request<Preferences>('/preferences', { signal })) },
  async savePreferences(value: Preferences) {
    return validatePreferences(await request<Preferences>('/preferences', { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) }))
  },
  async schedule(signal?: AbortSignal) {
    const response = await request<{ items: ScheduleEntry[] }>('/schedule', { signal })
    if (!Array.isArray(response.items)) throw new ApiError('日程列表响应格式无效', 502)
    const entries=response.items.map(validateEntry)
    if(new Set(entries.map(entry=>entry.id)).size!==entries.length)throw new ApiError('日程列表包含重复 ID，无法核查',502)
    return entries
  },
  async updateSchedule(entry: ScheduleEntry, value: ScheduleChange) {
    const updated=validateEntry(await request<ScheduleEntry>(`/schedule/${encodeURIComponent(entry.id)}`, {
      method:'PATCH',signal:AbortSignal.timeout(30000),headers:{'Content-Type':'application/json'},body:JSON.stringify(value),
    }))
    if(!matchesScheduleChange(updated,entry,value))throw new ApiError('日程响应与提交内容不一致，需要重新核查',502)
    return updated
  },
  async cancelSchedule(id: string) {
    const response=await fetch(`/api/schedule/${encodeURIComponent(id)}`,{method:'DELETE',signal:AbortSignal.timeout(30000),headers:{Accept:'application/json'}})
    if(response.status===204)return
    const payload=await response.json().catch(()=>null)
    if(!response.ok)throw new ApiError(payload?.error?.message||payload?.detail?.error?.message||`请求失败（${response.status}）`,response.status)
    throw new ApiError('取消接口未返回预期的 204，需要核查结果',502)
  },
  async createSchedule(value: ScheduleRequest) {
    const response = await request<{ entry: ScheduleEntry; reminders: unknown[] }>('/schedule', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) })
    return validateEntry(response.entry)
  },
}
