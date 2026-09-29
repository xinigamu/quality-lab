"""Checkpointed real-device acceptance. Uses platform APIs/Worker, not DemoDevice.

Run phases in order: prepare, discover, replay, regress, export.
Does not automatically change Bug confirmation/fixed status.
"""
import argparse
import os
from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import time
import httpx

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / 'data/quality-lab-acceptance.json'
PACKAGE = 'org.example.qualitylab'


def main(phase):
    config_path = ROOT / 'data/local-config.json'
    if not config_path.exists(): config_path = ROOT / 'data/demo-config.json'
    config = json.loads(config_path.read_text(encoding='utf-8-sig'))
    state = json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {}
    client = httpx.Client(base_url='http://127.0.0.1:8000',
                         headers={'Authorization': 'Bearer ' + config['admin_token']},
                         timeout=60, trust_env=False)

    def save():
        temp = STATE.with_suffix('.tmp')
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(STATE)

    def api(method, path, **kwargs):
        response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()

    def wait(run_id):
        deadline = time.monotonic() + 360
        while time.monotonic() < deadline:
            detail = api('GET', f'/api/runs/{run_id}')
            if detail['run']['status'] not in ('queued', 'running'):
                print(json.dumps({'run_id': run_id, 'status': detail['run']['status'],
                                  'outcome': detail['run']['replay_outcome'],
                                  'results': detail['results'], 'summary': detail['summary']}, ensure_ascii=False), flush=True)
                assert detail['run']['status'] == 'completed', detail['run']['note']
                return detail
            time.sleep(3)
        raise TimeoutError(f'RUN {run_id} still pending; inspect before resuming')

    def run(key, version):
        if key not in state:
            runs = api('POST', f"/api/projects/{state['project_id']}/runs", json={
                'version_id': state['versions'][version], 'device_ids': [state['device_id']],
                'case_ids': state['case_ids'], 'environment': 'Quality Lab fixture acceptance',
                'reset_app': True, 'explore_steps': 0, 'timeout_seconds': 240})
            state[key] = runs[0]['id']; save()
        return wait(state[key])

    def replay(key, bug, version):
        if key not in state:
            row = api('POST', f"/api/bugs/{bug['id']}/replay", json={
                'version_id': state['versions'][version], 'occurrence_id': bug['occurrence_id']})
            state[key] = row['id']; save()
        return wait(state[key])

    if phase == 'prepare':
        devices = api('GET', '/api/devices')
        serial = os.environ.get('ANDROID_SERIAL')
        candidates = [d for d in devices if d['kind'] == 'adb' and d['online'] and (not serial or d['serial'] == serial)]
        if len(candidates) != 1: raise RuntimeError('Select exactly one online fixture device with ANDROID_SERIAL')
        device = candidates[0]
        assert device['online'] and not device['quarantined'] and device['busy_run_id'] is None
        state['device_id'] = device['id']
        if 'project_id' not in state:
            project = api('POST', '/api/projects', json={'name': 'Quality Lab 真机闭环验收',
                'description': '源码内置已知故障/修复对照；真实 Android 设备；与模拟项目隔离。'})
            state['project_id'] = project['id']; save()
        prefix = f"/api/projects/{state['project_id']}"
        state.setdefault('versions', {})
        for variant in ('buggy', 'fixed'):
            if variant not in state['versions']:
                path = ROOT.parent / f'apks/quality-lab/quality-lab-{variant}.apk'
                with path.open('rb') as apk:
                    version = api('POST', prefix + '/versions', files={'file': (path.name, apk)})
                assert version['package'] == PACKAGE and version['kind'] == 'apk'
                state['versions'][variant] = version['id']; save()
        rid = lambda name: {'resource_id': PACKAGE + ':id/' + name}
        cases = [
            ('QL-HOME', '首页正常显示', '进入首页可见 My notes 标题与 New note 按钮',
             [{'action': 'assert_text', 'selector': rid('title'), 'value': 'My notes'},
              {'action': 'assert_exists', 'selector': rid('add')}]),
            ('QL-SAVE', '保存便签后显示成功页面', '输入便签并保存后，标题为 Saved',
             [{'action': 'click', 'selector': rid('add')},
              {'action': 'input', 'selector': rid('input'), 'value': 'Quality Lab real-device acceptance'},
              {'action': 'click', 'selector': rid('save')},
              {'action': 'assert_text', 'selector': rid('title'), 'value': 'Saved', 'timeout': 5}]),
            ('QL-DETAIL', '详情页保持运行', '点击 Details 后应用保持运行并显示 Details 标题',
             [{'action': 'click', 'selector': rid('details')},
              {'action': 'assert_text', 'selector': rid('title'), 'value': 'Details', 'timeout': 5}]),
        ]
        state.setdefault('case_ids', [])
        for code, title, expected, steps in cases[len(state['case_ids']):]:
            req = api('POST', prefix + '/requirements', json={'code': code, 'title': title,
                'module': '已知故障样例', 'purpose': '验证真机异常分类、证据与回归链路', 'expected': expected, 'priority': 'P1'})
            case = api('POST', prefix + '/cases', json={'requirement_id': req['id'], 'title': title, 'steps': steps})
            state['case_ids'].append(case['id']); save()
        print('PREPARED', json.dumps(state, ensure_ascii=False), flush=True)
    elif phase == 'discover':
        detail = run('discovery_run', 'buggy')
        assert Counter(r['status'] for r in detail['results']) == {'passed': 1, 'product_error': 2}
        listed = api('GET', f"/api/projects/{state['project_id']}/overview")['bugs']
        bugs = []
        for bug in listed:
            info = api('GET', f"/api/bugs/{bug['id']}")
            if any(o['run_id'] == state['discovery_run'] for o in info['occurrences']):
                bugs.append(bug)
        assert Counter(b['kind'] for b in bugs) == {'assertion': 1, 'crash': 1}
        state['bugs'] = []
        for bug in bugs:
            info = api('GET', f"/api/bugs/{bug['id']}")
            occurrence = next(o for o in info['occurrences'] if o['run_id'] == state['discovery_run'])
            state['bugs'].append({'id': bug['id'], 'kind': bug['kind'], 'occurrence_id': occurrence['id']})
        save()
    elif phase == 'replay':
        for bug in state['bugs']:
            detail = replay(f"buggy_replay_{bug['id']}", bug, 'buggy')
            assert detail['run']['replay_outcome'] == 'reproduced'
            assert all(r['status'] == 'product_error' for r in detail['results'])
    elif phase == 'regress':
        detail = run('fixed_full_run', 'fixed')
        assert len(detail['results']) == 3 and all(r['status'] == 'passed' for r in detail['results'])
        for round_no in (1, 2):
            for bug in state['bugs']:
                detail = replay(f"fixed_replay_{round_no}_{bug['id']}", bug, 'fixed')
                assert detail['run']['replay_outcome'] == 'not_reproduced'
                assert len(detail['results']) == 1 and detail['results'][0]['status'] == 'passed'
    elif phase == 'export':
        out = ROOT / 'data/reports/quality-lab'
        out.mkdir(parents=True, exist_ok=True)
        keys = [k for k in state if k in ('diagnostic_run', 'discovery_run', 'fixed_full_run') or '_replay_' in k]
        summary = []
        for key in keys:
            detail = wait(state[key])
            evidence_dir = out / 'evidence' / f'run-{state[key]}'
            evidence_dir.mkdir(parents=True, exist_ok=True)
            evidence_manifest = []
            for artifact in detail['artifacts']:
                response = client.get(f"/api/artifacts/{artifact['id']}"); response.raise_for_status()
                assert len(response.content) == artifact['size']
                assert hashlib.sha256(response.content).hexdigest() == artifact['sha256']
                suffix = {'hierarchy': 'xml', 'screenshot': 'png', 'log': 'log'}[artifact['kind']]
                name = f"{artifact['sequence']:03}-{artifact['kind']}.{suffix}"
                (evidence_dir / name).write_bytes(response.content)
                evidence_manifest.append({**artifact, 'file': name})
            (evidence_dir / 'manifest.json').write_text(json.dumps(evidence_manifest, indent=2), encoding='utf-8')
            links = ''.join(f'<li><a href="{a["file"]}">{a["file"]}</a> · {a["size"]} bytes · SHA-256 {a["sha256"]}</li>' for a in evidence_manifest)
            (evidence_dir / 'index.html').write_text(f'<!doctype html><meta charset="utf-8"><title>RUN {state[key]} evidence</title><h1>RUN {state[key]} evidence</h1><ul>{links}</ul>', encoding='utf-8')
            for ext in ('html', 'csv'):
                response = client.get(f"/api/runs/{state[key]}/report.{ext}"); response.raise_for_status()
                (out / f'{key}-run-{state[key]}.{ext}').write_bytes(response.content)
            summary.append({'stage': key, 'run_id': state[key], 'outcome': detail['run']['replay_outcome'],
                'summary': detail['summary'], 'evidence': dict(Counter(a['kind'] for a in detail['artifacts']))})
        bugs = [api('GET', f"/api/bugs/{bug['id']}") for bug in state['bugs']]
        audit = api('GET', f"/api/projects/{state['project_id']}/audit")
        (out / 'summary.json').write_text(json.dumps({'state': state, 'runs': summary, 'bugs': bugs, 'audit': audit}, ensure_ascii=False, indent=2), encoding='utf-8')
        labels = {'diagnostic_run': '初次诊断（崩溃分类待修正，原记录保留）', 'discovery_run': '故障版正式检测', 'fixed_full_run': '修复版完整回归'}
        rows = []
        for item in summary:
            stage = item['stage']
            label = labels.get(stage, ('故障版重放' if stage.startswith('buggy') else '修复版关联回归') + ' · ' + stage)
            counts = ', '.join(f'{k}: {v}' for k, v in item['summary']['counts'].items())
            rows.append(f'<tr><td>{html.escape(label)}</td><td>RUN {item["run_id"]}</td>'
                        f'<td>{html.escape(counts)}</td><td>{html.escape(item["outcome"] or "—")}</td>'
                        f'<td><a href="evidence/run-{item["run_id"]}/index.html">{sum(item["evidence"].values())} 个文件</a></td>'
                        f'<td><a href="{stage}-run-{item["run_id"]}.html">HTML</a> · '
                        f'<a href="{stage}-run-{item["run_id"]}.csv">CSV</a></td></tr>')
        bug_rows = ''.join(f'<tr><td>BUG {b["bug"]["id"]}</td><td>{html.escape(b["bug"]["kind"])}</td>'
                           f'<td>{html.escape(b["bug"]["status"])}</td><td>{len(b["occurrences"])}</td>'
                           f'<td>{html.escape(b["bug"]["note"])}</td></tr>' for b in bugs)
        page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Quality Lab 真机闭环验收</title>
<style>body{font:16px/1.6 system-ui,sans-serif;background:#f4f6fa;color:#17263b;margin:0;padding:40px}
main{max-width:1200px;margin:auto}h1{font-size:32px}section{background:white;padding:24px;border-radius:16px;margin:24px 0;overflow:auto}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{text-align:left;padding:12px;border-bottom:1px solid #dce3ed}
a{color:#185adb}small{color:#536478}.badge{color:#146441;font-weight:600}</style><main>
<small>QUALITY LAB / REAL DEVICE ACCEPTANCE</small><h1>故障发现 → 原版本复现 → 修复版回归</h1>
<p>Redmi K60 Ultra · Android 16 · org.example.qualitylab · 自有源码预置故障样例（非模拟 Worker）</p>
<section><h2>执行与证据</h2><p class="badge">下列证据文件均已逐个校验大小与 SHA-256。</p>
<table><thead><tr><th>阶段</th><th>运行</th><th>逐项结果</th><th>关联重放结果</th><th>证据数量</th><th>报告</th></tr></thead><tbody>'''
        page += ''.join(rows) + '</tbody></table></section><section><h2>Bug 处理记录</h2><table><thead><tr><th>编号</th><th>类型</th><th>状态</th><th>出现次数</th><th>核对说明</th></tr></thead><tbody>'
        page += bug_rows + '''</tbody></table></section><section><h2>范围说明</h2>
<p>故障版：保存后未显示 Saved；点击 Details 触发预置 Java 崩溃。修复版：两个路径按预期完成。</p>
<p>验证固定用例、确定性异常、证据、聚合和跨版本回归；未执行随机探索、ANR、弱网、性能或代码覆盖率检查。
平台采用本机 SQLite 演示部署模式，但本报告的设备执行与 APK 均为真实。</p>
<p>单次未复现不自动认定修复。Bug 状态由证据审查更新，原始失败与重放记录保留。</p></section></main></html>'''
        (out / 'index.html').write_text(page, encoding='utf-8')
        print('EXPORTED', out, flush=True)
    client.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['prepare', 'discover', 'replay', 'regress', 'export'])
    main(parser.parse_args().phase)
