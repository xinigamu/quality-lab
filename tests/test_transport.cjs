const test = require('node:test');
const assert = require('node:assert/strict');
const {createClient} = require('../platform_app/static/transport.js');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const response = (status, value) => ({ok: status < 400, status, json: async () => value});

test('case editor renders credential placeholder literally without a password variable', () => {
  const source = fs.readFileSync(path.join(__dirname, '../platform_app/static/app.js'), 'utf8');
  const editor = source.slice(source.indexOf('function newCase('), source.indexOf('function newRun('));
  assert.ok(editor.length > 0);
  let rendered;
  const context = {state:{data:{requirements:[{id:1,code:'REQ',title:'Example'}],cases:[]}},
    input:()=>'', options:()=>'', esc:String, formActions:()=>'',
    QualityEditor:{mount:()=>({})}, $:()=>null, modal:(title,html)=>{rendered=html;}, toast:()=>assert.fail('Unexpected toast')};
  vm.runInNewContext(editor+'\nnewCase();', context);
  assert.match(rendered, /&#36;\{password\}/);
  assert.match(rendered, /permission_dialog/);
  assert.match(rendered, /assert_exists/);
});

test('network outage preserves auth; successful retry recovers', async () => {
  let fail = true, logouts = 0; const states = [];
  const client = createClient({fetchImpl: async () => {if (fail) throw Error('offline'); return response(200, {status:'ok'});},
    onUnauthorized: () => logouts++, onConnection: s => states.push(s)});
  await assert.rejects(client.request('/api/me'), e => e.transport && !e.uncertain);
  assert.equal(logouts, 0); assert.equal(client.getStatus(), 'offline');
  fail = false; await client.request('/health'); assert.equal(client.getStatus(), 'online');
  assert.deepEqual(states, ['offline', 'online']);
});
test('write transport failure is uncertain and never auto-retried', async () => {
  let calls = 0;
  const client = createClient({fetchImpl: async () => {calls++; throw Error('connection reset');}});
  await assert.rejects(client.request('/api/projects/1/runs', {method:'POST',body:{case_ids:[1]}}), e => e.uncertain);
  assert.equal(calls, 1);
});
test('401 indicates an expired session, not an outage', async () => {
  let logouts = 0;
  const client = createClient({fetchImpl: async () => response(401, {detail:'expired'}), onUnauthorized: () => logouts++});
  await assert.rejects(client.request('/api/me'), e => e.status === 401);
  assert.equal(logouts, 1); assert.equal(client.getStatus(), 'online');
  await assert.rejects(client.request('/api/login', {method:'POST',body:{token:'bad'}}));
  assert.equal(logouts, 1);
});
test('server failures are distinct from validation errors', async () => {
  let status = 503; const client = createClient({fetchImpl: async () => response(status, {detail:'problem'})});
  await assert.rejects(client.request('/api/devices')); assert.equal(client.getStatus(), 'degraded');
  status = 422; await assert.rejects(client.request('/api/projects')); assert.equal(client.getStatus(), 'online');
});
test('timeout cancels a hung read', async () => {
  const client = createClient({timeoutMs:10, fetchImpl: (url, opts) => new Promise((resolve,reject) => {
    opts.signal.addEventListener('abort', () => reject(Error('aborted')));
  })});
  await assert.rejects(client.request('/health'), e => e.transport);
  assert.equal(client.getStatus(), 'offline');
});
test('CSRF is supplied, JSON encoded, input options left intact', async () => {
  const body = {title:'test'}; let sent;
  const client = createClient({getCsrf: () => 'test-csrf', fetchImpl: async (url, opts) => {sent = opts; return response(201, {id:1});}});
  await client.request('/api/projects', {method:'POST',body});
  assert.equal(sent.headers['X-CSRF-Token'], 'test-csrf'); assert.equal(sent.body, JSON.stringify(body));
  assert.deepEqual(body, {title:'test'});
});
test('non-JSON success is reported as degraded instead of blank data', async () => {
  const client = createClient({fetchImpl: async () => ({ok:true,status:200,json:async()=>{throw Error('html')}})});
  await assert.rejects(client.request('/api/projects'), e => e.status === 502);
  assert.equal(client.getStatus(), 'degraded');
});

 test('CSRF companion survives new tabs and matches the current browser session', () => {
  const {csrfFromCookie} = require('../platform_app/static/transport.js');
  assert.equal(csrfFromCookie('other=x; aql_csrf=abc_DEF-123'), 'abc_DEF-123');
  assert.equal(csrfFromCookie(''), '');
  assert.equal(csrfFromCookie('not_aql_csrf=wrong'), '');
});
