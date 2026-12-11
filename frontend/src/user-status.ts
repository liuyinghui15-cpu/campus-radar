export const userStatusLabels = {
  undecided: '待处理', interested: '已关注', ignored: '已忽略', completed: '已完成',
} as const
export type UserStatus = keyof typeof userStatusLabels
export function isUserStatus(value: unknown): value is UserStatus {
  return typeof value === 'string' && Object.hasOwn(userStatusLabels, value)
}
export function userStatusLabel(value: unknown) {
  return isUserStatus(value) ? userStatusLabels[value] : '未知状态'
}
interface StatusItem { id: string; userStatus?: unknown }
type Phase = 'idle' | 'saving' | 'verifying' | 'error' | 'uncertain'
interface StatusRecord {
  status: UserStatus | null
  phase: Phase
  intent: UserStatus | null
  message: string
  barrier: number
  blocked: boolean
  abort?: AbortController
}

/** Per-item writes and read barriers keep late GETs from replacing a newer confirmed state. */
export class UserStatusStore {
  private records = new Map<string, StatusRecord>()
  private clock = 0
  private disposed = false
  constructor(private transport: {
    read: (id: string, signal: AbortSignal) => Promise<StatusItem>
    write: (id: string, status: UserStatus, signal: AbortSignal) => Promise<StatusItem>
    canWrite: () => boolean
    changed: (id: string, value: Readonly<StatusRecord>) => void
  }) {}
  epoch() { return this.clock }
  view(id: string) {
    let record = this.records.get(id)
    if (!record) {
      record = { status: null, phase: 'idle', intent: null, message: '', barrier: 0, blocked: false }
      this.records.set(id, record)
    }
    return record
  }
  ingest<T extends StatusItem>(item: T, readEpoch: number): T {
    const record = this.view(item.id)
    if (record.barrier <= readEpoch && !['saving', 'verifying', 'uncertain'].includes(record.phase)) {
      record.status = isUserStatus(item.userStatus) ? item.userStatus : null
    }
    return { ...item, userStatus: record.status ?? undefined }
  }
  private notify(id: string, record: StatusRecord) {
    if (!this.disposed) this.transport.changed(id, record)
  }
  private validate(item: StatusItem, id: string, expected?: UserStatus) {
    if (item.id !== id || !isUserStatus(item.userStatus) || (expected && item.userStatus !== expected)) {
      throw new Error('状态响应与事项或所选状态不一致，保存结果尚未确认')
    }
    return item.userStatus
  }
  private async timed<T>(record: StatusRecord, action: (signal: AbortSignal) => Promise<T>) {
    const abort = new AbortController()
    record.abort = abort
    const timer = setTimeout(() => abort.abort(), 15000)
    try { return await action(abort.signal) }
    finally { clearTimeout(timer); if (record.abort === abort) record.abort = undefined }
  }
  async save(id: string, value: unknown) {
    const record = this.view(id)
    if (this.disposed || !this.transport.canWrite() || !isUserStatus(value) || record.status === null ||
        record.blocked || ['saving', 'verifying', 'uncertain'].includes(record.phase) || value === record.status) return
    record.intent = value; record.phase = 'saving'; record.barrier = ++this.clock
    record.message = `正在保存为${userStatusLabel(value)}；当前仍显示${userStatusLabel(record.status)}。`
    this.notify(id, record)
    try {
      const item = await this.timed(record, signal => this.transport.write(id, value, signal))
      if (this.disposed) return
      record.status = this.validate(item, id, value)
      record.phase = 'idle'; record.intent = null; record.barrier = ++this.clock
      record.message = `个人状态已保存：${userStatusLabel(record.status)}。`
      this.notify(id, record)
    } catch (cause) {
      if (this.disposed) return
      const error = cause as { status?: number; message?: string }
      record.barrier = ++this.clock
      if ((error.status && error.status >= 400 && error.status < 500) || error.status === 501) {
        record.phase = 'error'; record.blocked = error.status === 501
        record.message = record.blocked ? '当前服务尚未开放个人状态保存，仍显示已读取的状态。'
          : `未能保存为${userStatusLabel(value)}：${error.message || '请求被拒绝'}。仍显示已读取的状态。`
        this.notify(id, record)
      } else {
        record.phase = 'uncertain'; record.message = '保存结果尚未确认，请核查当前状态；不会自动再次提交。'
        this.notify(id, record)
        await this.verify(id)
      }
    }
  }
  async retry(id: string) {
    const record = this.view(id)
    if (record.phase === 'error' && record.intent) await this.save(id, record.intent)
  }
  async verify(id: string) {
    const record = this.view(id)
    if (this.disposed || !this.transport.canWrite() || ['saving', 'verifying'].includes(record.phase)) return
    record.phase = 'verifying'; record.barrier = ++this.clock
    record.message = '正在核查当前个人状态…'; this.notify(id, record)
    try {
      const item = await this.timed(record, signal => this.transport.read(id, signal))
      if (this.disposed) return
      record.status = this.validate(item, id)
      record.barrier = ++this.clock
      const matches = !record.intent || record.status === record.intent
      record.phase = matches ? 'idle' : 'error'
      record.message = record.blocked ? `当前状态：${userStatusLabel(record.status)}。保存功能尚未开放。`
        : matches ? `已核查当前个人状态：${userStatusLabel(record.status)}。`
          : `当前状态：${userStatusLabel(record.status)}；上次保存为${userStatusLabel(record.intent)}未确认，请核对后重新选择。`
      if (matches) record.intent = null
    } catch (cause) {
      if (this.disposed) return
      record.phase = 'uncertain'; record.barrier = ++this.clock
      record.message = '当前状态尚无法核查：' + ((cause as Error).message || '读取失败') + '。请先重新读取，不要重复保存。'
    }
    this.notify(id, record)
  }
  dispose() {
    this.disposed = true
    for (const record of this.records.values()) record.abort?.abort()
  }
}
