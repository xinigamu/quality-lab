import copy
import io
import time
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from sqlalchemy import select
from platform_app.models import Device,Run,Credential
from platform_app.demo import DemoDevice,PACKAGE
from platform_app.engine import execute,StopRun
from platform_app.worker import HttpSink
from platform_app.device import detect_runtime,mask_evidence,DeviceFailure
from platform_app.schemas import CaseInput
from platform_app.services import claim as claim_service
from platform_app.exploration import GraphExplorer,state_hash,candidates
from conftest import seeded,enqueue,claim
import pytest


def perform(client,data,payload,device=None):
    token=payload['lease_token'];run=payload['run']; headers={**data['worker'],'X-Lease-Token':token}
    # HttpSink uses the worker Bearer header without changing the UI test client's identity.
    class Sink(HttpSink):
        def post(self,suffix,**kwargs):
            response=client.post(self.base+suffix,headers=headers,**kwargs)
            assert response.status_code<300,response.text
            return response.json()
    sink=Sink(client,run['id'],token)
    device=device or DemoDevice('test-device',PACKAGE,run['snapshot']['version']['version_name'])
    execute(run['snapshot'],device,sink,payload['bindings'])
    response=client.post(sink.base+'/finish',headers=headers,json={'status':'completed'})
    assert response.status_code==200,response.text
    return client.get(f'/api/runs/{run["id"]}').json()


def test_full_bug_evidence_and_regression(lab):
    app,client,_=lab;data=seeded(lab)
    run=enqueue(client,data)
    report=perform(client,data,claim(client,data))
    assert report['summary']['counts']=={'passed':1,'product_error':2,'blocked':1,'execution_error':1}
    assert report['summary']['pass_rate']==20
    assert report['summary']['unfinished']==0
    assert len(report['artifacts'])>10
    overview=client.get(f'/api/projects/{data["project_id"]}/overview').json()
    assert len(overview['bugs'])==2
    bug=next(b for b in overview['bugs'] if b['kind']=='assertion')
    replay=client.post(f'/api/bugs/{bug["id"]}/replay',json={}).json()
    assert replay['id'] != run['id']
    replay_report=perform(client,data,claim(client,data))
    assert replay_report['run']['replay_outcome']=='reproduced'
    fixed=next(v for v in data['versions'] if v['version_name']=='2.0-fixed')
    client.post(f'/api/bugs/{bug["id"]}/replay',json={'version_id':fixed['id']})
    regression=perform(client,data,claim(client,data))
    assert regression['run']['replay_outcome']=='not_reproduced'
    detail=client.get(f'/api/bugs/{bug["id"]}').json()
    assert detail['bug']['status']=='open'
    assert len(detail['occurrences'])==2
    assert client.get(f'/api/runs/{run["id"]}/report.html').status_code==200
    assert 'data:image/png;base64' in client.get(f'/api/runs/{run["id"]}/report.html').text
    assert client.get('/api/artifacts/'+str(report['artifacts'][0]['id'])).status_code==200


def test_device_exclusion_and_fencing(lab):
    app,client,settings=lab;data=seeded(lab)
    first=enqueue(client,data);second=enqueue(client,data)
    payload=claim(client,data)
    assert payload['run']['id']==first['id']
    assert claim(client,data) is None
    wrong={**data['worker'],'X-Lease-Token':'invalid'}
    assert client.post(f'/api/worker/runs/{first["id"]}/heartbeat',headers=wrong).status_code==409
    perform(client,data,payload)
    next_claim=claim(client,data)
    assert next_claim['run']['id']==second['id']
    assert next_claim['lease_token'] != payload['lease_token']


def test_concurrent_claim_one_winner(lab):
    app,client,settings=lab;data=seeded(lab)
    enqueue(client,data);enqueue(client,data)
    def acquire(_):
        with app.state.factory.begin() as db:
            return claim_service(db,'test-worker',settings)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(acquire,range(2)))
    assert sum(r is not None for r in results)==1


def test_expired_worker_preserves_evidence_and_quarantines(lab):
    app,client,_=lab;data=seeded(lab);run=enqueue(client,data);payload=claim(client,data)
    h={**data['worker'],'X-Lease-Token':payload['lease_token']}
    client.post(f'/api/worker/runs/{run["id"]}/events',headers=h,json={'sequence':1,'case_key':'setup','action':{'action':'launch'}})
    with app.state.factory.begin() as db:
        device=db.get(Device,data['device_id']);device.lease_until=time.time()-1
    enqueue(client,data)
    assert claim(client,data) is None
    report=client.get(f'/api/runs/{run["id"]}').json()
    assert report['run']['status']=='interrupted'
    assert len(report['events'])==1
    assert client.get('/api/devices').json()[0]['quarantined'] is True
    assert client.post(f'/api/worker/runs/{run["id"]}/heartbeat',headers=h).status_code==409
    client.post(f'/api/devices/{data["device_id"]}/recover')
    assert claim(client,data) is not None


def test_cancel_and_missing_results(lab):
    _,client,_=lab;data=seeded(lab);run=enqueue(client,data);payload=claim(client,data)
    h={**data['worker'],'X-Lease-Token':payload['lease_token']}
    assert client.post(f'/api/worker/runs/{run["id"]}/finish',headers=h,json={'status':'completed'}).status_code==422
    client.post(f'/api/runs/{run["id"]}/cancel')
    assert client.post(f'/api/worker/runs/{run["id"]}/heartbeat',headers=h).json()['cancel']
    assert client.post(f'/api/worker/runs/{run["id"]}/finish',headers=h,json={'status':'cancelled'}).json()['status']=='cancelled'
    other=enqueue(client,data)
    client.post(f'/api/runs/{other["id"]}/cancel')
    assert claim(client,data) is None


def test_immutable_snapshot_credentials_and_redaction(lab):
    app,client,_=lab;data=seeded(lab)
    credential=client.post(f'/api/projects/{data["project_id"]}/credentials',json={'name':'test','values':{'password':'ULTRA-SECRET-987'}}).json()
    case=next(c for c in data['cases'] if c['title']=='首页正常显示')
    run=enqueue(client,data,[case['id']],credential_id=credential['id'])
    modified={**case['spec'],'title':'Changed title','requirement_id':case['requirement_id']}
    client.put(f'/api/cases/{case["id"]}',json={**modified,'expected_revision':case['revision']})
    frozen=client.get(f'/api/runs/{run["id"]}').json()['run']
    assert frozen['snapshot']['cases'][0]['title']=='首页正常显示'
    assert 'ULTRA-SECRET-987' not in str(frozen)
    with app.state.factory() as db:
        assert 'ULTRA-SECRET-987' not in db.get(Credential,credential['id']).encrypted
    payload=claim(client,data)
    assert payload['bindings']['password']=='ULTRA-SECRET-987'
    h={**data['worker'],'X-Lease-Token':payload['lease_token']}
    response=client.post(f'/api/worker/runs/{run["id"]}/events',headers=h,json={'sequence':1,'case_key':str(case['id']),
        'action':{'action':'input','value':'ULTRA-SECRET-987'},'message':'password=ULTRA-SECRET-987'})
    assert 'ULTRA-SECRET-987' not in response.text
    xml='<hierarchy><node password="true" text="ULTRA-SECRET-987" bounds="[0,0][10,10]"/></hierarchy>'
    clean,png=mask_evidence(xml,Image.new('RGB',(20,20),'white'),['ULTRA-SECRET-987'])
    assert 'ULTRA-SECRET-987' not in clean
    assert Image.open(io.BytesIO(png)).getpixel((5,5)) != (255,255,255)


def test_project_roles_protect_reports_and_artifacts(lab):
    _,client,_=lab;data=seeded(lab);run=enqueue(client,data);report=perform(client,data,claim(client,data))
    token=client.post('/api/users',json={'name':'reader'}).json()
    h={'Authorization':'Bearer '+token['access_token']}
    assert client.get(f'/api/runs/{run["id"]}',headers=h).status_code==403
    assert client.get(f'/api/artifacts/{report["artifacts"][0]["id"]}',headers=h).status_code==403
    client.put(f'/api/projects/{data["project_id"]}/members',json={'user_id':token['id'],'role':'viewer'})
    assert client.get(f'/api/runs/{run["id"]}',headers=h).status_code==200
    assert client.post(f'/api/runs/{run["id"]}/cancel',headers=h).status_code==403
    assert client.post('/api/users',headers=h,json={'name':'bad'}).status_code==403


def test_cookie_csrf_and_login_origin(lab):
    _,client,settings=lab
    assert client.post('/api/login',headers={'Origin':'https://evil.example'},json={'token':settings.admin_token}).status_code==403
    login=client.post('/api/login',json={'token':settings.admin_token}).json()
    del client.headers['Authorization']
    assert client.get('/api/me').status_code==200
    assert client.post('/api/projects',json={'name':'blocked'}).status_code==403
    assert client.post('/api/projects',headers={'X-CSRF-Token':login['csrf']},json={'name':'okay'}).status_code==201
    assert client.cookies.get('aql_csrf') == login['csrf']
    assert client.post('/api/logout',headers={'X-CSRF-Token':client.cookies.get('aql_csrf')}).status_code==200
    assert client.cookies.get('aql_csrf') is None
    assert client.get('/api/me').status_code==401


def test_validation_cross_project_and_bad_apk(lab):
    _,client,_=lab;data=seeded(lab)
    new=client.post('/api/projects',json={'name':'Another project'}).json()
    response=client.post(f'/api/projects/{new["id"]}/runs',json={'version_id':data['versions'][0]['id'],'device_ids':[data['device_id']], 'case_ids':[data['cases'][0]['id']]})
    assert response.status_code==422
    assert client.post(f'/api/projects/{data["project_id"]}/versions',files={'file':('bad.apk',b'not a zip')}).status_code==422
    with pytest.raises(ValueError):
        CaseInput(requirement_id=1,title='No oracle',steps=[{'action':'click','selector':{'text':'go'}}])


def test_runtime_detection_exact_app_and_normalized_fingerprint():
    a='FATAL EXCEPTION: main\nProcess: org.example.app, PID: 3\njava.lang.IllegalStateException: text\n at org.example.app.Main.go(Main.java:42)'
    assert detect_runtime(a,'org.example.app')['kind']=='crash'
    assert detect_runtime(a,'org.example') is None
    assert detect_runtime(a.replace('org.example.app,','org.example.app.extra,'),'org.example.app') is None
    assert detect_runtime(a,'org.example.app')['rule']==detect_runtime(a.replace(':42)',':75)'),'org.example.app')['rule']
    assert detect_runtime('page timeout','org.example.app') is None
    assert detect_runtime('ActivityManager: ANR in org.example.app\n','org.example.app')['kind']=='anr'


@pytest.mark.parametrize('algorithm',['random','dfs','bfs'])
def test_exploration_and_replay(lab,algorithm):
    _,client,_=lab;data=seeded(lab)
    enqueue(client,data,[],algorithm=algorithm,explore_steps=15)
    report=perform(client,data,claim(client,data))
    assert report['summary']['explored_states']>0
    assert report['summary']['selected_requirements']==0
    assert report['results'][0]['case_key']=='explore'
    assert report['summary']['unfinished']==0
    overview=client.get(f'/api/projects/{data["project_id"]}/overview').json()
    if overview['bugs']:
        client.post(f'/api/bugs/{overview["bugs"][0]["id"]}/replay',json={})
        repeated=perform(client,data,claim(client,data))
        assert repeated['run']['replay_outcome']=='reproduced'


def test_input_events_and_results_are_idempotent(lab):
    _,client,_=lab;data=seeded(lab);run=enqueue(client,data);payload=claim(client,data)
    h={**data['worker'],'X-Lease-Token':payload['lease_token']}
    event={'sequence':1,'case_key':str(data['cases'][0]['id']),'action':{'action':'launch'}}
    for _ in range(2):client.post(f'/api/worker/runs/{run["id"]}/events',headers=h,json=event)
    result={'case_key':event['case_key'],'status':'product_error','actual':'=HYPERLINK("bad")','expected':'<script>x</script>','rule':'test-rule'}
    for _ in range(2):client.post(f'/api/worker/runs/{run["id"]}/results',headers=h,json=result)
    report=client.get(f'/api/runs/{run["id"]}').json()
    assert len(report['events'])==len(report['results'])==1
    csv=client.get(f'/api/runs/{run["id"]}/report.csv').text
    assert "'=HYPERLINK" in csv
    html=client.get(f'/api/runs/{run["id"]}/report.html').text
    assert '<script>x</script>' not in html
    assert '&lt;script&gt;' in html


def test_setup_failure_is_not_a_product_bug(lab):
    _,client,_=lab;data=seeded(lab);enqueue(client,data)
    class BrokenDevice(DemoDevice):
        def prepare(self,*args):raise DeviceFailure('install environment error')
    report=perform(client,data,claim(client,data),BrokenDevice('test'))
    assert report['results'][0]['status']=='execution_error'
    assert report['summary']['pass_rate']==0
    assert all(r['status']=='blocked' for r in report['results'][1:])
    assert client.get(f'/api/projects/{data["project_id"]}/overview').json()['bugs']==[]


def test_explicit_stop_and_forbidden_actions(lab):
    _,client,_=lab;data=seeded(lab)
    case=next(c for c in data['cases'] if c['title']=='保存便签后显示成功提示')
    enqueue(client,data,[case['id']],forbidden_texts=['add'])
    report=perform(client,data,claim(client,data))
    assert report['results'][0]['status']=='blocked'


def test_selectors_scope_and_seed():
    xml=DemoDevice('test').xml()
    assert candidates(xml,'another.app',[])==[]
    assert len(candidates(xml,PACKAGE,['Details']))==1
    actions=candidates(xml,PACKAGE,[])
    a,b=GraphExplorer(42,'random'),GraphExplorer(42,'random')
    assert [a.choose('s',actions) for _ in range(20)]==[b.choose('s',actions) for _ in range(20)]
    assert state_hash(xml)==state_hash(xml)


def test_missing_bindings_rejected(lab):
    _,client,_=lab;data=seeded(lab)
    case=data['cases'][0]
    body={**case['spec'],'title':'Credential case','requirement_id':case['requirement_id'],
          'steps':[{'action':'input','selector':{'text':'field'},'value':'${password}'},{'action':'assert_exists','selector':{'text':'okay'}}]}
    changed=client.put(f'/api/cases/{case["id"]}',json={**body,'expected_revision':case['revision']})
    assert changed.status_code==200,changed.text
    response=client.post(f'/api/projects/{data["project_id"]}/runs',json={'version_id':data['versions'][0]['id'],'device_ids':[data['device_id']],'case_ids':[case['id']]})
    assert response.status_code==422


def test_application_shell_and_docs(lab):
    _,client,_=lab
    assert 'QUALITY LAB' in client.get('/').text
    assert client.get('/static/app.js').status_code==200
    assert client.get('/openapi.json').status_code==200
    assert len(client.get('/api/requirement-templates').json())==7


def test_missing_evidence_does_not_silently_pass(lab):
    _,client,_=lab;data=seeded(lab)
    case=next(c for c in data['cases'] if c['title']=='首页正常显示')
    enqueue(client,data,[case['id']])
    class LoglessDevice(DemoDevice):
        def logs(self):raise DeviceFailure('log access lost')
    report=perform(client,data,claim(client,data),LoglessDevice('test'))
    assert report['summary']['pass_rate']==0
    assert report['results'][0]['status']=='execution_error'
    assert any('evidence unavailable' in e['message'] for e in report['events'])


def test_crash_is_detected_even_if_screenshot_fails(lab):
    _,client,_=lab;data=seeded(lab)
    case=next(c for c in data['cases'] if c['title']=='详情页保持运行')
    enqueue(client,data,[case['id']])
    class CrashedScreen(DemoDevice):
        def screenshot(self):
            if self.crashed:raise DeviceFailure('UI unavailable after crash')
            return super().screenshot()
    report=perform(client,data,claim(client,data),CrashedScreen('test'))
    assert report['results'][0]['status']=='product_error'
    assert report['results'][0]['rule'].startswith('java.lang.IllegalStateException')


def test_run_snapshot_hides_input_but_worker_can_execute(lab):
    _,client,_=lab;data=seeded(lab)
    case=next(c for c in data['cases'] if c['title']=='保存便签后显示成功提示')
    run=enqueue(client,data,[case['id']])
    assert run['snapshot']['cases'][0]['spec']['steps'][1]['value']=='[REDACTED]'
    leased=claim(client,data)
    assert leased['run']['snapshot']['cases'][0]['spec']['steps'][1]['value']=='Test note'


def test_device_registration_cannot_take_over_another_worker(lab):
    _,client,_=lab;data=seeded(lab)
    response=client.post('/api/worker/register',headers=data['worker'],json={'worker_id':'other-worker','devices':[
        {'serial':'test-device','model':'other','android':'14','kind':'demo'}]})
    assert response.status_code==409


def test_task_stop_is_checked_before_device_mutation(lab):
    _,client,_=lab;data=seeded(lab);enqueue(client,data)
    leased=claim(client,data)
    class NeverDevice:
        def prepare(self,*args):raise AssertionError('device should not be touched')
    def stop():raise StopRun('operator cancelled')
    with pytest.raises(StopRun):
        execute(leased['run']['snapshot'],NeverDevice(),None,check=stop)


def test_android_log_window_filters_old_lines(monkeypatch):
    from platform_app.device import AndroidDevice
    device=AndroidDevice.__new__(AndroidDevice)
    device.serial='test';device.start_epoch=200;device.baseline={'200.100 1 2 E already observed'}
    monkeypatch.setattr('platform_app.device.adb',lambda *a:'199.123 1 2 E stale\n200.100 1 2 E already observed\n201.001 1 2 E new')
    assert device.logs()=='201.001 1 2 E new'
