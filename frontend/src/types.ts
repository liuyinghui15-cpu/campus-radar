export type DataMode = 'fixture' | 'api'
export type ReviewStatus = 'ready' | 'needs_review'
export type LifecycleStatus = 'active' | 'cancelled' | 'ended' | 'unknown'
export type UserStatus = 'undecided' | 'interested' | 'ignored' | 'completed'

export interface Evidence {
  source_id: string
  field: string
  quote: string
}

export interface Item {
  id: string
  revision: number | null
  updated_at: string
  kind: 'activity' | 'learning_task' | 'teaching_change' | 'campus_affair' | 'general_notice'
  relevance: 'action_required' | 'opportunity' | 'informational' | 'unknown'
  title: string
  summary: string
  category: string | null
  start_at: string | null
  end_at: string | null
  due_at: string | null
  venue: string | null
  eligibility_text: string | null
  action_url: string | null
  lifecycle_status: LifecycleStatus
  review_status: ReviewStatus
  review_reasons: string[]
  user_status: UserStatus
  source_ids: string[]
  evidence: Evidence[]
  match_info?: { time_conflict: 'free' | 'conflict' | 'unknown'; eligibility_status: 'eligible' | 'ineligible' | 'unknown'; reasons: string[] }
}

export interface Source {
  source_id: string
  source_type: string
  channel_label: string
  subject: string
  sent_at: string | null
  received_at: string | null
  body_text: string
  links: string[]
  synced_at: string | null
  data_mode: DataMode
}

export interface SyncStatus {
  status: 'idle' | 'running' | 'succeeded' | 'failed'
  last_success_at: string | null
  pending_count: number
  error: { code: string; message: string } | null
  mode: DataMode
  demo_reference_at: string | null
  job_id: string | null
}

export interface ItemListResponse { items: Item[]; total: number; last_sync_at: string | null; data_mode?: DataMode; mode?: DataMode; demo_reference_at?: string | null }
export interface SourceResponse extends Source { folder?: string; extract_status?: string }
