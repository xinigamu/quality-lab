import pytest
from pydantic import ValidationError
from platform_app.device import AndroidDevice, Blocked
from platform_app.schemas import RunInput, BatchExecution


@pytest.mark.parametrize('schema', [RunInput, BatchExecution])
def test_installed_mode_rejects_data_reset(schema):
    with pytest.raises(ValidationError, match='forbids clearing'):
        schema(version_id=1, device_ids=[1], explore_steps=1,
               installation_mode='installed', reset_app=True)


@pytest.mark.parametrize('fingerprint,paths', [
    ('a' * 64, 'package:/data/app/test/base.apk'),
    ('b' * 64, 'package:/data/app/test/base.apk'),
    ('a' * 64, 'package:/data/app/test/base.apk\npackage:/data/app/test/split.apk'),
    ('a' * 64, ''),
])
def test_existing_app_validates_fingerprint_without_install_or_clear(monkeypatch, fingerprint, paths):
    import platform_app.device as module
    calls = []
    device = object.__new__(AndroidDevice)
    device.serial, device.package = 'fixture', 'com.example.fixture'
    device.check_ready = lambda: calls.append('ready')
    device.begin_observation = lambda: calls.append('observe')
    device.restart = lambda: calls.append('restart')
    def fake(serial, *args, **kwargs):
        calls.append(args)
        if args[:3] == ('shell', 'pm', 'path'):
            return paths
        if args[:2] == ('shell', 'sha256sum'):
            return fingerprint + '  /data/app/test/base.apk'
        pytest.fail('Unexpected device mutation: ' + str(args))
    monkeypatch.setattr(module, 'adb', fake)
    okay = fingerprint == 'a' * 64 and paths.count('package:') == 1
    if okay:
        device.prepare_existing({'sha256': 'a' * 64})
        assert calls[-2:] == ['observe', 'restart']
    else:
        with pytest.raises(Blocked):
            device.prepare_existing({'sha256': 'a' * 64})
        assert 'restart' not in calls and 'observe' not in calls


def test_legacy_config_keeps_install_default():
    assert RunInput(version_id=1, device_ids=[1], explore_steps=1).installation_mode == 'apk'


def test_engine_existing_mode_uses_no_install(lab):
    from conftest import seeded, enqueue, claim
    from test_platform import perform
    from platform_app.demo import DemoDevice, PACKAGE
    _, client, _ = lab
    data = seeded(lab)
    enqueue(client, data)
    payload = claim(client, data)
    payload['run']['snapshot']['config']['installation_mode'] = 'installed'
    class Existing(DemoDevice):
        def prepare(self, *args):
            pytest.fail('Existing-app execution attempted installation')
        def prepare_existing(self, version):
            DemoDevice.prepare(self, None, False)
    report = perform(client, data, payload, Existing('test-device', PACKAGE, '1.0-buggy'))
    assert report['events'][0]['action']['action'] == 'verify_launch'
    assert report['summary']['counts']['passed'] == 1


def test_worker_existing_mode_skips_apk_download(monkeypatch, tmp_path):
    import platform_app.worker as worker
    posts, paths = [], []
    class Sink:
        def __init__(self, *args):
            pass
        def post(self, endpoint, **kwargs):
            posts.append((endpoint, kwargs))
    class NoNetwork:
        def stream(self, *args, **kwargs):
            pytest.fail('Existing mode requested APK download')
    monkeypatch.setattr(worker, 'HttpSink', Sink)
    monkeypatch.setattr(worker, 'AndroidDevice', lambda *args: object())
    monkeypatch.setattr(worker, 'execute', lambda snapshot, device, sink, bindings, check, path: paths.append(path))
    worker.run_claim(NoNetwork(), {'lease_token':'fixture','bindings':{},'run':{'id':1,'snapshot':{
        'version':{'package':'example.app','version_name':'1','sha256':'a'*64},
        'device':{'serial':'fixture','kind':'adb'},'config':{'installation_mode':'installed'}}}}, tmp_path)
    assert paths == [None]
    assert posts[-1][1]['json']['status'] == 'completed'
