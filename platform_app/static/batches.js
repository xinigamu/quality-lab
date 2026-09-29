'use strict';
const comparisonLabels={passed:'保持通过',regressed:'功能退化',recovered:'恢复通过',persistent_failure:'持续失败',added:'新增',missing:'缺失',conditions_changed:'条件变化',inconclusive:'证据不足 / 执行受阻'};
function suites(){return heading('测试套件','有序组织业务用例；提交批次时冻结版本与执行配置。',button('new-suite','＋ 新建套件','primary'))+panel('套件列表',state.data.suites.length?table(['名称','说明','用例','版本','状态','操作'],state.data.suites.map(s=>`<tr><td>${esc(s.name)}</td><td>${esc(s.description)}</td><td>${s.case_ids.length}</td><td>v${s.revision}</td><td>${s.archived?'已归档':'可执行'}</td><td><button data-suite="${s.id}">编辑</button> <button data-copy-suite="${s.id}">复制</button></td></tr>`)):empty('尚无测试套件','先创建业务用例，再组成可重复执行的套件。'));}
function editSuite(id){
  if(!state.data.cases.length)return toast('请先创建业务用例');
  const old=state.data.suites.find(s=>s.id===Number(id));let ids=[...(old?.case_ids||[])];
  modal(old?'编辑套件':'新建套件',`<form>${input('name','套件名称','核心业务回归',old?.name||'')}<label>说明<textarea name="description">${esc(old?.description||'')}</textarea></label><label>选择用例<select id="suite-candidate">${options(state.data.cases,c=>c.title)}</select></label><button type="button" id="suite-add">加入套件</button><div id="suite-order"></div>${old?`<label><input type="checkbox" name="archived" ${old.archived?'checked':''}>归档（历史批次保留）</label>`:''}${formActions('保存套件')}</form>`,fd=>{
    if(!ids.length)throw Error('至少加入一条用例');
    return api(old?`/api/suites/${old.id}`:`/api/projects/${state.project}/suites`,{method:old?'PUT':'POST',body:{name:fd.get('name'),description:fd.get('description'),case_ids:ids,...(old?{archived:fd.has('archived'),expected_revision:old.revision}:{})}});
  });
  const redraw=()=>{$('#suite-order').innerHTML=ids.map((id,i)=>`<div class="editor-row">${i+1}. ${esc(state.data.cases.find(c=>c.id===id)?.title||'CASE-'+id)} <button type="button" data-suite-op="up" data-i="${i}">上移</button> <button type="button" data-suite-op="down" data-i="${i}">下移</button> <button type="button" data-suite-op="delete" data-i="${i}">移除</button></div>`).join('');};
  $('#suite-add').onclick=()=>{const id=Number($('#suite-candidate').value);if(!ids.includes(id))ids.push(id);redraw();};
  $('#suite-order').onclick=event=>{const b=event.target.closest('[data-suite-op]');if(b){ids=QualityEditor.editList(ids,Number(b.dataset.i),b.dataset.suiteOp);redraw();}};redraw();
}
function batches(){return heading('回归批次','运行状态与业务结论分开显示。对比时核对用例、设备和环境条件。',button('compare-batches','版本对比')+button('new-batch','＋ 创建批次','primary'))+panel('批次列表',state.data.batches.length?table(['编号','名称','套件快照','来源','时间','操作'],state.data.batches.map(b=>`<tr><td>BATCH-${b.id}</td><td>${esc(b.name)}</td><td>${esc(b.suite_snapshot.name)} · v${b.suite_snapshot.revision}</td><td>${b.source_batch_id?'重跑 BATCH-'+b.source_batch_id:'首次执行'}</td><td>${when(b.created_at)}</td><td><button data-batch="${b.id}">结果与证据</button></td></tr>`)):empty('还没有回归批次','选择套件、APK 和设备开始。'));}
function newBatch(){
  const d=state.data,active=d.suites.filter(s=>!s.archived);
  if(!active.length||!d.versions.length||!state.devices.length)return toast('请先准备可用套件、APK 版本和设备');
  modal('创建回归批次',`<form>${input('name','批次名称','例如：v1.2 核心回归')}<div class="form-grid"><label>测试套件<select name="suite_id">${options(active,s=>s.name+' · v'+s.revision)}</select></label><label>应用版本<select name="version_id">${options(d.versions,v=>v.version_name+' · '+v.package)}</select></label><label>账号绑定<select name="credential_id"><option value="">无需账号</option>${options(d.credentials,c=>c.name)}</select></label></div><label>设备</label><div class="choice-box">${state.devices.map(d=>`<label><input name="device_ids" type="checkbox" value="${d.id}">${esc(d.model)} · ${esc(d.serial)} · ${d.kind==='demo'?'模拟':'真机'} · ${esc(d.connection_status)}</label>`).join('')}</div>${input('environment','测试环境','','测试环境')}<div class="form-grid">${input('timeout_seconds','时限（秒）','','600','number')}${input('seed','随机种子','','42','number')}${input('explore_steps','探索步数（0 为仅业务用例）','','0','number')}<label>探索策略<select name="algorithm"><option value="dfs">DFS</option><option value="bfs">BFS</option><option value="random">随机</option></select></label></div><label>禁止操作文本（逗号分隔）<input name="forbidden_texts" value="支付,购买,删除账号,Pay,Purchase"></label><label>应用准备方式<select name="installation_mode"><option value="apk">安装所选 APK</option><option value="installed">使用已安装应用（校验指纹，不安装、不清数据）</option></select></label><label><input type="checkbox" name="reset_app">安装后清除待测应用数据一次</label><p class="muted">各用例重启应用但保留数据，请准备独立前置条件。离线设备上的任务会保持排队。</p>${formActions('提交批次')}</form>`,async fd=>{
    const devices=fd.getAll('device_ids').map(Number);if(!devices.length)throw Error('至少选择一台设备');
    const detail=await api(`/api/projects/${state.project}/run-batches`,{method:'POST',body:{name:fd.get('name'),suite_id:Number(fd.get('suite_id')),execution:{version_id:Number(fd.get('version_id')),device_ids:devices,credential_id:fd.get('credential_id')?Number(fd.get('credential_id')):null,environment:fd.get('environment'),timeout_seconds:Number(fd.get('timeout_seconds')),seed:Number(fd.get('seed')),explore_steps:Number(fd.get('explore_steps')),algorithm:fd.get('algorithm'),reset_app:fd.has('reset_app'),installation_mode:fd.get('installation_mode'),forbidden_texts:String(fd.get('forbidden_texts')).split(',').map(x=>x.trim()).filter(Boolean)}}});state.batch=detail.batch.id;state.view='batch-detail';
  });
}
async function showBatch(id){
  const d=await api(`/api/run-batches/${id}`);state.batch=Number(id);state.view='batch-detail';
  const s=d.summary;
  const source=d.batch.source_batch_id?`<p class="notice info">使用原运行快照重跑；来源 <button data-batch="${d.batch.source_batch_id}">BATCH-${d.batch.source_batch_id}</button>，原结果保留。</p>`:'';
  $('#content').innerHTML=heading(`BATCH-${id} · ${esc(d.batch.name)}`,'点击运行查看完整动作时间线、截图、UI 树和日志。',`<a class="button" href="/api/run-batches/${id}/report.html" target="_blank" rel="noopener">HTML 报告</a><a class="button" href="/api/run-batches/${id}/report.csv">CSV</a><button data-retry-batch="${id}">失败 / 未完成项重跑</button>`)+source+`<div class="stats">${stat('运行状态',s.terminal?'已结束':'执行中 / 排队',JSON.stringify(s.run_states))}${stat('业务通过率',s.pass_rate+'%',s.all_passed?'全部通过':'存在未通过或未完成项')}${stat('用例总数',s.total,`${s.unfinished} 项未完成`)}</div>`+panel('各设备运行',table(['运行','版本','设备','状态','创建时间','操作'],runRows(d.runs.map(r=>r.run))))+panel('逐项结果',table(['运行','用例','结果','说明'],d.runs.flatMap(r=>r.results.map(x=>`<tr><td><a href="#" data-run="${r.run.id}">RUN-${r.run.id}</a></td><td>${esc(r.run.snapshot.cases.find(c=>String(c.id)===x.case_key)?.title||x.case_key)}</td><td>${tag(x.status)}</td><td>${esc(x.actual)}</td></tr>`))))+panel('关联缺陷',`<div class="panel-body">${d.bug_ids.map(id=>`<button data-bug="${id}">BUG-${id}</button>`).join(' ')||'暂无产品缺陷记录'}</div>`)+panel('截图与证据',`<div class="panel-body">${d.runs.map(r=>`<h4>RUN-${r.run.id}</h4>${r.artifacts.filter(a=>a.kind==='screenshot').slice(0,4).map(a=>`<a href="/api/artifacts/${a.id}" target="_blank" rel="noopener"><img class="timeline-image" loading="lazy" src="/api/artifacts/${a.id}" alt="运行 ${r.run.id} 步骤 ${a.sequence}"></a>`).join('')}<p><button data-run="${r.run.id}">全部截图、UI 树和日志</button></p>`).join('')}</div>`);
}
async function retryBatch(id){
  const d=await api(`/api/run-batches/${id}`);if(!d.summary.terminal)return toast('请等待批次结束，或先取消未完成运行');
  const choices=[];
  for(const r of d.runs){const keys=r.run.snapshot.cases.map(c=>String(c.id));if(r.run.snapshot.config.explore_steps)keys.push('explore');for(const key of keys){const result=r.results.find(x=>x.case_key===key);if(!result||['product_error','execution_error','blocked','suspected'].includes(result.status))choices.push({run:r.run.id,key,title:r.run.snapshot.cases.find(c=>String(c.id)===key)?.title||key,status:result?.status||'unfinished'});}}
  if(!choices.length)return toast('没有可重跑项');
  modal('选择失败 / 未完成项重跑',`<form>${input('name','新批次名称','','失败 / 未完成项重跑')}<div class="choice-box">${choices.map((c,i)=>`<label><input type="checkbox" name="selection" value="${i}" checked>RUN-${c.run} · ${esc(c.title)} · ${esc(labels[c.status]||'未完成')}</label>`).join('')}</div><p>使用原版本、原用例和原配置快照，不覆盖历史结果。</p>${formActions('创建重跑批次')}</form>`,async fd=>{
    const selected=fd.getAll('selection').map(i=>choices[Number(i)]);if(!selected.length)throw Error('请选择重跑项');
    const groups=new Map();for(const c of selected){if(!groups.has(c.run))groups.set(c.run,[]);groups.get(c.run).push(c.key);}
    const result=await api(`/api/run-batches/${id}/retry`,{method:'POST',body:{name:fd.get('name'),selections:[...groups].map(([run_id,case_keys])=>({run_id,case_keys}))}});state.batch=result.batch.id;state.view='batch-detail';
  });
}
function compareBatches(){
  if(state.data.batches.length<2)return toast('至少需要两个批次');
  modal('选择对比批次',`<form><label>基线批次<select name="before">${options(state.data.batches,b=>'BATCH-'+b.id+' · '+b.name)}</select></label><label>新批次<select name="after">${options(state.data.batches,b=>'BATCH-'+b.id+' · '+b.name)}</select></label>${formActions('对比结果')}</form>`,async fd=>{
    const d=await api(`/api/run-batches/${fd.get('before')}/compare/${fd.get('after')}`);state.view='comparison';state.comparison=d;
  });
}
function comparisonView(){const d=state.comparison;return heading(`批次对比 · ${d.before_batch_id} → ${d.after_batch_id}`,'设备按序列号匹配；条件不同或执行受阻时不判定功能退化。')+panel('对比结果',table(['设备','用例','基线结果','新结果','结论','条件变化'],d.rows.map(r=>`<tr><td>${esc(r.device_serial)}</td><td>${esc((r.after||r.before).case_title)}</td><td>${tag(r.before?.status||'missing')}</td><td>${tag(r.after?.status||'missing')}</td><td>${esc(comparisonLabels[r.classification])}</td><td>${esc(r.reasons.join(', '))}</td></tr>`)));}
document.addEventListener('click',async event=>{const b=event.target.closest('button,a');if(!b)return;try{
  if(b.dataset.suite){editSuite(b.dataset.suite);return;}
  if(b.dataset.copySuite){await api(`/api/suites/${b.dataset.copySuite}/copy`,{method:'POST'});await refresh();return;}
  if(b.dataset.batch){event.preventDefault();await showBatch(b.dataset.batch);return;}
  if(b.dataset.retryBatch){await retryBatch(b.dataset.retryBatch);return;}
  if(b.dataset.action==='new-suite')editSuite();
  if(b.dataset.action==='new-batch')newBatch();
  if(b.dataset.action==='compare-batches')compareBatches();
}catch(e){toast(e.message);}});
