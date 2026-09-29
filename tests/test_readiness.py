import time
from types import SimpleNamespace
import pytest
from platform_app import device as module
from platform_app.demo import DemoDevice, PACKAGE
from platform_app.device import Blocked
from platform_app.models import Device
from conftest import seeded, enqueue, claim
from test_platform import perform


@pytest.mark.parametrize('policy,expected', [
    ('KeyguardServiceDelegate\n  showing=true\n  secure=true\n', True),
    ('KeyguardServiceDelegate\n  showing=false\n  secure=true\n  KeyguardStateMonitor\n    mIsShowing=false\n', False),
    ('mShowingLockscreen=true', True),
    ('isStatusBarKeyguard=false', False), ('secure=true', None),
])
def test_keyguard_flags(policy, expected):
    assert module.keyguard_showing(policy) is expected


@pytest.mark.parametrize('screen,policy', [(False, ''), (True, 'KeyguardServiceDelegate\n  showing=true\n')])
def test_preflight_stops_before_install_and_clear(monkeypatch, screen, policy):
    calls = []
    def adb(serial, *args, **kwargs):
        calls.append(args)
        return 'device' if args == ('get-state',) else policy
    monkeypatch.setattr(module, 'adb', adb)
    d = module.AndroidDevice.__new__(module.AndroidDevice)
    d.serial = 'test'; d.ui = SimpleNamespace(info={'screenOn': screen})
    with pytest.raises(Blocked):
        d.prepare('test.apk', reset=True)
    assert all('install' not in args and 'clear' not in args for args in calls)


def homepage(data):
    return next(c for c in data['cases'] if c['title'] == '首页正常显示')


def test_locked_setup_classified_blocked_without_lockscreen_capture(lab):
    _, client, _ = lab; data = seeded(lab)
    enqueue(client, data, [homepage(data)['id']])
    class Locked(DemoDevice):
        def prepare(self, *args): raise Blocked('device locked')
        def screenshot(self): raise AssertionError('must not capture lockscreen')
    report = perform(client, data, claim(client, data), Locked('test'))
    assert all(r['status'] == 'blocked' for r in report['results'])
    assert report['summary']['pass_rate'] == 0
    assert report['artifacts'] == []
    assert client.get(f"/api/projects/{data['project_id']}/overview").json()['bugs'] == []


def test_foreign_app_assertion_is_blocked_not_bug_and_ui_is_omitted(lab):
    _, client, _ = lab; data = seeded(lab)
    enqueue(client, data, [homepage(data)['id']])
    class Foreign(DemoDevice):
        def current_package(self): return 'personal.other.app'
        def screenshot(self): raise AssertionError('must not capture unrelated app')
        def perform(self, step): raise AssertionError('must not operate unrelated app')
    report = perform(client, data, claim(client, data), Foreign('test'))
    assert report['results'][0]['status'] == 'blocked'
    assert all(a['kind'] == 'log' for a in report['artifacts'])
    assert client.get(f"/api/projects/{data['project_id']}/overview").json()['bugs'] == []


def test_switch_during_assertion_does_not_pass(lab):
    _, client, _ = lab; data = seeded(lab)
    enqueue(client, data, [homepage(data)['id']])
    class Switching(DemoDevice):
        switched = False
        def current_package(self): return 'launcher' if self.switched else self.package
        def perform(self, step):
            super().perform(step)
            self.switched = True
    report = perform(client, data, claim(client, data), Switching('test'))
    assert report['results'][0]['status'] == 'blocked'


def test_target_crash_takes_precedence_over_foreground_loss(lab):
    _, client, _ = lab; data = seeded(lab)
    case = next(c for c in data['cases'] if c['title'] == '详情页保持运行')
    enqueue(client, data, [case['id']])
    class CrashToLauncher(DemoDevice):
        def current_package(self): return 'launcher' if self.crashed else self.package
    report = perform(client, data, claim(client, data), CrashToLauncher('test'))
    assert report['results'][0]['status'] == 'product_error'
    assert 'IllegalStateException' in report['results'][0]['rule']


@pytest.mark.parametrize('context,expected', [('app', 'blocked'), ('permission_dialog', 'passed')])
def test_permission_dialog_requires_explicit_context(lab, context, expected):
    _, client, _ = lab; data = seeded(lab); case = homepage(data)
    spec = {**case['spec'], 'title': 'permission check', 'requirement_id': case['requirement_id'],
            'steps': [{'action': 'assert_exists', 'selector': {'text': 'Allow'}, 'context': context}]}
    assert client.put(f"/api/cases/{case['id']}", json={**spec,'expected_revision':case['revision']}).status_code == 200
    enqueue(client, data, [case['id']])
    class Permission(DemoDevice):
        def current_package(self): return 'com.android.permissioncontroller'
        def perform(self, step): pass
    report = perform(client, data, claim(client, data), Permission('test'))
    assert report['results'][0]['status'] == expected


def test_device_diagnostics_and_system_status_hide_paths_and_tokens(lab, monkeypatch):
    app, client, settings = lab; data = seeded(lab)
    with app.state.factory.begin() as db:
        db.get(Device, data['device_id']).seen_at = time.time() - 130
    device = client.get('/api/devices').json()[0]
    assert device['online'] is False and device['connection_status'] == 'stale'
    assert device['heartbeat_age_seconds'] >= 120
    monkeypatch.setattr('platform_app.api.shutil.which', lambda name: None)
    response = client.get('/api/system/status')
    assert response.status_code == 200
    assert response.json()['apk_parser']['available'] is False
    assert response.json()['devices']['online'] == 0
    assert response.json()['database']['backend'] == 'sqlite'
    assert str(settings.storage) not in response.text and settings.admin_token not in response.text
    assert client.get('/api/system/status', headers={'Authorization': ''}).status_code == 401


def test_heartbeat_keeps_long_run_online(lab):
    app, client, _ = lab; data = seeded(lab); run = enqueue(client, data); payload = claim(client, data)
    with app.state.factory.begin() as db:
        db.get(Device, data['device_id']).seen_at = time.time() - 130
    h = {**data['worker'], 'X-Lease-Token': payload['lease_token']}
    assert client.post(f"/api/worker/runs/{run['id']}/heartbeat", headers=h).status_code == 200
    device = client.get('/api/devices').json()[0]
    assert device['online'] and device['connection_status'] == 'busy'
