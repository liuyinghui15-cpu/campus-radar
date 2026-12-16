import { validInstant } from './personal-time'

export interface PushDevice {
  id: string
  status: 'active' | 'invalid'
  created_at: string
  failure_count: number
}

const record = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)

export function validatePushDevice(value: unknown): PushDevice {
  if (!record(value) || typeof value.id !== 'string' || !/^sub_[0-9a-f]{20}$/.test(value.id) ||
      (value.status !== 'active' && value.status !== 'invalid') ||
      typeof value.created_at !== 'string' || !validInstant(value.created_at) ||
      typeof value.failure_count !== 'number' || !Number.isSafeInteger(value.failure_count) || value.failure_count < 0) {
    throw new Error('无法核实推送订阅')
  }
  return { id: value.id, status: value.status, created_at: value.created_at, failure_count: value.failure_count }
}

export function validatePushDevices(value: unknown): PushDevice[] {
  if (!record(value) || !Array.isArray(value.items) || value.total !== value.items.length) {
    throw new Error('推送订阅列表格式无效')
  }
  const items = value.items.map(validatePushDevice)
  if (new Set(items.map(item => item.id)).size !== items.length) throw new Error('推送订阅列表含重复记录')
  return items
}

export function validatePushKey(value: unknown): Uint8Array<ArrayBuffer> {
  if (!record(value) || typeof value.public_key !== 'string' || !/^[A-Za-z0-9_-]{87}=?$/.test(value.public_key)) {
    throw new Error('浏览器推送公钥格式无效')
  }
  const decoded = atob(value.public_key.replaceAll('-', '+').replaceAll('_', '/'))
  const bytes = Uint8Array.from(decoded, char => char.charCodeAt(0))
  if (bytes.length !== 65 || bytes[0] !== 4) throw new Error('浏览器推送公钥格式无效')
  return bytes
}

export function browserPushSupport() {
  return window.isSecureContext && 'serviceWorker' in navigator &&
    'PushManager' in window && 'Notification' in window
}

const scope = import.meta.env.BASE_URL
const script = new URL(scope + 'baymuse-push-worker.js', location.origin).href

export async function currentPushSubscription() {
  if (!browserPushSupport()) return null
  const registration = await navigator.serviceWorker.getRegistration(scope)
  return registration?.active?.scriptURL === script ? registration.pushManager.getSubscription() : null
}

export async function subscribeBrowser(applicationServerKey: Uint8Array<ArrayBuffer>): Promise<PushSubscription> {
  const existing = await navigator.serviceWorker.getRegistration(scope)
  if (existing?.active && existing.active.scriptURL !== script) throw new Error('当前站点已有其他服务工作线程')
  const registration = await navigator.serviceWorker.register(script, { scope })
  const ready = await new Promise<ServiceWorkerRegistration>((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error('浏览器推送服务启动超时，请稍后再试')), 8000)
    void navigator.serviceWorker.ready.then(value => {
      clearTimeout(timeout)
      if (value.scope === registration.scope && value.active?.scriptURL === script) resolve(value)
      else reject(new Error('无法确认浏览器推送服务已启动'))
    })
  })
  const current = await ready.pushManager.getSubscription()
  if (!current) return ready.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey })
  const previousKey = current.options.applicationServerKey
  if (previousKey && (previousKey.byteLength !== applicationServerKey.length ||
    new Uint8Array(previousKey).some((byte, index) => byte !== applicationServerKey[index]))) {
    throw new Error('推送公钥已变更，请先撤销此浏览器的订阅，再重新启用')
  }
  return current
}
