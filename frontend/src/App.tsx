import { useEffect, useMemo, useState } from 'react'
import { dataMode, getItem, getSource, getSyncStatus, listItems, triggerSync } from './api'
import type { Item, SourceResponse, SyncStatus } from './types'

type View = 'today' | 'inbox' | 'calendar' | 'assistant' | 'settings'
const nav = [
  { id: 'today' as View, label: '今日', short: '01', icon: '✦' },
  { id: 'inbox' as View, label: '信息', short: '02', icon: '▤' },
  { id: 'calendar' as View, label: '日历', short: '03', icon: '◷' },
  { id: 'assistant' as View, label: '助理', short: '04', icon: '⌁' },
]

function formatDate(value: string | null, fallback = '时间待确认') {
  if (!value) return fallback
  return new Intl.DateTimeFormat('zh-CN', { month: 'short', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value))
}
function shortDate(value: string | null) { return value ? new Intl.DateTimeFormat('zh-CN', { month: 'short', day: 'numeric', weekday: 'short' }).format(new Date(value)) : '待确认' }

export default function App() {
  const [view, setView] = useState<View>(() => (location.hash.replace('#', '') as View) || 'today')
  const [items, setItems] = useState<Item[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [sync, setSync] = useState<SyncStatus | null>(null)
  const [source, setSource] = useState<SourceResponse | null>(null)
  const [sourceOpen, setSourceOpen] = useState(false)
  const [syncing, setSyncing] = useState(false)

  const selected = useMemo(() => items.find((item) => item.id === selectedId) || items[0] || null, [items, selectedId])
  const categories = useMemo(() => ['all', ...Array.from(new Set(items.map((item) => item.category).filter(Boolean) as string[]))], [items])

  async function loadItems() {
    setLoading(true); setError(null)
    try { const result = await listItems({ q: query, category }); setItems(result.items); if (selectedId && !result.items.some((item) => item.id === selectedId)) setSelectedId(null) } catch (err) { setError(err instanceof Error ? err.message : '读取信息失败') } finally { setLoading(false) }
  }
  useEffect(() => { void loadItems() }, [query, category])
  useEffect(() => { void getSyncStatus().then(setSync).catch(() => setSync(null)) }, [])
  useEffect(() => { if (!selected) return; setSource(null); setSourceOpen(false); void getSource(selected.source_ids[0]).then(setSource).catch(() => setSource(null)) }, [selected?.id])
  useEffect(() => { const onHash = () => setView((location.hash.replace('#', '') as View) || 'today'); addEventListener('hashchange', onHash); return () => removeEventListener('hashchange', onHash) }, [])

  async function syncNow() {
    setSyncing(true); setError(null)
    try { await triggerSync(); setSync(await getSyncStatus()); if (dataMode() === 'api') await loadItems() } catch (err) { setError(err instanceof Error ? err.message : '同步失败') } finally { setSyncing(false) }
  }

  const setRoute = (next: View) => { location.hash = next; setView(next) }
  return <div className="app-shell">
    <aside className="rail">
      <a className="wordmark" href="#today" aria-label="BAYMUSE 首页"><span>BAYMUSE</span><small>for GBUer</small></a>
      <div className="rail-rule" />
      <nav className="main-nav" aria-label="主导航">{nav.map((entry) => <button key={entry.id} className={view === entry.id ? 'nav-item active' : 'nav-item'} onClick={() => setRoute(entry.id)}><i>{entry.icon}</i><span>{entry.label}</span><em>{entry.short}</em></button>)}</nav>
      <div className="rail-bottom"><button className={view === 'settings' ? 'nav-item active' : 'nav-item'} onClick={() => setRoute('settings')}><i>⌘</i><span>设置</span></button><span className="status-dot" title="本地演示已就绪" /></div>
    </aside>
    <main className="main-stage">
      <header className="topbar"><div className="crumb"><span>湾觅</span><b>/</b><strong>{nav.find((entry) => entry.id === view)?.label || '设置'}</strong></div><div className="top-actions"><span className="mode-chip"><i />{dataMode() === 'fixture' ? '合成演示数据' : 'API 数据'}</span><button className="avatar" aria-label="账户">刘</button></div></header>
      {view === 'today' && <Today items={items} onOpen={(item) => { setSelectedId(item.id); setRoute('inbox') }} />}
      {view === 'inbox' && <Inbox items={items} selected={selected} selectedSource={source} sourceOpen={sourceOpen} setSourceOpen={setSourceOpen} query={query} setQuery={setQuery} category={category} setCategory={setCategory} categories={categories} loading={loading} error={error} onRetry={loadItems} onSelect={(id) => setSelectedId(id)} sync={sync} syncing={syncing} onSync={syncNow} />}
      {view === 'calendar' && <Calendar items={items} />}
      {view === 'assistant' && <Placeholder title="你的校园助理" eyebrow="COMING IN A3" body="推荐与确认会在这里发生。当前先从信息来源里收集值得你亲自决定的事。" />}
      {view === 'settings' && <Placeholder title="设置" eyebrow="PERSONAL SPACE" body="偏好、来源连接和提醒设置将在后续批次接入。当前页面只展示已实现范围。" />}
    </main>
  </div>
}

function Today({ items, onOpen }: { items: Item[]; onOpen: (item: Item) => void }) {
  const next = items.filter((item) => item.lifecycle_status === 'active')[0]
  return <section className="today-page">
    <div className="hero-copy"><span className="eyebrow">MONDAY · DEC 07, 2026</span><h1>让校园消息<br /><i>找到你。</i></h1><p>湾觅把散落在校园里的通知，整理成你今天真正需要决定的几件事。</p><button className="text-link" onClick={() => onOpen(next)}>查看今日信息 <span>↗</span></button></div>
    <div className="envelope-field" aria-label="BAYMUSE 信封入口"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><button className="envelope envelope-back" onClick={() => onOpen(next)} aria-label="打开今日来信"><span className="stamp">B</span><small>GBU / 001</small></button><div className="string-line" /><button className="envelope envelope-front" onClick={() => onOpen(next)} aria-label="打开最新来信"><span className="seal">✦</span><small>TO · 刘颖辉</small></button><div className="envelope-hint">HOVER TO OPEN <span>→</span></div></div>
    <div className="today-strip"><div><span className="strip-label">TODAY'S SIGNAL</span><strong>{items.length.toString().padStart(2, '0')} <small>条新整理</small></strong></div><div><span className="strip-label">NEXT DECISION</span><strong>{next ? shortDate(next.start_at || next.due_at) : '—'} <small>{next?.title || '暂无待处理事项'}</small></strong></div><div className="strip-note">所有内容都保留出处。<br />你始终拥有最后确认权。</div></div>
  </section>
}

function Inbox(props: { items: Item[]; selected: Item | null; selectedSource: SourceResponse | null; sourceOpen: boolean; setSourceOpen: (value: boolean) => void; query: string; setQuery: (value: string) => void; category: string; setCategory: (value: string) => void; categories: string[]; loading: boolean; error: string | null; onRetry: () => void; onSelect: (id: string) => void; sync: SyncStatus | null; syncing: boolean; onSync: () => void }) {
  const { items, selected, selectedSource, sourceOpen, setSourceOpen, query, setQuery, category, setCategory, categories, loading, error, onRetry, onSelect, sync, syncing, onSync } = props
  return <section className="inbox-page"><div className="page-heading"><div><span className="eyebrow">INBOX / INFORMATION</span><h1>来信</h1><p>先阅读，再决定要不要把它带进你的时间。</p></div><button className="sync-button" onClick={onSync} disabled={syncing}>{syncing ? '同步中…' : '检查更新'} <span>↗</span></button></div><div className="data-note"><span className="live-mark" />{dataMode() === 'fixture' ? '合成演示数据 · 参照时间 2026.12.07 08:00' : `API 数据 · ${sync?.last_success_at ? `上次成功 ${formatDate(sync.last_success_at)}` : '尚无成功同步'}`}<span className="note-right">{sync?.status === 'running' ? '正在同步' : `${items.length} 条记录`}</span></div><div className="inbox-layout"><div className="item-browser"><div className="filters"><label className="search-box"><span>⌕</span><input aria-label="搜索事项" placeholder="搜索标题、摘要或地点" value={query} onChange={(event) => setQuery(event.target.value)} /></label><div className="select-wrap"><select aria-label="按类别筛选" value={category} onChange={(event) => setCategory(event.target.value)}>{categories.map((item) => <option key={item} value={item}>{item === 'all' ? '全部类别' : item}</option>)}</select></div></div>{loading && <div className="state-card"><span className="loader" />正在整理你的信息…</div>}{error && <div className="state-card error-state"><strong>读取失败</strong><p>{error}</p><button onClick={onRetry}>再试一次</button></div>}{!loading && !error && items.length === 0 && <div className="state-card"><strong>没有匹配的来信</strong><p>试试清空搜索，或换一个类别。</p></div>}<div className="item-list">{!loading && !error && items.map((item, index) => <button className={`item-row ${selected?.id === item.id ? 'selected' : ''}`} key={item.id} onClick={() => onSelect(item.id)}><span className="row-number">0{index + 1}</span><span className="row-main"><span className="row-kicker">{item.category || '未分类'} <i className={item.review_status === 'needs_review' ? 'amber' : ''}>{item.review_status === 'needs_review' ? '待核对' : '已整理'}</i></span><strong>{item.title}</strong><small>{item.summary}</small></span><span className="row-date">{shortDate(item.start_at || item.due_at)}<b>{item.start_at ? '开始' : '截止'}</b></span><span className="row-arrow">↗</span></button>)}</div></div>{selected && <ItemDetail item={selected} source={selectedSource} sourceOpen={sourceOpen} setSourceOpen={setSourceOpen} />}</div></section>
}

function ItemDetail({ item, source, sourceOpen, setSourceOpen }: { item: Item; source: SourceResponse | null; sourceOpen: boolean; setSourceOpen: (value: boolean) => void }) {
  const safeUrl = item.action_url && /^https?:\/\//i.test(item.action_url) ? item.action_url : null
  return <article className="item-detail"><div className="detail-top"><span className="detail-type">{item.kind === 'activity' ? 'ACTIVITY' : item.kind === 'learning_task' ? 'LEARNING TASK' : 'CAMPUS NOTE'}</span><span className={`review-pill ${item.review_status}`}>{item.review_status === 'needs_review' ? '需要你的确认' : '已核对来源'}</span></div><h2>{item.title}</h2><p className="detail-summary">{item.summary}</p><div className="detail-facts"><Fact label="时间" value={formatDate(item.start_at || item.due_at)} /><Fact label={item.start_at ? '地点' : '事项' } value={item.venue || '原文未提供'} /><Fact label="资格" value={item.eligibility_text || '尚未说明'} /></div>{item.review_reasons.length > 0 && <div className="review-box"><span>!</span><div><strong>这里还需要你看一眼</strong>{item.review_reasons.map((reason) => <p key={reason}>{reason}</p>)}</div></div>}<div className="detail-actions">{safeUrl ? <a className="primary-action" href={safeUrl} target="_blank" rel="noreferrer">打开原入口 <span>↗</span></a> : <button className="primary-action" disabled>没有可用入口</button>}<button className="source-action" onClick={() => setSourceOpen(!sourceOpen)}>{sourceOpen ? '收起来源' : '查看来源'} <span>⌄</span></button></div>{sourceOpen && source && <div className="source-drawer"><div className="source-meta"><span className="source-icon">✉</span><div><strong>{source.channel_label}</strong><small>{source.subject}</small></div><time>{formatDate(source.sent_at)}</time></div><p>{source.body_text}</p><div className="evidence-list"><span>证据摘录</span>{item.evidence.map((evidence) => <blockquote key={evidence.field}>“{evidence.quote}” <small>· {evidence.field}</small></blockquote>)}</div></div>}</article>
}
function Fact({ label, value }: { label: string; value: string }) { return <div className="fact"><span>{label}</span><strong>{value}</strong></div> }

function Calendar({ items }: { items: Item[] }) { return <section className="placeholder-page"><div className="page-heading"><div><span className="eyebrow">WEEK / PERSONAL TIME</span><h1>日历</h1><p>个人课程与确认后的事项会在这里汇合。</p></div></div><div className="calendar-card"><div className="week-head"><span>MON 07</span><strong>TUE 08</strong><span>WED 09</span><span>THU 10</span><span>FRI 11</span></div><div className="calendar-body"><div className="time-col"><span>18:00</span><span>19:00</span><span>20:00</span><span>21:00</span></div><div className="days-grid"><div className="cal-line line-1" /><div className="cal-line line-2" /><div className="cal-line line-3" /><div className="calendar-event"><small>课程 · 合成</small><strong>示例课程</strong><span>18:30 — 20:30</span></div>{items.filter((item) => item.start_at).slice(0, 1).map((item) => <div className="calendar-event blue" key={item.id}><small>{item.category}</small><strong>{item.title.replace('[合成] ', '')}</strong><span>{formatDate(item.start_at).split(' ')[1]} — 20:00</span></div>)}</div></div></div><div className="soft-note">建议先预览，再确认。未确认的建议不会写入日历。</div></section> }
function Placeholder({ title, eyebrow, body }: { title: string; eyebrow: string; body: string }) { return <section className="placeholder-page"><div className="page-heading"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{body}</p></div></div><div className="coming-card"><span>✦</span><strong>这个空间正在准备中</strong><small>A1 先把来源、事项和核查做好。下一批再接入真实能力。</small></div></section> }
