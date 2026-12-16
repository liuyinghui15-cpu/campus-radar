import type { PreviewItem } from './api'
import type { CapabilitySnapshot } from './connections'
import type { ScheduleEntry } from './personal-time'
import type { Reminder } from './notifications'
import { localWithOffset, offsetAt } from './personal-time'

export interface ReminderRequest {
  item_id: string; schedule_id: string | null; item_revision: number
  channel: 'in_app' | 'email' | 'web_push'; due_at: string
}
export interface ReminderDraft { local: string; offset: string; channel: string; schedule: string }
export function canSetReminder(item: PreviewItem) {
  return !item.changeCandidate&&!item.changeWarning&&item.lifecycle==='active'&&Number.isSafeInteger(item.revision)&&
    (item.revision??0)>0&&['activity','learning_task','teaching_change','campus_affair','general_notice'].includes(item.rawKind||'')
}
export function reminderDraftAt(instant: string,timezone: string) {
  const offset=offsetAt(instant,timezone),minutes=(Number(offset.slice(1,3))*60+Number(offset.slice(4)))*(offset[0]==='-'?-1:1)
  return {local:new Date(Date.parse(instant)+minutes*60000).toISOString().slice(0,19),offset}
}
export function prepareReminder(item: PreviewItem,draft: ReminderDraft,entries: ScheduleEntry[],caps: CapabilitySnapshot,reference: string,hasPushDevice=false): ReminderRequest {
  if(caps.features.notifications!=='ready'||caps.features.items!=='ready'||!canSetReminder(item))throw new Error('事项或提醒能力尚未核实，请重新读取并核对来源。')
  const channel=draft.channel
  const emailReady=channel==='email'&&caps.features.email_push==='ready'
  const pushReady=channel==='web_push'&&caps.features.web_push==='ready'&&hasPushDevice
  if(channel!=='in_app'&&!emailReady&&!pushReady)throw new Error('所选提醒渠道尚未开通。')
  const due_at=localWithOffset(draft.local,draft.offset)
  if(!Number.isFinite(Date.parse(reference))||Date.parse(due_at)<=Date.parse(reference))throw new Error('提醒时间必须晚于当前时间；合成模式按演示参照时间核对。')
  if(draft.schedule){
    const entry=entries.find(e=>e.id===draft.schedule)
    if(caps.features.schedule!=='ready'||!entry||entry.item_id!==item.id||entry.item_revision!==item.revision||
      entry.entry_type!=='accepted_item'||!['confirmed','tentative'].includes(entry.status))throw new Error('所选日程不属于当前事项版本，或已取消，请重新读取。')
  }
  return {item_id:item.id,schedule_id:draft.schedule||null,item_revision:item.revision!,channel,due_at}
}
export function matchesReminder(value: Pick<Reminder,'item_id'|'schedule_id'|'item_revision'|'channel'|'due_at'>,request: Pick<Reminder,'item_id'|'schedule_id'|'item_revision'|'channel'|'due_at'>) {
  return value.item_id===request.item_id&&value.schedule_id===request.schedule_id&&value.item_revision===request.item_revision&&
    value.channel===request.channel&&Date.parse(value.due_at)===Date.parse(request.due_at)
}
export function sameReminder(a: Reminder,b: Reminder) {
  return a.id===b.id&&matchesReminder(a,b)&&a.status===b.status&&a.delivery_status===b.delivery_status
}
