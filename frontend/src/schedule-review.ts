import type { PreviewItem } from './api'
import type { ScheduleEntry } from './personal-time'
import { localWithOffset, validInterval } from './personal-time'

export interface ScheduleChange { title: string; start_at: string; end_at: string; item_revision?: number }
export function sameScheduleSnapshot(a: ScheduleEntry,b: ScheduleEntry) {
  return a.id===b.id&&a.entry_type===b.entry_type&&a.item_id===b.item_id&&a.item_revision===b.item_revision&&
    a.title===b.title&&a.status===b.status&&a.start_at===b.start_at&&a.end_at===b.end_at&&a.updated_at===b.updated_at
}
export function matchesScheduleChange(actual: ScheduleEntry,original: ScheduleEntry,value: ScheduleChange) {
  return actual.id===original.id&&actual.entry_type===original.entry_type&&actual.item_id===original.item_id&&
    actual.item_revision===(value.item_revision??original.item_revision)&&actual.status===original.status&&
    actual.title===value.title&&Date.parse(actual.start_at)===Date.parse(value.start_at)&&Date.parse(actual.end_at)===Date.parse(value.end_at)
}
export function scheduleEditBlock(entry: ScheduleEntry,item?: PreviewItem|null) {
  if(entry.status==='cancelled')return '这项安排已经取消，请重新读取。'
  if(entry.entry_type!=='accepted_item')return ''
  if(!item||item.id!==entry.item_id||item.rawKind!=='activity'||item.lifecycle!=='active'||item.changeCandidate||item.changeWarning)
    return '关联事项暂无法确认，修改仍只预览；请先核对事项与来源。'
  if(item.revision!==entry.item_revision&&scheduleUpdateState(entry,item)!=='pending')return '事项版本与原确认版本不同，修改仍只预览；接受事项更新尚未开放，个人安排与提醒尚未更新。'
  return ''
}
export function scheduleUpdateState(entry: ScheduleEntry,item?: PreviewItem|null) {
  if(entry.entry_type!=='accepted_item')return 'not_applicable'
  if(!item||item.id!==entry.item_id||!Number.isSafeInteger(entry.item_revision)||
    (entry.item_revision??0)<1||!Number.isSafeInteger(item.revision)||(item.revision??0)<1)return 'unknown'
  const latest=item.revision!,saved=entry.item_revision!
  if(latest>saved)return 'pending'
  return latest===saved?'current':'inconsistent'
}
export interface ScheduleDraft { title: string; start: string; end: string; offset: string; endOffset: string }
export function prepareScheduleChange(entry: ScheduleEntry,draft: ScheduleDraft,item?: PreviewItem) {
  if(entry.status==='cancelled')throw new Error('该安排已取消，请重新读取日程')
  if(!draft.title.trim()||draft.title.trim().length>300)throw new Error('请填写不超过300字的安排名称')
  const start_at=localWithOffset(draft.start,draft.offset),end_at=localWithOffset(draft.end,draft.endOffset)
  if(!validInterval(start_at,end_at))throw new Error('结束时间必须晚于开始时间')
  let item_revision: number|undefined
  if(entry.entry_type==='accepted_item'){
    if(!item||item.id!==entry.item_id||item.rawKind!=='activity'||item.lifecycle!=='active'||
      !Number.isInteger(item.revision)||(item.revision??0)<1)throw new Error('关联事项已变更或暂无法核查，请先查看原文')
    item_revision=item.revision!
  }
  return {title:draft.title.trim(),start_at,end_at,...(item_revision?{item_revision}:{}),
    timeChanged:Date.parse(start_at)!==Date.parse(entry.start_at)||Date.parse(end_at)!==Date.parse(entry.end_at)}
}
