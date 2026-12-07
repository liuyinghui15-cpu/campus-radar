/** M1 read-only transport. No API failure is replaced with demonstration data. */
export const apiMode = import.meta.env.VITE_DATA_MODE === 'api'

export interface PreviewItem {
  id: string; kind: string; category: string; title: string; subtitle: string
  source: string; date: string; time: string | null; start: string | null; end: string | null
  due: string | null; venue: string | null; eligibility: string | null
  review: string[]; summary: string; evidence: { field: string; quote: string }[]
  conflict: boolean; stamp: string; lifecycle?: string; userStatus?: string
  actionUrl?: string | null; revision?: number | null; updatedAt?: string | null
}
export interface PreviewSource {
  label: string; type: string; subject: string; sent: string; body: string
}
export interface SyncSnapshot {
  status: string; mode: string; demo_reference_at: string | null
  last_success_at: string | null; error: { code: string; message: string } | null
}
interface LegacyEvent {
  id: string; title: string; category?: string | null
  start_at: string | null; end_at: string | null; registration_deadline: string | null
  venue: string | null; eligibility_text: string | null; registration_url: string | null
  review_reasons: string[]; lifecycle_status: string; user_status: string
  source_ids: string[]; evidence: { field: string; quote: string }[]
  match_info?: { time_conflict?: string }; updated_at?: string; revision?: number
}
interface SourcePayload {
  source_id: string; subject: string; sent_at: string | null; body_text: string
  source_type?: string; channel_label?: string
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, { ...init, headers: { Accept: 'application/json', ...init?.headers } })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(payload?.error?.message || payload?.detail?.error?.message || `请求失败（${response.status}）`, response.status)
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
  return { label: source.channel_label || '邮件来源', type: source.source_type || '邮箱', subject: source.subject,
    sent: source.sent_at ? `${date(source.sent_at)} ${clock(source.sent_at)}` : '发送时间未知', body: source.body_text }
}
function itemView(event: LegacyEvent): PreviewItem {
  if (!event.id || !Array.isArray(event.source_ids) || !Array.isArray(event.review_reasons) || !Array.isArray(event.evidence)) {
    throw new ApiError('事项响应缺少必需字段，无法安全展示', 502)
  }
  return {
    id: event.id, kind: '活动', category: event.category || '未分类', title: event.title, subtitle: '',
    source: event.source_ids[0] || '', date: date(event.start_at),
    time: event.start_at ? `${clock(event.start_at)}${event.end_at ? ' — ' + clock(event.end_at) : ' · 结束时间未知'}` : null,
    start: event.start_at, end: event.end_at,
    due: event.registration_deadline ? `${date(event.registration_deadline)} ${clock(event.registration_deadline)}` : null,
    venue: event.venue, eligibility: event.eligibility_text, actionUrl: event.registration_url,
    review: event.review_reasons, summary: '', evidence: event.evidence,
    conflict: event.match_info?.time_conflict === 'conflict', stamp: '', lifecycle: event.lifecycle_status,
    userStatus: event.user_status, revision: event.revision ?? null, updatedAt: event.updated_at ?? null,
  }
}

export const api = {
  async capabilities() {
    try { return await request<{ data_mode: string; features: Record<string, string> }>('/capabilities') }
    catch (error) { if (error instanceof ApiError && error.status === 404) return null; throw error }
  },
  async list(query: string) {
    const response = await request<{ items: LegacyEvent[]; mode: string; demo_reference_at: string | null }>(`/events?${new URLSearchParams(query ? { q: query } : {})}`)
    if (!Array.isArray(response.items)) throw new ApiError('列表响应缺少 items 数组', 502)
    const items = response.items.map(itemView)
    const ids = [...new Set(response.items.flatMap(item => item.source_ids))]
    const sources = Object.fromEntries(await Promise.all(ids.map(async id => [id, await api.source(id)]))) as Record<string, PreviewSource>
    // Missing evidence stays explicitly missing; never substitute a demonstration source.
    sources[''] = { label: '来源缺失', type: '未知', subject: '未提供来源', sent: '发送时间未知', body: '此事项未提供可读取的来源原文。' }
    return { items, sources, mode: response.mode, reference: response.demo_reference_at }
  },
  async detail(id: string) { return itemView(await request<LegacyEvent>(`/events/${encodeURIComponent(id)}`)) },
  async source(id: string) { return sourceView(await request<SourcePayload>(`/sources/${encodeURIComponent(id)}`)) },
  syncStatus() { return request<SyncSnapshot>('/sync/status') },
  sync() { return request<{ job_id: string; status: string }>('/sync', { method: 'POST' }) },
}
