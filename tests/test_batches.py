import copy
import sqlite3
import pytest
from sqlalchemy import create_engine, inspect, select
from fastapi.testclient import TestClient
from platform_app.models import Run, Bug
from platform_app.schemas import Step
from platform_app.batches import compare
from platform_app.migrate import ensure_database, upgrade_database
from platform_app.config import Settings
from platform_app.api import create_app
from migrations.legacy_schema import Base as LegacyBase
from conftest import seeded, claim
from test_platform import perform


def suite(client,data):
    r=client.post(f'/api/projects/{data["project_id"]}/suites',json={'name':'核心业务','case_ids':[c['id'] for c in reversed(data['cases'])]})
    assert r.status_code==201,r.text
    return r.json()


def batch(client,data,s,version='1.0-buggy',**extra):
    r=client.post(f'/api/projects/{data["project_id"]}/run-batches',json={'name':version,'suite_id':s['id'],'execution':{
        'version_id':next(v['id'] for v in data['versions'] if v['version_name']==version),'device_ids':[data['device_id']],**extra}})
    assert r.status_code==201,r.text
    return r.json()


def test_suite_revision_archive_copy_and_scope(lab):
    _,c,_=lab;d=seeded(lab);s=suite(c,d)
    payload={k:s[k] for k in ('name','description','case_ids')}
    updated=c.put(f'/api/suites/{s["id"]}',json={**payload,'archived':True,'expected_revision':1})
    assert updated.status_code==200
    assert c.put(f'/api/suites/{s["id"]}',json={**payload,'expected_revision':1}).status_code==409
    assert c.post(f'/api/projects/{d["project_id"]}/run-batches',json={'name':'bad','suite_id':s['id'],'execution':{'version_id':d['versions'][0]['id'],'device_ids':[d['device_id']]}}).status_code==422
    copied=c.post(f'/api/suites/{s["id"]}/copy').json()
    assert copied['case_ids']==s['case_ids'] and not copied['archived'] and copied['revision']==1
    other=c.post('/api/projects',json={'name':'other'}).json()
    assert c.post(f'/api/projects/{other["id"]}/suites',json=payload).status_code==422
    assert c.post(f'/api/projects/{d["project_id"]}/suites',json={**payload,'case_ids':[s['case_ids'][0]]*2}).status_code==422


def test_case_and_requirement_conflict(lab):
    _,c,_=lab;d=seeded(lab);case=d['cases'][0];req=d['requirements'][0]
    body={**case['spec'],'title':case['title'],'requirement_id':case['requirement_id'],'expected_revision':case['revision']}
    assert c.put(f'/api/cases/{case["id"]}',json=body).json()['revision']==2
    assert c.put(f'/api/cases/{case["id"]}',json=body).status_code==409
    body={k:req[k] for k in ('code','title','module','purpose','expected','priority')};body['expected_revision']=req['revision']
    assert c.put(f'/api/requirements/{req["id"]}',json=body).json()['revision']==2
    assert c.put(f'/api/requirements/{req["id"]}',json=body).status_code==409


def test_batch_freezes_order_and_case_edits(lab):
    app,c,_=lab;d=seeded(lab);s=suite(c,d);b=batch(c,d,s)
    snap=b['runs'][0]['run']['snapshot'];assert [x['id'] for x in snap['cases']]==s['case_ids']
    case=d['cases'][0]
    change={**case['spec'],'title':'new title','requirement_id':case['requirement_id'],'expected_revision':case['revision']}
    assert c.put(f'/api/cases/{case["id"]}',json=change).status_code==200
    reread=c.get(f'/api/run-batches/{b["batch"]["id"]}').json()
    assert reread['runs'][0]['run']['snapshot']==snap
    assert c.post(f'/api/run-batches/{b["batch"]["id"]}/retry',json={}).status_code==409


def test_batch_compare_retry_reports_and_reopening(lab):
    app,c,_=lab;d=seeded(lab);s=suite(c,d);a=batch(c,d,s)
    perform(c,d,claim(c,d))
    old=c.get(f'/api/run-batches/{a["batch"]["id"]}').json()
    assert old['summary']['terminal'] and not old['summary']['all_passed']
    for bug_id in old['bug_ids']:
        assert c.patch(f'/api/bugs/{bug_id}',json={'status':'fixed'}).status_code==200
    retry=c.post(f'/api/run-batches/{a["batch"]["id"]}/retry',json={})
    assert retry.status_code==201,retry.text
    new=retry.json();assert new['batch']['source_batch_id']==a['batch']['id']
    assert new['runs'][0]['summary']['total']==4
    assert new['runs'][0]['run']['source_run_id']==a['runs'][0]['run']['id']
    perform(c,d,claim(c,d))
    for bug_id in old['bug_ids']:
        assert c.get(f'/api/bugs/{bug_id}').json()['bug']['status']=='open'
    audits=c.get(f'/api/projects/{d["project_id"]}/audit').json()
    assert any(a['action']=='bug.reopened' for a in audits)
    fixed=batch(c,d,s,'2.0-fixed');perform(c,d,claim(c,d))
    result=c.get(f'/api/run-batches/{a["batch"]["id"]}/compare/{fixed["batch"]["id"]}').json()
    assert result['counts']=={'passed':1,'recovered':2,'inconclusive':2}
    for ext in ('html','csv'):
        r=c.get(f'/api/run-batches/{a["batch"]["id"]}/report.{ext}');assert r.status_code==200
    assert c.post(f'/api/run-batches/{a["batch"]["id"]}/retry',json={'selections':[{'run_id':999,'case_keys':['1']}]}).status_code==422
    assert c.post(f'/api/run-batches/{a["batch"]["id"]}/retry',json={'selections':[]}).status_code==422


def test_retry_preserves_original_snapshot_and_selection(lab):
    _,c,_=lab;d=seeded(lab);s=suite(c,d);a=batch(c,d,s);perform(c,d,claim(c,d))
    run=a['runs'][0]['run'];detail=c.get(f'/api/runs/{run["id"]}').json()
    key=next(r['case_key'] for r in detail['results'] if r['status']=='product_error')
    case=next(ca for ca in d['cases'] if str(ca['id'])==key)
    c.put(f'/api/cases/{case["id"]}',json={**case['spec'],'title':'later change','requirement_id':case['requirement_id'],'expected_revision':1})
    retry=c.post(f'/api/run-batches/{a["batch"]["id"]}/retry',json={'selections':[{'run_id':run['id'],'case_keys':[key]}]}).json()
    assert retry['runs'][0]['run']['snapshot']['cases']==[next(ca for ca in run['snapshot']['cases'] if str(ca['id'])==key)]


def test_compare_changed_conditions_and_devices(lab):
    _,c,_=lab;d=seeded(lab);s=suite(c,d);a=batch(c,d,s);perform(c,d,claim(c,d));a=c.get(f'/api/run-batches/{a["batch"]["id"]}').json()
    b=copy.deepcopy(a);b['runs'][0]['run']['snapshot']['config']['environment']='different'
    assert set(compare(a,b)['counts'])=={'conditions_changed'}
    b=copy.deepcopy(a);b['runs'][0]['run']['snapshot']['cases'][0]['revision']+=1
    assert compare(a,b)['counts']['conditions_changed']==1
    b=copy.deepcopy(a);b['runs'][0]['run']['snapshot']['device']['serial']='new-device'
    assert compare(a,b)['counts']=={'missing':5,'added':5}


def test_batch_access_and_viewer(lab):
    _,c,_=lab;d=seeded(lab);s=suite(c,d);b=batch(c,d,s)
    outsider=c.post('/api/users',json={'name':'outside'}).json()
    headers={'Authorization':'Bearer '+outsider['access_token']}
    assert c.get(f'/api/run-batches/{b["batch"]["id"]}',headers=headers).status_code==403
    assert c.get(f'/api/run-batches/{b["batch"]["id"]}/report.csv',headers=headers).status_code==403
    c.put(f'/api/projects/{d["project_id"]}/members',json={'user_id':outsider['id'],'role':'viewer'})
    assert c.get(f'/api/run-batches/{b["batch"]["id"]}',headers=headers).status_code==200
    assert c.post(f'/api/suites/{s["id"]}/copy',headers=headers).status_code==403


def test_legacy_migration_and_fail_closed(tmp_path):
    path=tmp_path/'legacy.sqlite';e=create_engine('sqlite:///'+str(path));LegacyBase.metadata.create_all(e)
    with e.begin() as db:
        db.exec_driver_sql("INSERT INTO projects(id,name,description,created_at) VALUES (1,'retained','evidence',0)")
    with pytest.raises(RuntimeError):ensure_database(e)
    upgrade_database(e,adopt=True);ensure_database(e)
    with e.connect() as db:
        assert db.exec_driver_sql('SELECT name FROM projects').scalar()=='retained'
        assert db.exec_driver_sql('SELECT version_num FROM alembic_version').scalar()=='0002'
    assert 'batch_id' in {c['name'] for c in inspect(e).get_columns('runs')}
    upgrade_database(e,adopt=True)
    e.dispose()
    bad=create_engine('sqlite:///'+str(tmp_path/'bad.sqlite'))
    with bad.begin() as db:db.exec_driver_sql('CREATE TABLE unrelated(id INT)')
    with pytest.raises(RuntimeError):upgrade_database(bad,adopt=True)
    assert inspect(bad).get_table_names()==['unrelated']
    bad.dispose()


def test_local_mode_has_no_automatic_demo(tmp_path):
    settings=Settings(database_url='sqlite:///'+str(tmp_path/'local.sqlite'),storage=tmp_path/'storage',local=True,demo=False,admin_token='a'*32,worker_token='w'*32)
    app=create_app(settings)
    with TestClient(app) as c:
        c.headers['Authorization']='Bearer '+settings.admin_token
        assert c.get('/api/projects').json()==[]
        assert c.post('/api/demo/seed').status_code in (403,404)
        assert c.get('/api/devices').json()==[]

def test_explicit_android_launcher(monkeypatch):
    from platform_app.device import AndroidDevice, Blocked
    import platform_app.device as module
    calls=[]
    def fake(serial,*args,**kwargs):
        calls.append(args)
        return 'org.example.fixture/.MainActivity' if 'resolve-activity' in args else 'Status: ok'
    monkeypatch.setattr(module,'adb',fake)
    device=object.__new__(AndroidDevice);device.serial='fixture';device.package='org.example.fixture'
    device.restart()
    assert calls[0]==('shell','am','force-stop','org.example.fixture')
    assert calls[-1]==('shell','am','start','-W','-n','org.example.fixture/.MainActivity')
    monkeypatch.setattr(module,'adb',lambda *a,**k:'com.other/.MainActivity')
    with pytest.raises(Blocked):device.launch()

def test_android16_focus_uses_window_not_background_tasks(monkeypatch):
    import platform_app.device as module
    calls=[]
    def fake(serial,*args,**kwargs):
        calls.append(args)
        return 'mCurrentFocus=Window{93818d7 u0 org.example.fixture/.MainActivity}'
    monkeypatch.setattr(module,'adb',fake)
    device=object.__new__(module.AndroidDevice);device.serial='fixture'
    assert device.current_package()=='org.example.fixture'
    assert calls==[('shell','dumpsys','window','displays')]
    monkeypatch.setattr(module,'adb',lambda *a,**k:'ACTIVITY com.background/.Main pid=1')
    assert device.current_package()==''
    monkeypatch.setattr(module,'adb',lambda *a,**k:'mCurrentFocus=Window{abc u0 one.app/.A}\nmCurrentFocus=Window{def u0 two.app/.B}')
    assert device.current_package()==''
