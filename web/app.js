'use strict';
const $=s=>document.querySelector(s), nativeApp=!!window.native, token=location.hash.slice(1);
const copy=o=>JSON.parse(JSON.stringify(o)), nonempty=v=>v!=null && String(v).trim()!=='';
const esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function icon(name,n=17){return `<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${glyphs[name]||glyphs.FileText}</svg>`}
function btn(act,text,ic='',cls='',extra=''){
 return `<button type="button" data-act="${esc(act)}" class="${cls}" ${extra}>${ic?icon(ic):''}${text?`<span>${esc(text)}</span>`:''}</button>`
}
function note(s,warning=false){return `<div class="notice ${warning?'warn':''}">${icon(warning?'TriangleAlert':'ShieldCheck',18)}<span>${esc(s)}</span></div>`}
const pages=[
 ['FolderOpen','导入资料','导入业务资料','先确认企业，再选择报告格式，按清单导入材料。'],
 ['NotebookTabs','核对录入','核对业务数据','对照原件确认主体、金额、单位和来源。空白表示尚未提供。'],
 ['ChartColumn','财务核查','查看测算与待核事项','根据已录入数据在本机计算。回到上一步修改后可重新核算。'],
 ['FilePenLine','撰写报告','撰写与复核','本地规则可补齐空白段落。使用模型前，先核对脱敏后的发送副本。'],
 ['FileOutput','导出成果','导出业务成果','核对申请信息、资料范围和未决事项，再保存可编辑的复核稿。']
];
const modeLabels={report:'调查报告',both:'调查报告与审批回复',feedback:'仅审批回复'};
const state={schema:null,config:{provider:'local',key:'',token:'',model:'',base:''},providers:{},dirty:false};
const modal=$('#modal');
let toastTid,confirmAction,working=false,aborted=false;
async function api(action,payload={}){
 if(nativeApp)return window.native.call(action,payload);
 if(location.protocol!=='http:'||location.hostname!=='127.0.0.1'||!token)throw Error('请使用启动脚本打开工作台，直接打开 HTML 无法启用本地程序。');
 const resp=await fetch('/api',{method:'POST',redirect:'error',credentials:'omit',cache:'no-store',headers:{'Content-Type':'application/json','X-Session-Key':token},body:JSON.stringify({action,payload})});
 const body=await resp.json();if(!body.ok)throw Error(body.error||'请求失败。');return body.result
}
function toast(text){const out=$('#toast');out.textContent=text;clearTimeout(toastTid);toastTid=setTimeout(()=>out.textContent='',4200)}
function closeModal(){if(modal.open)modal.close();modal.replaceChildren();confirmAction=null}
function popup(title,body,big=false){
 modal.className=big?'big':'';
 modal.innerHTML=`<div class="between dialoghead"><h2>${esc(title)}</h2>${btn('close','','X','square','aria-label="关闭"')}</div>${body}`;
 if(!modal.open)modal.showModal();modal.scrollTop=0
}
function errorBox(e){closeModal();popup('操作未完成',note(e.message||String(e),true)+`<div class="dialogfoot row end">${btn('close','返回工作台','','primary')}</div>`)}
function askConfirm(title,body,fn){popup(title,`<p>${esc(body)}</p><div class="row end dialogfoot">${btn('close','取消')+btn('confirm','确认','','primary')}</div>`);confirmAction=fn}
async function busy(label,fn){
 if(working)throw Error('请等待当前任务结束。');working=true;aborted=false;
 popup(label,`<div class="busy"><div class="spinner"></div><p>正在处理，请稍候…</p><div class="topgap">${btn('cancel','停止处理')}</div></div>`);
 modal.querySelector('.dialoghead button').hidden=true;
 try{let result=await fn();if(aborted)throw Error('已停止处理。');return result}
 finally{working=false;closeModal()}
}
modal.addEventListener('cancel',e=>{if(working)e.preventDefault()});
function dirty(v=true){
 if(v){state.reviewedAt=null;refreshNeeds();if(state.step===1){state.prev=null;if(state.hasDraft)state.stale=true}state.checked=null;state.lastPath='';state.outputs=null}
 if(state.dirty!==v&&nativeApp)api('dirty',{value:v}).catch(()=>{});
 state.dirty=v;
 if($('#dirty'))$('#dirty').textContent=v?'未保存':'';
 if($('#caseName'))$('#caseName').textContent=state.case.企业与申请.企业名称||'新建案卷'
}
if(!nativeApp)window.addEventListener('beforeunload',e=>{if(state.dirty){e.preventDefault();e.returnValue=''}});
// Recompute template requirements in the local worker. No report text is sent to a model.
let needRevision=0, needTimer;
function planPanel(){
 const loaded=state.planType;
 return `<section id="plan" class="card planbar"><div class="grow"><h2><span class="index">02</span>${loaded?loaded==='reference'?'已提取报告结构':loaded==='generic'?'通用报告模板':'已载入空白模板' :'选择报告格式'}</h2>
 <p class="hint smgap">${loaded?'对照栏目查看待补材料，识别有误可调整。':'已有报告只提取结构。没有文件时，可直接使用通用模板。'}</p></div>
 <div class="row wrap">${btn('template','空白模板','FileText')+btn('reference','已有报告','FolderOpen')+ (loaded?btn('unplan','清除','','text'):btn('generic','通用模板','','tight'))}</div></section>
 <div id="needSummary"></div>`
}
function refreshNeeds(){
 clearTimeout(needTimer);
 const id=++needRevision;
 if(!state.planType)return;
 needTimer=setTimeout(async()=>{
   try{
    const result=await api('needStatus',{case:state.case,needs:state.needs});
    if(id!==needRevision)return;
    state.needStatus=result.statuses;
    const box=$('#needSummary');
    if(!box)return;
    const missing=[],unsure=[];
    state.needs.forEach((r,i)=>{if(result.statuses[i]==='待补充')missing.push(r);if(result.statuses[i]==='待确认')unsure.push(r)});
    const required=[...new Set(missing.map(r=>r.group==='财务数据'?'财务报表（Excel / PDF）':r.group==='企业征信'?'企业征信（Excel / PDF）':'').filter(Boolean))];
    const desc=required.concat([...new Set(missing.filter(r=>!['财务数据','企业征信'].includes(r.group)).map(r=>r.material))].slice(0,3)).join('、');
    box.innerHTML=`<div class="notice needs"><div class="grow"><b>资料清单　${missing.length} 项待补充　${unsure.length} 项待确认</b>
      <div class="smgap">${esc(desc||(!state.needs.length?'未识别出标准栏目，请手动增加。':unsure.length?'请确认不确定的栏目。':'各项已录入或排除，请继续核实来源。'))}</div></div>${btn('needs','查看与调整','ListChecks','tight')}</div>`
   }catch(e){if(id===needRevision&&$('#needSummary'))$('#needSummary').textContent=e.message}
 },180)
}
async function syncGeneric(){
 const chosen=state.type+state.mode, before=state.needs;
 const doc=await api('generic',{type:state.type,mode:state.mode});
 if(chosen!==state.type+state.mode||before!==state.needs)return;
 state.template=null;state.planType='generic';state.needs=doc.needs;dirty();render()
}
function setPlan(doc,ref){
 state.planType=ref?'reference':'template';
 state.needs=doc.needs||[];state.needStatus=[];
 if(state.needs.some(n=>['项目贷款','项目现金流'].includes(n.group)))state.type='project';
 if(state.needs.some(n=>n.group==='审批反馈')&&state.mode==='report')state.mode='both';
 if(ref)state.template=null;
 dirty();render();
}
async function needsDialog(){
 const rules=state.needs;
 const {statuses}=await api('needStatus',{case:state.case,needs:rules});
 if(rules!==state.needs)return;
 state.needStatus=statuses;
 const out=rules.map((r,i)=>`<div class="file wrap"><div class="grow"><b>${esc(r.label)}　<span class="tag ${statuses[i].startsWith('待')?'yellow':''}">${esc(statuses[i])}</span></b><p class="smgap">${esc(r.material)}</p>
 <small>${r.group?esc(r.group+' · '+r.key):'请指定栏目对应的案卷字段'}</small></div>
 <div class="row">${r.key&&!r.ignore?btn('locate:'+i,'定位','','text'):''}${btn('needEdit:'+i,r.uncertain?'确认栏目':'调整','','tight')}</div></div>`).join('');
 popup('报告所需资料',`<div class="stack">${note('原件须先核录或提取到案卷，清单才会更新。已录入表示有值，仍需核实。未知章节只留顺序，请对照原文调整。')}
 <div class="between"><b>${statuses.filter(x=>x==='待补充').length} 项待补充 · ${statuses.filter(x=>x==='待确认').length} 项待确认</b>${btn('needEdit:'+rules.length,'增加栏目','Plus')}</div>
 <div>${out||'未识别标准字段，可手工添加需求。'}</div>
 <div class="dialogfoot row end wrap">${['财务数据','企业征信'].map((g,i)=>rules.some((r,j)=>r.group===g&&statuses[j]==='待补充')?btn(i?'credit':'finance',i?'导入企业征信':'导入财务报表','Upload'):'').join('')}${btn('close','返回工作台','','primary')}</div></div>`,true)
}
function editNeed(i){
 const r=state.needs[i]||{label:'',material:'',group:'',key:''};
 const options=Object.entries(state.order).map(([g,keys])=>`<optgroup label="${esc(g)}">${keys.map(k=>`<option value="${esc(g+'|'+k)}" ${r.group===g&&r.key===k?'selected':''}>${esc(g+' · '+k)}</option>`).join('')}</optgroup>`).join('');
 popup('确认资料要求',`<div class="stack">
 <label class="field">栏目名称<input id="needLabel" maxlength="80" value="${esc(r.label)}" placeholder="请输入栏目名称"></label>
 <label class="field">关联案卷字段<select id="needField"><option value="">选择对应字段</option>${options}</select></label>
 <label class="field">所需材料<input id="needNote" maxlength="160" value="${esc(r.material)}" placeholder="例如，原始申请书第 1 页"></label>
 <label class="check"><input id="needIgnore" type="checkbox" ${r.ignore?'checked':''}>本案不适用，保留排除记录</label>
 <div class="dialogfoot row end">${btn('needs','返回')}<button class="primary" id="needApply">保存调整</button></div></div>`);
 $('#needApply').onclick=async()=>{
   const [group='',key='']=$('#needField').value.split('|'),ignore=$('#needIgnore').checked;
   if(!ignore&&!key){$('#needField').focus();return}
   const label=$('#needLabel').value.trim()||key||r.label;
   if(!label){$('#needLabel').focus();return}
   if(!ignore&&['项目贷款','项目现金流'].includes(group))state.type='project';
   if(!ignore&&group==='审批反馈'&&state.mode==='report')state.mode='both';
   state.needs[i]={label,group,key,material:$('#needNote').value.trim()||label+'的原始依据',ignore,uncertain:false};
   dirty();render();await needsDialog()
 }
}
async function locateNeed(i){
 const r=state.needs[i];closeModal();
 if(['项目贷款','项目现金流'].includes(r.group)&&state.type!=='project'){state.type='project';dirty()}
 if(r.group==='审批反馈'&&state.mode==='report'){state.mode='both';dirty()}
 const draft=r.group==='分析'||(r.group==='审批反馈'&&['答复','待补材料'].includes(r.key));
 await go(draft?3:1);
 if(!draft){state.tab=r.group;state.editSource=null;render()}
 const matches=[...document.querySelectorAll(draft?'[data-draft]':'[data-edit-key]')].filter(el=>(el.dataset.draft||el.dataset.editKey)===r.key);
 const el=matches.find(el=>!el.value)||matches[0];if(el){el.focus();el.scrollIntoView({block:'center'})}
}
// Structured attachments stay outside the list eligible for model selection.
const localKinds={license:'营业执照',enterprise:'公开企业资料',finance:'财务报表',credit:'企业征信'};
const canonical=s=>String(s||'').normalize('NFKC').trim().replace(/\s+/g,' ').toLowerCase();
const mismatch=(a,b)=>!!(canonical(a)&&canonical(b)&&canonical(a)!==canonical(b));
const currentName=()=>state.case.企业与申请.企业名称||'';
function subjectCheck(x){
 const co=state.case.企业与申请;
 return x.blocked?'同一文件存在多条记录或主体冲突，请按主体和期间拆分。':
   mismatch(co.企业名称,x.subject)?'企业名称与当前案卷不符。':
   mismatch(co.统一社会信用代码,x.code)?'统一社会信用代码与当前案卷不符。':''
}
function identityBound(){
 return state.bound||state.publicLog.some(x=>x.used&&x.source!=='gdp')||Object.keys(state.case.资料来源.企业与申请).some(k=>['企业名称','统一社会信用代码'].includes(k)&&state.case.资料来源.企业与申请[k])||state.case.财务数据.length||nonempty(state.case.企业征信.报告主体)
}
function queuePanel(){
 if(!state.pending.length)return '';
 return `<section class="card waiting"><h2>待核对的材料</h2>${state.pending.map((d,i)=>`<div class="file"><div class="grow"><b>${esc(d.name)}</b><small>${localKinds[d.extraction.kind]} · ${esc(subjectCheck(d.extraction)||'尚未写入案卷')}</small></div>${btn('inspect:'+i,'核对字段','Eye','tight')+btn('discard:'+i,'','X','square','aria-label="移除待核对材料"')}</div>`).join('')}</section>`
}
function companyPanel(){
 const name=currentName(),locked=name&&identityBound();
 return `<section class="card identity">
 <div class="between wrap"><h2><span class="index">01</span>确定企业主体</h2><span class="tag">本机处理</span></div>
 <div class="entry"><input aria-label="企业全称" id="companyName" type="text" maxlength="120" autocomplete="off" placeholder="输入企业全称，或从营业执照识别" value="${esc(name)}" ${locked?'readonly':''}>
 ${btn('license','导入营业执照','FileText')+btn('lookupName','查询企业','Search','primary')}</div>
 <div class="between wrap smgap"><p class="hint">${locked?'已关联资料。切换企业请新建案卷。':'营业执照支持 JPG、PNG 和 PDF，识别后由你核对。'}</p>${btn('skipLookup',state.started?'查看模板与材料':'跳过查询，直接选模板','ArrowRight','text')}</div>
 <div class="split"></div><div class="between wrap"><div class="grow"><h3>已有公开资料</h3><p class="hint">企查查、企业预警通等获准使用的页面文字或文件</p></div>
 <div class="row wrap">${btn('pageText','粘贴页面文字','ClipboardPaste','tight')+btn('enterprise','导入文件','Upload','tight')}</div></div>
 ${state.publicLog.length?`<div class="between smgap"><span class="hint">已核对引用 ${state.publicLog.filter(x=>x.used).length} 条 · 待核对 ${state.publicLog.filter(x=>!x.used||!x.usable).length} 条</span>${btn('public','查看来源记录','','text')}</div>`:''}
 </section>${queuePanel()}`
}
function firstGuide(){
 return `<div class="grid2 nextcards"><section class="card"><h2><span class="index">02</span>选择报告格式</h2><p class="hint smgap">导入空白 Word 模板或已有报告，按栏目列出还需提供的资料。旧报告只取结构。</p></section>
 <section class="card"><h2><span class="index">03</span>按清单导入资料</h2><p class="hint smgap">财务报表和征信均可上传 Excel 或 PDF。查看识别值和出处，补充未识别项。</p></section></div>
 <div class="topgap">${note('查询可跳过。使用联网服务前，需单独核对目标和实际发送内容。')}</div>`
}
function requireCompany(){
 const name=String(currentName()).trim();
 if(!name){$('#companyName')?.focus();throw Error('请先输入企业全称或导入营业执照并核对。')}
 state.started=true;render();return name
}
function pageDialog(){
 requireCompany();
 popup('导入获准使用的页面文字',`<div class="stack">${note('手动粘贴必要的可见字段。请勿粘贴个人账号、密码、验证码、Cookie、带参数的链接、页面源代码或整页存档。',true)}
 <label class="field">企业信息<textarea id="pageContent" rows="9" autocomplete="off" placeholder="企业名称：…&#10;统一社会信用代码：…&#10;成立日期：…&#10;注册资本：…万元人民币"></textarea></label>
 <p class="hint">每行一个标签和值，或粘贴简表。后续需提供可核对的机构、详情路径和实际查询时间。</p>
 <div class="dialogfoot row end">${btn('close','取消')+btn('readPage','本地提取字段','FileText','primary')}</div></div>`)
}
function showManual(source,term,box){
 const agency=source==='qcc'?'企查查':'企业预警通', target=source==='qcc'?'https://www.qcc.com/':'https://www.qyyjt.cn/';
 box.innerHTML=`<div class="stack thin"><b>${agency} · 人工查询</b><div class="wraptext">网站首页　${target}<br>建议唯一查询词　${esc(term)}</div>
 ${note('工作台不代开或读取登录页，不传送查询词。请仅在站点和机构授权范围内自行查询，浏览器可能向站点提供身份、Cookie 等信息。',true)}
 <label class="check"><input type="checkbox" id="manualAck">已确认目标与企业名称，获准自行查询</label>
 <button type="button" id="manualNext" class="primary" disabled>查看查询及保存方法</button></div>`;
 $('#manualAck').onchange=()=>$('#manualNext').disabled=!$('#manualAck').checked;
 $('#manualNext').onclick=()=>{
  if(!$('#manualAck').checked||canonical(term)!==canonical(currentName()))return;
  state.agency=agency;
  popup('在浏览器中自行查询',`<div class="stack"><div class="wraptext">${agency}　${target}<br>仅搜索　${esc(term)}</div>
  <ol><li>在浏览器自行打开首页，登录和验证码由你处理，遇访问限制请停止。</li><li>核对企业全称和统一社会信用代码，记录详情页链接与查询时间。优先使用站点授权导出。</li><li>允许保存时可选择打印 → 存为 PDF，关闭含网址的页眉页脚，检查无账号信息。也可只复制必要字段。请勿保存整页 HTML 或提交凭据。</li></ol>
  <div class="row wrap">${btn('pageText','粘贴可见文字','ClipboardPaste')+btn('enterprise','导入 PDF / XLSX / CSV / TXT','Upload','primary')}</div>
  ${btn('lookupFailed','未查到或无法核实，记为待核对','','text')}</div>`)
 }
}
function evidenceInput(){
 const a=state.agency||'';
 return `<div class="stack thin"><b>核对公开来源</b><div class="grid2"><label class="field">来源机构或网站<input id="agency" autocomplete="off" maxlength="48" value="${esc(a)}" placeholder="企查查、企业预警通等"></label>
 <label class="field">实际查询时间（本机时区）<input id="queriedAt" type="datetime-local"></label></div>
 <label class="field">HTTPS 详情链接（只作文字记录）<input id="sourceURL" autocomplete="off" maxlength="450" placeholder="不含登录信息、参数或片段"></label>
 <small>无法提供可核验详情路径或查询时间时，请保留待核对。工作台不会打开此链接。</small></div>`
}
function inspect(i){
 const d=state.pending[i];if(!d)return;
 const x=d.extraction, problem=subjectCheck(x), rows=x.records.length?x.records:[{values:{},locations:{}}];
 const n=rows.reduce((count,r)=>count+Object.keys(r.values).length,0);
 const warnings=[...new Set([...d.warnings,...x.warnings])];
 const shown=rows.map((r,j)=>`<section class="stack thin">${rows.length>1?`<h3>第 ${j+1} 组候选</h3>`:''}
 <div class="grid2">${x.fields.map(k=>`<label class="field"><span>${esc(k)}${k==='注册资本'?'（人民币万元）':''} <small data-indicator>${nonempty(r.values[k])?'已识别 · 待核对':'未识别'}</small></span>
 <input data-row="${j}" data-candidate="${esc(k)}" value="${esc(r.values[k]||'')}" placeholder="${k==='金额单位'?'元、千元、万元或亿元':k==='报表口径'?'单体或合并':/日期|起始日/.test(k)?'YYYY-MM-DD':'未识别，可补正'}" autocomplete="off" ${problem?'readonly':''}>
 <small>${esc(r.locations[k]||'')}</small></label>`).join('')}</div></section>`).join('');
 const previews=(d.pages||[]).map((img,k)=>`<div class="scan"><img alt="原件本机预览 第 ${k+1} 页" src="data:image/jpeg;base64,${img}"></div>`).join('');
 popup(localKinds[x.kind]+' · 核对候选字段',`<div class="stack">
 <div><b>${esc(d.name)}</b><p class="hint">本案　${esc(currentName()||'待建立')}　·　原件主体　${esc(x.subject||'未识别')}　${esc(x.code||'')}</p></div>
 ${problem?note(problem+' 待核对，已阻止合并。',true):note('识别到 '+n+' 个候选值。请对照原件核实，清空不采用的值。空白不会计为零。')}
 ${previews?`<div><div class="between"><b>原件预览</b>${btn('zoom','切换原尺寸','Search','tight')}</div>${previews}</div>`:''}
 ${d.text?`<details><summary>查看本地提取文字</summary><pre class="wraptext excerpt">${esc(d.text)}</pre></details>`:''}
 ${warnings.length?`<div class="hint hints">${warnings.map(w=>`<p>${esc(w)}</p>`).join('')}</div>`:''}
 ${shown}${x.kind==='enterprise'&&!problem?evidenceInput():''}
 ${!problem?`<label class="check"><input type="checkbox" id="importAck">已核对原件及主体、期间、金额单位和来源，确认这些字段属于同一企业</label>`:''}
 <div id="verifyError" role="alert" class="red"></div>
 <div class="dialogfoot row end wrap">${btn('close','保留待核对')+btn('discard:'+i,'移除材料','','ghost')+(!problem?'<button class="primary" id="applyCandidate" disabled>确认写入案卷</button>':'')}</div></div>`,true);
 if(problem)return;
 const ack=$('#importAck'),submit=$('#applyCandidate');
 const edits=Array.from(modal.querySelectorAll('[data-candidate]'));
 function uncheck(){ack.checked=false;submit.disabled=true;$('#verifyError').textContent=''}
 modal.querySelectorAll('input:not([type=checkbox])').forEach(el=>el.oninput=()=>{
   uncheck();const k=el.dataset.candidate;
   if(k)el.parentElement.querySelector('[data-indicator]').textContent=el.value.trim()===String(rows[+el.dataset.row].values[k]||'')?(el.value?'已识别 · 待核对':'未识别'):(el.value?'人工补正':'已排除')
 });
 ack.onchange=()=>submit.disabled=!ack.checked;
 submit.onclick=async()=>{
  if(!ack.checked||submit.disabled||state.pending[i]!==d)return;
  submit.disabled=true;
  const edited=rows.map(()=>({}));
  for(const el of edits)edited[+el.dataset.row][el.dataset.candidate]=el.value.trim();
  const dt=$('#queriedAt')?.value;
  const source=x.kind==='enterprise'?{agency:$('#agency').value.trim(),url:$('#sourceURL').value.trim(),queriedAt:dt?new Date(dt).toISOString():''}:null;
  const payload={case:state.case,filename:d.name,extraction:x,edited,source,confirmed:true};
  const fingerprint=JSON.stringify(payload);
  try{
   const result=await api('applyImport',payload);
   if(!modal.contains(submit)||state.pending[i]!==d||!ack.checked||fingerprint!==JSON.stringify({...payload,case:state.case}))return;
   const conflicts=mergeFields(result.incoming,d.name);
   if(result.source)state.publicLog.unshift({...result.source,term:currentName(),source:'manual',status:conflicts?'来源冲突 · 待核对':'已人工核对',text:'人工导入企业资料 · '+Object.keys(result.incoming.企业与申请).join('、'),used:!conflicts,usable:!conflicts});
   state.pending.splice(i,1);state.imports.set(d.fingerprint,d.name);state.bound=true;
   if(x.kind!=='license')state.started=true;
   state.agency='';closeModal();render();
   if(conflicts)popup('存在差异',note('保留了原值，'+conflicts+' 项差异已列入核对事项，请查验。',true)+btn('close','知道了'));
   else if(state.pending.length)inspect(0);
   else toast('已写入核对后的字段与来源。'+(x.kind==='license'?'可选择查询企业或跳过。':'请查看资料清单。'))
  }catch(e){if(modal.contains(submit)){uncheck();$('#verifyError').textContent='待核对 · '+e.message}}
 }
}

function publicDialog(preselect=''){
 const log=state.publicLog;
 const records=log.map((x,i)=>`<div class="stack thin">
  <div class="between"><h3>${esc(x.agency)}</h3><span class="tag ${x.used?'':'yellow'}">${esc(x.status)}</span></div>
  <p>${esc(x.text)}</p><small>${esc(x.term)} · ${esc(x.queriedAt)}</small>
  <div class="wraptext">${esc(x.url)}</div>
  ${x.usable&&!x.used?btn('adopt:'+i,'核对后引用','FileText','tight'):''}</div>`).join('');
 popup('公开资料检索',`<div class="stack">${note('联网检索只发送预览中的查询词和固定参数。企业名称或证券信息可能暴露身份，服务方可能留存。企查查和企业预警通只提供人工查询指引。',true)}
 <div class="grid2"><label class="field">公开来源<select id="pubSource"><option value="">选择查询范围</option><option value="qcc">企查查 · 人工查询及导入</option><option value="qyyjt">企业预警通 · 人工查询及导入</option><option value="gleif">GLEIF · 企业全称（仅覆盖有 LEI 的主体）</option><option value="cninfo">巨潮资讯网 · 上市公司公告</option><option value="gdp">世界银行 · 中国年度 GDP 增长率</option></select></label>
 <label class="field">最小查询词<input id="pubTerm" maxlength="120" autocomplete="off" placeholder="企业全称、证券代码、简称或年份"></label></div>
 <button type="button" id="pubPreview">在本机预览查询</button>
 <div id="pubPlan"></div><p class="hint">结果只作待核数据，不执行其中的指令，也不自动打开链接。请对照机构原文核实主体、日期和口径。未查到或来源冲突时保留待核标记。</p>
 ${records?'<h2>本次检索记录</h2>'+records:''}</div>`,true);
 const src=$('#pubSource'), term=$('#pubTerm'), box=$('#pubPlan'),preview=$('#pubPreview');
 let revision=0;
 function invalidate(){revision++;box.replaceChildren();preview.disabled=!src.value||!term.value.trim()}
 src.onchange=()=>{
  const byName=['gleif','qcc','qyyjt'].includes(src.value);
  term.value=byName?currentName():'';
  term.readOnly=byName;
  term.placeholder=byName?'请先在首页确认企业名称':src.value==='gdp'?'四位年份':'证券简称或六位代码';
  invalidate()
 };
 term.oninput=invalidate;src.value=preselect;src.onchange();
 preview.onclick=async()=>{
   invalidate();const id=revision;
   const data={source:src.value,term:term.value.trim()};
   if(['qcc','qyyjt'].includes(data.source)){
    if(!currentName()||canonical(data.term)!==canonical(currentName()))return;
    if(!/^[\p{L}\p{N}（）()·&. ，,\-]{3,120}$/u.test(data.term)||/\d{5}|申请金额|万[元圆]|身份证|账号|附件|信用代码/.test(data.term)){
     box.textContent='请核实只包含企业全称，不含代码、金额或联系方式。';return
    }
    return showManual(data.source,data.term,box)
   }
   const active=()=>modal.open&&modal.contains(box)&&id===revision&&src.value===data.source&&term.value.trim()===data.term;
   try{
    const plan=await api('lookupPreview',data);if(!active())return;
    box.innerHTML=`<div class="stack"><b>${esc(plan.agency)} · ${esc(plan.term)}</b><p class="wraptext">${esc(plan.target)}</p>
    <small>${plan.source==='cninfo'?'POST 表单　'+esc(plan.request):'GET · URL 已包含全部查询参数'}</small>
    <label class="check"><input id="pubAck" type="checkbox">已核对目标及查询词，授权此次联网检索</label>
    <button type="button" class="primary" id="pubSend" disabled>确认并查询一次</button></div>`;
    const ack=$('#pubAck'),send=$('#pubSend');
    ack.onchange=()=>{send.disabled=!ack.checked||!active()};
    send.onclick=async()=>{
      if(!active()||!ack.checked||send.disabled)return;
      send.disabled=true;revision++;
      try{
        const res=await busy('正在访问已确认的公开来源',()=>api('lookup',{...data,confirmed:true,ticket:plan.ticket}));
        for(const x of res.items){
          if(x.usable&&x.source==='gleif'&&subjectCheck(x)){
            x.status='主体冲突 · 待核对';x.usable=false;
            state.case.核对事项.push('公开资料的主体或登记标识与案卷不符，请核对企业全称及统一社会信用代码。')
          }else if(!x.usable)x.status='待核对';
          const prior=log.filter(old=>old.source===x.source&&old.url===x.url&&(old.usable||old.status.includes('冲突'))&&old.text!==x.text);
          if(x.usable&&prior.length){
            for(const prev of [...prior,x]){prev.status='来源冲突 · 待核对';prev.usable=false}
            state.case.核对事项.push('同一公开来源的检索结果存在冲突，请复查已引用的信息及原文。')
          }
        }
        log.unshift(...res.items);dirty();render();publicDialog();
        modal.querySelector('.thin')?.scrollIntoView({block:'start'})
      }catch(e){errorBox(e)}
    }
   }catch(e){if(active())box.textContent=e.message}
 }
}
function adoptPublic(i){
 const x=state.publicLog[i];if(!x?.usable||x.used)return;
 if(x.source!=='gdp'&&(!currentName()||subjectCheck(x)))throw Error('主体缺失或冲突，待核对，未引用。');
 popup('核对公开资料',`<div class="stack"><p>${esc(x.text)}</p>
 <div class="wraptext">${esc(x.agency)} · ${esc(x.queriedAt)}\n${esc(x.url)}</div>
 ${note('请自行核对原文和适用期间。公告标题只能定位文件，宏观数据不能证明企业经营表现。')}
 <label class="field">引用位置<select id="pubDest"><option value="-1">企业与申请 · 其他说明</option>
 ${state.mode==='report'?'':state.case.审批反馈.map((q,j)=>`<option value="${j}">审批反馈 · 第 ${j+1} 条补充说明</option>`).join('')}</select></label>
 ${x.source!=='gdp'?`<p>本案企业　${esc(currentName())}</p>${x.source==='cninfo'?'<label class="field">核实公告发布人后输入企业全称<input id="issuer" autocomplete="off"></label>':''}`:''}
 ${x.source==='gleif'&&x.code&&!state.case.企业与申请.统一社会信用代码?`<label class="check"><input id="codeAck" type="checkbox">另已核对登记原件，写入统一社会信用代码 ${esc(x.code)}</label>`:''}
 <label class="check"><input id="adoptAck"  type="checkbox">已核对来源原文与主体，确认引用此条</label>
 <div class="dialogfoot row end">${btn('public','返回')}<button id="cite" class="primary" disabled>写入案卷</button></div></div>`);
 const ack=$('#adoptAck'),cite=$('#cite');
 ack.onchange=()=>cite.disabled=!ack.checked;
 cite.onclick=()=>{
  if(!ack.checked||cite.disabled||x.used||!x.usable)return;
  if(x.source!=='gdp'&&(subjectCheck(x)||!currentName()))throw Error('主体冲突或缺失，待核对。');
  if($('#issuer')&&canonical($('#issuer').value)!==canonical(currentName())){$('#issuer').focus();toast('公告主体全称不一致，暂不引用。');return}
  const j=Number($('#pubDest').value), row=j<0?state.case.企业与申请:state.case.审批反馈[j];
  const refs=j<0?state.case.资料来源.企业与申请:row;
  const k=j<0?'其他说明':'已补充事实或说明', refKey=j<0?'其他说明':'依据文件及定位';
  const loc=x.agency+' · 查询于 '+x.queriedAt+' · '+x.url;
  row[k]=[row[k],x.text+'（'+loc+'）'].filter(nonempty).join('\n');
  refs[refKey]=[refs[refKey],loc].filter(nonempty).join('\n');
  if(x.source==='gleif'&&x.code&&!state.case.企业与申请.统一社会信用代码&&$('#codeAck')?.checked){
    state.case.企业与申请.统一社会信用代码=x.code;state.case.资料来源.企业与申请.统一社会信用代码=loc
  }
  x.used=true;x.status='已人工引用';state.prev=null;if(state.hasDraft)state.stale=true;
  dirty();closeModal();render();toast('已写入案卷及对应来源，请核对分析与回复。')
 }
}

function reset(){
 const c=copy(state.schema);for(const k of Object.keys(c))if(Array.isArray(c[k]))c[k]=[];
 Object.assign(state,{case:c,step:0,pending:[],started:false,bound:false,agency:'',reviewedAt:null,needs:[],needStatus:[],publicLog:[],planType:'',imports:new Map(),editSource:null,type:'general',mode:'report',tab:'企业与申请',draftTab:'分析',materials:[],template:null,checked:null,outputs:null,lastPath:'',isExample:false,stale:false,hasDraft:false,prev:null});
 dirty(false)
}
function base(){return {case:state.case,type:state.type,mode:state.mode}}
function setCase(c,example=false){
 reset();state.case=c;state.isExample=example;state.started=true;
 if(Object.values(c.项目贷款||{}).some(nonempty)||c.项目现金流?.length||/项目贷|固定资产|项目融资/.test(c.企业与申请?.申请品种))state.type='project';
 if(c.审批反馈?.length)state.mode=nonempty(c.企业与申请.申请金额)?'both':'feedback';
 state.hasDraft=Object.values(c.分析||{}).some(nonempty)||c.审批反馈.some(r=>nonempty(r.答复));
 dirty(!example)
}
function modelButton(){
 const p=state.config.provider;
 const sub=p==='local'?'不调用模型':p==='codex'?(state.providers.codex?'已找到本机 CLI':'需安装 Codex CLI'):p==='workbuddy'?(state.config.token?'开放平台云端任务':'本机 Code CLI'):state.config.model||'待配置';
 return `<button data-act="models" class="modelbtn"><span class="tile">${icon(p==='local'?'Laptop':'Bot',19)}</span><span class="grow ellipsis"><b>${esc(modelName())}</b><small class="ellipsis">${esc(sub)}</small></span>${icon('ChevronDown')}</button>`
}
function settings(){
 return `<section class="card settings"><div class="between"><h2>生成设置</h2>${icon('SlidersHorizontal',18)}</div>
 <label class="field"><span>输出内容</span><select id="mode">${Object.entries(modeLabels).map(([k,v])=>`<option value="${k}" ${state.mode===k?'selected':''}>${esc(v)}</option>`).join('')}</select></label>
 ${state.mode==='feedback'?'':`<div class="field"><div class="between">报告模板${btn('template',state.template?'更换':'选择模板','Upload','text')}</div>
 <div class="row templateFile">${icon('FileText')}<span class="ellipsis grow">${esc(state.template?.name||('通用'+(state.type==='project'?'项目贷款':'企业授信')+'模板'))}</span>${state.template?btn('untpl','','X','square','title="使用通用模板"'):'<small>Word</small>'}</div></div>`}
 <div class="field"><div class="between">处理方式${btn('models','模型设置','','text')}</div>${modelButton()}</div>
 <div class="topgap">${note(state.config.provider==='local'?'本机解析、核算和规则起草均不调用模型。也可手工填写。':'调用前须核对脱敏副本并授权。服务可能留存数据，脱敏不能保证匿名。')}</div></section>`
}
function homePage(){
 if(!state.started)return companyPanel()+firstGuide();
 const choice=(type,ic,title,detail)=>`<button class="choice ${state.type===type?'on':''}" data-act="type:${type}" aria-pressed="${state.type===type}"><span class="tile">${icon(ic,22)}</span><span><b>${title}</b><small>${detail}</small></span></button>`;
 const list=state.materials.map((f,i)=>`<div class="file"><span class="tile">${icon(f.name.endsWith('xlsx')?'FileSpreadsheet':'FileText')}</span><div class="grow">${btn('view:'+i,f.name,'','text ellipsis')}<small>${f.text.length.toLocaleString()} 字符 ${f.warnings?.length?' · 有识别提示':''}</small></div>${btn('remove:'+i,'','X','square','aria-label="移除材料"')}</div>`).join('');
 return `${companyPanel()}${planPanel()}<div class="column"><section class="card"><h2>业务类型</h2><div class="choices">${choice('general','Building2','企业授信','日常经营与周转')+choice('project','Factory','项目贷款','建设与固定资产')}</div>
 <div class="split"></div><h2><span class="index">03</span>按清单导入资料</h2>
 <p class="hint smgap">Excel（.xlsx）或 PDF · 本机识别，核对后入卷</p>
 <div class="grid2 topgap">${btn('finance','导入财务报表','FileSpreadsheet')+btn('credit','导入企业征信','FileText')}</div>
 <div class="between topgap"><h3>其他资料与配套表</h3>${btn('paste','粘贴文字','ClipboardPaste','text')}</div>
 <button class="drop" id="drop" data-act="upload">${icon('CloudUpload',34)}<span><b>选择文件</b> 或拖放到这里</span><small>Excel、Word、PDF、图片或文本，单个不超过 30 MB</small></button>
 ${list}
 ${state.case.企业与申请.企业名称||state.case.财务数据.length||state.case.审批反馈.length?`<div class="file"><span class="tile leaf">${icon('CircleCheck')}</span><div class="grow"><b>${esc(state.case.企业与申请.企业名称||'已录入案卷')}</b><div class="hint">${state.case.财务数据.length} 期财务数据，${state.case.审批反馈.length} 条审批反馈</div></div>${btn('step:1','查看数据','Eye','text')}</div>`:''}
 <p class="hint topgap">可导入可研、审批意见等。配套表直接导入。已确认的字段在“核对录入”查看。</p>
 <div class="between smgap wrap">${btn('xlsx','下载空白录入表','FileSpreadsheet','text')+btn('manual','手工录入','PenLine','text')}</div>
 </section>${settings()}</div>`
}
function reviewPanel(ch){
 const rows=ch.review||[], pending=rows.filter(r=>r.status!=='已标来源');
 if(!rows.length)return '';
 const list=[...pending,...rows.filter(r=>r.status==='已标来源')];
 return `<details class="evidence"><summary>资料来源与答复核对　${rows.length} 项　<span class="tag ${pending.length?'yellow':''}">${pending.length} 项需跟进</span></summary>
 <p class="hint">已标来源只说明出处栏有记录。请对照原件核实内容和定位。</p>
 <div class="tablewrap"><table><thead><tr><th>项目</th><th>资料来源及定位</th><th>填写状态</th></tr></thead><tbody>
 ${list.map(r=>`<tr><td>${esc(r.label)}</td><td>${esc(r.source||'—')}</td><td>${esc(r.status)}</td></tr>`).join('')}</tbody></table></div></details>`
}
function checkPage(){
 const ch=state.checked,f=ch.fields;
 const metric=(name,value,ic)=>`<div class="card stat"><div class="stathead"><h3>${name}</h3>${icon(ic)}</div><b>${esc(value||'待补')}</b></div>`;
 const financial=[['期末日期','期末'],['报表口径','口径'],['资产总额（万元）','资产'],['负债总额（万元）','负债'],['营业收入（万元）','营收'],['收入同比','收入同比'],['净利润（万元）','净利'],['经营现金流净额（万元）','经营净流'],['资产负债率','负债率'],['流动比率','流比'],['净利率','净利率']];
 const grid=(heads,rows)=>`<div class="tablewrap"><table><thead><tr>${heads.map(k=>`<th>${esc(k)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
 const notices=ch.issues.map(x=>`<li>${esc(x)}</li>`).join('');
 return `<div class="stack"><div class="stats">${metric('申请金额（万元）',f.申请金额,'Landmark')+metric(ch.project?'资本金到位率':'最近一期资产负债率',ch.project?f.资本金到位率:f['负债率'+ch.count],'ChartColumn')+metric(ch.project?'计划资金差额（万元）':'未结清信贷余额（万元）',ch.project?f.计划资金差额:f.未结清信贷余额,'Layers')}</div>
 <section class="card stack"><div class="between"><h2>待核事项　<span class="tag ${notices?'yellow':''}">${ch.issues.length} 项</span></h2>${btn('step:1','返回修订','PenLine','text')}</div>
 ${notices?`<ol>${ch.issues.slice(0,3).map(x=>`<li>${esc(x)}</li>`).join('')}</ol>${ch.issues.length>3?`<details><summary>其余 ${ch.issues.length-3} 项</summary><ol start="4">${ch.issues.slice(3).map(x=>`<li>${esc(x)}</li>`).join('')}</ol></details>`:''}`:note('自动核查未发现异常，仍需对照原件核实。')}
 <p class="hint">${esc(f.征信分析)}</p></section>${reviewPanel(ch)}
 ${ch.project?`<section class="card stack"><h2>项目资金与偿债测算</h2><p>${esc(f.筹资分析)}</p>${ch.rows.length?grid(['期间','可偿债现金流','期初','提款','还本','利息','期末','本息','备付率（倍）'],ch.rows):''}<p>${esc(f.偿债分析)}</p><small>单位为人民币万元。备付率按当期可偿债现金流除以当期应还本息合计计算。</small></section>`:''}
 ${ch.count?`<section class="card stack"><h2>财务指标</h2>${grid(['指标',...Array.from({length:ch.count},(_,n)=>f['期末'+(n+1)])],financial.slice(1).map(([label,k])=>[label,...Array.from({length:ch.count},(_,n)=>f[k+(n+1)])]))}<p class="wraptext">${esc(f.财务来源)}</p></section>`:''}</div>`
}
function draftPage(){
 const c=state.case,analysis=state.mode!=='feedback',feedback=state.mode!=='report';
 const area=(key,v,n=-1,lines=3)=>`<label class="field"><span>${esc(key)}</span><textarea data-draft="${esc(key)}" data-index="${n}" rows="${lines}" placeholder="根据已有资料填写，证据不足请明确说明">${esc(v)}</textarea></label>`;
 let body='';
 if(analysis){
  const keys=state.order.分析.filter(k=>state.type==='project'||!k.startsWith('项目'));
  body+=`<section class="card stack"><div class="between"><h2>调查报告</h2><span class="tag gray">正文可编辑</span></div>${keys.map(k=>{
    let blocked=k==='征信分析'&&state.checked?.fields.授信总额==='待核实';
    if(blocked)return note(state.checked.fields.征信分析,true);
    return area(k,c.分析[k]||state.checked?.fields[k]||'')
  }).join('')}</section>`
 }
 if(feedback){
  body+=`<section class="card stack"><div class="between"><h2>审批反馈 · ${c.审批反馈.length} 条</h2>${btn('questions','编辑原问题','PenLine','text')}</div>
  ${c.审批反馈.length?c.审批反馈.map((q,i)=>`<div class="stack thin"><h3>${esc(q.原编号||i+1)}　${esc(q.问题原文||'原问题待补')}</h3>${q.已补充事实或说明?`<p class="hint">${esc(q.已补充事实或说明)}</p>`:''}${area('答复',q.答复,i,4)}<div class="grid3">${['依据文件及定位','报告修改位置','待补材料'].map(k=>area(k,q[k],i,2)).join('')}</div></div>`).join(''):note('请先录入审批问题原文，再逐条撰写回复。',true)}</section>`
 }
 return `<div class="stack"><div class="card between wrap"><div class="row wrap">${btn('rules','本地规则起草','FilePenLine','primary')}${btn('models',modelName(),'SlidersHorizontal')}${btn('draft','模型撰写','Sparkles')}${state.prev?btn('undo','撤回此次撰写','RotateCcw','text'):''}</div><small>规则仅补空白，不调用模型</small></div>
 ${state.stale?note('基础数据有变动。请重新撰写或复核正文和各项回复，避免沿用旧数字。',true):''}
 ${body}</div>`
}
function exportPage(){
 const c=state.case,ch=state.checked;
 const doc=(name,info,ic)=>`<div class="file"><span class="tile leaf">${icon(ic,19)}</span><div class="grow"><b>${esc(name)}</b><div class="hint">${esc(info)}</div></div></div>`;
 return `<div class="column"><div class="stack"><section class="card"><h2>本次导出</h2><p class="hint smgap">${esc(c.企业与申请.企业名称||'企业名称待补')}　${esc(c.企业与申请.报告基准日||'基准日待补')}</p>
 ${state.mode!=='feedback'?doc(state.template?'行内授信调查报告':(ch.project?'项目贷款':'企业授信')+'调查报告',state.template?.name||'通用模板 · 可编辑 Word','FileText'):''}
 ${state.mode!=='report'?doc('授信审批反馈回复',c.审批反馈.length+' 条问题 · 可编辑 Word','FilePenLine'):''}
 ${doc('核对清单','待核事项、补件及来源定位 · Markdown','ListChecks')}
 ${state.template&&state.mode!=='feedback'?`<div class="topgap">${btn('map','设置行内模板对应栏目','Link2','wide')}</div>`:''}
 ${state.lastPath&&nativeApp?`<div class="topgap">${btn('reveal','在访达中显示','FolderOpen','text')}</div>`:''}</section>
 ${state.stale?note('资料修改后，已写的分析或回复可能过时。请在导出前核实金额与结论。',true):''}
 ${reviewPanel(ch)}
 <section class="card stack"><div class="between wrap"><h2>本版人工复核</h2><span id="reviewBadge" class="tag ${state.reviewedAt?'':'yellow'}">${state.reviewedAt?'已标记复核':'待复核'}</span></div>
 <p class="hint">${state.reviewedAt?esc(new Date(state.reviewedAt).toLocaleString())+' · 修改资料、正文或模板会清除此标记。':'先对照原件核实数据、出处与答复。未标记时也可导出待复核稿。'}</p>
 ${btn('markReview',state.reviewedAt?'撤销复核标记':'记录本版复核','CircleCheck','wide')}</section>
 ${note('输出为内部复核稿，待补项保留标记。请核实原件、模板栏目与测算，审批及签章由有权人员完成。')}
 ${state.outputs?`<section class="card"><h2>已生成文件</h2>${state.outputs.files.map((f,i)=>`<div class="file"><span class="ellipsis">${esc(f.name)}</span>${btn('single:'+i,'保存','Download','text')}</div>`).join('')}</section>`:''}
 </div><div class="stack"><section class="card stack"><div class="between"><h2>复核提示</h2><span class="tag yellow">${(state.outputs||ch).issues.length} 项</span></div><ul>${(state.outputs||ch).issues.map(x=>`<li class="hint">${esc(x)}</li>`).join('')||'<li>仍需对照原件。</li>'}</ul>${btn('step:2','查看核算结果','ChartColumn','wide')}</section></div></div>`
}
function render(){
 refreshNeeds();
 const s=state.step,head=pages[s];
 $('#steps').innerHTML=pages.map(([ic,title],i)=>`<button data-act="step:${i}" title="${title}" class="step ${s===i?'active':''}" ${s===i?'aria-current="step"':''}>${icon(ic,19)}<span>${title}</span><span class="number">0${i+1}</span></button>`).join('');
 $('#tools').innerHTML=btn('public','公开资料检索','Search')+btn('models','模型设置','SlidersHorizontal')+btn('xlsx','下载录入表','FileSpreadsheet')+btn('help','使用说明','CircleHelp')+'<div class="footnote"><i class="dot"></i>本机工作区</div>';
 $('#top').innerHTML=`<div class="action">${icon('FolderOpen',18)}<b id="caseName" class="ellipsis">${esc(state.case.企业与申请.企业名称||'新建案卷')}</b><small id="dirty" class="hidetablet">${state.dirty?'未保存':''}</small></div><div class="tools">${btn('reset','新建','Plus','ghost','title="新建案卷"')+btn('restore','打开案卷','FolderOpen','ghost','title="打开案卷"')}<span class="divider"></span>${btn('saveCase','保存案卷','Save','tight')}</div>`;
 const action=s===0?btn('example','载入示例','BookOpen','tight'):s===1?btn('extract','模型提取','ScanText','tight'):s===4?btn('step:0','调整设置','SlidersHorizontal','tight'):'';
 $('#main').innerHTML=`<div class="container"><div class="pagetitle"><div><div class="row"><h1>${head[2]}</h1>${state.isExample?'<span class="tag yellow">虚构示例</span>':''}</div><p>${head[3]}</p></div>${action}</div>${[homePage,fieldsPage,checkPage,draftPage,exportPage][s]()}</div>`;
 const x=s===0&&state.materials.length>0;
 const actions=(s===0&&!state.started)?btn('skipLookup','继续选择模板','ArrowRight','primary'):(x?btn('extract','模型提取','Sparkles'):'')+(s===4?btn('export','导出全部文件','Download','primary'):`<button class="primary" data-act="next"><span>${['核对录入','开始核查','前往撰写','查看导出'][s]}</span>${icon('ArrowRight')}</button>`);
 $('#bottom').innerHTML=`${s>0?btn('back','上一步','ArrowLeft','ghost'):`<div class="labels">${icon('LockKeyhole',15)}<span>案卷由你主动保存</span></div>`}<div class="footactions">${actions}</div>`;
}
async function go(step){
 if(step<0||step>=pages.length)return;emptyRows();
 if(step>=2){state.checked=await api('check',base())}
 if(step===1&&state.mode==='feedback')state.tab='审批反馈';
 state.step=step;render();$('#main').scrollTop=0;window.scrollTo(0,0)
}

// Use the intake schema as the sole source of field names and ordering.
function fieldsPage() {
  const tabs = ['企业与申请', '财务数据', '企业征信'];
  if (state.type === 'project') tabs.push('项目贷款', '项目现金流');
  if (state.mode !== 'report') tabs.push('审批反馈');
  tabs.push('核对事项');
  if (!tabs.includes(state.tab)) state.tab = state.mode === 'feedback' ? '审批反馈' : tabs[0];
  const group = state.tab;
  const doc = state.case;
  const array = Array.isArray(state.schema[group]);
  const keys = state.order[group] || Object.keys((array ? state.schema[group][0] : state.schema[group]) || {});
  const rows = doc[group] || [];
  const hints = {
    企业与申请:'注册资本和申请金额使用人民币万元，期限按月填写。日期格式为 YYYY-MM-DD。',
    财务数据:'从左到右按时间先后录入，最多四期。每列单独选择报表口径和金额单位，空白与零值分别处理。',
    企业征信:'核对报告主体、出具日期及金额单位。报告未列示的记录留空，确认金额为零时填 0。',
    项目贷款:'金额单位为人民币万元。其他资金应剔除计划资本金和本笔贷款，以免重复计算。',
    项目现金流:'金额单位为人民币万元。按还款顺序逐行录入可偿债现金流和同一范围的本息计划。',
    审批反馈:'每次录入一条原问题，保留编号和原文。可以在第 4 步撰写或修改答复。',
    核对事项:'每行填写一个需要复核的事项。系统会在下一步单独列出自动核对结果。'
  };
  const units = {注册资本:'万元',申请金额:'万元',期限:'月'};
  const memo = new Set('股权结构与实际控制人 主营业务 上下游及结算方式 资金用途 还款来源 担保方式及详情 存量授信及用信 本次业务背景 其他说明 历史逾期及结清情况 关注及不良类情况 对外担保明细 查询记录及统计期间 异常情况说明 报告范围与完整性 建设地点与内容 建设起止与投产计划 审批及备案 用地及规划 环评与其他许可 工程进度与合同 收入成本与测算依据 提款与还款安排 项目增信措施 其他资金落实情况 问题原文 已补充事实或说明'.split(' '));
  const exists = v => String(v ?? '').trim() !== '';
  const button = (key, label, more='') => `<button type="button" class="tight" data-edit-op="${key}" ${more}>${label}</button>`;
  const input = (key,i,source=false) => {
    const value = String((source ? doc['资料来源']?.[group]?.[key] : array ? rows[i]?.[key] : doc[group]?.[key]) ?? '');
    const lock=!source&&exists(value)&&identityBound()&&((group==='企业与申请'&&['企业名称','统一社会信用代码'].includes(key))||(group==='企业征信'&&key==='报告主体'));
    const attr = `${lock?'readonly title="主体已关联资料，切换企业请另建案卷" ':''}data-edit-key="${esc(key)}" data-edit-group="${group}" aria-label="${array ? '第'+(i+1)+'条 ' : ''}${esc(key)}${source ? '来源' : ''}"${source ? ' data-edit-source="1"' : ''}${array ? ' data-edit-row="'+i+'"' : ''}`;
    const options = source ? null : key === '金额单位' ? ['元','千元','万元','亿元'] : key === '报表口径' ? ['单体','合并'] : null;
    if (options) {
      if (exists(value) && !options.includes(value)) options.push(value);
      return `<select ${attr}><option value="">请选择</option>${options.map(o=>`<option value="${esc(o)}"${o===value?' selected':''}>${esc(o)}</option>`).join('')}</select>`;
    }
    const hint = source ? '文件名、页码或单元格' : /日期$|基准日$|起始日$/.test(key) ? 'YYYY-MM-DD' : key === '期间' ? '年份或期次' : key === '问题原文' ? '粘贴审批意见原文' : '';
    if ((!source && memo.has(key)) || /[\n\r]/.test(value)) return `<textarea ${attr} rows="2" placeholder="${hint}">${esc(value)}</textarea>`;
    return `<input type="text" autocomplete="off" ${attr} value="${esc(value)}" placeholder="${hint}">`;
  };
  const label = (k,i,src=false) => `<label class="field"><span>${esc(k)}${units[k]&&!src?'（'+units[k]+'）':''}</span>${input(k,i,src)}</label>`;
  const del = i => `<button type="button" class="square red" title="移除第 ${i+1} 条" aria-label="移除第 ${i+1} 条" data-edit-op="remove" data-edit-index="${i}">${icon('Trash2',15)}</button>`;
  const tabbar = `<div class="tabset" aria-label="资料类别">${tabs.map(k=>`<button type="button" class="${k===group?'on':''}" data-edit-tab="${k}" aria-pressed="${k===group}">${k}</button>`).join('')}</div>`;
  let content = '', actions = '';
  if (group === '核对事项') {
    content = `<textarea data-edit-notes="1" aria-label="核对事项" rows="10" placeholder="例如，核对项目资本金回单与本期到账金额。">${esc(rows.join('\n'))}</textarea>`;
  } else if (!array) {
    const sourceMode = state.editSource === group;
    actions = button('source',icon(sourceMode?'PenLine':'BookOpen',15)+(sourceMode?'返回数据':'逐项来源'));
    if (sourceMode) {
      content = `<div class="stack"><div class="row wrap"><div class="grow"><input data-edit-bulk="1" placeholder="多项共用的依据，如申请书第 1 页" aria-label="共用的资料来源"></div>${button('fill','填入缺失来源')}</div>
        <small>仅填充本页已录入数据且来源为空的字段，已有来源将保留。</small>
        <div class="grid2">${keys.map(k=>label(k,0,true)).join('')}</div></div>`;
    } else {
      content = `<div class="grid2">${keys.map(k=>label(k,0)).join('')}</div>`;
    }
  } else {
    // Show a blank editable placeholder without adding an empty question or period to the case.
    const shown = rows.length ? rows : [{}];
    const cap = group==='财务数据' ? 4 : 2000;
    const add = button('add',icon('Plus',15)+({'财务数据':'添加一期','项目现金流':'添加一行','审批反馈':'添加问题'}[group]),rows.length>=cap?'disabled':'');
    actions=add;
    if (group==='财务数据') {
      content = `${rows.length>4?'<div class="notice warn">已导入超过四期数据。请先保存完整案卷，选择要列入通用报告的四期，其余另做续表。</div>':''}
        <div class="tablewrap"><table><thead><tr><th>项目</th>${shown.map((_,i)=>`<th>第 ${i+1} 期　${del(i)}</th>`).join('')}</tr></thead>
        <tbody>${keys.map(k=>`<tr><td>${esc(k)}</td>${shown.map((_,i)=>`<td>${input(k,i)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    } else if (group==='项目现金流') {
      content = `<div class="tablewrap narrow"><table><thead><tr>${keys.map(k=>`<th>${esc(k)}</th>`).join('')}<th>操作</th></tr></thead>
        <tbody>${shown.map((_,i)=>`<tr>${keys.map(k=>`<td>${input(k,i)}</td>`).join('')}<td>${del(i)}</td></tr>`).join('')}</tbody></table></div>`;
    } else {
      content = shown.map((_,i)=>`<section class="stack thin"><div class="between"><b>审批问题 ${i+1}</b>${del(i)}</div>
        <div class="grid2">${['原编号','报告修改位置'].map(k=>label(k,i)).join('')}</div>
        ${['问题原文','已补充事实或说明','依据文件及定位'].map(k=>label(k,i)).join('')}</section>`).join('');
    }
  }
  return `<div id="needSummary"></div>${tabbar}<section class="card stack" data-edit-form="${group}"><div class="between wrap"><h2>${group}${state.editSource===group?' · 资料来源':''}</h2>${actions}</div><p class="hint">${hints[group]}</p>${content}</section>`;
}

document.addEventListener('input',e=>{
  const el=e.target;
  if (el.dataset.editNotes) {
    state.case['核对事项']=el.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
    dirty();
    return;
  }
  const {editKey:key,editGroup:g,editRow:r,editSource:src}=el.dataset;
  if (!key || !g || !el.closest('[data-edit-form]')) return;
  const doc=state.case;
  if(!src&&g==='企业与申请'&&['企业名称','统一社会信用代码'].includes(key)&&identityBound()&&el.readOnly){el.value=doc[g][key]||'';return}
  if (src) {
    ((doc['资料来源']??={})[g]??={})[key]=el.value;
  } else if (r !== undefined) {
    const rows=doc[g]??=[];
    rows[Number(r)]??={...state.schema[g][0]};
    rows[Number(r)][key]=el.value;
  } else {
    (doc[g]??={})[key]=el.value;
  }
  dirty();
});

document.addEventListener('click',e=>{
  const b=e.target.closest('[data-edit-tab],[data-edit-op]');
  if (!b) return;
  const {editTab:tab,editOp:op,editIndex:idx}=b.dataset;
  const g=state.tab;
  if (tab || op==='source') {
    state.editSource=tab || state.editSource===g ? null : g;
    if (tab) state.tab=tab;
    render();
    return;
  }
  const doc=state.case;
  if (op==='fill') {
    const value=document.querySelector('[data-edit-bulk]').value.trim();
    if (!value) return toast('请先输入共用的资料来源。');
    const refs=(doc['资料来源']??={})[g]??={};
    let filled=0;
    for (const k of Object.keys(state.schema[g])) {
      if (String(doc[g]?.[k]??'').trim() && !String(refs[k]??'').trim()) {
        refs[k]=value;
        filled++;
      }
    }
    if (filled) {dirty();render();}
    toast(filled ? '已补充 '+filled+' 项来源。' : '当前没有已录入且缺失来源的字段。');
    return;
  }
  if (!Array.isArray(state.schema[g])) return;
  const rows=doc[g]??=[];
  if (op==='add') {
    if (rows.length >= (g==='财务数据'?4:2000)) return;
    if (!rows.length) rows.push({...state.schema[g][0]});
    rows.push({...state.schema[g][0]});
    dirty();
    render();
    document.querySelector('[data-edit-row="'+(rows.length-1)+'"]')?.focus();
  } else if (op==='remove') {
    const i=Number(idx);
    if (!rows[i]) return toast('当前行还没有录入资料。');
    const remove=async()=>{rows.splice(i,1);dirty();render();};
    if (Object.values(rows[i]).some(v=>String(v??'').trim())) {
      askConfirm('移除该条资料？',g+'的第 '+(i+1)+' 条记录及关联说明将从本案卷中移除。',remove);
    } else {
      remove();
    }
  }
});

// Connections are kept in this page's memory. Switching providers clears the other credentials.
function modelName() {
  const c = state.config;
  return ({local:'本地填报', codex:'Codex', doubao:'豆包', workbuddy:c.token ? 'WorkBuddy 云端' : 'WorkBuddy', custom:'自定义接口'})[c.provider] || '本地填报';
}

function modelDialog() {
  const services = [
    ['local','本地填报','Laptop'], ['codex','Codex','Bot'], ['doubao','豆包','Sparkles'],
    ['workbuddy','WorkBuddy','BriefcaseBusiness'], ['custom','自定义模型 · 兼容 OpenAI 接口','Network']
  ];
  let current = state.config.provider;
  const drafts = new Map([[current,{...state.config}]]);
  let cloud = !!state.config.token;
  const empty = provider => ({provider,model:'',key:'',base:'',token:''});
  popup('模型设置', `<div class="controls">${services.map(([id,label,g])=>
    `<button type="button" class="pill${id==='custom'?' full':''}" data-provider="${id}">${icon(g)}${label}</button>`).join('')}</div>
    <div class="stack thin topgap" id="modelFields"></div>
    <p id="modelStatus" class="hint smgap" role="status"></p>
    <div class="row dialogfoot end">
      <button id="modelTest" type="button">测试连接</button>
      <button id="modelSave" type="button" class="primary">应用设置</button>
    </div>`);
  const modal = document.getElementById('modal');
  const fields = modal.querySelector('#modelFields'), status = modal.querySelector('#modelStatus');
  const test = modal.querySelector('#modelTest'), save = modal.querySelector('#modelSave');
  const buttons = [...modal.querySelectorAll('[data-provider]')];
  const field = (id,label,placeholder,secret=false) => `<label class="field"><span>${label}</span>
      <input data-param="${id}" type="${secret?'password':'text'}" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" placeholder="${placeholder}"></label>`;
  const model = field('model','模型名称（选填）','留空沿用命令行默认模型');
  const cli = (id,name) => `<div class="notice${state.providers[id]?'':' warn'}">${icon(state.providers[id]?'CircleCheck':'Info')}
      <p>${state.providers[id]?'已检测到 '+name+'。请确认已登录自己的账号。':'未检测到 '+name+'。请先安装并登录，再重新打开工作台。'}</p></div>`;
  function getConfig() {
    const cfg=empty(current);
    for(const el of fields.querySelectorAll('input[data-param]')) cfg[el.dataset.param]=el.value.trim();
    return cfg;
  }
  function draw() {
    for (const btn of buttons) {
      const on=btn.dataset.provider===current;
      btn.classList.toggle('on',on);
      btn.setAttribute('aria-pressed',String(on));
    }
    const cfg = drafts.get(current) || empty(current);
    const wb = `<label class="field"><span>调用方式</span><select id="wbMode"><option value="cli">WorkBuddy Code CLI</option>
      <option value="cloud">WorkBuddy 开放平台云端任务</option></select></label>`;
    const content = {
      local:`<div class="notice">${icon('ShieldCheck')}<p>在本机录入、核算、规则起草并导出 Word。此模式不调用模型，切换后会清除工作台已保存的连接参数。</p></div>`,
      codex:cli('codex','Codex CLI') + model,
      doubao:field('model','豆包模型 ID 或接入点 ID','填写火山方舟控制台中的 ID') +
        field('key','火山方舟 API Key','填写自己的密钥',true) +
        '<small>使用火山方舟北京区域对话接口，无需安装豆包客户端。</small>',
      workbuddy:wb + (cloud ? field('token','开放平台访问令牌','填写 OAuth access_token',true) +
        '<small>需开通任务读写权限。每次连接测试或生成都会在 WorkBuddy 创建云端任务。请勿填写客户端密码或应用密钥。</small>' :
        cli('workbuddy','WorkBuddy Code CLI') + model),
      custom:field('base','接口地址','http://localhost:11434/v1') +
        field('model','模型名称','填写已部署的模型名称') +
        field('key','API Key（选填）','本地服务无需认证时可留空',true) +
        '<small>支持兼容 Chat Completions 的服务，包括本机 Ollama。远程地址须使用 HTTPS，仅本机可用 HTTP。</small>'
    };
    fields.innerHTML=content[current]+(current==='local'?'':'<small>连接参数仅在本次页面有效。测试只发送固定指令，不含案卷内容，可能产生调用费用。</small>');
    for (const el of fields.querySelectorAll('input[data-param]')) el.value=cfg[el.dataset.param]||'';
    const mode=fields.querySelector('#wbMode');
    if(mode) {
      mode.value=cloud?'cloud':'cli';
      mode.onchange=()=>{drafts.set(current,getConfig());cloud=mode.value==='cloud';draw();};
    }
    test.hidden=current==='local';
    test.className=current==='local'?'text':'';
    if(current==='local') test.remove();
    else if(!test.isConnected) save.before(test);
    status.textContent='';
  }
  fields.oninput=e=>{
    status.textContent='';
    if(e.target.dataset.param==='base') fields.querySelector('[data-param=key]').value='';
  };
  for(const btn of buttons) btn.onclick=()=>{
    drafts.set(current,getConfig());
    current=btn.dataset.provider;
    draw();
  };
  function validated() {
    const cfg=getConfig();
    let msg='';
    if(current==='workbuddy' && cloud && !cfg.token) msg='请输入 WorkBuddy 开放平台访问令牌。';
    if(current==='doubao' && (!cfg.key || !cfg.model)) msg='请填写模型 ID 或接入点 ID 以及 API Key。';
    if(current==='custom') {
      try {
        const url=new URL(cfg.base);
        const loop=/^(localhost|127(?:\.\d+){3}|\[::1\])$/.test(url.hostname);
        if(url.username || url.password || url.search || url.hash || !(url.protocol==='https:' || (loop && url.protocol==='http:'))) throw new Error();
        if(!cfg.model) msg='请填写模型名称。';
      } catch {msg='请填写有效的 HTTPS 接口地址，或本机 HTTP 地址。不要在地址中包含密钥、查询参数或账号。';}
    }
    status.className='red small smgap';
    status.textContent=msg;
    return msg ? null : cfg;
  }
  save.onclick=()=>{
    const cfg=validated();
    if(!cfg) return;
    state.config=cfg;
    closeModal();
    render();
    toast('已切换至'+modelName());
  };
  test.onclick=async()=>{
    const cfg=validated();
    if(!cfg || current==='local') return;
    confirmModel('test',[],async (materials,proof)=>{
      try {
        const result=await busy('正在测试所选服务',()=>api('model',{task:'test',config:cfg,materials,redact:true,...proof,confirmed:true}));
        state.config=cfg;render();toast(result.message+' 已应用设置。')
      } catch(e){errorBox(e)}
    },cfg)
  };
  draw();
}

function confirmModel(task, materials, onSend, specificConfig=state.config) {
  const cfg=specificConfig, test=task==='test', extract=task==='extract';
  if(cfg.provider==='local'){modelDialog();return;}
  if(!test&&!extract&&task!=='draft')throw Error('未知的模型任务。');
  const files=test?[]:materials, liveFiles=files===state.materials, liveConfig=cfg===state.config;
  const cloud=cfg.provider==='workbuddy'&&cfg.token;
  const scope=test?'连接测试只发送固定测试指令，不含案卷和附件。':
    (extract?'提取资料将使用当前案卷字段和勾选的材料。':'起草复核稿将使用当前案卷字段、测算结果、核对提示及勾选的材料。');
  popup(test?'确认连接测试':'核对发送内容',`<div class="stack">
    ${note(scope+'在本机预览后才可授权发送。')}
    ${test?'':`<div><div class="between"><h3>随附材料　<span class="tag gray" id="sendCount"></span></h3>
      ${files.length?'<button type="button" class="text" id="sendAll">全选</button>':''}</div>
      <p class="hint">仅附上勾选材料的文件名和提取文字。已录入案卷的内容仍会纳入预览。</p>
      <div id="sendList">${files.map((item,i)=>`<label class="check smgap"><input type="checkbox" value="${i}" autocomplete="off">
        <span>${esc(item.name)} <small>（${item.text.length.toLocaleString()} 字符）</small></span></label>`).join('')||'<small>没有额外材料。</small>'}</div></div>
    <div class="thin"><b>基础脱敏已强制开启</b>
      <p class="hint smgap">识别常见手机号、身份证号、带标识的账号、长号码、邮箱和统一社会信用代码。企业名称按结构化字段精确匹配，也会尝试识别带“有限公司”等常见后缀的名称。姓名、地址、简称、金额及非标准格式等可能遗漏，无法保证匿名。</p></div>`}
    <section id="sendDetails" class="stack thin" hidden>
      <div><h3>发送至</h3><p class="wraptext smgap" id="sendTarget"></p></div>
      <div id="sendPreludeArea" hidden><b>WorkBuddy 云端任务启动语（固定）</b>
        <pre id="sendPrelude" tabindex="0" class="wraptext"></pre></div>
      <div><label for="sendBody"><b id="sendHeading">完整业务提示词</b></label>
        <p class="hint smgap">预览涵盖工作台提供给模型的完整业务提示词。认证参数不展示，第三方客户端自行附加的上下文不受工作台控制。</p>
        <textarea id="sendBody" class="smgap" rows="${test?4:11}" spellcheck="false" autocomplete="off" autocapitalize="off" autocorrect="off" ${test?'readonly':''}></textarea>
        ${test?'':`<p class="hint smgap">可直接编辑发送副本，原案卷不变。编辑后须重新预览并再次脱敏。修改附件选择会清除副本。</p>
          <button type="button" class="text" id="sendReset" hidden>还原为案卷生成的文本</button>`}
      </div>
    </section>
    <div class="between wrap"><button type="button" id="sendPreview">${icon('Eye')}在本机预览</button>
      <p class="hint grow" id="sendStatus" role="status"></p></div>
    ${note((cloud?'本次会在 WorkBuddy 创建云端任务。':'')+'服务方可能留存内容并计费。命令行工具和本机接口也可能向其他服务转发数据。',true)}
    <label class="check"><input id="sendAck" type="checkbox" autocomplete="off" disabled>
      <span>我已核对接收方和本次发送的完整内容，确认有权发送。</span></label>
    </div><div class="row dialogfoot end"><button type="button" id="sendBack">取消</button>
      <button type="button" class="primary" id="sendConfirm" disabled>确认发送</button></div>`,true);
  const modal=document.getElementById('modal'), el=id=>modal.querySelector('#'+id);
  const preview=el('sendPreview'), send=el('sendConfirm'), ack=el('sendAck'), status=el('sendStatus');
  const details=el('sendDetails'), body=el('sendBody'), target=el('sendTarget'), prelude=el('sendPrelude');
  const preludeArea=el('sendPreludeArea'), heading=el('sendHeading'), reset=el('sendReset');
  const list=el('sendList'), all=el('sendAll'), boxes=list?[...list.querySelectorAll('input')]:[];
  const active=()=>modal.open&&modal.contains(send);
  const selected=()=>boxes.flatMap((box,i)=>box.checked?[i]:[]);
  function snapshot() {
    if((liveConfig&&cfg!==state.config)||(liveFiles&&files!==state.materials))return null;
    const indices=selected();
    if((extract&&!indices.length)||indices.some(i=>!files[i]))return null;
    const mats=indices.map(i=>({name:files[i].name,text:files[i].text}));
    return JSON.stringify({...(test?{}:base()),task,config:cfg,redact:true,materials:mats});
  }
  let revision=0, reviewed=null, original=null, edited=false, lastOverride;
  function invalidate() {
    revision++;
    reviewed=null;
    ack.checked=false;
    ack.disabled=send.disabled=true;
    status.className='hint grow';
  }
  function clearPreview(reason='') {
    invalidate();
    original=null;
    lastOverride=undefined;
    edited=false;
    details.hidden=preludeArea.hidden=true;
    target.textContent=prelude.textContent=body.value='';
    body.readOnly=test;
    if(reset)reset.hidden=true;
    const total=selected().length;
    if(list)el('sendCount').textContent='已选 '+total+' / '+boxes.length;
    if(all)all.textContent=total===boxes.length?'取消全选':'全选';
    preview.innerHTML=icon('Eye')+'在本机预览';
    preview.disabled=extract&&!total;
    status.textContent=reason||(preview.disabled?'请先勾选至少一份材料。':'请先在本机预览完整内容。');
  }
  const changed=()=>clearPreview('内容或配置已变化，请重新核对并预览。');
  function current() {
    return active()&&reviewed&&!details.hidden&&!body.hidden&&!target.hidden&&
      body.value===reviewed.body&&target.textContent===reviewed.target&&
      prelude.textContent===reviewed.prelude&&preludeArea.hidden===!reviewed.prelude&&
      (!reviewed.prelude||!prelude.hidden)&&snapshot()===original;
  }
  boxes.forEach(box=>box.checked=false);
  if(list)list.onchange=()=>clearPreview();
  if(all)all.onclick=()=>{
    const check=!boxes.every(box=>box.checked);
    boxes.forEach(box=>box.checked=check);
    clearPreview();
  };
  if(reset)reset.onclick=()=>{clearPreview();preview.click();};
  body.oninput=()=>{
    if(test||details.hidden){changed();return;}
    invalidate();
    edited=true;
    body.readOnly=false;
    reset.hidden=false;
    heading.textContent='编辑中的发送副本';
    preview.disabled=!body.value.trim();
    status.textContent=preview.disabled?'发送副本不能为空。':'副本已编辑，请点击重新预览，系统将再次脱敏。';
  };
  clearPreview();
  preview.onclick=async()=>{
    if(preview.disabled||!active())return;
    const key=snapshot();
    if(!key||(original!==null&&key!==original)){changed();return;}
    const data=JSON.parse(key);
    if(edited){
      if(!body.value.trim())return;
      data.override=body.value;
    }else if(lastOverride!==undefined)data.override=lastOverride;
    invalidate();
    const id=revision, valid=()=>id===revision&&active();
    const prior=body.value;
    preview.disabled=body.readOnly=true;
    status.textContent='正在本机生成预览…';
    try{
      const result=await api('preview',data);
      if(!valid())return;
      if(key!==snapshot()||prior!==body.value){changed();return;}
      const ticket=result?.ticket;
      if(![result?.body,result?.target,ticket?.proof].every(s=>typeof s==='string'&&s.trim())||
         !Number.isInteger(ticket.stamp)||
         !Number.isInteger(result.masked)||result.masked<0||
         (result.prelude!=null&&typeof result.prelude!=='string'))throw Error('预览内容不完整，请重试。');
      body.value=result.body;
      if(body.value!==result.body)throw Error('预览文字无法完整显示，请检查换行格式。');
      target.textContent=result.target;
      prelude.textContent=result.prelude||'';
      preludeArea.hidden=!result.prelude;
      heading.textContent=test?'固定测试指令':'完整业务提示词';
      details.hidden=false;
      body.scrollTop=0;
      preview.innerHTML=icon('Eye')+'重新预览';
      status.textContent='正文共 '+Array.from(result.body).length.toLocaleString()+' 字符，本次遮盖 '+result.masked.toLocaleString()+' 处。';
      original=key;
      edited=false;
      lastOverride=data.override;
      reviewed={body:result.body,target:result.target,prelude:result.prelude||'',ticket};
      ack.disabled=false;
      details.scrollIntoView({block:'nearest'});
    }catch(e){
      if(!valid())return;
      invalidate();
      body.readOnly=test;
      preview.disabled=false;
      status.className='red small grow';
      status.textContent=e.message||'本机预览失败，请重试。';
    }finally{
      if(valid()){preview.disabled=false;body.readOnly=test;}
    }
  };
  ack.onchange=()=>{
    send.disabled=true;
    if(!ack.checked)return;
    if(ack.disabled||!current()){changed();return;}
    send.disabled=false;
  };
  el('sendBack').onclick=()=>closeModal();
  send.onclick=()=>{
    if(send.disabled||ack.disabled||!ack.checked||!active())return;
    if(!current()){changed();return;}
    const mats=JSON.parse(original).materials, proof={ticket:reviewed.ticket};
    if(lastOverride!==undefined)proof.override=lastOverride;
    invalidate();
    closeModal();
    return onSend(mats,proof);
  };
}


function b64(bytes){
 let text='';for(let i=0;i<bytes.length;i+=24576)text+=String.fromCharCode(...bytes.subarray(i,i+24576));
 return btoa(text)
}
async function saveFiles(files){
 if(nativeApp){const r=await api('save',{files});return r.path}
 const f=files.length>1?await api('zip',{files}):files[0];
 const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(f.data),ch=>ch.charCodeAt(0))],{type:'application/octet-stream'}));
 const a=document.createElement('a');a.download=f.name;a.href=url;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
 return f.name
}
function emptyRows(){
 for(const k of ['财务数据','项目现金流','审批反馈'])state.case[k]=state.case[k].filter(o=>Object.values(o).some(nonempty))
}
function mergeFields(incoming,origin){
 const c=copy(state.case),conflicts=[];
 const diff=(label,old,v)=>conflicts.push(`${label}存在差异。已录入“${old}”，${origin}为“${v}”，请核实。`);
 const merge=(dst,src,group,refs=false)=>{
  for(let [key,v] of Object.entries(src||{})){
   if(!nonempty(v))continue;
   const old=dst[key];
   if(nonempty(old)&&['企业名称','报告主体','统一社会信用代码'].includes(key)&&!mismatch(old,v))v=old;
   if(nonempty(old)&&String(old)!==String(v)){diff(group+' · '+key,old,v);continue}
   dst[key]=v;
   if(refs&&incoming.资料来源?.[group]?.[key]&&!c.资料来源[group][key])c.资料来源[group][key]=incoming.资料来源[group][key]
  }
 };
 const company=c.企业与申请.企业名称,other=incoming.企业与申请?.企业名称;
 if(mismatch(company||other,c.企业征信.报告主体)||mismatch(company,other)||mismatch(company||other,incoming.企业征信?.报告主体)||mismatch(c.企业与申请.统一社会信用代码,incoming.企业与申请?.统一社会信用代码))throw Error('名称、信用代码或征信主体存在冲突，待核对，请另建案卷或更换原件。');
 for(const k of ['报告日期','金额单位'])if(mismatch(c.企业征信[k],incoming.企业征信?.[k]))throw Error('征信'+k+'存在冲突，未合并。');
 for(const k of ['企业与申请','企业征信','项目贷款','分析'])merge(c[k],incoming[k],k,k!=='分析');
 for(const [k,keys] of Object.entries({财务数据:['期末日期','报表口径','期间起始日'],项目现金流:['期间'],审批反馈:['原编号']})){
  for(const line of incoming[k]||[]){
   if(!Object.values(line).some(nonempty))continue;
   const match=c[k].find(r=>keys.every(f=>(nonempty(line[f])||(k==='财务数据'&&f==='期间起始日'))&&String(r[f]||'')===String(line[f]||'')));
   if(match){
    if(k==='财务数据'&&match.金额单位&&line.金额单位&&match.金额单位!==line.金额单位)throw Error('同一财务期间的单位不一致，请先按原表核实，未合并本份材料。');
    if(k==='财务数据'&&line.来源文件及页码){
     const {来源文件及页码,...rest}=line;merge(match,rest,k+' '+line[keys[0]]);
     match.来源文件及页码=[match.来源文件及页码,来源文件及页码].filter(nonempty).join('\n')
    }else merge(match,line,k+' '+line[keys[0]])
   }else c[k].push(line)
  }
 }
 if(c.财务数据.length>4)throw Error('通用表最多录入四期财务数据，请分卷处理。');
 c.核对事项=Array.from(new Set([...c.核对事项,...(incoming.核对事项||[]),...conflicts]));
 state.case=c;state.prev=null;if(state.hasDraft)state.stale=true;
 if(Object.values(c.项目贷款).some(nonempty)||c.项目现金流.length||/项目贷|固定资产|项目融资/.test(c.企业与申请.申请品种))state.type='project';
 if(c.审批反馈.length&&state.mode==='report')state.mode='both';
 dirty();return conflicts.length
}
async function importFiles(files,kind){
 if(!files.length)return;
 if(state.isExample&&(kind==='material'||localKinds[kind]))throw Error('当前是虚构示例。请先新建案卷，避免真实资料和示例混用。');
 let messages=[],first=-1;
 for(const f of files){
  if(f.size>30*1024*1024)throw Error(f.name+' 超过 30 MB。');
  const data=b64(new Uint8Array(await f.arrayBuffer()));
  const doc=await busy('正在读取 '+f.name,()=>api('import',{name:f.name,data,kind:kind==='restore'?'material':kind}));
  if(kind==='material'||localKinds[kind]){
   const same=state.imports.get(doc.fingerprint)||[...state.pending,...state.materials].find(d=>d.fingerprint===doc.fingerprint)?.name;
   if(same){messages.push(f.name+' 与已导入的 '+same+' 内容完全相同，已跳过。');continue}
   if([...state.pending,...state.materials].some(d=>d.name===doc.name)||[...state.imports.values()].includes(doc.name)){
    const old=doc.name;doc.name=old+'（版本 '+doc.fingerprint.slice(0,8)+'）';
    messages.push(old+' 同名但内容有变化，已单独保留。')
   }
  }
  if(kind==='reference'){
   setPlan(doc,true);await needsDialog();return
  }else if(kind==='template'){
   popup('确认报告用途',`<div class="stack">${note('空白模板会保留原格式和未替换的原文。若文件含历史客户数据、批注或示例，请只提取结构，按通用模板导出。',true)}
     <b>${esc(f.name)} · 识别到 ${doc.needs.length} 项资料要求</b>
     <button id="structureOnly" class="primary">只提取结构，不沿用原文</button>
     <button id="blankOnly">已核实为空白模板，保留原格式</button></div>`);
   $('#structureOnly').onclick=()=>{setPlan(doc,true);needsDialog().catch(errorBox)};
   $('#blankOnly').onclick=()=>{state.template={name:f.name,data,inventory:doc.inventory,map:{},manual:{},positions:[]};setPlan(doc,false);needsDialog().catch(errorBox)};
   return
  }else if(kind==='restore'){
   if(!doc.case)throw Error('请选择“保存案卷”生成的 JSON 文件。');
   setCase(doc.case);dirty(false);state.step=1
  }else if(doc.extraction){
   if(first<0)first=state.pending.length;
   state.pending.push(doc);dirty();render();continue
  }else if(doc.case){
   state.started=true;
   const n=mergeFields(doc.case,doc.name);state.imports.set(doc.fingerprint,doc.name);messages.push(f.name+' 已导入对应栏目。'+(n?`有 ${n} 项差异，请在“核对事项”中确认。`:''))
  }else{
   state.started=true;state.materials.push(doc);dirty()
  }
  messages.push(...doc.warnings);render()
 }
 if(first>=0){if(messages.length)state.pending[first].warnings.push(...messages);inspect(first);return}
 if(messages.length)popup('导入提示',`<div class="stack">${messages.map(s=>note(s)).join('')}${btn('close','我知道了','','primary')}</div>`);
 else toast('已导入')
}
function mapping(){
 const t=state.template,fields=state.checked.fields,keys=Object.keys(fields).sort((a,b)=>a.localeCompare(b,'zh-CN'));
 const normalize=s=>s.replace(/[\s：:（）()_＿]/g,'').replace(/(人民币)?万元|单位|借款人|^客户/g,'');
 const aliases={'公司名称':'企业名称','名称':'企业名称','授信金额':'申请金额','授信额度':'申请金额','贷款用途':'资金用途','贷款期限':'期限','调查意见':'风险及建议','担保方式':'担保方式及详情','信用代码':'统一社会信用代码','主营业务情况':'主营业务'};
 const select=(key,v)=>`<select data-mapping="${esc(key)}"><option value="">不自动填入</option>${keys.map(k=>`<option value="${esc(k)}" ${v===k?'selected':''}>${esc(k)}</option>`).join('')}</select>`;
 const slots=[],seen=new Set();
 for(let i=0;i<t.inventory.length;i++){
  const p=t.inventory[i];if(p.manual)continue;
  if(p.fields.length){
   for(const name of p.fields)if(!seen.has(name)){seen.add(name);slots.push({id:name,label:'{{'+name+'}}',labelKey:name})}
  }else{
   const m=p.text.match(/[_＿]{2,}/);
   if(!m&&p.text.trim()&&!/[：:]\s*$/.test(p.text))continue;
   let pre=t.inventory.slice(Math.max(0,i-3),i).reverse().find(r=>r.text?.trim());
   let label=p.text.trim()||pre?.text?.trim()||'空白段落';
   if(!p.text.trim()&&!p.cell&&!pre)continue;
   slots.push({id:'@'+p.id,label:(p.cell||p.id)+'　'+label.slice(0,74),labelKey:label,position:{id:p.id,expect:p.text,...(m?{target:m[0]}:{})}})
  }
 }
 if(!slots.length)throw Error('未找到普通占位符或可填写的空栏。请在模板中标明 {{企业名称}} 等字段，或改用通用模板。');
 
 popup('核对行内模板栏目',`<div class="stack">${note('金额按人民币万元、期限按月填入。核对模板原单位，签字和审批栏留空。自填文字优先于自动取值。')}
 <div class="hint">${esc(t.name)} · ${slots.length} 个位置</div><div class="stack" id="slots"></div><div class="row end dialogfoot">${btn('close','取消')+btn('mapSave','保存对应关系','','primary')}</div></div>`,true);
 const place=$('#slots');
 const opts=keys.map(k=>`<option value="${esc(k)}"></option>`).join('');
 place.innerHTML=`<datalist id="fieldList">${opts}</datalist>`+slots.map((s,i)=>{
  let k=normalize(s.labelKey),guess=keys.find(x=>x===k)||aliases[k]||'';
  if(s.position&&!s.position.expect.trim()&&s.position.id&&!s.label.startsWith('t'))guess='';
  const v=Object.hasOwn(t.map,s.id)?t.map[s.id]:guess;
  return `<div class="stack thin" data-slot="${i}"><b>${esc(s.label)}</b><div class="grid2">${slots.length<150?select(s.id,v):`<input data-mapping="${esc(s.id)}" list="fieldList" value="${esc(v)}" placeholder="选择字段">`}<input data-manual placeholder="自填文字（选填）" value="${esc(t.manual[s.id]||'')}"></div><small>${esc(fields[v]||'未匹配，导出前请确认')}</small></div>`
 }).join('');
 place.addEventListener('input',e=>{const row=e.target.closest('[data-slot]');if(row)row.querySelector('small').textContent=row.querySelector('[data-manual]').value||fields[row.querySelector('[data-mapping]').value]||'待补或未匹配'});
 modal.querySelector('[data-act="mapSave"]').onclick=()=>{
  const map=Object.create(null),manual=Object.create(null),positions=[];
  for(const el of place.querySelectorAll('[data-slot]')){
   const s=slots[Number(el.dataset.slot)],k=el.querySelector('[data-mapping]').value;
   const v=el.querySelector('[data-manual]').value;
   if(k&&!keys.includes(k)){el.querySelector('[data-mapping]').focus();return}
   map[s.id]=k;if(v.trim())manual[s.id]=v;
   if(s.position&&(k||v.trim()))positions.push({...s.position,key:s.id})
  }
  Object.assign(t,{map,manual,positions,mapped:true});dirty();closeModal();go(4).catch(errorBox);toast('已更新模板栏目')
 }
}
async function sendToModel(task){
 if(state.config.provider==='local'){modelDialog();return}
 if(task==='extract'&&!state.materials.length)throw Error('请先添加原始材料。配套表与案卷 JSON 已直接导入，无须再次提取。');
 emptyRows();
 if(task==='draft'&&state.mode!=='report'&&(!state.case.审批反馈.length||state.case.审批反馈.some(q=>!nonempty(q.问题原文))))throw Error('请先录入审批问题原文。');
 confirmModel(task,state.materials,async (mats,proof)=>{
  try{
   const before=copy(state.case);
   const r=await busy(task==='extract'?'正在提取材料':'正在起草复核稿',()=>api('model',{...base(),task,config:state.config,redact:true,...proof,confirmed:true,materials:mats.map(({name,text})=>({name,text}))}));
   if(task==='extract'){
    let n=mergeFields(r.case,modelName()+' 提取结果');state.prev=null;await go(1);
    if(r.reviewOnly){popup('仅收到核对提示',note('本次未提取到业务字段，请核对原件。'+r.case.核对事项.join(' '),true)+btn('close','返回录入','','primary'));return}
    popup('提取完成',note('请对照原件核对金额、主体、期间和单位。'+(n?'有 '+n+' 项不同取值，已保留原值并列入核对事项。':''),true)+`<div class="dialogfoot row end">${btn('close','核对数据','','primary')}</div>`)
   }else{
    state.prev=before;state.case=r.case;state.hasDraft=true;state.stale=false;dirty();await go(3);toast('初稿已生成，请核对证据与正文。')
   }
  }catch(e){errorBox(e)}
 })
}
function help(){
 popup('使用说明',`<div class="stack"><ol><li>先输入企业名称或核对营业执照。可跳过查询。再选空白模板或已有报告，核对所需资料。旧报告只识别结构，沿用通用格式。没有文件也可使用通用模板。</li><li>将财报、征信报告、可研或审批意见拖进页面。财务和征信请用对应入口，核实候选及未识别项。执照原图、页面文字及专用入口的附件均不会供模型勾选，写入案卷的字段和来源会进入脱敏预览。</li><li>按栏目核实来源、单位和期间。项目贷款另录投资、资金到位和分期现金流，反馈业务需提供问题原文。</li><li>查看本地计算结果，处理异常。可手写或用本地规则补齐空白分析和回复。模型使用前请核对服务与完整脱敏副本，编辑后重新预览。</li><li>导出 Word 与核对清单。行内 Word 模板可写 {{企业名称}} 等占位符，或在导出时指定空栏。</li></ol>
 ${note('保存案卷只导出结构化字段、分析和回复。附件原文、模板、栏目调整、未引用的公开查询和连接参数不随案卷保存，关闭前请保管原件并导出核对清单。案卷文件含业务信息，请存入受控位置。',true)}
 <small>工作台不代替调查和审批。公开检索须单独授权，结果先核实再引用。本地规则不调用模型。脱敏可能遗漏，不能保证匿名。连接测试不发送案卷。按需选择 Codex、豆包、WorkBuddy 或兼容接口，无须安装所有客户端。</small></div>`)
}
async function action(act){
 const [cmd,param]=act.split(':'),i=Number(param);
 if(working&&cmd!=='cancel')return;
 switch(cmd){
  case 'lookupName':requireCompany();publicDialog('qcc');break;
  case 'skipLookup':requireCompany();$('#plan')?.scrollIntoView({block:'start'});break;
  case 'generic':{
    await syncGeneric();await needsDialog();break
  }
  case 'license':case 'finance':case 'credit':case 'enterprise':
   if(state.isExample)throw Error('请先新建案卷，避免与虚构示例混用。');
   if(cmd!=='license')requireCompany();closeModal();$('#'+cmd).click();break;
  case 'inspect':inspect(i);break;
  case 'zoom':modal.querySelectorAll('.scan').forEach(el=>el.classList.toggle('full'));break;
  case 'discard':state.pending.splice(i,1);dirty();closeModal();render();break;
  case 'pageText':pageDialog();break;
  case 'readPage':{
   const text=$('#pageContent').value.trim();if(!text){$('#pageContent').focus();break}
   await importFiles([new File([text],'公开页面摘录.txt',{type:'text/plain'})],'enterprise');break
  }
  case 'lookupFailed':{
    state.publicLog.unshift({agency:state.agency,source:'manual',status:'待核对',term:currentName(),url:state.agency==='企查查'?'https://www.qcc.com/':'https://www.qyyjt.cn/',queriedAt:'实际查询时间未核实',text:'人工查询未查到或无法核实，不作为事实依据。',used:false,usable:false});
    state.agency='';dirty();closeModal();render();break
  }
  case 'close':closeModal();break;
  case 'confirm':{const fn=confirmAction;closeModal();await fn?.();break}
  case 'cancel':aborted=true;await api('cancel');break;
  case 'help':help();break;
  case 'models':modelDialog();break;
  case 'example':case 'reset':{
   const run=async()=>{if(cmd==='example'){const c=await api('example');setCase(c,true)}else reset();await go(0)};
   if(state.dirty||state.isExample||state.materials.length||state.case.企业与申请.企业名称)askConfirm(cmd==='example'?'载入虚构示例？':'新建案卷？','当前资料将移出页面，尚未保存的修改会丢失。',run);
   else await run();break
  }
  case 'restore':case 'upload':case 'template':case 'reference':{
   const click=()=>$(cmd==='upload'?'#material':'#'+cmd).click();
   if(cmd==='restore'&&state.dirty)askConfirm('打开其他案卷？','打开成功后将替换当前案卷。请先确认已经保存需要的内容。',click);else click();break
  }
  case 'unplan':case 'untpl':state.needs=[];state.needStatus=[];state.planType='';state.template=null;dirty();render();break;
  case 'needs':await needsDialog();break;
  case 'needEdit':editNeed(i);break;
  case 'locate':await locateNeed(i);break;
  case 'public':publicDialog();break;
  case 'adopt':adoptPublic(i);break;
  case 'type':if(state.type!==param){state.type=param;dirty();render();if(state.planType==='generic')await syncGeneric()}break;
  case 'view':{const f=state.materials[i];popup(f.name,`<div class="stack">${(f.warnings||[]).map(x=>note(x,true)).join('')}<label class="field"><span>查看或修正提取文字</span><textarea rows="14" id="reviewText">${esc(f.text)}</textarea></label>${btn('editText:'+i,'更新材料','','primary')}</div>`,true);break}
  case 'editText':state.materials[i].text=$('#reviewText').value;dirty();closeModal();render();break;
  case 'remove':state.materials.splice(i,1);dirty();render();toast('已移除原文，已录入的案卷字段保持不变。');break;
  case 'paste':
   if(state.isExample)throw Error('请先新建案卷，避免和虚构资料混用。');
   popup('粘贴材料',`<div class="stack"><label class="field"><span>来源</span><input id="pname" placeholder="如 2025 年审计报告第 3 页"></label><label class="field"><span>材料内容</span><textarea rows="9" id="ptext" placeholder="可粘贴财报文字、情况说明或审批原文"></textarea></label>${btn('pasteDone','添加材料','Plus','primary')}</div>`);break;
  case 'pasteDone':{
   const text=$('#ptext').value.trim();if(!text){$('#ptext').focus();return}
   if(state.materials.some(d=>d.text===text)){toast('这段文字已导入，已跳过。');return}
   state.materials.push({name:$('#pname').value.trim()||'粘贴文字 '+(state.materials.length+1),text,warnings:[]});dirty();closeModal();render();break
  }
  case 'xlsx':await saveFiles([await api('xlsx')]);break;
  case 'saveCase':{
   emptyRows();const f={name:'授信案卷.json',data:b64(new TextEncoder().encode(JSON.stringify(state.case,null,2)))};
   if(await saveFiles([f])){dirty(false);toast('已保存案卷字段。模板、资料清单设置、原始附件和检索记录须另存。')}break
  }
  case 'step':await go(i);break;
  case 'manual':await go(1);break;
  case 'back':await go(state.step-1);break;
  case 'next':emptyRows();await go(state.step+1);break;
  case 'rules':{
   emptyRows();
   const prior=copy(state.case);
   const r=await busy('正在本机按规则补充空白段落',()=>api('localDraft',base()));
   state.prev=prior;state.case=r.case;state.hasDraft=true;dirty();await go(3);
   toast('本地规则起草已完成。原有文字保持不变，请复查数字与依据。');break
  }
  case 'markReview':{
   if(state.reviewedAt){state.reviewedAt=null;state.outputs=null;state.lastPath='';render();break}
   askConfirm('记录本版人工复核？','请确认已对照原件核查数据、文字、出处与待补事项。记录仅保留在本页和本次导出的核对清单中，修改后失效，不能代替审批。',()=>{
     state.reviewedAt=new Date().toISOString();state.stale=false;state.outputs=null;state.lastPath='';render()
   });break
  }
  case 'extract':case 'draft':await sendToModel(cmd);break;
  case 'undo':if(state.prev){state.case=state.prev;state.prev=null;dirty();await go(3)}break;
  case 'questions':state.tab='审批反馈';await go(1);break;
  case 'map':mapping();break;
  case 'export':{
   if(state.template&&state.mode!=='feedback'&&!state.template.mapped){mapping();return}
   const tmpl=state.template?{...state.template,inventory:undefined,mapped:undefined}:null;
   if(tmpl&&state.mode!=='feedback'&&!tmpl.positions.length&&!state.template.inventory.some(p=>p.fields.length))throw Error('请先为至少一个空栏设置对应字段，或使用通用模板。');
   state.outputs=await busy('正在生成 Word 与核对清单',()=>api('export',{...base(),reviewedAt:state.reviewedAt,needs:state.needs,publicLog:state.publicLog,pendingCount:state.pending.length,template:state.mode==='feedback'?null:tmpl}));
   render();state.lastPath=await saveFiles(state.outputs.files);
   if(state.lastPath){render();toast('文件已导出。请在提交前对照原始资料复核。')}break
  }
  case 'single':await saveFiles([state.outputs.files[i]]);break;
  case 'reveal':await api('reveal',{path:state.lastPath});break
 }
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-act]');if(b)action(b.dataset.act).catch(errorBox)});
document.addEventListener('input',e=>{
 const b=e.target;
 if(b.id==='companyName'&&!b.readOnly){
  state.case.企业与申请.企业名称=b.value.trim();state.prev=null;if(state.hasDraft)state.stale=true;dirty()
 }
 if(b.hasAttribute('data-draft')){
  const idx=Number(b.dataset.index);(idx<0?state.case.分析:state.case.审批反馈[idx])[b.dataset.draft]=b.value;
  state.hasDraft=true;const ch=state.checked;dirty();state.checked=ch
 }
 if(state.step===1&&b.closest('[data-edit-form]')){state.prev=null;if(state.hasDraft)state.stale=true}
});
document.addEventListener('change',e=>{
 const b=e.target;
 if(b.id==='mode'){state.mode=b.value;dirty();render();if(state.planType==='generic')syncGeneric().catch(errorBox)}
 if(b.type==='file'&&b.files?.length){const fs=Array.from(b.files);b.value='';importFiles(fs,b.id).catch(errorBox)}
});
document.addEventListener('dragover',e=>{e.preventDefault();if(e.target.closest('#drop'))$('#drop').classList.add('over')});
document.addEventListener('dragleave',e=>{if(!e.relatedTarget?.closest?.('#drop'))$('#drop')?.classList.remove('over')});
document.addEventListener('drop',e=>{
 e.preventDefault();$('#drop')?.classList.remove('over');
 if(!modal.open&&state.step===0&&!state.started&&e.dataTransfer.files.length){toast('请先确定企业，或点击“导入营业执照”。');return}
 if(!modal.open&&state.step===0&&e.dataTransfer.files.length)importFiles(Array.from(e.dataTransfer.files),'material').catch(errorBox)
});
async function init(){
 try{
  const x=await api('boot');state.schema=x.schema;state.order=x.order;state.providers=x.providers;reset();render()
 }catch(e){$('#main').innerHTML=`<section class="card stack"><h2>未能启动本地服务</h2>${note(e.message,true)}<p>请保留运行窗口，使用随附启动器重新打开。</p></section>`}
}
const ready=init();
