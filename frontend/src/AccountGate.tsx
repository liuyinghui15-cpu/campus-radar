import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { apiMode } from './api'

type AccountStatus = { enabled: boolean; registered: boolean; authenticated: boolean }

export default function AccountGate({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AccountStatus | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function check() {
    setError('')
    try {
      const response = await fetch('/api/account/status', { signal: AbortSignal.timeout(10000) })
      if (response.status === 404 || response.status === 501) {
        setStatus({ enabled: false, registered: false, authenticated: false })
        return
      }
      if (!response.ok) throw new Error('账户状态暂不可用，请重新检查服务')
      const value = await response.json()
      document.documentElement.dataset.baymuseOwner = value.authenticated ? value.display_name || '我的校园' : ''
      setStatus(value)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '连接失败，请重试')
    }
  }

  useEffect(() => {
    if (!apiMode) return
    try { document.documentElement.dataset.theme = localStorage.getItem('baymuse-product-theme-v2') === 'light' ? 'light' : 'dark' } catch { document.documentElement.dataset.theme = 'dark' }
    void check()
    const loginRequired = () => { setStatus(null); void check() }
    window.addEventListener('baymuse-login-required', loginRequired)
    return () => window.removeEventListener('baymuse-login-required', loginRequired)
  }, [])

  if (!apiMode || status && (!status.enabled || status.authenticated)) return children

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !status) return
    const form = new FormData(event.currentTarget)
    const password = String(form.get('password') || '')
    const payload = status.registered ? { password } : { password, display_name: String(form.get('display_name') || '') }
    if (!status.registered && password !== form.get('confirm_password')) {
      setError('两次输入的密码需要一致')
      return
    }
    setBusy(true)
    setError('')
    try {
      const response = await fetch(`/api/account/${status.registered ? 'login' : 'register'}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error?.message || result.detail?.error?.message || '登录失败')
      document.documentElement.dataset.baymuseOwner = result.display_name || String(form.get('display_name') || '我的校园')
      if (!status.registered) location.hash = '#settings/account'
      setStatus({ ...status, registered: true, authenticated: true })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '登录失败')
    } finally { setBusy(false) }
  }

  return <main className="account-gate">
    <a className="brand" href="#home">baymuse</a>
    <section className="account-entry">
      <span className="mini-label">你的校园个人空间</span>
      <h1>{status?.registered ? '欢迎回来' : '开始使用 BAYMUSE'}</h1>
      <p className="account-description">登录后连接邮箱、配置模型，再选择关注的群聊与通知。</p>
      {status ? <form className="personal-time-form" onSubmit={submit}>
        <fieldset disabled={busy}>
          {!status.registered && <label className="pt-field">显示名称<input name="display_name" autoComplete="nickname" maxLength={50} required /></label>}
          <label className="pt-field">本机空间密码<input name="password" type="password" autoComplete={status.registered ? 'current-password' : 'new-password'} minLength={status.registered ? 1 : 8} maxLength={200} required /></label>
          {!status.registered && <label className="pt-field">再次输入密码<input name="confirm_password" type="password" autoComplete="new-password" minLength={8} maxLength={200} required /></label>}
          <button className="primary" type="submit">{busy ? '正在验证…' : status.registered ? '登录个人空间' : '创建个人空间'}</button>
        </fieldset>
      </form> : <button className="secondary" onClick={() => void check()}>重新检查连接</button>}
      {error && <p className="pt-error" role="alert">{error}</p>}
      <p className="quiet-note">账户用于此电脑上的个人部署。邮箱客户端专用密码与 API Key 在登录后的设置页填写。</p>
    </section>
  </main>
}
