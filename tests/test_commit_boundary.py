"""A response must never acknowledge data that is not committed yet."""
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from platform_app.models import Event
from conftest import seeded, enqueue, claim


def test_event_committed_before_http_success(lab):
    app,client,_=lab
    data=seeded(lab);run=enqueue(client,data);payload=claim(client,data)
    visible=[]
    async def observed(scope,receive,send):
        async def watch(message):
            if message['type']=='http.response.start' and message['status']==201:
                with app.state.factory() as db:
                    visible.append(db.scalar(select(func.count()).select_from(Event).where(Event.run_id==run['id'])))
            await send(message)
        await app(scope,receive,watch)
    with TestClient(observed) as network:
        response=network.post(f'/api/worker/runs/{run["id"]}/events',headers={**data['worker'],'X-Lease-Token':payload['lease_token']},json={'sequence':1,'case_key':'setup','action':{'action':'restart'}})
    assert response.status_code==201,response.text
    assert visible==[1], 'HTTP success preceded transaction commit; next artifact request can return 422'
