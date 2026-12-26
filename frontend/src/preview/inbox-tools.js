import { userStatusLabels } from '../user-status';

const sourceLabels = { email: '邮箱', wechat: '微信', wecom: '企业微信', website: '网站', manual: '手动录入' };
const day = value => {
 const date = new Date(value);
 if (!value || !Number.isFinite(date.getTime())) return null;
 return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(date);
};

/** Filters source timestamps and reuses the per-item write/verification barriers. */
export function createInboxTools({ e, statuses, canWrite, repaint, scopeChanged, reference }) {
 let range = '7', sourceType = 'all', from = '', to = '', selected = new Set();
 let pending = null, busy = false, disposed = false, stopRequested = false, feedback = '';

 function filter(items) {
  const today = day(reference());
  const first = today ? new Date(today + 'T00:00:00Z') : null;
  if (first && ['7', '30'].includes(range)) first.setUTCDate(first.getUTCDate() - (Number(range) - 1));
  const lower = first?.toISOString().slice(0, 10);
  return items.filter(item => {
   const summaries = item.sourceSummaries?.length ? item.sourceSummaries : [{ source_type: 'unknown', sent_at: null }];
   return summaries.some(source => {
    if (sourceType !== 'all' && source.source_type !== sourceType) return false;
    const sent = day(source.sent_at);
    if (range === 'all') return true;
    if (range === 'unknown') return sent === null;
    if (range === 'custom') return Boolean(sent) && (!from || sent >= from) && (!to || sent <= to);
    // Older servers and unreadable source dates stay discoverable.
    return !sent || (sent >= lower && sent <= today);
   });
  });
 }

 function controls(matches) {
  const visible = new Set(matches.map(item => item.id));
  selected = new Set([...selected].filter(id => visible.has(id)));
  if (pending && pending.ids.some(id => !selected.has(id))) pending = null;
  const disabled = busy ? 'disabled' : '';
  const unknown = matches.filter(item => !item.sourceSummaries?.some(source => day(source.sent_at))).length;
  const validRange = !from || !to || from <= to;
  return `<div class="inbox-tools">
   <div class="inbox-filter-row">
    <label>来源日期<select id="inbox-date-range" ${disabled}>${[['7', '最近7天'], ['30', '最近30天'], ['all', '全部日期'], ['unknown', '日期未知'], ['custom', '自选日期']].map(([value, label]) => `<option value="${value}" ${range === value ? 'selected' : ''}>${label}</option>`).join('')}</select></label>
    <label>来源<select id="inbox-source-filter" ${disabled}><option value="all">全部来源</option>${Object.entries(sourceLabels).map(([value, label]) => `<option value="${value}" ${sourceType === value ? 'selected' : ''}>${label}</option>`).join('')}</select></label>
   </div>
   ${range === 'custom' ? `<div class="inbox-filter-row"><label>起始日期<input id="inbox-date-from" type="date" value="${e(from)}" ${disabled}></label><label>结束日期<input id="inbox-date-to" type="date" value="${e(to)}" ${disabled}></label></div>${!validRange ? '<p role="alert">起始日期应早于或等于结束日期。</p>' : ''}` : ''}
   <p class="quiet-note">按来源发送日期（上海时区）。${unknown ? `当前含 ${unknown} 条日期未知记录。` : ''}</p>
   ${canWrite() ? `<div class="inbox-bulk-row"><label><input id="inbox-select-all" type="checkbox" ${matches.length && selected.size === matches.length ? 'checked' : ''} ${disabled}> 全选当前结果</label><span>已选 ${selected.size} 项</span></div>
    <div class="inbox-bulk-actions">${['ignored', 'interested', 'completed'].map(status => `<button type="button" data-bulk-status="${status}" ${busy || !selected.size ? 'disabled' : ''}>${userStatusLabels[status]}</button>`).join('')}</div>` : ''}
   ${pending ? `<div class="inbox-bulk-confirm" role="group" aria-label="批量操作确认"><p>将 ${pending.ids.length} 项标记为${userStatusLabels[pending.status]}，更新个人处理状态。</p><button type="button" data-bulk-confirm>确认修改</button><button type="button" data-bulk-cancel>取消</button></div>` : ''}
   ${feedback ? `<p class="inbox-bulk-feedback" role="status" aria-live="polite">${e(feedback)}</p>` : ''}
   ${busy ? '<button type="button" data-bulk-stop>停止后续处理</button>' : ''}
  </div>`;
 }

 function checkbox(item) {
  if (!canWrite()) return '';
  return `<label class="inbox-item-check"><input type="checkbox" data-inbox-select="${e(item.id)}" aria-label="选择${e(item.title)}" ${selected.has(item.id) ? 'checked' : ''} ${busy ? 'disabled' : ''}></label>`;
 }

 async function run() {
  if (busy || !pending || !canWrite()) return;
  const { ids, status } = pending;
  pending = null; busy = true; stopRequested = false;
  let succeeded = 0, failed = 0, uncertain = 0;
  for (const id of ids) {
   if (disposed || stopRequested) break;
   const before = statuses.view(id);
   if (before.phase === 'uncertain' || before.blocked || ['saving', 'verifying'].includes(before.phase)) {
    uncertain++;
   } else {
    await statuses.save(id, status);
    const result = statuses.view(id);
    if (result.phase === 'idle' && result.status === status) { succeeded++; selected.delete(id); }
    else if (['uncertain', 'verifying', 'saving'].includes(result.phase)) uncertain++;
    else failed++;
   }
   feedback = `已确认 ${succeeded} 项，失败 ${failed} 项，待核查 ${uncertain} 项。正在处理 ${ids.length} 项…`;
   if (!disposed) repaint();
  }
  busy = false;
  feedback = `批量处理结束：已确认 ${succeeded} 项，失败 ${failed} 项，待核查 ${uncertain} 项。`;
  const remaining = ids.length - succeeded - failed - uncertain;
  if (remaining) feedback += `另有 ${remaining} 项未执行。`;
  if (!disposed) repaint();
 }

 function bind(root, matches) {
  const selectAll = root.querySelector('#inbox-select-all');
  if (selectAll) selectAll.indeterminate = selected.size > 0 && selected.size < matches.length;
  root.querySelectorAll('#inbox-date-range,#inbox-source-filter,#inbox-date-from,#inbox-date-to').forEach(control => control.addEventListener('change', () => {
   if (busy) return;
   if (control.id === 'inbox-date-range') range = control.value;
   if (control.id === 'inbox-source-filter') sourceType = control.value;
   if (control.id === 'inbox-date-from') from = control.value;
   if (control.id === 'inbox-date-to') to = control.value;
   selected.clear(); pending = null; repaint(); scopeChanged();
  }));
  root.querySelector('#inbox-select-all')?.addEventListener('change', event => {
   if (busy) return;
   selected = new Set(event.target.checked ? matches.map(item => item.id) : []);
   pending = null; repaint();
  });
  root.querySelectorAll('[data-inbox-select]').forEach(control => control.addEventListener('change', () => {
   if (busy) return;
   if (control.checked) selected.add(control.dataset.inboxSelect); else selected.delete(control.dataset.inboxSelect);
   pending = null; repaint();
  }));
  root.querySelectorAll('[data-bulk-status]').forEach(button => button.addEventListener('click', () => {
   if (busy || !canWrite()) return;
   pending = { ids: [...selected], status: button.dataset.bulkStatus }; repaint();
  }));
  root.querySelector('[data-bulk-cancel]')?.addEventListener('click', () => { pending = null; repaint(); });
  root.querySelector('[data-bulk-confirm]')?.addEventListener('click', () => { void run(); });
  root.querySelector('[data-bulk-stop]')?.addEventListener('click', () => { stopRequested = true; });
 }

 return { filter, controls, checkbox, bind, reset() { range = 'all'; sourceType = 'all'; from = ''; to = ''; selected.clear(); pending = null; }, dispose() { disposed = true; } };
}
