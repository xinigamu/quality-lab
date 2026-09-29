(function(root){
'use strict';
const actions=['click','input','back','home','launch','restart','rotate','wait','assert_exists','assert_absent','assert_text'];
const fields=['resource_id','text','description','class_name'];
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone=x=>JSON.parse(JSON.stringify(x));
function selector(value){
  if(!value || typeof value!=='object' || Array.isArray(value))throw Error('定位条件应为对象');
  if(Object.keys(value).some(k=>!fields.includes(k)&&k!=='instance'))throw Error('定位条件包含未知字段');
  const out={};for(const k of fields){if(value[k]!=null&&typeof value[k]!=='string')throw Error('定位字段应为文本');if(value[k])out[k]=value[k];}
  if(!Object.keys(out).length)throw Error('请填写至少一个定位字段');
  if(value.instance!=null){if(!Number.isInteger(value.instance)||value.instance<0||value.instance>99)throw Error('匹配序号应为 0–99 的整数');out.instance=value.instance;}return out;
}
function validate(data){
  if(!Array.isArray(data.steps)||!data.steps.length||data.steps.length>100)throw Error('步骤数量应为 1–100');
  if(!Array.isArray(data.preconditions)||data.preconditions.length>20)throw Error('前置条件应为数组，最多 20 项');
  const steps=data.steps.map((s,i)=>{
    if(!s||!actions.includes(s.action))throw Error(`第 ${i+1} 步动作无效`);
    if(Object.keys(s).some(k=>!['action','selector','value','timeout','context'].includes(k)))throw Error(`第 ${i+1} 步存在未知字段`);
    const out={action:s.action,value:s.value??'',timeout:s.timeout??3,context:s.context??'app'};
    if(typeof out.value!=='string'||out.value.length>2000)throw Error('输入值应为不超过 2000 字的文本');
    if(typeof out.timeout!=='number'||!Number.isFinite(out.timeout)||out.timeout<0.1||out.timeout>20)throw Error('超时应为 0.1–20 秒');
    if(!['app','permission_dialog'].includes(out.context))throw Error('步骤上下文无效');
    if(s.selector)out.selector=selector(s.selector);
    if(['click','input','assert_exists','assert_absent','assert_text'].includes(s.action)&&!out.selector)throw Error(`第 ${i+1} 步需要定位条件`);
    if(s.action==='rotate'&&!['left','natural'].includes(out.value))throw Error('旋转值应为 left 或 natural');
    return out;
  });
  if(!steps.at(-1).action.startsWith('assert_'))throw Error('最后一步需为明确断言');
  return {steps,preconditions:data.preconditions.map(selector)};
}
function editList(list,index,operation){
  const copy=clone(list);
  if(operation==='copy')copy.splice(index+1,0,clone(copy[index]));
  if(operation==='delete')copy.splice(index,1);
  const to=operation==='up'?index-1:operation==='down'?index+1:index;
  if(to>=0&&to<copy.length&&to!==index)[copy[to],copy[index]]=[copy[index],copy[to]];
  return copy;
}
function mount(root,initial){
  let data=clone(initial),mode='form';
  root.innerHTML='<div class="row-actions"><button type="button" data-mode="form">表单编辑</button><button type="button" data-mode="json">高级 JSON</button></div><p class="error" role="alert" data-editor-error></p><div data-form-editor></div><label data-json-editor hidden>步骤与前置条件 JSON<textarea class="code" data-json style="min-height:350px"></textarea></label>';
  const form=root.querySelector('[data-form-editor]'),jsonBox=root.querySelector('[data-json-editor]'),json=root.querySelector('[data-json]');
  const error=message=>root.querySelector('[data-editor-error]').textContent=message;
  function readForm(){
    const parseRow=row=>{const s={};row.querySelectorAll('[data-field]').forEach(el=>{if(el.dataset.field==='instance'){if(el.value!=='')s.instance=Number(el.value);}else s[el.dataset.field]=el.value;});return s;};
    const preconditions=[...form.querySelectorAll('[data-precondition]')].map(row=>parseRow(row));
    const steps=[...form.querySelectorAll('[data-step]')].map(row=>{
      const s={action:row.querySelector('[data-action-field]').value,value:row.querySelector('[data-value]').value,timeout:Number(row.querySelector('[data-timeout]').value),context:row.querySelector('[data-context]').value};
      const selected=parseRow(row);if(Object.values(selected).some(Boolean)||selected.instance!=null)s.selector=selected;return s;
    });
    return {steps,preconditions};
  }
  const selectorFields=s=>fields.map(k=>`<label>${k}<input data-field="${k}" value="${esc(s?.[k])}" maxlength="${['resource_id','class_name'].includes(k)?300:500}"></label>`).join('')+`<label>匹配序号（可选，从 0 开始）<input data-field="instance" type="number" min="0" max="99" step="1" value="${esc(s?.instance)}"></label>`;
  const controls=i=>['up','down','copy','delete'].map((op,j)=>`<button type="button" data-op="${op}" data-index="${i}">${['上移','下移','复制','删除'][j]}</button>`).join('');
  function render(){
    form.innerHTML='<h3>前置条件</h3>'+data.preconditions.map((s,i)=>`<section class="editor-row" data-precondition="${i}"><div class="form-grid">${selectorFields(s)}</div><button type="button" data-delete-pre="${i}">删除前置条件</button></section>`).join('')+'<button type="button" data-add-pre>＋ 前置条件</button><h3>操作步骤</h3>'+data.steps.map((s,i)=>`<section class="editor-row" data-step="${i}"><div class="row-actions"><b>步骤 ${i+1}</b>${controls(i)}</div><div class="form-grid"><label>动作<select data-action-field>${actions.map(a=>`<option ${a===s.action?'selected':''}>${a}</option>`).join('')}</select></label><label>上下文<select data-context><option value="app">待测应用</option><option value="permission_dialog" ${s.context==='permission_dialog'?'selected':''}>系统权限弹窗</option></select></label>${selectorFields(s.selector)}<label>输入值 / 预期文本 / 旋转方向<input data-value value="${esc(s.value)}" maxlength="2000"></label><label>超时（秒）<input type="number" data-timeout min="0.1" max="20" step="0.1" value="${s.timeout??3}"></label></div></section>`).join('')+'<button type="button" data-add-step>＋ 添加步骤</button>';
  }
  root.addEventListener('click',event=>{
    const b=event.target.closest('button');if(!b)return;
    try{
      if(b.dataset.mode){
        if(b.dataset.mode===mode)return;
        const next=validate(mode==='form'?readForm():JSON.parse(json.value));
        data=next;mode=b.dataset.mode;error('');
        form.hidden=mode!=='form';jsonBox.hidden=mode!=='json';
        // Hidden form controls must not participate in native validation.
        form.querySelectorAll('input,select').forEach(el=>el.disabled=mode!=='form');
        if(mode==='json')json.value=JSON.stringify(data,null,2);else render();return;
      }
      if(mode!=='form')return;
      data=readForm();
      if(b.hasAttribute('data-add-step'))data.steps.push({action:'click',selector:{text:''},value:'',timeout:3});
      else if(b.hasAttribute('data-add-pre'))data.preconditions.push({text:''});
      else if(b.hasAttribute('data-delete-pre'))data.preconditions.splice(Number(b.dataset.deletePre),1);
      else if(b.dataset.op)data.steps=editList(data.steps,Number(b.dataset.index),b.dataset.op);
      else return;
      render();error('');
    }catch(e){error(e.message);}
  });
  render();
  return {read(){try{return validate(mode==='form'?readForm():JSON.parse(json.value));}catch(e){error(e.message);throw e;}}};
}
const api={actions,validate,editList,mount};if(typeof module!=='undefined')module.exports=api;root.QualityEditor=api;
})(typeof window!=='undefined'?window:globalThis);
