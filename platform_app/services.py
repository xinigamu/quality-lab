import copy
import hashlib
import time
import uuid
from collections import Counter
from fastapi import HTTPException
from sqlalchemy import select, update, or_, func
from .models import *
from .security import decrypt, encrypt, redact

TERMINAL = {'completed', 'cancelled', 'interrupted', 'failed'}
PRIVATE = {'path', 'encrypted', 'secrets_encrypted', 'token_hash', 'lease_token', 'csrf_hash'}


def device_status(device, now=None):
    now = time.time() if now is None else now
    age = max(0, now - device.seen_at)
    online = bool(device.online and age < 120)
    if device.quarantined:
        status, reason = 'quarantined', '设备隔离：先确认旧 Worker 已停止，再解除隔离'
    elif age >= 120:
        status, reason = 'stale', '超过 120 秒未收到设备心跳，请检查 Worker 与 USB 连接'
    elif not device.online:
        status, reason = 'offline', 'Worker 最近一次发现设备时，ADB 未报告此设备在线'
    elif device.busy_run_id and (device.lease_until or 0) <= now:
        status, reason = 'lease_expired', '执行租约过期，等待平台中断任务并隔离设备'
    elif device.busy_run_id:
        status, reason = 'busy', '设备正在执行任务'
    else:
        status = 'ready'
        reason = ('模拟 Worker 在线，此设备不连接真机' if device.kind == 'demo'
                  else 'ADB 在线；锁屏与应用前台状态将在执行时检查')
    return {**public(device), 'online': online, 'connection_status': status,
            'status_reason': reason, 'heartbeat_age_seconds': round(age, 1)}


def public(row, worker=False):
    output = {c.name: getattr(row, c.name) for c in row.__table__.columns if c.name not in PRIVATE}
    if isinstance(row, Run) and not worker:
        output['snapshot'] = copy.deepcopy(output['snapshot'])
        for case in output['snapshot']['cases']:
            for step in case['spec']['steps']:
                if step['action'] == 'input':
                    step['value'] = '[REDACTED]'
    return output


def get(db, model, identifier):
    row = db.get(model, identifier)
    if row is None:
        raise HTTPException(404, 'Record not found')
    return row


def access(db, user, project_id, edit=False):
    get(db, Project, project_id)
    member = db.get(Member, (project_id, user.id))
    if not user.admin and (not member or (edit and member.role != 'editor')):
        raise HTTPException(403, 'Project access denied')


def audit(db, user, project, action, detail):
    db.add(Audit(user_id=user.id, project_id=project, action=action, detail=detail))


def update_revision(db, row, expected, values):
    model = type(row)
    changed = db.execute(update(model).where(model.id == row.id, model.revision == expected).values(
        **values, revision=expected + 1), execution_options={'synchronize_session': False}).rowcount
    if changed != 1:
        raise HTTPException(409, '记录已被修改。草稿已保留，请重新加载后核对修改。')
    db.refresh(row)
    return row


def create_runs(db, user, project_id, data, settings):
    access(db, user, project_id, True)
    version = get(db, Version, data.version_id)
    if data.installation_mode == 'installed' and version.kind != 'apk':
        raise HTTPException(422, 'Installed-app mode requires a real APK version')
    if version.kind == 'demo' and not settings.demo:
        raise HTTPException(422, 'Demo versions require explicit demo mode')
    if version.project_id != project_id:
        raise HTTPException(422, 'Version belongs to another project')
    cases = []
    for case_id in data.case_ids:
        case = get(db, Case, case_id)
        if case.project_id != project_id:
            raise HTTPException(422, 'Case belongs to another project')
        requirement = get(db, Requirement, case.requirement_id)
        cases.append({**public(case), 'requirement': public(requirement)})
    secrets = {}
    if data.credential_id:
        credential = get(db, Credential, data.credential_id)
        if credential.project_id != project_id:
            raise HTTPException(422, 'Credential belongs to another project')
        secrets = decrypt(credential.encrypted, settings)
    import re
    for case in cases:
        for step in case['spec']['steps']:
            for name in re.findall(r'\$\{([\w]+)\}', step.get('value', '')):
                if name not in secrets:
                    raise HTTPException(422, f'Missing credential binding: {name}')
    runs = []
    for device_id in data.device_ids:
        device = get(db, Device, device_id)
        if (version.kind == 'demo') != (device.kind == 'demo'):
            raise HTTPException(422, 'Demo versions and real devices must not be mixed')
        snapshot = {
            'schema_version': 1, 'version': public(version), 'cases': copy.deepcopy(cases),
            'device': {k: getattr(device, k) for k in ('id', 'serial', 'model', 'android', 'kind')},
            'config': data.model_dump(exclude={'device_ids', 'case_ids', 'version_id'}),
        }
        run = Run(project_id=project_id, version_id=version.id, device_id=device.id,
                  created_by=user.id, snapshot=snapshot, secrets_encrypted=encrypt(secrets, settings))
        db.add(run)
        runs.append(run)
    db.flush()
    audit(db, user, project_id, 'runs.created', ','.join(str(r.id) for r in runs))
    return runs


def expire_leases(db, now=None):
    now = now or time.time()
    expired = db.scalars(select(Device).where(Device.busy_run_id.is_not(None), Device.lease_until < now).with_for_update()).all()
    for device in expired:
        run = db.get(Run, device.busy_run_id)
        if run and run.status == 'running':
            run.status, run.finished_at = 'interrupted', now
            run.note = 'Worker lease expired. Device quarantined pending operator recovery.'
            if run.replay_bug_id:
                run.replay_outcome = 'blocked'
        device.busy_run_id = None
        device.lease_token = None
        device.lease_until = None
        device.quarantined = True


def claim(db, worker_id, settings):
    expire_leases(db)
    db.flush()
    now = time.time()
    candidates = db.scalars(select(Run).join(Device, Run.device_id == Device.id).where(
        Run.status == 'queued', Run.cancel_requested.is_(False), Device.worker_id == worker_id,
        Device.online.is_(True), Device.quarantined.is_(False), Device.busy_run_id.is_(None),
        Device.seen_at > now - 120,
    ).order_by(Run.id).limit(10)).all()
    for run in candidates:
        token = uuid.uuid4().hex
        acquired = db.execute(update(Device).where(Device.id == run.device_id,
            Device.busy_run_id.is_(None), Device.quarantined.is_(False)).values(
                busy_run_id=run.id, lease_token=token, lease_until=now + settings.lease_seconds)).rowcount
        if not acquired:
            continue
        changed = db.execute(update(Run).where(Run.id == run.id, Run.status == 'queued').values(
            status='running', started_at=now)).rowcount
        if not changed:
            db.execute(update(Device).where(Device.id == run.device_id, Device.lease_token == token).values(
                busy_run_id=None, lease_token=None, lease_until=None))
            continue
        db.flush()
        db.refresh(run)
        return {'run': public(run, worker=True), 'lease_token': token, 'lease_seconds': settings.lease_seconds,
                'bindings': decrypt(run.secrets_encrypted, settings)}
    return None


def leased(db, run_id, token):
    # Lock the device for every accepted update: finish, expiry and stale writes serialize.
    run = get(db, Run, run_id)
    device = db.scalar(select(Device).where(Device.id == run.device_id).with_for_update())
    db.refresh(run)
    if (run.status != 'running' or device.busy_run_id != run.id or not token
            or device.lease_token != token or (device.lease_until or 0) <= time.time()):
        raise HTTPException(409, 'Lease lost; stop device operations')
    return run, device


def expected_keys(run):
    keys = [str(c['id']) for c in run.snapshot['cases']]
    if run.snapshot['config']['explore_steps']:
        keys.append('explore')
    return keys


def result(db, run, payload, settings):
    if payload.case_key not in expected_keys(run) and payload.case_key != 'setup':
        raise HTTPException(422, 'Unknown case key')
    existing = db.scalar(select(CaseResult).where(CaseResult.run_id == run.id, CaseResult.case_key == payload.case_key))
    if existing:
        return existing  # Idempotent retry; the first accepted observation is immutable.
    values = redact(payload.model_dump(exclude={'kind'}), decrypt(run.secrets_encrypted, settings).values())
    entry = CaseResult(run_id=run.id, **values)
    db.add(entry)
    db.flush()
    if entry.status == 'product_error':
        if not entry.rule:
            raise HTTPException(422, 'A product error requires a rule or crash fingerprint')
        package = run.snapshot['version']['package']
        fingerprint = hashlib.sha256(f'{payload.kind}|{entry.rule}'.encode()).hexdigest()
        # Project row is a low-volume aggregation lock; prevents duplicate bugs across devices.
        db.scalar(select(Project).where(Project.id == run.project_id).with_for_update())
        bug = db.scalar(select(Bug).where(Bug.project_id == run.project_id, Bug.package == package, Bug.fingerprint == fingerprint))
        if not bug:
            bug = Bug(project_id=run.project_id, package=package, fingerprint=fingerprint,
                      kind=payload.kind, title=entry.actual[:250], severity='P0' if payload.kind == 'crash' else 'P1')
            db.add(bug)
            db.flush()
        elif bug.status == 'fixed':
            bug.status = 'open'
            db.add(Audit(user_id=run.created_by, project_id=run.project_id,
                         action='bug.reopened', detail=f'bug={bug.id},run={run.id}'))
        db.add(Occurrence(bug_id=bug.id, run_id=run.id, result_id=entry.id, case_key=entry.case_key))
    return entry


def finish(db, run, device, status, note=''):
    keys = set(db.scalars(select(CaseResult.case_key).where(CaseResult.run_id == run.id)))
    if status == 'completed' and not set(expected_keys(run)).issubset(keys):
        raise HTTPException(422, 'Missing case results; completion rejected')
    if run.cancel_requested:
        status = 'cancelled'
    run.status, run.finished_at, run.note = status, time.time(), note
    if run.replay_bug_id:
        reproduced = db.scalar(select(Occurrence.id).where(Occurrence.run_id == run.id, Occurrence.bug_id == run.replay_bug_id))
        states = list(db.scalars(select(CaseResult.status).where(CaseResult.run_id == run.id)))
        run.replay_outcome = ('reproduced' if reproduced else 'blocked' if status != 'completed' or any(
            s in ('blocked', 'not_applicable', 'execution_error', 'suspected') for s in states) else 'not_reproduced')
    device.busy_run_id = device.lease_token = device.lease_until = None


def replay(db, user, bug, occurrence, version_id, settings):
    access(db, user, bug.project_id, True)
    old = get(db, Run, occurrence.run_id)
    version = get(db, Version, version_id or old.version_id)
    if version.project_id != bug.project_id or version.package != bug.package or version.kind != old.snapshot['version']['kind']:
        raise HTTPException(422, 'Replay requires the same project, package and device kind')
    snapshot = copy.deepcopy(old.snapshot)
    snapshot['version'] = public(version)
    snapshot['cases'] = [c for c in snapshot['cases'] if str(c['id']) == occurrence.case_key]
    if occurrence.case_key != 'explore':
        snapshot['config']['explore_steps'] = 0
    else:
        actions = list(db.scalars(select(Event.action).where(Event.run_id == old.id, Event.case_key == 'explore').order_by(Event.sequence)))
        snapshot['replay_actions'] = actions
        snapshot['config']['explore_steps'] = max(len(actions), 1)
    snapshot['replay_source_run'] = old.id
    new = Run(project_id=old.project_id, version_id=version.id, device_id=old.device_id,
              created_by=user.id, snapshot=snapshot, secrets_encrypted=old.secrets_encrypted, replay_bug_id=bug.id)
    db.add(new)
    db.flush()
    audit(db, user, bug.project_id, 'bug.replay', f'bug={bug.id},run={new.id}')
    return new


def report(db, run):
    results = list(db.scalars(select(CaseResult).where(CaseResult.run_id == run.id).order_by(CaseResult.id)))
    events = list(db.scalars(select(Event).where(Event.run_id == run.id).order_by(Event.sequence)))
    counts = Counter(r.status for r in results if r.case_key != 'setup')
    selected = run.snapshot['cases']
    requirements = {c['requirement_id'] for c in selected}
    evaluated = {c['requirement_id'] for c in selected if any(r.case_key == str(c['id']) and r.status in ('passed', 'product_error') for r in results)}
    total = len(expected_keys(run))
    artifacts = list(db.scalars(select(Artifact).where(Artifact.run_id == run.id).order_by(Artifact.id)))
    return {'run': public(run), 'results': [public(r) for r in results], 'events': [public(e) for e in events],
            'artifacts': [public(a) for a in artifacts], 'summary': {
                'total': total, 'finished': sum(counts.values()), 'unfinished': max(0, total - sum(counts.values())),
                'counts': dict(counts), 'pass_rate': round(counts['passed'] / total * 100, 1) if total else 0,
                'selected_requirements': len(requirements), 'evaluated_requirements': len(evaluated),
                'explored_states': len({e.state_hash for e in events if e.case_key == 'explore' and e.state_hash}),
                'event_count': len(events),
            }}
