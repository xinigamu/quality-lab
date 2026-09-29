import re
import time
from .device import AssertionFailure, Blocked, DeviceFailure, Suspected, detect_runtime, mask_evidence
from .exploration import ALGORITHMS, state_hash, candidates
from .security import redact


class StopRun(Exception):
    pass


class RuntimeBug(Exception):
    def __init__(self, issue):
        self.issue = issue


PERMISSION_PACKAGES = {'com.android.permissioncontroller', 'com.google.android.permissioncontroller'}


def execute(snapshot, device, sink, bindings=None, check=lambda: None, apk_path=None):
    bindings = bindings or {}
    config = snapshot['config']
    package = snapshot['version']['package']
    sequence = 0
    started = time.monotonic()
    captured_package = None

    def guard():
        check()
        if time.monotonic()-started > config['timeout_seconds']:
            raise StopRun('Run time limit reached')

    def capture(case_key, action, message='', allowed_packages=None):
        nonlocal sequence, captured_package
        sequence += 1
        captured_package = None
        xml, image, logs, hash_value = '', None, '', ''
        warnings = []
        notes = []
        try:
            captured_package = device.current_package()
            if captured_package in (allowed_packages or {package}):
                raw = device.xml()
                hash_value = state_hash(raw)
                # Recheck immediately before taking an image to reduce app-switch races.
                captured_package = device.current_package()
                if captured_package in (allowed_packages or {package}):
                    xml, image = mask_evidence(raw, device.screenshot(), bindings.values())
                else:
                    notes.append('前台已切换，省略非待测页面的 UI 证据')
            else:
                notes.append('前台不在本步骤范围，省略非待测页面的 UI 证据')
        except Exception as exc:
            warnings.append(f'UI evidence unavailable: {type(exc).__name__}')
        try:
            logs = redact(device.logs(), bindings.values())
        except Exception as exc:
            warnings.append(f'Log evidence unavailable: {type(exc).__name__}')
        safe_action = redact(action, bindings.values())
        safe_action['observed_package'] = captured_package
        if safe_action.get('action') == 'input': safe_action['value'] = '[REDACTED]'
        sink.event({'sequence':sequence,'case_key':case_key,'action':safe_action,'state_hash':hash_value,
                    'message':redact('; '.join([message]+notes+warnings),bindings.values())})
        if xml: sink.artifact(sequence,'hierarchy',xml.encode())
        if image: sink.artifact(sequence,'screenshot',image)
        if logs: sink.artifact(sequence,'log',logs.encode())
        if warnings and not detect_runtime(logs, package):
            raise Suspected('证据采集不完整；' + '; '.join(warnings))
        return logs

    def action(case_key, step):
        guard()
        resolved = dict(step)
        resolved['value'] = re.sub(r'\$\{(\w+)\}', lambda m: bindings[m[1]], step.get('value',''))
        selector_text = ' '.join(str(v) for v in (step.get('selector') or {}).values() if v)
        if step['action'] in ('click','input') and any(v.casefold() in selector_text.casefold() for v in config['forbidden_texts'] if v):
            raise Blocked('操作命中任务的禁止操作规则')
        failure = None
        allowed = {package} | (PERMISSION_PACKAGES if step.get('context') == 'permission_dialog' else set())
        guarded = step['action'] in ('click', 'input', 'rotate', 'assert_exists', 'assert_absent', 'assert_text') or (step['action'] == 'wait' and step.get('selector'))
        try:
            if guarded and device.current_package() not in allowed:
                raise Blocked('前台应用不在本步骤范围；请检查锁屏、系统弹窗或手动切换，重新准备后执行')
            device.perform(resolved)
        except Exception as exc:
            failure = exc
        try:
            logs = capture(case_key, step, str(failure) if failure else '动作执行完成', allowed)
        except Suspected:
            if isinstance(failure, DeviceFailure):
                raise failure
            raise
        issue = detect_runtime(logs, package)
        if issue:
            raise RuntimeBug(issue)
        if step['action'].startswith('assert_') and captured_package not in allowed:
            raise Blocked('断言期间前台离开步骤范围，结果记为受阻而非产品 Bug')
        if failure:
            raise failure

    def emit_result(key, status, actual, expected='', rule='', kind='assertion'):
        sink.result({'case_key':key,'status':status,'actual':redact(actual,bindings.values()),
                     'expected':expected,'rule':rule,'kind':kind})

    try:
        guard()
        installed = config.get('installation_mode', 'apk') == 'installed'
        if installed:
            if config['reset_app']:
                raise Blocked('已安装应用模式禁止清理数据')
            device.prepare_existing(snapshot['version'])
        else:
            device.prepare(apk_path, config['reset_app'])
        logs = capture('setup', {'action':'verify_launch' if installed else 'install_launch'},
                       '已校验现有 APK 指纹并启动，未安装或清理数据' if installed else '安装启动完成')
        issue = detect_runtime(logs, package)
        if issue: raise RuntimeBug(issue)
    except StopRun:
        raise
    except Blocked as exc:
        # Preflight failed before app mutation. Do not capture the personal lockscreen.
        sink.event({'sequence': 1, 'case_key': 'setup', 'action': {'action': 'preflight'},
                    'state_hash': '', 'message': redact(str(exc), bindings.values())})
        emit_result('setup', 'blocked', str(exc))
        for key in [str(c['id']) for c in snapshot['cases']] + (['explore'] if config['explore_steps'] else []):
            emit_result(key, 'blocked', '设备预检受阻，测试未执行')
        return
    except RuntimeBug as exc:
        emit_result('setup','product_error',**exc.issue)
        for key in [str(c['id']) for c in snapshot['cases']] + (['explore'] if config['explore_steps'] else []):
            emit_result(key,'blocked','安装启动阶段已发现应用异常')
        return
    except Exception as exc:
        try:
            capture('setup',{'action':'install_launch'},str(exc))
        except Suspected:
            pass
        emit_result('setup','execution_error',str(exc))
        for key in [str(c['id']) for c in snapshot['cases']] + (['explore'] if config['explore_steps'] else []):
            emit_result(key,'blocked','环境准备失败，测试未执行')
        return

    for case in snapshot['cases']:
        guard()
        key, spec = str(case['id']), case['spec']
        expected = case['requirement']['expected']
        rule, step_index = f"requirement:{case['requirement']['code']}:case:{case['id']}", 0
        try:
            if spec.get('android_versions') and snapshot['device']['android'] not in spec['android_versions']:
                emit_result(key,'not_applicable','当前安卓版本不在用例适用范围',expected)
                continue
            device.begin_observation()
            device.restart()
            logs = capture(key, {'action':'restart'}, '用例起点；保留应用数据')
            issue = detect_runtime(logs, package)
            if issue: raise RuntimeBug(issue)
            if not all(device.exists(s,3) for s in spec.get('preconditions',[])):
                emit_result(key,'blocked','前置条件不满足，未执行用例',expected)
                continue
            for step_index, step in enumerate(spec['steps']):
                action(key,step)
            emit_result(key,'passed','全部步骤及最终断言通过',expected)
        except StopRun:
            raise
        except RuntimeBug as exc:
            emit_result(key,'product_error',expected=expected,**exc.issue)
        except AssertionFailure as exc:
            emit_result(key,'product_error',str(exc),expected,rule+f':step:{step_index}')
        except Blocked as exc:
            emit_result(key,'blocked',str(exc),expected)
        except Suspected as exc:
            emit_result(key,'suspected',str(exc),expected)
        except Exception as exc:
            emit_result(key,'execution_error',str(exc),expected)

    if config['explore_steps']:
        try:
            device.begin_observation()
            device.restart()
            capture('explore',{'action':'restart'},'探索起点')
            explorer = ALGORITHMS[config['algorithm']](config['seed'])
            previous, last = None, None
            replay_actions = snapshot.get('replay_actions')
            count = len(replay_actions) if replay_actions is not None else config['explore_steps']
            for i in range(count):
                guard()
                if replay_actions is not None:
                    step = replay_actions[i]
                    if step['action'] == 'restart':
                        device.restart()
                        continue
                else:
                    raw = device.xml()
                    state = state_hash(raw)
                    explorer.observe(previous,last,state)
                    if device.current_package() != package:
                        step = {'action':'launch'}
                    else:
                        step = explorer.choose(state,candidates(raw,package,config['forbidden_texts']))
                    previous, last = state, step
                action('explore',step)
            emit_result('explore','passed','探索预算内未观察到目标应用崩溃或系统 ANR；不代表业务功能全部正确',kind='runtime')
        except StopRun:
            raise
        except RuntimeBug as exc:
            emit_result('explore','product_error',**exc.issue)
        except Blocked as exc:
            emit_result('explore','blocked',str(exc),kind='runtime')
        except Suspected as exc:
            emit_result('explore','suspected',str(exc),kind='runtime')
        except Exception as exc:
            emit_result('explore','execution_error',str(exc),kind='runtime')
