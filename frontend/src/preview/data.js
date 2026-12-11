export const referenceNow='2026-12-07T08:00:00+08:00';
export const sources={
 'demo-source-001':{label:'合成校园通知',type:'邮箱',subject:'[合成] AI交流与材料提交',sent:'12月7日 07:00',body:'本条为合成开发数据。AI交流讲座于2026年12月9日19:00至20:00在示例教学楼101举行，面向全校学生。报名截止为2026年12月8日18:00，入口：https://example.invalid/demo-lecture。另外，示例课程的项目简介须在2026年12月11日17:00前提交。'},
 'demo-source-002':{label:'合成更正通知',type:'手动导入',subject:'[合成] AI交流讲座改期',sent:'12月8日 10:00 · 情景预览',body:'合成更正：原定12月9日的AI交流讲座改为2026年12月10日19:00至20:00，地点不变。其他报名要求未在本条说明。'},
 'demo-source-003':{label:'合成设计社通知',type:'手动录入',subject:'[合成] 校园纸艺工作坊',sent:'12月7日 07:20',body:'本条为补充合成界面样例。校园纸艺工作坊于2026年12月12日14:00至16:00在示例艺术空间举行，名额与参加条件尚未公布，请等待后续通知。'},
 'demo-source-004':{label:'合成图书馆通知',type:'手动录入',subject:'[合成] 阅读空间开放',sent:'12月7日 07:40',body:'本条为补充合成界面样例。示例图书馆二层阅读空间将开放试用，具体开放日期与时间尚未公布。请以之后的正式通知为准。'},
};
export const items=[
 {id:'lecture',kind:'活动',category:'讲座',title:'AI 交流讲座',subtitle:'在一个晚上的交流里，打开新的视角。',source:'demo-source-001',date:'12月9日 · 周三',time:'19:00 — 20:00',start:'2026-12-09T19:00:00+08:00',end:'2026-12-09T20:00:00+08:00',due:'12月8日 18:00',venue:'示例教学楼 101',eligibility:'面向全校学生',review:['与示例课程时间重叠','资格背景仍需核对'],summary:'一场关于人工智能的校园交流活动。活动时间与报名截止分别列出，具体要求可在来源原文中核查。',evidence:[{field:'活动时间',quote:'2026年12月9日19:00至20:00'},{field:'报名截止',quote:'报名截止为2026年12月8日18:00'},{field:'参加条件',quote:'面向全校学生'}],conflict:true,stamp:'01'},
 {id:'project',kind:'任务',category:'课程任务',title:'提交项目简介',subtitle:'给这一阶段的想法，一个清楚的开场。',source:'demo-source-001',date:'12月11日 · 周五',time:null,start:null,end:null,due:'12月11日 17:00',venue:null,eligibility:'示例课程，修读情况待确认',review:['尚未确认你是否修读示例课程','原文未提供提交入口'],summary:'示例课程要求提交项目简介。请在截止前核对修读情况与提交方式。',evidence:[{field:'提交截止',quote:'示例课程的项目简介须在2026年12月11日17:00前提交'}],stamp:'02'},
 {id:'workshop',kind:'活动',category:'工作坊',title:'校园纸艺工作坊',subtitle:'让双手慢下来，让想象力留下来。',source:'demo-source-003',date:'12月12日 · 周六',time:'14:00 — 16:00',start:'2026-12-12T14:00:00+08:00',end:'2026-12-12T16:00:00+08:00',due:null,venue:'示例艺术空间',eligibility:null,review:['参加条件与名额尚未公布'],summary:'在校园纸艺工作坊体验折叠与拼贴，尝试用纸表达想法。参加条件和名额尚未公布，请关注后续通知。',evidence:[{field:'活动时间',quote:'2026年12月12日14:00至16:00'},{field:'地点',quote:'在示例艺术空间举行'}],stamp:'03'},
 {id:'library',kind:'通知',category:'校园事务',title:'阅读空间开放',subtitle:'校园里，又多了一个可以停留的地方。',source:'demo-source-004',date:'时间待公布',time:null,start:null,end:null,due:null,venue:'示例图书馆二层',eligibility:null,review:['开放日期与时间尚未公布'],summary:'阅读空间即将开放试用，具体日期与时段尚未公布。后续安排请以正式通知为准。',evidence:[{field:'开放安排',quote:'具体开放日期与时间尚未公布'}],stamp:'04'},
];
export const course={id:'course',title:'示例课程',date:'12月9日',day:2,startHour:18.5,endHour:20.5,time:'18:30 — 20:30',venue:'示例教学楼 201'};
export const findItem=id=>items.find(item=>item.id===id)||items[0];
export const escapeHTML=value=>String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
