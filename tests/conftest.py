from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.config import Settings


@pytest.fixture
def lab(tmp_path):
    settings = Settings(database_url='sqlite:///'+(tmp_path/'test.sqlite').as_posix(), storage=tmp_path/'storage',
                        demo=True, admin_token='admin-test-token-123456789012345', worker_token='worker-test-token-123456789012345')
    app = create_app(settings)
    with TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer '+settings.admin_token
        yield app,client,settings


def seeded(lab):
    app,client,settings = lab
    project = client.post('/api/demo/seed').json()['project_id']
    worker = {'Authorization':'Bearer '+settings.worker_token}
    response = client.post('/api/worker/register',headers=worker,json={'worker_id':'test-worker','devices':[
        {'serial':'test-device','model':'Simulated device','android':'14','kind':'demo'}]})
    assert response.status_code == 200, response.text
    data=client.get(f'/api/projects/{project}/overview').json()
    data['project_id']=project
    data['device_id']=client.get('/api/devices').json()[0]['id']
    data['worker']=worker
    return data


def enqueue(client,data,case_ids=None,version=None,**extra):
    version = version or next(v for v in data['versions'] if v['version_name']=='1.0-buggy')['id']
    response=client.post(f'/api/projects/{data["project_id"]}/runs',json={
        'version_id':version,'device_ids':[data['device_id']],
        'case_ids':case_ids if case_ids is not None else [c['id'] for c in data['cases']],**extra})
    assert response.status_code==201,response.text
    return response.json()[0]


def claim(client,data):
    response=client.post('/api/worker/claim',headers=data['worker'],json={'worker_id':'test-worker'})
    assert response.status_code==200,response.text
    return response.json()
