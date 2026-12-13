import { validInstant, validInterval, weekDays, zonedParts } from './personal-time'
import type { ScheduleEntry } from './personal-time'
import type { PreviewItem } from './api'

export interface TodayRow {
  key: string
  at: string
  title: string
  type: 'deadline' | 'activity' | 'notice' | 'schedule'
  itemId?: string
  entryId?: string
  end?: string | null
  status: string
  overdue: boolean
  ongoing: boolean
}
export interface TodayConflict { key: string; titles: string[]; itemId?: string }
export function buildToday(items: PreviewItem[], entries: ScheduleEntry[], reference: string, timezone: string) {
  if (!validInstant(reference)) throw new Error('缺少有效参照时间，无法生成今日概览')
  const now = Date.parse(reference), today = zonedParts(reference, timezone).key
  const days = weekDays(reference, 0, timezone)
  const visible = items.filter(item => item.lifecycle !== 'cancelled' && item.lifecycle !== 'ended' &&
    item.userStatus !== 'ignored' && item.userStatus !== 'completed')
  const activeEntries = entries.filter(entry => entry.status !== 'cancelled')
  const overlapsWeek = (start: string, end: string) => Date.parse(end) > now &&
    zonedParts(start, timezone).key <= days[6] && zonedParts(end, timezone).key >= today
  const accepted = new Set(activeEntries.filter(entry => entry.item_id).map(entry => entry.item_id))
  const rows: TodayRow[] = []
  for (const entry of activeEntries) {
    if (!validInterval(entry.start_at, entry.end_at) || !overlapsWeek(entry.start_at, entry.end_at)) continue
    rows.push({ key: 'schedule:' + entry.id, at: entry.start_at, end: entry.end_at, title: entry.title,
      type: 'schedule', entryId: entry.id, itemId: entry.item_id || undefined,
      status: entry.status === 'tentative' ? '暂定安排' : '已确认安排', overdue: false, ongoing: Date.parse(entry.start_at) <= now })
  }
  for (const item of visible) {
    const start = validInstant(item.start) ? item.start : null
    const end = validInterval(item.start, item.end) ? item.end! : null
    const due = validInstant(item.dueAt) ? item.dueAt : null
    if (due) {
      const overdue = Date.parse(due) < now
      const pendingTask = item.rawKind === 'learning_task' || (item.rawKind === 'campus_affair' && item.relevance === 'action_required')
      const missedRegistration = item.rawKind === 'activity' && start && Date.parse(start) >= now && zonedParts(start, timezone).key <= days[6]
      if ((!overdue && zonedParts(due, timezone).key <= days[6]) || (overdue && (pendingTask || missedRegistration))) {
        rows.push({ key: 'deadline:' + item.id, at: due, title: item.title,
          type: 'deadline', itemId: item.id, status: item.rawKind === 'activity' ? '报名截止' : '提交截止',
          overdue, ongoing: false })
      }
    }
    const timedNotice = item.rawKind === 'teaching_change' || item.rawKind === 'campus_affair'
    if ((!timedNotice && item.rawKind !== 'activity') || !start || (item.rawKind === 'activity' && accepted.has(item.id))) continue
    if ((end ? overlapsWeek(start, end) : Date.parse(start) >= now && zonedParts(start, timezone).key <= days[6])) {
      rows.push({ key: 'item:' + item.id, at: start, end, title: item.title, type: timedNotice ? 'notice' : 'activity', itemId: item.id,
        status: item.rawKind === 'teaching_change' ? '教学变更待核查' : item.rawKind === 'campus_affair' ? '校园事务时间' : item.lifecycle !== 'active' ? '生命周期待确认' : end ? '活动开始' : '结束时间待确认',
        overdue: false, ongoing: Date.parse(start) <= now })
    }
  }
  rows.sort((a, b) => Number(b.overdue) - Number(a.overdue) || Date.parse(a.at) - Date.parse(b.at) || a.key.localeCompare(b.key))
  const confirmed = activeEntries.filter(entry => entry.status === 'confirmed' && validInterval(entry.start_at, entry.end_at))
  const conflicts: TodayConflict[] = []
  for (let i = 0; i < confirmed.length; i++) for (let j = i + 1; j < confirmed.length; j++) {
    const a = confirmed[i], b = confirmed[j]
    if (overlapsWeek(a.start_at, a.end_at) && overlapsWeek(b.start_at, b.end_at) &&
        Date.parse(a.start_at) < Date.parse(b.end_at) && Date.parse(b.start_at) < Date.parse(a.end_at)) {
      conflicts.push({ key: a.id + ':' + b.id, titles: [a.title, b.title], itemId: a.item_id || b.item_id || undefined })
    }
  }
  for (const item of visible) {
    if (item.rawKind !== 'activity' || item.lifecycle !== 'active' || accepted.has(item.id) ||
        !validInterval(item.start, item.end) || !overlapsWeek(item.start!, item.end!)) continue
    for (const entry of confirmed) {
      if (Date.parse(item.start!) < Date.parse(entry.end_at) && Date.parse(entry.start_at) < Date.parse(item.end!)) {
        conflicts.push({ key: item.id + ':' + entry.id, titles: [item.title, entry.title], itemId: item.id })
      }
    }
  }
  const unknown = visible.filter(item => item.rawKind === 'activity' ? !validInterval(item.start, item.end)
    : (item.rawKind === 'learning_task' || item.relevance === 'action_required') && !validInstant(item.dueAt) && !validInstant(item.start))
  const discovery = visible.filter(item => item.rawKind === 'activity' && (!validInterval(item.start, item.end) || Date.parse(item.end!) > now))
  const occupied = days.map(day => activeEntries.some(entry => validInterval(entry.start_at, entry.end_at) &&
    zonedParts(entry.start_at, timezone).key <= day && zonedParts(entry.end_at, timezone).key >= day &&
    !(zonedParts(entry.end_at, timezone).key === day && zonedParts(entry.end_at, timezone).hour === 0)) ||
    rows.some(row => zonedParts(row.at, timezone).key === day))
  return { reference, timezone, today, days, rows, conflicts, unknown, discovery, occupied }
}
