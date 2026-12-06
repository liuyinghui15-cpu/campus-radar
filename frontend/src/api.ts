import { demoItems, demoSource, demoSync } from './data'
import type { DataMode, Item, ItemListResponse, SourceResponse, SyncStatus } from './types'

const mode: DataMode = (import.meta.env.VITE_DATA_MODE || 'fixture') === 'api' ? 'api' : 'fixture'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, { ...init, headers: { Accept: 'application/json', ...(init?.headers || {}) } })
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error?.message || body?.detail?.error?.message || `请求失败（${response.status}）`)
  return body as T
}

export function dataMode(): DataMode { return mode }

/** Keep the legacy M1 events API honest while presenting the shared Item shape. */
function legacyEventToItem(raw: Record<string, any>): Item {
  return {
    id: String(raw.id), revision: typeof raw.revision === 'number' ? raw.revision : null,
    updated_at: raw.updated_at || '', kind: 'activity', relevance: 'unknown',
    title: raw.title || '', summary: '', category: raw.category || null,
    start_at: raw.start_at || null, end_at: raw.end_at || null, due_at: raw.registration_deadline || null,
    venue: raw.venue || null, eligibility_text: raw.eligibility_text || null, action_url: raw.registration_url || null,
    lifecycle_status: raw.lifecycle_status === 'scheduled' ? 'active' : (raw.lifecycle_status || 'unknown'),
    review_status: raw.review_status === 'needs_review' ? 'needs_review' : 'ready',
    review_reasons: Array.isArray(raw.review_reasons) ? raw.review_reasons : [],
    user_status: raw.user_status || 'undecided', source_ids: Array.isArray(raw.source_ids) ? raw.source_ids : [],
    evidence: Array.isArray(raw.evidence) ? raw.evidence : [], match_info: raw.match_info || undefined,
  }
}

export async function listItems(filters: { q?: string; category?: string }): Promise<ItemListResponse> {
  if (mode === 'fixture') {
    const q = filters.q?.trim().toLowerCase() || ''
    const category = filters.category || 'all'
    const items = demoItems.filter((item) => (!q || `${item.title} ${item.summary} ${item.venue || ''}`.toLowerCase().includes(q)) && (category === 'all' || item.category === category))
    return { items, total: items.length, last_sync_at: null, data_mode: 'fixture', demo_reference_at: '2026-12-07T08:00:00+08:00' }
  }
  const query = new URLSearchParams()
  if (filters.q) query.set('q', filters.q)
  if (filters.category && filters.category !== 'all') query.set('category', filters.category)
  const result = await request<Record<string, any>>(`/events?${query}`)
  const items = Array.isArray(result.items) ? result.items.map(legacyEventToItem) : []
  return { items, total: typeof result.total === 'number' ? result.total : items.length, last_sync_at: result.last_sync_at || null, data_mode: 'api', demo_reference_at: result.demo_reference_at || null }
}

export async function getItem(id: string): Promise<Item> {
  if (mode === 'fixture') return demoItems.find((item) => item.id === id) || demoItems[0]
  const event = await request<Record<string, any>>(`/events/${encodeURIComponent(id)}`)
  return legacyEventToItem(event)
}

export async function getSource(id: string): Promise<SourceResponse> {
  if (mode === 'fixture') return demoSource
  const source = await request<Record<string, any>>(`/sources/${encodeURIComponent(id)}`)
  return { ...source, source_type: source.source_type || 'email', channel_label: source.channel_label || '', data_mode: 'api' } as unknown as SourceResponse
}

export async function getSyncStatus(): Promise<SyncStatus> {
  if (mode === 'fixture') return demoSync
  return request<SyncStatus>('/sync/status')
}

export async function triggerSync(): Promise<{ job_id: string; status: string }> {
  if (mode === 'fixture') return { job_id: 'fixture-no-sync', status: 'idle' }
  return request('/sync', { method: 'POST' })
}
