'use strict';
const $ = (s, root=document) => root.querySelector(s);
const $$ = (s, root=document) => [...root.querySelectorAll(s)];
const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const state = {user:null, projects:[], project:null, data:null, devices:[], view:'dashboard', run:null};
const labels={queued:'排队中',running:'执行中',completed:'已完成',cancelled:'已取消',interrupted:'已中断',failed:'执行失败',passed:'通过',product_error:'产品异常',execution_error:'执行异常',blocked:'执行受阻',not_applicable:'不适用',suspected:'疑似问题',open:'待确认',confirmed:'已确认',false_positive:'误报',fixed:'已修复',reproduced:'已复现',not_reproduced:'未复现'};
const tones={passed:'green',completed:'green',fixed:'green',running:'blue',queued:'blue',confirmed:'red',product_error:'red',failed:'red',execution_error:'orange',blocked:'orange',interrupted:'orange',suspected:'orange',reproduced:'red',not_reproduced:'green'};
const tag = (value,label) => `<span class="tag ${tones[value]||''}">${esc(label||labels[value]||value)}</span>`;
const when = t => t ? new Date(t*1000).toLocaleString('zh-CN',{hour12:false}) : '—';
const empty = (title,desc,action='') => `<div class="empty"><span class="empty-symbol">▧</span><h3>${esc(title)}</h3><div>${esc(desc)}</div>${action}</div>`;
const button = (action,text,cls='') => `<button data-action="${action}" class="${cls}">${text}</button>`;
const stat = (name,value,desc,icon='↗') => `<div class="stat"><div class="stat-label">${esc(name)}<span class="stat-icon">${icon}</span></div><strong>${esc(value)}</strong><small>${esc(desc)}</small></div>`;
const panel = (title,body,extra='',sub='') => `<section class="panel"><div class="panel-head"><div><h3>${title}</h3>${sub?`<small>${sub}</small>`:''}</div>${extra}</div>${body}</section>`;
const heading = (title,desc,actions='') => `<div class="page-heading"><div><h1>${title}</h1><p>${desc}</p></div><div class="heading-actions">${actions}</div></div>`;
const table = (headers,rows) => `<div class="table-scroll"><table><thead><tr>${headers.map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;

function connectionChanged(status){
  const online=status==='online';
  $('#connection-banner').classList.toggle('hidden',online);
  $('#dialog-connection').classList.toggle('hidden',online);
  $('#connection-title').textContent=status==='degraded'?'后端服务异常':'工作台连接中断';
  $('#connection-message').textContent='当前数据可能不是最新；页面与未提交表单已保留。每 5 秒检查一次连接，恢复后再核对任务状态。';
  $('#mode-label').textContent=online?(document.body.dataset.demo==='1'?'本地演示模式':document.body.dataset.local==='1'?'本机工作台在线':'团队平台在线'):'连接异常 · 显示缓存数据';
}
const transport=QualityTransport.createClient({getCsrf:()=>QualityTransport.csrfFromCookie(document.cookie),onConnection:connectionChanged,onUnauthorized:showLogin});
const api=(path,options={})=>transport.request(path,options);
function toast(message){$('#toast').textContent=message;$('#toast').classList.remove('hidden');clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').classList.add('hidden'),5500);}
function showLogin(){$('#login').classList.remove('hidden');$('#workspace').classList.add('hidden');state.user=null;state.authKnown=true;}
function bindPreparation(form){
  const mode=form?.elements.namedItem('installation_mode'),reset=form?.elements.namedItem('reset_app');
  if(!mode||!reset)return;
  const sync=()=>{reset.disabled=mode.value==='installed';if(reset.disabled)reset.checked=false;};
  mode.addEventListener('change',sync);sync();
}
function modal(title,body,onSubmit){
  $('#dialog-title').textContent=title;$('#dialog-body').innerHTML=body;
  if(!$('#dialog').open) $('#dialog').showModal();
  const form=$('form',$('#dialog-body'));
  bindPreparation(form);
  if(form && onSubmit) form.onsubmit=async event=>{
    event.preventDefault();const submit=$('button[type="submit"]',form);if(submit)submit.disabled=true;
    try{await onSubmit(new FormData(form),form);$('#dialog').close();await refresh();}
    catch(error){toast(error.message);if(error.status===409){const note=document.createElement('p');note.className='error';note.textContent='记录已更新。当前草稿保留；请复制所需内容，关闭后刷新并重新编辑。';form.prepend(note);}}
    finally{if(submit)submit.disabled=false;}
  };
}
const formActions=text=>`<div class="form-actions"><button type="button" data-action="close">取消</button><button type="submit" class="primary">${text}</button></div>`;
const input=(name,title,placeholder='',value='',type='text')=>`<label>${title}<input name="${name}" type="${type}" placeholder="${esc(placeholder)}" value="${esc(value)}" required></label>`;
const options=(items,label,selected)=>items.map(item=>`<option value="${item.id}" ${String(selected)===String(item.id)?'selected':''}>${esc(label(item))}</option>`).join('');

async function bootstrap(){
  state.bootstrapped=false;
  try{
    if(!QualityTransport.csrfFromCookie(document.cookie)){showLogin();return;}
    state.user=await api('/api/me');
    state.authKnown=false;
    $('#login').classList.add('hidden');$('#workspace').classList.remove('hidden');
    $('#user-name').textContent=state.user.name;
    $('#new-project').classList.toggle('hidden',!state.user.admin);
    $('#mode-label').textContent=document.body.dataset.demo==='1'?'本地演示模式':document.body.dataset.local==='1'?'本机工作台在线':'团队平台在线';
    state.projects=await api('/api/projects');
    const stored=Number(localStorage.getItem('aql_project'));
    state.project=state.projects.some(p=>p.id===state.project)?state.project:(state.projects.find(p=>p.id===stored)?.id||state.projects[0]?.id||null);
    $('#project-select').innerHTML=options(state.projects,p=>p.name,state.project)||'<option>尚无项目</option>';
    await refresh();
    state.bootstrapped=true;
  }catch(error){if(error.status===401)showLogin();else if(!error.transport)toast(error.message);}
}
async function refresh(){
  if(!state.user)return;
  const project=state.project;
  const [deviceData,projectData]=await Promise.all([api('/api/devices'),project?api(`/api/projects/${project}/overview`):Promise.resolve(null)]);
  if(project!==state.project)return;
  state.devices=deviceData;state.data=projectData;
  $('#bug-count').textContent=state.data?.bugs.filter(b=>['open','confirmed'].includes(b.status)).length||0;
  if(state.view==='run-detail' && state.run){await showRun(state.run);return;}
  if(state.view==='batch-detail' && state.batch){await showBatch(state.batch);return;}
  if(state.data){[state.data.suites,state.data.batches]=await Promise.all([api(`/api/projects/${project}/suites`),api(`/api/projects/${project}/run-batches`)]);}
  render();
}
function render(){
  $$('#navigation button').forEach(b=>b.classList.toggle('active',b.dataset.view===state.view||(state.view==='run-detail'&&b.dataset.view==='runs')));
  if(!state.data){
    $('#content').innerHTML=heading('构建你的质量工作空间','从一个应用开始，串联测试要求、设备和缺陷。')+panel('开始使用',empty('还没有项目','管理员可创建项目，也可载入明确标注的模拟验收数据。',button('project','＋ 创建项目','primary')+(document.body.dataset.demo==='1'?button('seed','载入模拟示例'):'')));
    return;
  }
  const views={dashboard:dashboard,versions:versions,requirements:requirements,devices:devices,runs:runs,bugs:bugs,credentials:credentials,suites:suites,batches:batches,comparison:comparisonView};
  $('#content').innerHTML=(views[state.view]||dashboard)();
}
function runRows(items){return items.map(r=>`<tr><td><a href="#" data-run="${r.id}" class="cell-main">RUN-${String(r.id).padStart(4,'0')}</a><span class="cell-sub">${esc(r.snapshot.version.package)}</span></td><td>${esc(r.snapshot.version.version_name)}${r.snapshot.version.kind==='demo'?'<span class="cell-sub">模拟测试</span>':''}</td><td>${esc(r.snapshot.device.model)}<span class="cell-sub">Android ${esc(r.snapshot.device.android)}</span></td><td>${tag(r.status)}${r.cancel_requested&&r.status==='running'?'<span class="cell-sub">等待 Worker 停止</span>':''}</td><td>${when(r.created_at)}</td><td><div class="row-actions"><button data-run="${r.id}">查看报告 ↗</button>${['queued','running'].includes(r.status)?`<button data-cancel="${r.id}">取消</button>`:''}</div></td></tr>`);}
function dashboard(){
  const d=state.data,active=d.runs.filter(r=>r.status==='running').length,completed=d.runs.filter(r=>r.status==='completed').length;
  const pending=d.bugs.filter(b=>['open','confirmed'].includes(b.status)).length;
  return heading('质量概览','以测试要求为起点，让缺陷发现和修复验证形成闭环。',button('refresh','↻ 刷新')+button('new-run','＋ 新建测试','primary'))+
    (d.versions.some(v=>v.kind==='demo')?'<div class="notice">此项目包含模拟应用版本。模拟测试用于验证平台流程，不代表实际 APK 的质量。</div>':'')+
    `<div class="stats">${stat('测试任务',d.runs.length,`${active} 个正在执行 · ${completed} 个已完成`,'▷')}${stat('待处理 Bug',pending,'已聚合相同规则 / 异常指纹','◇')}${stat('测试要求',d.requirements.length,`${d.cases.length} 条业务测试用例`,'☷')}${stat('在线设备',state.devices.filter(d=>d.online&&!d.quarantined).length,'设备独占执行 · 租约保护','▯')}</div>`+
    panel('最近测试任务',d.runs.length?table(['测试任务','应用版本','执行设备','状态','创建时间','操作'],runRows(d.runs.slice(0,6))):empty('还没有测试记录','配置要求与设备，然后发起第一次测试。',button('new-run','创建测试','primary')),button('go-runs','全部任务 →','text-button'))+
    `<div class="grid-two">${panel('缺陷追踪',d.bugs.length?table(['缺陷','级别','状态','出现次数'],d.bugs.slice(0,5).map(b=>`<tr><td class="long-text"><a href="#" data-bug="${b.id}">BUG-${b.id} · ${esc(b.title)}</a></td><td>${tag('product_error',b.severity)}</td><td>${tag(b.status)}</td><td>${b.occurrences}</td></tr>`)):empty('暂无已记录的产品 Bug','执行异常与前置条件受阻会单独分类，不会混入产品缺陷。'))}${panel('测试闭环',`<div class="panel-body"><ol class="checklist"><li><span class="check-num">01</span><div><b>定义预期</b><small>标准模板 + 业务步骤 + 明确断言</small></div></li><li><span class="check-num">02</span><div><b>执行与取证</b><small>冻结输入，记录每个动作及页面状态</small></div></li><li><span class="check-num">03</span><div><b>确认与回归</b><small>复现原始问题，在修复版本重新验证</small></div></li></ol></div>`)}</div>`;
}
function versions(){const list=state.data.versions;return heading('应用与版本','APK 元数据自动解析，每次运行锁定唯一版本和文件哈希。',button('upload','↑ 上传 APK','primary'))+panel('版本库',list.length?table(['版本','应用包名','文件','文件指纹','创建时间'],list.map(v=>`<tr><td class="cell-main">${esc(v.version_name)}<span class="cell-sub">versionCode ${esc(v.version_code)}</span></td><td>${esc(v.package)}</td><td>${esc(v.filename)}${v.kind==='demo'?'<span class="cell-sub">模拟版本 · 无实际 APK</span>':''}</td><td><span title="${esc(v.sha256)}">${esc(v.sha256.slice(0,16))}…</span></td><td>${when(v.created_at)}</td></tr>`)):empty('上传第一个 APK','支持 .apk 文件，最大 512 MiB。服务端需要 Android Build Tools。'))+`<div class="notice info">版本记录不可覆盖。新版 APK 作为新版本提交，历史运行继续引用原始 SHA-256 与要求快照。</div>`;}
function requirements(){const d=state.data;return heading('要求与用例','把“应该怎样”转化为可执行步骤，最后一个步骤必须是明确断言。',button('new-requirement','＋ 新建要求')+button('new-case','＋ 新建用例','primary'))+
 panel('测试要求',d.requirements.length?table(['编号 / 模块','测试要求','预期结果','优先级','版本'],d.requirements.map(r=>`<tr><td>${esc(r.code)}<span class="cell-sub">${esc(r.module)}</span></td><td class="cell-main">${esc(r.title)}</td><td class="long-text">${esc(r.expected)}</td><td>${tag('queued',r.priority)}</td><td>v${r.revision} <button data-edit-requirement="${r.id}" class="text-button">编辑</button></td></tr>`)):empty('先定义测试要求','写清测试目的、预期结果与优先级。'))+
 panel('自动化用例',d.cases.length?table(['用例','关联要求','前置条件','步骤','适用 Android','操作'],d.cases.map(c=>`<tr><td class="cell-main">${esc(c.title)}<span class="cell-sub">CASE-${c.id} · v${c.revision}</span></td><td>${esc(d.requirements.find(r=>r.id===c.requirement_id)?.code||c.requirement_id)}</td><td>${c.spec.preconditions.length} 项</td><td>${c.spec.steps.length} 步</td><td>${esc(c.spec.android_versions.join(', ')||'全部已选设备')}</td><td><button data-edit-case="${c.id}">编辑</button></td></tr>`)):empty('还没有业务用例','从登录、搜索、保存等关键流程开始。'));
}
function devices(){return heading('设备中心','由独立 Worker 自动发现。每台设备同一时间只执行一个任务。',button('system-status','服务诊断')+button('refresh','↻ 刷新'))+
 (state.devices.length?`<div class="device-grid">${state.devices.map(d=>`<section class="device-card"><div class="device-top"><span class="device-icon">▯</span>${tag(d.quarantined?'blocked':!d.online?'interrupted':d.busy_run_id?'running':'passed',d.quarantined?'隔离中':!d.online?(d.connection_status==='stale'?'心跳超时':'离线'):d.busy_run_id?'使用中':'在线 · 空闲')}</div><h3>${esc(d.model)}</h3><small>${esc(d.serial)}</small>${d.kind==='demo'?'<p><span class="tag orange">模拟设备 · 非真机</span></p>':''}<dl><dt>系统版本</dt><dd>Android ${esc(d.android)}</dd><dt>执行节点</dt><dd>${esc(d.worker_id)}</dd><dt>当前任务</dt><dd>${d.busy_run_id?'RUN-'+d.busy_run_id:'—'}</dd><dt>最近心跳</dt><dd>${when(d.seen_at)}</dd><dt>诊断说明</dt><dd>${esc(d.status_reason||'—')}</dd></dl>${d.quarantined&&state.user.admin?`<button data-recover="${d.id}">确认旧 Worker 停止后解除隔离</button>`:''}</section>`).join('')}</div>`:panel('设备接入',empty('等待 Worker 注册设备','启动独立 Worker，连接已开启 USB 调试的安卓设备。')))+
 `<div class="notice info" style="margin-top:24px">Worker 失联后任务标记中断，设备进入隔离。请先停止旧 Worker、确认设备空闲，再解除隔离，避免旧进程与新任务交叉操作。</div>`;}
function runs(){return heading('测试任务','任务状态与测试结论分开记录：运行完成，不等于全部测试通过。',button('new-run','＋ 新建测试','primary'))+panel('任务列表',state.data.runs.length?table(['测试任务','应用版本','执行设备','状态','创建时间','操作'],runRows(state.data.runs)):empty('等待第一次执行','选定应用版本、要求用例与设备，即可排队执行。'));}
function bugs(){return heading('Bug 中心','聚合异常、复核证据，记录原版本复现与修复版本回归。')+panel('缺陷列表',state.data.bugs.length?table(['编号 / 缺陷','类型','严重程度','状态','出现次数','操作'],state.data.bugs.map(b=>`<tr><td class="long-text"><a href="#" data-bug="${b.id}" class="cell-main">BUG-${b.id} · ${esc(b.title)}</a><span class="cell-sub">${esc(b.package)}</span></td><td>${esc(b.kind)}</td><td>${tag('product_error',b.severity)}</td><td>${tag(b.status)}</td><td>${b.occurrences}</td><td><button data-bug="${b.id}">证据与回归 ↗</button></td></tr>`)):empty('暂无已记录的产品 Bug','明确断言失败与目标应用崩溃会在这里聚合；疑似问题保留在测试报告。'));}
function credentials(){return heading('测试账号','凭据加密存储，用例中通过 ${username}、${password} 引用。',button('credential','＋ 添加测试账号','primary'))+panel('账号绑定',state.data.credentials.length?table(['名称','标识','存储方式'],state.data.credentials.map(c=>`<tr><td class="cell-main">${esc(c.name)}</td><td>#${c.id}</td><td>${tag('passed','加密 · 不回显明文')}</td></tr>`)):empty('尚无账号绑定','使用专用测试账号，不在用例 JSON 或报告中填写密码。'))+`<div class="notice info">任务提交时冻结加密凭据。输入值、日志敏感字段与输入框截图将进行隐藏；截图中的自绘内容仍需人工检查后再分享。</div>`;}

async function showRun(id){
  state.view='run-detail';state.run=Number(id);const r=await api(`/api/runs/${id}`),s=r.summary;
  state.runLive=['running','queued'].includes(r.run.status);
  $$('#navigation button').forEach(b=>b.classList.toggle('active',b.dataset.view==='runs'));
  const shot=n=>r.artifacts.find(a=>a.sequence===n&&a.kind==='screenshot');
  $('#content').innerHTML=heading(`测试报告 · RUN-${id}`,`${r.run.snapshot.version.version_name} / ${r.run.snapshot.device.model}`,button('go-runs','← 任务列表')+`<a class="primary" style="padding:10px 16px;border-radius:7px" href="/api/runs/${id}/report.html" target="_blank" rel="noopener">HTML 报告 ↗</a><a style="padding:10px" href="/api/runs/${id}/report.csv">导出 CSV</a>`)+
    (r.run.snapshot.version.kind==='demo'?'<div class="notice">模拟执行结果 · 本报告用于平台流程验收，不代表真实 APK 测试。</div>':'')+
    `<div class="stats">${stat('计划测试项',s.total,`${s.finished} 已结束 / ${s.unfinished} 未完成`)}${stat('通过率',s.pass_rate+'%','分母包含全部计划项')}${stat('要求评估',s.evaluated_requirements+' / '+s.selected_requirements,'通过或产品异常的要求')}${stat('探索页面状态',s.explored_states,'不是代码覆盖率')}</div>`+
    `<div class="notice info">运行状态：${tag(r.run.status)} ${esc(r.run.note)}${r.run.replay_outcome?` · 回归 Bug #${r.run.replay_bug_id}：${tag(r.run.replay_outcome)}`:''}<br>环境：${esc(r.run.snapshot.config.environment)} · 随机种子：${r.run.snapshot.config.seed} · APK 指纹：${esc(r.run.snapshot.version.sha256)}</div>`+
    panel('逐项结果',r.results.length?table(['用例 / 阶段','结果','预期','实际'],r.results.map(x=>`<tr><td class="long-text">${esc(r.run.snapshot.cases.find(c=>String(c.id)===x.case_key)?.title||x.case_key)}</td><td>${tag(x.status)}</td><td class="long-text">${esc(x.expected)}</td><td class="long-text">${esc(x.actual)}</td></tr>`)):empty('等待执行结果','Worker 会逐项上报步骤、证据和断言结果。'))+
    panel('动作时间线',`<div class="timeline">${r.events.length?r.events.map(e=>`<article class="timeline-item"><span class="timeline-index">${e.sequence}</span><div><b>${esc(e.case_key)} / ${esc(e.action.action)}</b><p>${esc(JSON.stringify(e.action.selector||{}))}</p><p>${esc(e.message)}</p><div class="row-actions">${r.artifacts.filter(a=>a.sequence===e.sequence&&a.kind!=='screenshot').map(a=>`<a href="/api/artifacts/${a.id}" data-artifact="${a.id}">${a.kind==='log'?'日志':'UI 树'} ↗</a>`).join('')}</div>${shot(e.sequence)?`<a href="/api/artifacts/${shot(e.sequence).id}" target="_blank" rel="noopener"><img loading="lazy" class="timeline-image" src="/api/artifacts/${shot(e.sequence).id}" alt="步骤 ${e.sequence} 截图"></a>`:''}</div></article>`).join(''):empty('尚无动作证据','此处展示实际执行步骤及采集到的证据。')}</div>`,tag('queued',`${s.event_count} 条记录`));
}
function newProject(){modal('创建项目',`<form>${input('name','项目名称','例如：安卓客户应用')}<label>项目说明<textarea name="description"></textarea></label>${formActions('创建项目')}</form>`,async fd=>{const p=await api('/api/projects',{method:'POST',body:Object.fromEntries(fd)});state.project=p.id;await bootstrap();});}
function newRequirement(id){const old=state.data.requirements.find(r=>r.id===Number(id));modal(old?'编辑测试要求':'新建测试要求',`<form><div class="form-grid">${input('code','要求编号','REQ-001',old?.code||'')}${input('module','模块','登录 / 首页 / 保存',old?.module||'通用')}</div>${input('title','要求标题','拒绝相机权限后可以返回首页',old?.title||'')}<label>测试目的<textarea name="purpose">${esc(old?.purpose||'')}</textarea></label><label>预期结果<textarea name="expected" required>${esc(old?.expected||'')}</textarea></label><label>优先级<select name="priority">${['P0','P1','P2','P3'].map(p=>`<option ${p===(old?.priority||'P1')?'selected':''}>${p}</option>`).join('')}</select></label>${formActions('保存要求')}</form>`,fd=>api(old?`/api/requirements/${old.id}`:`/api/projects/${state.project}/requirements`,{method:old?'PUT':'POST',body:{...Object.fromEntries(fd),...(old?{expected_revision:old.revision}:{})}}));}
function newCase(id){
  if(!state.data.requirements.length)return toast('请先创建测试要求');
  const old=state.data.cases.find(c=>c.id===Number(id));
  const sample=[{action:'click',selector:{text:'登录'}},{action:'assert_exists',selector:{text:'首页'}}];
  let editor;
  modal(old?'编辑测试用例':'新建测试用例',`<form>${input('title','用例标题','例如：登录后显示首页',old?.title||'')}<label>关联要求<select name="requirement_id">${options(state.data.requirements,r=>r.code+' · '+r.title,old?.requirement_id)}</select></label><div class="notice info">密码使用 &#36;{password} 引用。最后一步为 assert_exists / assert_absent / assert_text。系统权限步骤使用 permission_dialog；其余步骤限定待测应用。旋转值为 left 或 natural。</div><div id="case-editor"></div><div class="form-grid">${input('android_versions','适用安卓版本','留空表示全部',old?.spec.android_versions.join(',')||'').replace(' required','')}${input('test_data','测试数据说明','',old?.spec.test_data||'').replace(' required','')}</div>${formActions('保存用例')}</form>`,fd=>api(old?`/api/cases/${old.id}`:`/api/projects/${state.project}/cases`,{method:old?'PUT':'POST',body:{title:fd.get('title'),requirement_id:Number(fd.get('requirement_id')),...editor.read(),test_data:fd.get('test_data'),android_versions:String(fd.get('android_versions')).split(',').map(x=>x.trim()).filter(Boolean),...(old?{expected_revision:old.revision}:{})}}));
  editor=QualityEditor.mount($('#case-editor'),{steps:old?.spec.steps||sample,preconditions:old?.spec.preconditions||[]});
}
function newRun(){
  const d=state.data;if(!d?.versions.length)return toast('请先上传 APK 或载入模拟示例');
  if(!state.devices.length)return toast('请先启动 Worker 并注册设备');
  modal('新建测试任务',`<form><div class="form-grid"><label>应用版本<select name="version_id">${options(d.versions,v=>v.version_name+' · '+(v.kind==='demo'?'模拟':'APK'))}</select></label><label>账号绑定<select name="credential_id"><option value="">无需账号</option>${options(d.credentials,c=>c.name)}</select></label></div><label>测试设备（类型须与应用版本一致）</label><div class="choice-box">${state.devices.map(device=>`<label><input type="checkbox" name="device_ids" value="${device.id}">${esc(device.model)} / Android ${esc(device.android)} ${device.kind==='demo'?'[模拟]':''}</label>`).join('')}</div><label>业务用例</label><div class="choice-box">${d.cases.map(c=>`<label><input type="checkbox" name="case_ids" value="${c.id}" checked>${esc(c.title)}</label>`).join('')||'暂无业务用例，可设置探索步数。'}</div><div class="form-grid"><label>探索策略<select name="algorithm"><option value="dfs">DFS · 深度优先</option><option value="bfs">BFS · 广度优先</option><option value="random">Random · 随机探索</option></select></label>${input('explore_steps','探索步数','0 表示仅执行业务用例','0','number')}${input('seed','随机种子','','42','number')}${input('timeout_seconds','运行时限（秒）','','600','number')}</div>${input('environment','测试环境','','测试环境')}<label>禁止操作的控件文本 / ID 片段（逗号分隔）<input name="forbidden_texts" value="支付,购买,删除账号,Pay,Purchase"></label><label>应用准备方式<select name="installation_mode"><option value="apk">安装所选 APK</option><option value="installed">使用已安装应用（校验指纹，不安装、不清数据）</option></select></label><label><input type="checkbox" name="reset_app">安装后清除待测应用数据（会退出登录；不清理其他应用）</label><div class="notice">提交后冻结 APK、用例、规则、设备配置与账号绑定。每台设备生成一条独立运行记录。</div>${formActions('提交测试任务')}</form>`,async fd=>{
    const ids=fd.getAll('device_ids').map(Number);if(!ids.length)throw new Error('至少选择一台设备');
    await api(`/api/projects/${state.project}/runs`,{method:'POST',body:{version_id:Number(fd.get('version_id')),device_ids:ids,case_ids:fd.getAll('case_ids').map(Number),credential_id:fd.get('credential_id')?Number(fd.get('credential_id')):null,algorithm:fd.get('algorithm'),explore_steps:Number(fd.get('explore_steps')),seed:Number(fd.get('seed')),timeout_seconds:Number(fd.get('timeout_seconds')),environment:fd.get('environment'),reset_app:fd.has('reset_app'),installation_mode:fd.get('installation_mode'),forbidden_texts:String(fd.get('forbidden_texts')).split(',').map(s=>s.trim()).filter(Boolean)}});
    state.view='runs';toast('任务已入队，等待设备执行');
  });
}
async function attachTemplates(){
  const items=await api('/api/requirement-templates');
  const form=$('#dialog-body form');
  if(!form)return;
  const label=document.createElement('label');label.textContent='从标准测试要求开始';
  const select=document.createElement('select');
  select.innerHTML='<option value="">自定义要求</option>'+items.map((r,i)=>`<option value="${i}">${esc(r.module+' · '+r.title)}</option>`).join('');
  label.append(select);form.prepend(label);
  select.onchange=()=>{if(select.value==='')return;const item=items[Number(select.value)];Object.entries(item).forEach(([key,value])=>{const field=form.elements.namedItem(key);if(field)field.value=value;});};
}
async function bugDetail(id){
  const data=await api(`/api/bugs/${id}`),b=data.bug;
  modal(`BUG-${id} · 缺陷处理`,`<form><div class="notice info">${esc(b.title)}<br>${esc(b.kind)} · ${esc(b.package)}</div><div class="form-grid"><label>处理状态<select name="status">${['open','confirmed','false_positive','fixed'].map(x=>`<option value="${x}" ${b.status===x?'selected':''}>${labels[x]}</option>`).join('')}</select></label><label>严重程度<select name="severity">${['P0','P1','P2','P3'].map(p=>`<option ${b.severity===p?'selected':''}>${p}</option>`).join('')}</select></label></div><label>处理说明<textarea name="note">${esc(b.note)}</textarea></label><h3>出现记录</h3><p>${data.occurrences.map(o=>`<a href="#" data-run="${o.run_id}">RUN-${o.run_id} / 用例 ${esc(o.case_key)}</a>`).join(' · ')}</p><label>重放 / 回归的应用版本<select id="replay-version">${options(state.data.versions.filter(v=>v.package===b.package),v=>v.version_name)}</select></label><button type="button" data-replay="${id}">↻ 在选定版本重放</button><p class="muted">单次“未复现”不会自动标记已修复。误报只隐藏缺陷关注状态，原始证据继续保留。</p><h3>回归记录</h3><p>${data.replays.map(r=>`<a href="#" data-run="${r.id}">RUN-${r.id}</a> ${tag(r.replay_outcome||r.status)}`).join('<br>')||'<span class="muted">尚无回归记录</span>'}</p>${formActions('保存处理结果')}</form>`,fd=>api(`/api/bugs/${id}`,{method:'PATCH',body:Object.fromEntries(fd)}));
}

async function systemStatus(){
  const s=await api('/api/system/status');
  modal('服务与设备诊断',`<div class="notice info">服务运行 ${Math.floor(s.uptime_seconds/60)} 分钟 · ${esc(s.mode)} 模式。此页面不执行安装、清理或设备操作。</div><dl class="diagnostic-list"><dt>数据库</dt><dd>${esc(s.database.backend)} · ${esc(s.database.status)}</dd><dt>APK 元数据解析</dt><dd>${s.apk_parser.available?esc(s.apk_parser.tool):'待配置 Android Build Tools'}</dd><dt>设备心跳在线</dt><dd>${s.devices.online} / ${s.devices.total}</dd><dt>空闲且未隔离</dt><dd>${s.devices.ready}</dd><dt>隔离设备</dt><dd>${s.devices.quarantined}</dd><dt>有在线设备的 Worker</dt><dd>${esc(s.worker_ids.join('、')||'暂无')}</dd></dl><p class="muted">设备心跳在线不代表手机已解锁。任务执行前会检查屏幕、锁屏与应用上下文。</p>`);
}

async function previewArtifact(id){
  const a=await api(`/api/artifacts/${id}/preview`);
  modal(`步骤 ${a.sequence} · ${a.kind==='log'?'日志':'UI XML'}`,
    `<p>大小 ${a.size} bytes · SHA-256 ${esc(a.sha256)}</p>${a.truncated?'<p class="notice">仅预览前 64 KiB；完整文件保留在原始证据中。</p>':''}<pre class="evidence-preview">${esc(a.text)}</pre><a href="/api/artifacts/${a.id}" target="_blank" rel="noopener">原始证据 ↗</a>`);
}

document.addEventListener('click',async event=>{
  const target=event.target.closest('button,a');if(!target)return;
  try{
    if(target.dataset.artifact){event.preventDefault();await previewArtifact(target.dataset.artifact);return;}
    if(target.dataset.view){state.view=target.dataset.view;await refresh();return;}
    if(target.dataset.run){event.preventDefault();$('#dialog').close();await showRun(target.dataset.run);return;}
    if(target.dataset.bug){event.preventDefault();await bugDetail(target.dataset.bug);return;}
    if(target.dataset.cancel){await api(`/api/runs/${target.dataset.cancel}/cancel`,{method:'POST'});await refresh();return;}
    if(target.dataset.editCase){newCase(target.dataset.editCase);return;}
    if(target.dataset.editRequirement){newRequirement(target.dataset.editRequirement);return;}
    if(target.dataset.replay){const r=await api(`/api/bugs/${target.dataset.replay}/replay`,{method:'POST',body:{version_id:Number($('#replay-version').value)}});$('#dialog').close();await showRun(r.id);return;}
    if(target.dataset.recover){if(confirm('请确认旧 Worker 已停止，设备已检查为空闲。是否解除隔离？')){await api(`/api/devices/${target.dataset.recover}/recover`,{method:'POST'});await refresh();}return;}
    switch(target.dataset.action){
      case 'system-status':await systemStatus();break;
      case 'close':$('#dialog').close();break;
      case 'project':newProject();break;
      case 'refresh':await refresh();break;
      case 'go-runs':state.view='runs';await refresh();break;
      case 'seed':{const data=await api('/api/demo/seed',{method:'POST'});state.project=data.project_id;await bootstrap();break;}
      case 'new-requirement':newRequirement();await attachTemplates();break;
      case 'new-case':newCase();break;
      case 'new-run':newRun();break;
      case 'upload':modal('上传安卓应用',`<form><label>APK 文件<input type="file" name="file" accept=".apk" required></label><div class="notice info">自动提取包名、版本号及文件哈希。最大 512 MiB；暂不接受 AAB 或拆分安装包。</div>${formActions('上传并解析')}</form>`,fd=>api(`/api/projects/${state.project}/versions`,{method:'POST',body:fd}));break;
      case 'credential':modal('添加测试账号',`<form>${input('name','账号名称','回归测试专用账号')}<label>凭据绑定（JSON 对象）<textarea name="values" class="code" required>{"username":"", "password":""}</textarea></label><div class="notice">使用专用测试账号。保存后只显示名称，凭据原文不回显。</div>${formActions('加密保存')}</form>`,fd=>api(`/api/projects/${state.project}/credentials`,{method:'POST',body:{name:fd.get('name'),values:JSON.parse(fd.get('values'))}}));break;
    }
  }catch(error){toast(error.message);}
});
$('#login-form').onsubmit=async event=>{event.preventDefault();const b=$('button',event.target);b.disabled=true;try{const result=await api('/api/login',{method:'POST',body:{token:new FormData(event.target).get('token')}});event.target.reset();$('#login-error').textContent='';await bootstrap();}catch(error){$('#login-error').textContent=error.message;}finally{b.disabled=false;}};
$('#logout').onclick=async()=>{try{await api('/api/logout',{method:'POST'});}finally{sessionStorage.removeItem('aql_csrf');showLogin();}};
$('#new-project').onclick=newProject;
$('#dialog-close').onclick=()=>$('#dialog').close();
$('#project-select').onchange=async event=>{state.project=Number(event.target.value);localStorage.setItem('aql_project',state.project);state.view='dashboard';await refresh();};
let pollBusy=false;
async function pollConnection(){
  if(pollBusy)return;pollBusy=true;
  const previous=transport.getStatus();
  try{
    const health=await api('/health',{timeoutMs:4000});
    if(health.status!=='ok'){connectionChanged('degraded');return;}
    if(!state.bootstrapped&&(!state.authKnown||state.user)){await bootstrap();return;}
    if(state.user&&!$('#dialog').open&&(['dashboard','runs','run-detail','devices','batches','batch-detail'].includes(state.view)||previous!=='online'))await refresh();
  }catch(error){/* Transport keeps the visible outage notice; never replay writes. */}
  finally{pollBusy=false;}
}
$('#connection-retry').onclick=pollConnection;
setInterval(pollConnection,5000);
bootstrap();
