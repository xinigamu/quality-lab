"""Replay old-schema data through migration, preserving evidence and encrypted bindings."""
import os
import uuid
from dataclasses import replace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from migrations.legacy_schema import Base as LegacyBase
from platform_app.api import create_app
from platform_app.migrate import upgrade_database
from platform_app.models import Credential
from platform_app.security import decrypt
from conftest import seeded, enqueue, claim
from test_platform import perform


@pytest.mark.parametrize('backend', ['sqlite', 'postgres'])
def test_legacy_reports_and_credentials_survive(lab, tmp_path, backend):
    if backend == 'postgres' and not os.getenv('TEST_POSTGRES_URL'):
        pytest.skip('PostgreSQL migration requires TEST_POSTGRES_URL')
    app, client, settings = lab
    data = seeded(lab)
    values = {'username': 'migration-fixture', 'password': 'synthetic-migration-secret'}
    credential = client.post(f'/api/projects/{data["project_id"]}/credentials',
                             json={'name': 'migration', 'values': values}).json()
    run = enqueue(client, data, credential_id=credential['id'])
    original = perform(client, data, claim(client, data))
    control = None
    schema = 'aql_migration_' + uuid.uuid4().hex
    url = 'sqlite:///' + str(tmp_path / 'legacy-copy.sqlite')
    if backend == 'postgres':
        parsed = make_url(os.environ['TEST_POSTGRES_URL'])
        control = create_engine(parsed)
        with control.begin() as db:
            db.execute(text(f'CREATE SCHEMA {schema}'))
        url = parsed.update_query_dict({'options': '-csearch_path=' + schema}).render_as_string(hide_password=False)
    legacy = create_engine(url)
    try:
        LegacyBase.metadata.create_all(legacy)
        with app.state.factory() as source, legacy.begin() as dest:
            for table in LegacyBase.metadata.sorted_tables:
                rows = [dict(row) for row in source.execute(select(table)).mappings()]
                if rows:
                    dest.execute(table.insert(), rows)
        upgrade_database(legacy, adopt=True)
        upgraded = create_app(replace(settings, database_url=url))
        with TestClient(upgraded) as recovered:
            recovered.headers['Authorization'] = 'Bearer ' + settings.admin_token
            detail = recovered.get(f'/api/runs/{run["id"]}').json()
            assert detail == original
            assert detail['run']['batch_id'] is None
            assert recovered.get(f'/api/runs/{run["id"]}/report.html').status_code == 200
            for artifact in detail['artifacts']:
                assert recovered.get(f'/api/artifacts/{artifact["id"]}').status_code == 200
            with upgraded.state.factory() as db:
                encrypted = db.get(Credential, credential['id']).encrypted
                assert decrypt(encrypted, settings) == values
    finally:
        legacy.dispose()
        if control is not None:
            with control.begin() as db:
                db.execute(text(f'DROP SCHEMA {schema} CASCADE'))
            control.dispose()
