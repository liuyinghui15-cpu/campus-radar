import { validInstant } from './personal-time'

export interface Notification {
  id: string; kind: string; item_id: string | null; title: string; body: string
  created_at: string; read_at: string | null
}
export interface Reminder {
  id: string; item_id: string; schedule_id: string | null; item_revision: number
  channel: string; due_at: string; status: string; delivery_status: string
  last_error: string | null
}
const object=(value: unknown): value is Record<string,unknown>=>value!==null&&typeof value==='object'&&!Array.isArray(value)
const id=(value: unknown): value is string=>typeof value==='string'&&Boolean(value.trim())&&value===value.trim()
const nullableId=(value: unknown)=>value===null||id(value)

export function validateNotification(value: unknown): Notification {
  if(!object(value)||!id(value.id)||!nullableId(value.item_id)||
    typeof value.kind!=='string'||typeof value.title!=='string'||typeof value.body!=='string'||
    !validInstant(value.created_at)||!(value.read_at===null||validInstant(value.read_at))) {
    throw new Error('通知响应格式无效，暂不能核实消息或已读状态')
  }
  return value as unknown as Notification
}
export function validateNotifications(value: unknown): { items: Notification[]; total: number } {
  if(!object(value)||!Array.isArray(value.items)||!Number.isInteger(value.total)||Number(value.total)<value.items.length)throw new Error('通知列表响应无效')
  const items=value.items.map(validateNotification)
  if(new Set(items.map(item=>item.id)).size!==items.length)throw new Error('通知列表含重复标识')
  return {items,total:Number(value.total)}
}
export function validateReminders(value: unknown): Reminder[] {
  if(!object(value)||!Array.isArray(value.items))throw new Error('提醒列表响应无效')
  const items=value.items.map(item=>{
    if(!object(item)||!id(item.id)||!id(item.item_id)||!nullableId(item.schedule_id)||
      !Number.isInteger(item.item_revision)||Number(item.item_revision)<1||!validInstant(item.due_at)||
      !['channel','status','delivery_status'].every(key=>typeof item[key]==='string')||
      !(item.last_error===null||typeof item.last_error==='string'))throw new Error('提醒响应缺少有效事项、版本或状态')
    return item as unknown as Reminder
  })
  if(new Set(items.map(item=>item.id)).size!==items.length)throw new Error('提醒列表含重复标识')
  return items
}
const label=(values: Record<string,string>,key: string,fallback: string)=>Object.hasOwn(values,key)?values[key]:fallback
export function validateReminder(value: unknown): Reminder { return validateReminders({items:[value]})[0] }
export const notificationKind=(kind: string)=>label({reminder:'到点提醒',change:'事项变更',system:'系统消息'},kind,'其他消息')
export const reminderStatus=(status: string)=>label({pending:'等待处理',processing:'处理中',submitted:'已提交',failed:'处理失败',cancelled:'已取消'},status,'状态未知')
export const reminderChannel=(channel: string)=>label({in_app:'站内消息',email:'邮件',web_push:'浏览器推送'},channel,'未知渠道')
export function deliveryLabel(reminder: Pick<Reminder,'channel'|'delivery_status'>): string {
  // Only the local notification write has a reliable receipt in the current backend.
  return reminder.channel==='in_app'&&reminder.delivery_status==='delivered'?'已写入消息中心':'送达情况未知'
}
