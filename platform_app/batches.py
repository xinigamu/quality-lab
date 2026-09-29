"""Suites, immutable run batches, evidence indexes and explicit regression comparison."""
import copy
import csv
import html
import io
from collections import Counter
from fastapi import Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from .models import Suite, RunBatch, Run, Case, Occurrence
from .schemas import SuiteInput, SuiteUpdate, BatchInput, RetryInput, RunInput
from . import services as svc

RETRY = {'product_error', 'execution_error', 'blocked', 'suspected', 'unfinished'}

def validate_cases(db, project_id, ids):
    for identifier in ids:
        if svc.get(db, Case, identifier).project_id != project_id:
            raise HTTPException(422, 'Suite contains a case from another project')

def batch_detail(db, batch):
    runs = db.scalars(select(Run).where(Run.batch_id == batch.id).order_by(Run.id)).all()
    details = [svc.report(db, run) for run in runs]
    counts = Counter()
    total = 0
    for detail in details:
        counts.update(detail['summary']['counts'])
        total += detail['summary']['total']
    unfinished = sum(d['summary']['unfinished'] for d in details)
    bug_ids = sorted(set(db.scalars(select(Occurrence.bug_id).where(Occurrence.run_id.in_([r.id for r in runs])))))
    terminal = bool(runs) and all(r.status in svc.TERMINAL for r in runs)
    return {'batch': svc.public(batch), 'runs': details, 'bug_ids': bug_ids,
            'summary': {'total': total, 'counts': dict(counts), 'unfinished': unfinished,
                        'pass_rate': round(100 * counts['passed'] / total, 1) if total else 0,
                        'terminal': terminal, 'all_passed': terminal and all(r.status == 'completed' for r in runs) and total > 0 and counts['passed'] == total,
                        'run_states': dict(Counter(r.status for r in runs))}}

def rows(detail):
    output = []
    for entry in detail['runs']:
        run = entry['run']
        results = {r['case_key']: r for r in entry['results']}
        cases = [(str(c['id']), c) for c in run['snapshot']['cases']]
        if run['snapshot']['config']['explore_steps']:
            cases.append(('explore', None))
        for key, case in cases:
            result = results.get(key, {})
            output.append({'run_id': run['id'], 'case_key': key,
                'case_title': case['title'] if case else '自动探索',
                'device': run['snapshot']['device'], 'version': run['snapshot']['version'],
                'status': result.get('status', 'unfinished'), 'actual': result.get('actual', ''),
                'case_revision': case['revision'] if case else None,
                'requirement_revision': case['requirement']['revision'] if case else None,
                'requirement_id': case['requirement_id'] if case else None,
                'config': run['snapshot']['config']})
    return output

def compare(left, right):
    def index(detail):
        return {(r['device']['serial'], r['case_key']): r for r in rows(detail)}
    before, after = index(left), index(right)
    output = []
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        reasons = []
        if not a:
            label = 'added'
        elif not b:
            label = 'missing'
        else:
            for field in ('case_revision', 'requirement_revision', 'requirement_id', 'device', 'config'):
                if a[field] != b[field]:
                    reasons.append(field)
            if a['version']['package'] != b['version']['package'] or a['version']['kind'] != b['version']['kind']:
                reasons.append('application')
            if reasons:
                label = 'conditions_changed'
            elif a['status'] not in ('passed', 'product_error') or b['status'] not in ('passed', 'product_error'):
                label = 'inconclusive'
            elif a['status'] == b['status'] == 'passed':
                label = 'passed'
            elif a['status'] == 'passed':
                label = 'regressed'
            elif b['status'] == 'passed':
                label = 'recovered'
            else:
                label = 'persistent_failure'
        output.append({'device_serial': key[0], 'case_key': key[1], 'classification': label,
                       'reasons': reasons, 'before': a, 'after': b})
    return {'before_batch_id': left['batch']['id'], 'after_batch_id': right['batch']['id'],
            'rows': output, 'counts': dict(Counter(r['classification'] for r in output))}

def retry_batch(db, user, batch, data):
    detail = batch_detail(db, batch)
    if not detail['summary']['terminal']:
        raise HTTPException(409, 'Wait for the source batch to finish or cancel it before retrying')
    eligible = {}
    for row in rows(detail):
        if row['status'] in RETRY:
            eligible.setdefault(row['run_id'], []).append(row['case_key'])
    selected = eligible if data.selections is None else {s.run_id: list(dict.fromkeys(s.case_keys)) for s in data.selections}
    if data.selections and len(selected) != len(data.selections):
        raise HTTPException(422, 'Duplicate source run')
    if not selected:
        raise HTTPException(422, 'No retryable cases')
    for run_id, keys in selected.items():
        if not set(keys).issubset(eligible.get(run_id, [])):
            raise HTTPException(422, 'Selection contains a foreign run or non-retryable case')
    new = RunBatch(project_id=batch.project_id, name=data.name, suite_snapshot=copy.deepcopy(batch.suite_snapshot),
                   source_batch_id=batch.id, created_by=user.id)
    db.add(new)
    db.flush()
    for run_id, keys in selected.items():
        old = svc.get(db, Run, run_id)
        snapshot = copy.deepcopy(old.snapshot)
        snapshot['cases'] = [c for c in snapshot['cases'] if str(c['id']) in keys]
        if 'explore' not in keys:
            snapshot['config']['explore_steps'] = 0
        db.add(Run(project_id=old.project_id, version_id=old.version_id, device_id=old.device_id,
                   created_by=user.id, batch_id=new.id, source_run_id=old.id,
                   snapshot=snapshot, secrets_encrypted=old.secrets_encrypted))
    db.flush()
    svc.audit(db, user, batch.project_id, 'batch.retried', f'{batch.id}->{new.id}')
    return new

def register_routes(app, user, db_session, settings):
    def owned(db, u, model, identifier, edit=False):
        row = svc.get(db, model, identifier)
        svc.access(db, u, row.project_id, edit)
        return row

    @app.get('/api/projects/{project_id}/suites')
    def suites(project_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id)
        return [svc.public(s) for s in db.scalars(select(Suite).where(Suite.project_id == project_id).order_by(Suite.id.desc()))]

    @app.post('/api/projects/{project_id}/suites', status_code=201)
    def create_suite(project_id: int, data: SuiteInput, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id, True)
        validate_cases(db, project_id, data.case_ids)
        row = Suite(project_id=project_id, **data.model_dump())
        db.add(row); db.flush()
        svc.audit(db, u, project_id, 'suite.created', str(row.id))
        return svc.public(row)

    @app.put('/api/suites/{suite_id}')
    def update_suite(suite_id: int, data: SuiteUpdate, u=Depends(user), db=Depends(db_session, scope='function')):
        row = owned(db, u, Suite, suite_id, True)
        validate_cases(db, row.project_id, data.case_ids)
        svc.update_revision(db, row, data.expected_revision, data.model_dump(exclude={'expected_revision'}))
        svc.audit(db, u, row.project_id, 'suite.updated', f'{row.id}:revision={row.revision}')
        return svc.public(row)

    @app.post('/api/suites/{suite_id}/copy', status_code=201)
    def copy_suite(suite_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        old = owned(db, u, Suite, suite_id, True)
        row = Suite(project_id=old.project_id, name=old.name[:155]+' 副本', description=old.description,
                    case_ids=list(old.case_ids))
        db.add(row); db.flush()
        svc.audit(db, u, row.project_id, 'suite.copied', f'{old.id}->{row.id}')
        return svc.public(row)

    @app.get('/api/projects/{project_id}/run-batches')
    def batches(project_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id)
        return [svc.public(b) for b in db.scalars(select(RunBatch).where(RunBatch.project_id == project_id).order_by(RunBatch.id.desc()))]

    @app.post('/api/projects/{project_id}/run-batches', status_code=201)
    def create_batch(project_id: int, data: BatchInput, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id, True)
        suite = owned(db, u, Suite, data.suite_id, True)
        if suite.project_id != project_id or suite.archived:
            raise HTTPException(422, 'Select an active suite in this project')
        execution = RunInput(**{**data.execution.model_dump(), 'case_ids': suite.case_ids})
        batch = RunBatch(project_id=project_id, name=data.name, suite_snapshot=copy.deepcopy(svc.public(suite)), created_by=u.id)
        db.add(batch); db.flush()
        for run in svc.create_runs(db, u, project_id, execution, settings):
            run.batch_id = batch.id
        db.flush()
        svc.audit(db, u, project_id, 'batch.created', str(batch.id))
        return batch_detail(db, batch)

    @app.get('/api/run-batches/{batch_id}')
    def detail(batch_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        return batch_detail(db, owned(db, u, RunBatch, batch_id))

    @app.get('/api/run-batches/{batch_id}/compare/{other_id}')
    def comparison(batch_id: int, other_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        before = owned(db, u, RunBatch, batch_id)
        after = owned(db, u, RunBatch, other_id)
        if before.project_id != after.project_id:
            raise HTTPException(422, 'Compare batches in the same project')
        return compare(batch_detail(db, before), batch_detail(db, after))

    @app.post('/api/run-batches/{batch_id}/retry', status_code=201)
    def retry(batch_id: int, data: RetryInput, u=Depends(user), db=Depends(db_session, scope='function')):
        batch = owned(db, u, RunBatch, batch_id, True)
        return batch_detail(db, retry_batch(db, u, batch, data))

    @app.get('/api/run-batches/{batch_id}/report.csv')
    def csv_report(batch_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        data = batch_detail(db, owned(db, u, RunBatch, batch_id))
        out = io.StringIO(); writer = csv.writer(out)
        writer.writerow(['run','device','case','status','actual'])
        def safe(value):
            value = str(value)
            return "'"+value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else value
        for r in rows(data):
            writer.writerow([safe(v) for v in (r['run_id'], r['device']['model'], r['case_title'], r['status'], r['actual'])])
        return Response('\ufeff'+out.getvalue(), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename=batch-{batch_id}.csv'})

    @app.get('/api/run-batches/{batch_id}/report.html', response_class=HTMLResponse)
    def html_report(batch_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        data = batch_detail(db, owned(db, u, RunBatch, batch_id))
        esc = lambda v: html.escape(str(v))
        body = ''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in (r['run_id'], r['device']['model'], r['case_title'], r['status'], r['actual']))+'</tr>' for r in rows(data))
        links = ''.join(f'<li><a href="/api/runs/{d["run"]["id"]}/report.html">RUN-{d["run"]["id"]} 完整证据报告</a></li>' for d in data['runs'])
        return f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>批次报告</title><style>body{{font:16px sans-serif;padding:32px}}td,th{{padding:12px;border:1px solid #ddd}}table{{border-collapse:collapse}}</style><h1>{esc(data["batch"]["name"])}</h1><p>运行完成：{data["summary"]["terminal"]}；全部通过：{data["summary"]["all_passed"]}；通过率：{data["summary"]["pass_rate"]}%</p><table><tr><th>运行</th><th>设备</th><th>用例</th><th>结果</th><th>实际</th></tr>{body}</table><p>以下证据链接需登录平台；离线取证请另存各运行的完整报告。</p><ul>{links}</ul></html>'
