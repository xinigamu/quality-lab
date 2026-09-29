"""Populate explicit demo fixtures and enqueue one initial run against a registered worker."""
import os
import time
import httpx


def main():
    with httpx.Client(base_url='http://127.0.0.1:8000',headers={'Authorization':'Bearer '+os.environ['ADMIN_TOKEN']},trust_env=False,timeout=15) as client:
        response=client.post('/api/demo/seed');response.raise_for_status()
        project=response.json()['project_id']
        data=client.get(f'/api/projects/{project}/overview').json()
        if data['runs']:
            print(f'Demo project #{project} already contains runs.')
            return
        for _ in range(20):
            devices=client.get('/api/devices').json()
            device=next((d for d in devices if d['kind']=='demo' and d['online']),None)
            if device:break
            time.sleep(1)
        else:
            raise RuntimeError('Demo worker did not register a device')
        version=next(v for v in data['versions'] if v['version_name']=='1.0-buggy')
        response=client.post(f'/api/projects/{project}/runs',json={'version_id':version['id'],'device_ids':[device['id']],
            'case_ids':[c['id'] for c in data['cases']],'explore_steps':12,'algorithm':'dfs'})
        response.raise_for_status()
        print(f'Demo project #{project}; initial run #{response.json()[0]["id"]} queued.')


if __name__=='__main__':main()
