import type { PreviewItem } from './api'

export interface ScheduleEntry {
  id: string; item_id: string | null; item_revision: number | null
  entry_type: 'course' | 'personal' | 'accepted_item'; title: string
  start_at: string; end_at: string; status: 'confirmed' | 'tentative' | 'cancelled'
  review_reasons: string[]; updated_at: string
}
export interface Preferences {
  interests: string[]; goals: string[]; background_text: string
  available_intervals: { start_at: string; end_at: string }[]
  quiet_hours: { enabled: boolean; start: string; end: string }
  commute_buffer_minutes: number; timezone: string
}
export interface ScheduleRequest {
  entry_type: ScheduleEntry['entry_type']; title: string; start_at: string; end_at: string
  item_id?: string; item_revision?: number; reminders: never[]
}
export function validInstant(value: unknown): value is string {
  return typeof value === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value))
}
export function validInterval(start: unknown, end: unknown): boolean {
  return validInstant(start) && validInstant(end) && Date.parse(start) < Date.parse(end)
}
export function validateEntry(entry: ScheduleEntry): ScheduleEntry {
  if (!entry || typeof entry.id !== 'string' || !entry.id || typeof entry.title !== 'string' ||
      !['course', 'personal', 'accepted_item'].includes(entry.entry_type) ||
      !['confirmed', 'tentative', 'cancelled'].includes(entry.status) || !validInterval(entry.start_at, entry.end_at) ||
      (entry.entry_type === 'accepted_item' && (typeof entry.item_id !== 'string' || !Number.isInteger(entry.item_revision) || (entry.item_revision ?? 0) < 1))) {
    throw new Error('日程响应格式无效，无法确认保存结果')
  }
  return entry
}
export function validatePreferences(value: Preferences): Preferences {
  if (!value || !Array.isArray(value.interests) || !value.interests.every(v => typeof v === 'string') ||
      !Array.isArray(value.goals) || !value.goals.every(v => typeof v === 'string') ||
      typeof value.background_text !== 'string' || typeof value.timezone !== 'string' || !value.timezone ||
      !Number.isInteger(value.commute_buffer_minutes) || value.commute_buffer_minutes < 0 || value.commute_buffer_minutes > 1440 ||
      !Array.isArray(value.available_intervals) || !value.available_intervals.every(v => validInterval(v?.start_at, v?.end_at)) ||
      typeof value.quiet_hours?.enabled !== 'boolean' || !/^\d{2}:\d{2}$/.test(value.quiet_hours.start) ||
      !/^\d{2}:\d{2}$/.test(value.quiet_hours.end)) throw new Error('个人偏好响应格式无效')
  new Intl.DateTimeFormat('zh-CN', { timeZone: value.timezone }).format()
  return value
}
export function canAccept(item: PreviewItem): boolean {
  return !item.changeCandidate && !item.changeWarning && item.rawKind === 'activity' && item.lifecycle === 'active' && Number.isInteger(item.revision) &&
    (item.revision ?? 0) > 0 && validInterval(item.start, item.end)
}
export function existingAcceptance(entries: ScheduleEntry[], item: PreviewItem) {
  return entries.find(e => e.entry_type === 'accepted_item' && e.item_id === item.id && e.status !== 'cancelled')
}
export function confirmedOverlaps(entries: ScheduleEntry[], start: string, end: string) {
  return entries.filter(e => e.status === 'confirmed' && Date.parse(start) < Date.parse(e.end_at) && Date.parse(e.start_at) < Date.parse(end))
}
export function localWithOffset(local: string, offset: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(local)
  const zone = /^([+-])(\d{2}):(\d{2})$/.exec(offset)
  if (!match || !zone || Number(zone[2]) > 14 || Number(zone[3]) > 59 || (zone[2] === '14' && zone[3] !== '00')) throw new Error('请填写完整日期、时间和有效时区偏移')
  const [year, month, day, hour, minute, second] = match.slice(1).map(v => Number(v || 0))
  const check = new Date(Date.UTC(year, month - 1, day, hour, minute, second))
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day || check.getUTCHours() !== hour || check.getUTCMinutes() !== minute || check.getUTCSeconds() !== second) throw new Error('日期或时间无效')
  return `${local.length === 16 ? local + ':00' : local}${offset}`
}
export function intervalForm(interval: { start_at: string; end_at: string }) {
  const split = (value: string) => ({ local: value.slice(0, 16), offset: value.endsWith('Z') ? '+00:00' : value.slice(-6) })
  return { start: split(interval.start_at).local, end: split(interval.end_at).local, offset: split(interval.start_at).offset, endOffset: split(interval.end_at).offset }
}
export function offsetAt(value: string, timezone: string): string {
  const name = new Intl.DateTimeFormat('en-US', { timeZone: timezone, timeZoneName: 'longOffset' }).formatToParts(new Date(value)).find(part => part.type === 'timeZoneName')?.value
  if (name === 'GMT') return '+00:00'
  const match = /^GMT([+-]\d{2}:\d{2})$/.exec(name || '')
  if (!match) throw new Error('无法确定时区偏移，请核对时区设置')
  return match[1]
}
export function zonedParts(value: string, timezone: string) {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(value))
  const get = (name: string) => parts.find(part => part.type === name)!.value
  return { key: `${get('year')}-${get('month')}-${get('day')}`, hour: Number(get('hour')) + Number(get('minute')) / 60 }
}
export function weekDays(reference: string, offset: number, timezone: string) {
  const day = new Date(zonedParts(reference, timezone).key + 'T12:00:00Z')
  day.setUTCDate(day.getUTCDate() - (day.getUTCDay() + 6) % 7 + offset * 7)
  return Array.from({ length: 7 }, (_, index) => { const next = new Date(day); next.setUTCDate(next.getUTCDate() + index); return next.toISOString().slice(0, 10) })
}
export function calendarSegments(entries: ScheduleEntry[], days: string[], timezone: string) {
  const segments = entries.filter(entry => entry.status !== 'cancelled').flatMap(entry => {
    const start = zonedParts(entry.start_at, timezone), end = zonedParts(entry.end_at, timezone)
    return days.flatMap((key, day) => {
      if (key < start.key || key > end.key || (key === end.key && end.hour === 0)) return []
      return [{ entry, day, start: key === start.key ? start.hour : 0, end: key === end.key ? end.hour : 24, lane: 0, lanes: 1 }]
    })
  })
  // Lay out each connected overlap group side by side so confirmations cannot hide a course.
  for (let day = 0; day < days.length; day++) {
    let group: typeof segments = [], groupEnd = 0
    const flush = () => {
      const laneEnds: number[] = []
      for (const segment of group) {
        let lane = laneEnds.findIndex(end => end <= segment.start)
        if (lane < 0) lane = laneEnds.length
        laneEnds[lane] = segment.end; segment.lane = lane
      }
      for (const segment of group) segment.lanes = laneEnds.length
      group = []
    }
    for (const segment of segments.filter(s => s.day === day).sort((a, b) => a.start - b.start || a.end - b.end)) {
      if (group.length && segment.start >= groupEnd) flush()
      if (!group.length) groupEnd = segment.end
      group.push(segment); groupEnd = Math.max(groupEnd, segment.end)
    }
    flush()
  }
  return segments
}
