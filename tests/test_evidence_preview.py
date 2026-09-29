import hashlib

import pytest
from platform_app.models import Artifact
from conftest import seeded, enqueue


def evidence(lab, kind='hierarchy', body=b'<hierarchy/>'):
    app, client, settings = lab
    data = seeded(lab)
    run = enqueue(client, data)
    path = settings.storage / 'preview-test'
    path.write_bytes(body)
    with app.state.factory.begin() as db:
        row = Artifact(run_id=run['id'], sequence=1, kind=kind, path=str(path),
                       size=len(body), sha256=hashlib.sha256(body).hexdigest())
        db.add(row)
        db.flush()
        return data, row.id, path


@pytest.mark.parametrize('kind', ['hierarchy', 'log'])
def test_preview_text_metadata_and_access(lab, kind):
    _, client, _ = lab
    data, artifact_id, _ = evidence(lab, kind, '<node text="= 5"/>'.encode())
    url = f'/api/artifacts/{artifact_id}/preview'
    response = client.get(url)
    assert response.status_code == 200
    assert response.json()['text'] == '<node text="= 5"/>'
    assert response.json()['truncated'] is False
    assert response.json()['sequence'] == 1
    user = client.post('/api/users', json={'name': 'preview-reader'}).json()
    headers = {'Authorization': 'Bearer ' + user['access_token']}
    assert client.get(url, headers=headers).status_code == 403
    client.put(f'/api/projects/{data["project_id"]}/members', json={'user_id': user['id'], 'role': 'viewer'})
    assert client.get(url, headers=headers).status_code == 200


def test_preview_is_bounded_and_raw_evidence_unchanged(lab):
    _, client, _ = lab
    body = b'x' * 65536 + b'end'
    _, artifact_id, _ = evidence(lab, 'log', body)
    result = client.get(f'/api/artifacts/{artifact_id}/preview').json()
    assert result['truncated'] is True
    assert len(result['text']) == 65536
    assert result['size'] == len(body)
    assert client.get(f'/api/artifacts/{artifact_id}').content == body


def test_missing_evidence_is_404_without_local_path(lab):
    _, client, _ = lab
    _, artifact_id, path = evidence(lab)
    path.unlink()
    for suffix in ['', '/preview']:
        response = client.get(f'/api/artifacts/{artifact_id}{suffix}')
        assert response.status_code == 404
        assert str(path) not in response.text


def test_binary_evidence_rejects_text_preview(lab):
    _, client, _ = lab
    _, artifact_id, _ = evidence(lab, 'screenshot', b'\x89PNG')
    assert client.get(f'/api/artifacts/{artifact_id}/preview').status_code == 422
