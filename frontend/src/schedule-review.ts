import type { PreviewItem } from './api'
import type { ScheduleEntry } from './personal-time'
import { localWithOffset, validInterval } from './personal-time'

// Backend repairs #31/#32 are merged; writes remain closed until A verifies
// the edit/cancel flow over HTTP. This batch has no PATCH/DELETE transport.
export const scheduleMutationsEnabled=false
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
