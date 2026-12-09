/** Read-only connection snapshots. No credential or connection-management payloads. */
export interface Connection {
  id: string
  source_type: string
  label: string
  status: string
  last_success_at: string | null
  coverage_note: string
}
export interface ConnectionSnapshot {
  items: Connection[]
  data_mode?: 'fixture' | 'real'
}
export interface CapabilitySnapshot {
  data_mode: 'fixture' | 'real'
  features: Record<string, string>
}
const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
export function validateConnections(value: unknown): ConnectionSnapshot {
  if (!object(value) || !Array.isArray(value.items) ||
      (value.data_mode !== undefined && value.data_mode !== 'fixture' && value.data_mode !== 'real')) {
    throw new Error('来源状态响应格式无效，无法确认连接情况')
  }
  const ids = new Set<string>()
  for (const item of value.items) {
    if (!object(item) || typeof item.id !== 'string' || !item.id.trim() || ids.has(item.id) ||
        !['source_type', 'label', 'status', 'coverage_note'].every(key => typeof item[key] === 'string') ||
        !(item.last_success_at === null || (typeof item.last_success_at === 'string' &&
          /^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(item.last_success_at) && Number.isFinite(Date.parse(item.last_success_at))))) {
      throw new Error('来源状态缺少有效的标识、状态或读取时间，无法确认连接情况')
    }
    ids.add(item.id)
  }
  return value as unknown as ConnectionSnapshot
}
export function validateCapabilitySnapshot(value: unknown): CapabilitySnapshot {
  if (!object(value) || (value.data_mode !== 'fixture' && value.data_mode !== 'real') || !object(value.features) ||
      !Object.values(value.features).every(feature => typeof feature === 'string')) {
    throw new Error('能力状态响应格式无效，无法确认可用功能')
  }
  return value as unknown as CapabilitySnapshot
}
