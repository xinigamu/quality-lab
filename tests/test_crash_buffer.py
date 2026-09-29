from platform_app import device as module


def crash(epoch, package='org.example.qualitylab'):
    return '\n'.join([
        f'{epoch}.100 42 42 E AndroidRuntime: FATAL EXCEPTION: main',
        f'{epoch}.100 42 42 E AndroidRuntime: Process: {package}, PID: 42',
        f'{epoch}.100 42 42 E AndroidRuntime: java.lang.IllegalStateException: fixture',
        f'{epoch}.100 42 42 E AndroidRuntime: at {package}.MainActivity.home(MainActivity.java:44)',
    ])


def test_crash_buffer_survives_system_log_flood_and_excludes_history(monkeypatch):
    data = {'normal': '100.001 1 1 I System: baseline', 'crash': crash(99)}
    def adb(serial, *args, **kwargs):
        if args[0] == 'shell':
            return '100'
        return data['crash'] if '-b' in args else data['normal']
    monkeypatch.setattr(module, 'adb', adb)
    d = module.AndroidDevice.__new__(module.AndroidDevice)
    d.serial = 'fixture'
    d.begin_observation()
    assert module.detect_runtime(d.logs(), 'org.example.qualitylab') is None
    data['normal'] = '\n'.join(f'102.{i:03} 1 1 I System: noise-{i}' for i in range(1000))
    data['crash'] += '\n' + crash(101)
    evidence = d.logs()
    assert '99.100' not in evidence
    assert module.detect_runtime(evidence, 'org.example.qualitylab')['kind'] == 'crash'
    assert module.detect_runtime(evidence, 'org.example.other') is None
    d.begin_observation()
    assert module.detect_runtime(d.logs(), 'org.example.qualitylab') is None


def test_missing_crash_buffer_keeps_normal_log_collection(monkeypatch):
    def adb(serial, *args, **kwargs):
        if args[0] == 'shell':
            return '100'
        if '-b' in args:
            raise module.DeviceFailure('buffer unavailable')
        return '100.200 1 1 I System: ready'
    monkeypatch.setattr(module, 'adb', adb)
    d = module.AndroidDevice.__new__(module.AndroidDevice)
    d.serial = 'fixture'
    d.begin_observation()
    assert d.crash_buffer_available is False
    assert d.logs() == ''


def test_duplicate_crash_in_both_buffers_has_one_stack(monkeypatch):
    monkeypatch.setattr(module, 'adb', lambda *args, **kwargs: crash(101))
    d = module.AndroidDevice.__new__(module.AndroidDevice)
    d.serial = 'fixture'
    d.crash_buffer_available = True
    evidence = d.read_log_window()
    assert evidence.count('FATAL EXCEPTION') == 1
    assert module.detect_runtime(evidence, 'org.example.qualitylab')['kind'] == 'crash'


def test_partial_normal_stack_does_not_change_crash_fingerprint(monkeypatch):
    complete = crash(101)
    def adb(serial, *args, **kwargs):
        return complete if '-b' in args else complete.splitlines()[-1]
    monkeypatch.setattr(module, 'adb', adb)
    d = module.AndroidDevice.__new__(module.AndroidDevice)
    d.serial = 'fixture'
    d.crash_buffer_available = True
    assert module.detect_runtime(d.read_log_window(), 'org.example.qualitylab') == module.detect_runtime(complete, 'org.example.qualitylab')
