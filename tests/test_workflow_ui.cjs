const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../platform_app/static/app.js'), 'utf8');

test('installed preparation clears and disables reset, APK mode restores choice', () => {
  const mode={value:'apk',addEventListener:(event,fn)=>{mode.change=fn;}};
  const reset={checked:true,disabled:false};
  const form={elements:{namedItem:name=>({installation_mode:mode,reset_app:reset})[name]}};
  const code=source.slice(source.indexOf('function bindPreparation('),source.indexOf('function modal('));
  vm.runInNewContext(code+';bindPreparation(form);',{form});
  assert.equal(reset.checked,true);
  mode.value='installed';mode.change();
  assert.equal(reset.checked,false);assert.equal(reset.disabled,true);
  mode.value='apk';mode.change();
  assert.equal(reset.disabled,false);assert.equal(reset.checked,false);
  vm.runInNewContext(code+';bindPreparation(null);bindPreparation({elements:{namedItem:()=>null}});');
});

test('inline evidence escapes untrusted text and shows truncation', async () => {
  const escCode=source.slice(source.indexOf('const esc ='),source.indexOf('const state ='));
  const preview=source.slice(source.indexOf('async function previewArtifact('),source.indexOf("document.addEventListener('click'"));
  let html;
  await vm.runInNewContext(escCode+preview+';previewArtifact(1);',{
    api:async()=>({id:1,kind:'log',sequence:3,size:99999,sha256:'a'.repeat(64),text:'<script>alert(1)</script>',truncated:true}),
    modal:(_,body)=>{html=body;}
  });
  assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));
  assert.ok(html.includes('64 KiB'));assert.ok(html.includes('/api/artifacts/1'));
});
