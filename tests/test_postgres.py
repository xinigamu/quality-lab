"""Runs against an isolated schema when TEST_POSTGRES_URL is configured (CI provides it)."""
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from fastapi.testclient import TestClient
from platform_app.config import Settings
from platform_app.api import create_app
from platform_app.services import claim as acquire
from conftest import seeded,enqueue
from test_platform import perform


@pytest.mark.skipif(not os.getenv('TEST_POSTGRES_URL'),reason='PostgreSQL integration requires TEST_POSTGRES_URL')
def test_postgres_concurrent_queue_and_full_evidence(tmp_path):
    url=make_url(os.environ['TEST_POSTGRES_URL'])
    schema='aql_test_'+uuid.uuid4().hex
    control=create_engine(url)
    with control.begin() as db:
        db.execute(text(f'CREATE SCHEMA {schema}'))
    scoped=url.update_query_dict({'options':'-csearch_path='+schema})
    settings=Settings(database_url=scoped.render_as_string(hide_password=False),storage=tmp_path/'storage',demo=True,
        admin_token='postgres-admin-token-1234567890',worker_token='postgres-worker-token-1234567890')
    try:
        app=create_app(settings)
        with TestClient(app) as client:
            client.headers['Authorization']='Bearer '+settings.admin_token
            data=seeded((app,client,settings))
            first=enqueue(client,data);second=enqueue(client,data)
            def claim(_):
                with app.state.factory.begin() as db:
                    return acquire(db,'test-worker',settings)
            with ThreadPoolExecutor(max_workers=4) as executor:
                claims=list(executor.map(claim,range(4)))
            winners=[value for value in claims if value]
            assert len(winners)==1
            assert winners[0]['run']['id']==first['id']
            report=perform(client,data,winners[0])
            assert report['summary']['counts']['product_error']==2
            next_run=claim(0)
            assert next_run['run']['id']==second['id']
            perform(client,data,next_run)
            from test_batches import test_batch_compare_retry_reports_and_reopening as verify_batches
            verify_batches((app,client,settings))
    finally:
        with control.begin() as db:
            db.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        control.dispose()
