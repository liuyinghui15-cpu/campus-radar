const statuses={parsed:'已读取',parsed_partial:'部分页面有文字，仍需核对原附件',unsupported:'暂不支持此格式',too_large:'超过 15 MB，未读取',text_limit:'文本过长，未读取',mail_text_limit:'超过整封邮件附件文字预算，未纳入提取',no_readable_text:'未识别出可读文字',dependency_unavailable:'缺少解析或 OCR 依赖',parse_failed:'解析未完成',attachment_limit:'超过每封 12 个附件的上限'};

export function attachmentHTML(source,e){
 if(!source.attachments?.length)return '';
 return `<section class="source-attachments" aria-label="邮件附件"><h4>附件读取</h4>${source.attachments.map(file=>`<details><summary>${e(file.name)}<span>${e(statuses[file.status]||'状态未知')}</span></summary><p>${e(file.mime)} · ${Math.ceil(file.size/1024)} KB</p>${file.segments.map(segment=>`<p>${e(segment.location)}${segment.method==='ocr'?' · 本机识别，需人工核对':''}</p>`).join('')}${file.unreadable_locations?.length?`<p>${e(file.unreadable_locations.join('、'))} 未识别出文字，请核对原附件。</p>`:''}${['parsed','parsed_partial'].includes(file.status)?'<p>已读取文字并入下方原文，可按引文核查。</p>':'<p>请打开邮件原附件人工核查。</p>'}</details>`).join('')}</section>`;
}
