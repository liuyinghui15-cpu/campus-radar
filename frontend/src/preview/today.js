import { buildToday } from '../today';
import { validInstant, zonedParts } from '../personal-time';

/** Read-only API overview inside the approved Today layout. */
export function createToday({api,main,e,icon,openItem,openInbox,statusEpoch=()=>0,reconcileItems=items=>items,applyCurrentStatus=items=>items,now=()=>new Date().toISOString()}){
 const lifetime=new AbortController();
 let disposed=false,active=false,loading=false,generation=0,controller=null;
 let data=null,input=null,error='',warnings=[],dataMode=null,checkedAt=null,legacy=false,scheduleKnown=false,itemsKnown=false;
 const format=(value,options={})=>new Intl.DateTimeFormat('zh-CN',{timeZone:data?.timezone||'Asia/Shanghai',...options}).format(new Date(value));
 const timestamp=value=>format(value,{year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});
 const message=cause=>cause?.name==='AbortError'?'读取超时，请重新读取。':cause?.message||'读取失败';
 const repaint=()=>{if(active&&!disposed)paint();};
 function render(){const entering=!active;active=true;if(entering)void load();else paint();}
 async function load(){
  if(loading||disposed||!active)return;
  const token=++generation,readEpoch=statusEpoch();controller=new AbortController();const abort=controller,timer=setTimeout(()=>abort.abort(),30000);
  loading=true;error='';warnings=[];repaint();
  try{
   const caps=await api.capabilities(abort.signal);
   if(disposed||!active||token!==generation)return;
   legacy=!caps;
   const personal=caps?.features.schedule==='ready';
   const [list,sync,schedules,prefs]=await Promise.allSettled([
    api.list('',abort.signal),api.syncStatus(abort.signal),
    personal?api.schedule(abort.signal):Promise.resolve(null),personal?api.preferences(abort.signal):Promise.resolve(null),
   ]);
   if(disposed||!active||token!==generation)return;
   const result=list.status==='fulfilled'?list.value:null,status=sync.status==='fulfilled'?sync.value:null;
   const modes=[caps?.data_mode,result?.mode,status?.mode].filter(value=>value!==undefined&&value!==null);
   if(!modes.length||modes.some(value=>!['fixture','real'].includes(value))||new Set(modes).size!==1)throw new Error('来源数据模式不明确或不一致，暂不能生成概览。');
   dataMode=modes[0];
   if(dataMode==='fixture'&&validInstant(status?.demo_reference_at)&&validInstant(result?.reference)&&Date.parse(status.demo_reference_at)!==Date.parse(result.reference))throw new Error('合成参照时间不一致，无法生成今日概览。');
   const reference=dataMode==='fixture'?(status?.demo_reference_at||result?.reference):now();
   if(!validInstant(reference))throw new Error('合成数据未提供有效参照时间，请重新读取；不会使用真实今天代替。');
   const timezone=prefs.status==='fulfilled'&&prefs.value?prefs.value.timezone:'Asia/Shanghai';
   const records=schedules.status==='fulfilled'&&schedules.value?schedules.value:[];
   scheduleKnown=personal&&schedules.status==='fulfilled';itemsKnown=list.status==='fulfilled';
   if(list.status==='rejected')warnings.push('事项读取失败：'+message(list.reason)+'。当前仅展示已读取的安排。');
   if(sync.status==='rejected')warnings.push('来源同步状态读取失败：'+message(sync.reason));
   if(!personal)warnings.push(legacy?'旧活动兼容视图尚未开放个人时间，不能判断你的空闲。':'个人时间功能尚未就绪，不能判断你的空闲。');
   if(personal&&schedules.status==='rejected')warnings.push('个人日程读取失败：'+message(schedules.reason)+'。不能判断你的空闲。');
   if(personal&&prefs.status==='rejected')warnings.push('个人时区读取失败，暂按Asia/Shanghai展示：'+message(prefs.reason));
   input={items:result?.items||[],records,reference,timezone,readEpoch};
   data=buildToday(reconcileItems(input.items,readEpoch),records,reference,timezone);checkedAt=now();
  }catch(cause){if(disposed||!active||token!==generation)return;data=null;input=null;error=message(cause);}
  finally{clearTimeout(timer);if(!disposed&&active&&token===generation){loading=false;repaint();}}
 }
 function header(){
  return `<div class="page-heading"><h1>今日</h1><div class="demo-badge">${dataMode==='fixture'?'API · 合成演示数据':dataMode==='real'?'API 数据':'API · 正在核查'}<span>${dataMode==='fixture'&&data?e(zonedParts(data.reference,data.timezone).key):e(data?.timezone||'核查时间')}</span><button type="button" data-today-refresh ${loading?'disabled':''}>${loading?'读取中…':'刷新概览'}</button></div></div>`;
 }
 function rowHTML(row){
  const tag=row.overdue?row.status+'已过':row.ongoing?'进行中 · '+row.status:row.status;
  const period=timestamp(row.at)+(row.end?' — '+timestamp(row.end):'');
  return `<div class="timeline-row" data-today-row="${e(row.key)}"><time datetime="${e(row.at)}"><strong>${zonedParts(row.at,data.timezone).key.slice(8)}</strong>${format(row.at,{month:'numeric',weekday:'short'})}</time><a href="${row.itemId?'#inbox/'+encodeURIComponent(row.itemId):'#calendar'}" ${row.itemId?`data-today-item="${e(row.itemId)}"`:''}><div><h3>${e(row.title)}</h3><p>${e(period)} · ${row.type==='deadline'?'截止时间':row.type==='schedule'?'个人安排':row.type==='notice'?'来源事项':'活动时间'}</p></div><span class="small-status ${row.overdue?'amber':''}">${e(tag)}</span></a></div>`;
 }
 function paint(){
  if(disposed)return;
  if(loading||error||!data){main.innerHTML=`<section class="page today-page api-today">${header()}<div class="empty" role="${error?'alert':'status'}">${e(error||'正在读取事项与已保存安排…')}${error?'<p><button class="text-link" data-today-refresh>重新读取 ↗</button></p>':''}</div><p class="quiet-note"><a href="#inbox" data-today-inbox>查看来信 ↗</a></p></section>`;return;}
  const hour=zonedParts(data.reference,data.timezone).hour,greeting=hour<6?'夜深了':hour<12?'早上好':hour<18?'下午好':'晚上好';
  const focus=data.conflicts[0],visible=data.rows.slice(0,6);
  const focusText=focus?focus.titles.join(' 与 ')+'存在明确时间重叠，请打开详情核对。':scheduleKnown?'未在已读取的明确时段中发现重叠；已保存日程未必覆盖全部课程与个人安排。':'个人时间覆盖尚未核实，不能视为没有时间冲突。';
  main.innerHTML=`<section class="page today-page api-today">${header()}<div class="today-welcome"><div><p>${e(format(data.reference,{month:'long',day:'numeric',weekday:'long'}))}${dataMode==='fixture'?' · 合成参照日':''}</p><h2>${greeting}，颖辉。</h2><span>从已读取的来信与个人安排出发。</span></div><a class="secondary" href="#calendar">${icon('calendar')} 查看周历</a></div>${warnings.length?`<div class="today-warnings" role="alert">${warnings.map(warning=>`<p>${e(warning)}</p>`).join('')}</div>`:''}<div class="today-overview"><section class="upcoming"><div class="section-top"><h2>接下来</h2><span>本周与待处理截止</span></div>${visible.length?visible.map(rowHTML).join(''):'<p class="quiet-note today-empty">已读取的数据中暂无本周后续记录；这不表示课表完整或没有待办。</p>'}${data.rows.length>visible.length?`<p class="quiet-note">另有 ${data.rows.length-visible.length} 条记录，请查看来信与周历。</p>`:''}${data.unknown.length?`<p class="quiet-note">还有 ${data.unknown.length} 条事项缺少明确时间，<a class="text-link" href="#inbox" data-today-inbox>查看原文核查 ↗</a></p>`:''}</section><aside class="week-peek"><div class="section-top"><h2>这一周</h2><span>${e(data.days[0])} — ${e(data.days[6])}</span></div><div class="mini-week">${data.days.map((day,index)=>`<div class="${day===data.today?'current':''}" data-today-day="${day}"><span>${'一二三四五六日'[index]}</span><strong>${Number(day.slice(8))}</strong><i class="${data.occupied[index]?'has-event':''}"></i></div>`).join('')}</div><div class="week-focus">${icon('circle')}<div><strong>${focus?'有 '+data.conflicts.length+' 处明确时间重叠':'时间覆盖仍需核查'}</strong><p>${e(focusText)}</p><a href="${focus?.itemId?'#inbox/'+encodeURIComponent(focus.itemId):'#calendar'}" ${focus?.itemId?`data-today-item="${e(focus.itemId)}"`:''}>${focus?.itemId?'查看事项详情':'查看周历'} →</a></div></div></aside></div><section class="today-discover"><div class="section-top"><h2>发现校园</h2><a href="#inbox" data-today-inbox>查看全部 ${icon('arrow')}</a></div><div class="discovery-grid">${data.discovery.slice(0,3).map((item,index)=>`<a class="discovery-card" href="#inbox/${encodeURIComponent(item.id)}" data-today-item="${e(item.id)}"><div class="discovery-image"><img src="/assets/${['discovery-lecture.jpg','discovery-paper.jpg','discovery-library.jpg'][index]}" alt="校园氛围配图，不是该事项照片"><span>${e(item.category)}</span></div><h3>${e(item.title)}</h3><p>${e(validInstant(item.start)?timestamp(item.start):'时间待确认')}</p></a>`).join('')}</div>${!data.discovery.length?`<p class="quiet-note">${itemsKnown?'当前没有可展示的活动，其他事项请查看来信。':'事项尚未读取成功，请刷新概览。'}</p>`:''}<p class="quiet-note">按已读取活动展示，氛围配图不代表真实场地或个人推荐结论。</p></section><p class="quiet-note today-provenance">${dataMode==='fixture'?'固定合成参照：':'概览时间：'}<time data-today-reference datetime="${e(data.reference)}">${e(timestamp(data.reference))}</time> · ${e(data.timezone)}。最近读取：${e(validInstant(checkedAt)?timestamp(checkedAt):'未知')}。<a href="#settings/sources">核查来源覆盖 ↗</a></p></section>`;
 }
 main.addEventListener('click',event=>{
  const refresh=event.target.closest('[data-today-refresh]');if(refresh){void load();return;}
  const item=event.target.closest('[data-today-item]');if(item){event.preventDefault();openItem(item.dataset.todayItem);return;}
  if(event.target.closest('[data-today-inbox]')){event.preventDefault();openInbox();}
 },{signal:lifetime.signal});
 return {render,statusChanged(){if(active&&data&&input&&!loading){data=buildToday(applyCurrentStatus(input.items),input.records,input.reference,input.timezone);repaint();}},leave(){if(!active)return;active=false;generation++;controller?.abort();loading=false;},dispose(){disposed=true;active=false;generation++;controller?.abort();lifetime.abort();}};
}
