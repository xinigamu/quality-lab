import asyncio
import base64
import csv
import hashlib
import io
import json
import re
import secrets
import shutil
import subprocess
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Depends, HTTPException, Request, Response, UploadFile, File, Form, Header
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from .config import Settings
from .database import init_database
from .models import *
from .schemas import *
from .security import digest, encrypt, decrypt, redact
from . import services as svc

ROOT = Path(__file__).parent
templates = Environment(loader=FileSystemLoader(ROOT / 'templates'), autoescape=select_autoescape())


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field('', max_length=4000)


class LoginInput(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class UserInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class MemberInput(BaseModel):
    user_id: int
    role: Literal['viewer', 'editor']


class CredentialInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    values: dict[str, str]


class BugInput(BaseModel):
    status: Literal['open', 'confirmed', 'false_positive', 'fixed']
    severity: Literal['P0', 'P1', 'P2', 'P3'] = 'P1'
    note: str = Field('', max_length=4000)


class ReplayInput(BaseModel):
    version_id: int | None = None
    occurrence_id: int | None = None


class ClaimInput(BaseModel):
    worker_id: str = Field(min_length=1, max_length=120)


class FinishInput(BaseModel):
    status: Literal['completed', 'failed', 'cancelled', 'interrupted']
    note: str = Field('', max_length=4000)


def create_app(settings=None):
    settings = settings or Settings()
    settings.prepare()
    engine, factory = init_database(settings)
    started_at = time.time()

    @asynccontextmanager
    async def lifespan(app):
        async def reaper():
            while True:
                await asyncio.sleep(10)
                await asyncio.to_thread(reap)
        def reap():
            with factory.begin() as db:
                svc.expire_leases(db)
        task = asyncio.create_task(reaper())
        yield
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        engine.dispose()

    app = FastAPI(title='Android Quality Lab', version='0.1.0', lifespan=lifespan)
    app.state.settings, app.state.factory = settings, factory
    app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')

    @app.middleware('http')
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        if not request.url.path.startswith('/static'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=409, content={'detail': 'Duplicate record or concurrent update; refresh and retry.'})

    def db_session():
        with factory.begin() as db:
            yield db

    def user(request: Request, db=Depends(db_session, scope='function')):
        header = request.headers.get('authorization', '')
        if header.startswith('Bearer '):
            found = db.scalar(select(User).where(User.token_hash == digest(header[7:])))
        else:
            session = db.get(LoginSession, digest(request.cookies.get('aql_session', '')))
            if not session or session.expires < time.time():
                raise HTTPException(401, 'Please sign in')
            if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                if not secrets.compare_digest(session.csrf_hash, digest(request.headers.get('x-csrf-token', ''))):
                    raise HTTPException(403, 'CSRF check failed')
            found = db.get(User, session.user_id)
        if not found:
            raise HTTPException(401, 'Invalid access token')
        return found

    def admin(u=Depends(user)):
        if not u.admin:
            raise HTTPException(403, 'Administrator role required')
        return u

    def worker(authorization: str = Header('')):
        if not secrets.compare_digest(authorization, 'Bearer ' + settings.worker_token):
            raise HTTPException(401, 'Invalid worker token')

    def lease(run_id: int, x_lease_token: str = Header(''), db=Depends(db_session, scope='function'), _=Depends(worker)):
        return svc.leased(db, run_id, x_lease_token)

    @app.get('/', response_class=HTMLResponse)
    def index():
        return templates.get_template('index.html').render(demo=settings.demo, local=settings.local)

    @app.get('/health')
    def health(db=Depends(db_session, scope='function')):
        db.execute(select(1))
        return {'status': 'ok', 'mode': 'demo' if settings.demo else 'local' if settings.local else 'team'}

    @app.post('/api/login')
    def login(data: LoginInput, response: Response, request: Request, db=Depends(db_session, scope='function')):
        origin = request.headers.get('origin')
        if origin and origin != str(request.base_url).rstrip('/'):
            raise HTTPException(403, 'Cross-origin login rejected')
        found = db.scalar(select(User).where(User.token_hash == digest(data.token)))
        if not found:
            raise HTTPException(401, 'Invalid access token')
        sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        db.add(LoginSession(id=digest(sid), user_id=found.id, csrf_hash=digest(csrf), expires=time.time()+28800))
        response.set_cookie('aql_session', sid, httponly=True, secure=settings.secure_cookie, samesite='strict', max_age=28800)
        # The browser session spans tabs; the CSRF companion must have the same lifetime.
        response.set_cookie('aql_csrf', csrf, httponly=False, secure=settings.secure_cookie, samesite='strict', max_age=28800)
        return {'user': svc.public(found), 'csrf': csrf}

    @app.post('/api/logout')
    def logout(response: Response, request: Request, u=Depends(user), db=Depends(db_session, scope='function')):
        session = db.get(LoginSession, digest(request.cookies.get('aql_session', '')))
        if session:
            db.delete(session)
        response.delete_cookie('aql_session')
        response.delete_cookie('aql_csrf')
        return {'ok': True}

    @app.get('/api/me')
    def me(u=Depends(user)):
        return svc.public(u)

    @app.get('/api/requirement-templates')
    def requirement_templates(u=Depends(user)):
        from .requirement_templates import TEMPLATES
        return TEMPLATES

    @app.post('/api/users', status_code=201)
    def create_user(data: UserInput, u=Depends(admin), db=Depends(db_session, scope='function')):
        token = secrets.token_urlsafe(32)
        row = User(name=data.name, token_hash=digest(token))
        db.add(row)
        db.flush()
        svc.audit(db, u, None, 'user.created', str(row.id))
        return {**svc.public(row), 'access_token': token}

    @app.get('/api/projects')
    def projects(u=Depends(user), db=Depends(db_session, scope='function')):
        stmt = select(Project)
        if not u.admin:
            stmt = stmt.join(Member).where(Member.user_id == u.id)
        return [svc.public(r) for r in db.scalars(stmt.order_by(Project.id.desc()))]

    @app.post('/api/projects', status_code=201)
    def create_project(data: ProjectInput, u=Depends(admin), db=Depends(db_session, scope='function')):
        row = Project(**data.model_dump())
        db.add(row)
        db.flush()
        svc.audit(db, u, row.id, 'project.created', row.name)
        return svc.public(row)

    @app.put('/api/projects/{project_id}/members')
    def member(project_id: int, data: MemberInput, u=Depends(admin), db=Depends(db_session, scope='function')):
        svc.get(db, Project, project_id)
        svc.get(db, User, data.user_id)
        row = db.get(Member, (project_id, data.user_id))
        if row:
            row.role = data.role
        else:
            db.add(Member(project_id=project_id, **data.model_dump()))
        svc.audit(db, u, project_id, 'member.updated', f'{data.user_id}:{data.role}')
        return {'ok': True}

    @app.get('/api/projects/{project_id}/overview')
    def overview(project_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id)
        collections = {}
        for name, model in [('versions', Version), ('requirements', Requirement), ('cases', Case), ('credentials', Credential), ('runs', Run), ('bugs', Bug)]:
            rows = db.scalars(select(model).where(model.project_id == project_id).order_by(model.id.desc()).limit(300))
            collections[name] = [svc.public(r) for r in rows]
        for bug in collections['bugs']:
            bug['occurrences'] = db.scalar(select(func.count()).select_from(Occurrence).where(Occurrence.bug_id == bug['id']))
        return {'project': svc.public(svc.get(db, Project, project_id)), **collections}

    @app.post('/api/projects/{project_id}/versions', status_code=201)
    def upload_version(project_id: int, file: UploadFile = File(...), u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id, True)
        if not (file.filename or '').lower().endswith('.apk'):
            raise HTTPException(422, 'Upload an APK file')
        target = settings.storage / 'apks' / f'{uuid.uuid4().hex}.apk'
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            size, hasher = 0, hashlib.sha256()
            with target.open('wb') as out:
                while chunk := file.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > settings.max_apk_bytes:
                        raise HTTPException(413, 'APK exceeds 512 MiB')
                    hasher.update(chunk)
                    out.write(chunk)
            with zipfile.ZipFile(target) as apk:
                if 'AndroidManifest.xml' not in apk.namelist():
                    raise HTTPException(422, 'APK has no AndroidManifest.xml')
            aapt = shutil.which('aapt2') or shutil.which('aapt')
            if not aapt:
                raise HTTPException(503, 'Install Android Build Tools and add aapt2 or aapt to PATH on the API host')
            parsed = subprocess.run([aapt, 'dump', 'badging', str(target)], capture_output=True, text=True, errors='replace', timeout=30)
            line = next((l for l in parsed.stdout.splitlines() if l.startswith('package:')), '')
            fields = dict(re.findall(r"(\w+)='([^']*)'", line))
            package = fields.get('name', '')
            if parsed.returncode or not re.fullmatch(r'[A-Za-z][\w]*(?:\.[\w]+)+', package) or not fields.get('versionCode'):
                raise HTTPException(422, 'APK metadata parsing failed')
            row = Version(project_id=project_id, package=package, version_name=fields.get('versionName', '')[:120],
                          version_code=fields['versionCode'][:40], sha256=hasher.hexdigest(), path=str(target), filename=Path(file.filename).name[:250])
            db.add(row)
            db.flush()
            svc.audit(db, u, project_id, 'apk.uploaded', f'version={row.id},sha256={row.sha256}')
            return svc.public(row)
        except (zipfile.BadZipFile, subprocess.TimeoutExpired):
            target.unlink(missing_ok=True)
            raise HTTPException(422, 'Invalid APK or metadata parser timed out')
        except Exception:
            target.unlink(missing_ok=True)
            raise

    @app.post('/api/projects/{project_id}/requirements', status_code=201)
    def requirement(project_id: int, data: RequirementInput, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id, True)
        row = Requirement(project_id=project_id, **data.model_dump())
        db.add(row)
        db.flush()
        return svc.public(row)

    @app.put('/api/requirements/{requirement_id}')
    def update_requirement(requirement_id: int, data: RequirementUpdate, u=Depends(user), db=Depends(db_session, scope='function')):
        row = svc.get(db, Requirement, requirement_id)
        svc.access(db, u, row.project_id, True)
        svc.update_revision(db, row, data.expected_revision, data.model_dump(exclude={'expected_revision'}))
        svc.audit(db, u, row.project_id, 'requirement.updated', f'{row.id}:revision={row.revision}')
        return svc.public(row)

    def save_case(db, project_id, data, row=None):
        requirement = svc.get(db, Requirement, data.requirement_id)
        if requirement.project_id != project_id:
            raise HTTPException(422, 'Requirement belongs to another project')
        if row is None:
            row = Case(project_id=project_id, requirement_id=data.requirement_id, title=data.title, spec={})
            db.add(row)
        else:
            svc.update_revision(db, row, data.expected_revision, {'requirement_id': data.requirement_id,
                'title': data.title, 'spec': data.model_dump(exclude={'requirement_id', 'title', 'expected_revision'})})
            return svc.public(row)
        row.requirement_id, row.title = data.requirement_id, data.title
        row.spec = data.model_dump(exclude={'requirement_id', 'title', 'expected_revision'})
        db.flush()
        return svc.public(row)

    @app.post('/api/projects/{project_id}/cases', status_code=201)
    def new_case(project_id: int, data: CaseInput, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id, True)
        return save_case(db, project_id, data)

    @app.put('/api/cases/{case_id}')
    def update_case(case_id: int, data: CaseUpdate, u=Depends(user), db=Depends(db_session, scope='function')):
        row = svc.get(db, Case, case_id)
        svc.access(db, u, row.project_id, True)
        result = save_case(db, row.project_id, data, row)
        svc.audit(db, u, row.project_id, 'case.updated', f'{row.id}:revision={row.revision}')
        return result

    @app.post('/api/projects/{project_id}/credentials', status_code=201)
    def credential(project_id: int, data: CredentialInput, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id, True)
        if not data.values or len(data.values) > 30 or any(not re.fullmatch(r'\w{1,60}', k) or not v or len(v)>2000 for k,v in data.values.items()):
            raise HTTPException(422, 'Use 1–30 nonempty named bindings, up to 2000 characters each')
        row = Credential(project_id=project_id, name=data.name, encrypted=encrypt(data.values, settings))
        db.add(row)
        db.flush()
        svc.audit(db, u, project_id, 'credential.created', str(row.id))
        return svc.public(row)

    @app.get('/api/devices')
    def devices(u=Depends(user), db=Depends(db_session, scope='function')):
        now = time.time()
        return [svc.device_status(d, now) for d in db.scalars(select(Device).order_by(Device.id))]

    @app.get('/api/system/status')
    def system_status(u=Depends(user), db=Depends(db_session, scope='function')):
        db.execute(select(1))
        rows = [svc.device_status(d) for d in db.scalars(select(Device))]
        parser = shutil.which('aapt2') or shutil.which('aapt')
        return {'status': 'ok', 'mode': 'demo' if settings.demo else 'local' if settings.local else 'team',
                'started_at': started_at, 'uptime_seconds': round(time.time()-started_at),
                'database': {'status': 'ok', 'backend': engine.dialect.name},
                'apk_parser': {'available': bool(parser), 'tool': Path(parser).name if parser else None},
                'devices': {'total': len(rows), 'online': sum(d['online'] for d in rows),
                            'ready': sum(d['connection_status'] == 'ready' for d in rows),
                            'quarantined': sum(d['quarantined'] for d in rows)},
                'worker_ids': sorted({d['worker_id'] for d in rows if d['online']})}

    @app.post('/api/devices/{device_id}/recover')
    def recover(device_id: int, u=Depends(admin), db=Depends(db_session, scope='function')):
        device = db.scalar(select(Device).where(Device.id == device_id).with_for_update())
        if not device:
            raise HTTPException(404, 'Device not found')
        if device.busy_run_id:
            raise HTTPException(409, 'Device is busy')
        device.quarantined = False
        svc.audit(db, u, None, 'device.recovered', f'{device.serial}; operator verified old worker stopped')
        return svc.public(device)

    @app.post('/api/projects/{project_id}/runs', status_code=201)
    def runs(project_id: int, data: RunInput, u=Depends(user), db=Depends(db_session, scope='function')):
        return [svc.public(r) for r in svc.create_runs(db, u, project_id, data, settings)]

    def visible_run(db, u, run_id, edit=False):
        run = svc.get(db, Run, run_id)
        svc.access(db, u, run.project_id, edit)
        return run

    @app.get('/api/runs/{run_id}')
    def run_detail(run_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        return svc.report(db, visible_run(db, u, run_id))

    @app.post('/api/runs/{run_id}/cancel')
    def cancel(run_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        run = visible_run(db, u, run_id, True)
        if run.status not in svc.TERMINAL:
            run.cancel_requested = True
            if run.status == 'queued':
                run.status, run.finished_at = 'cancelled', time.time()
                if run.replay_bug_id:
                    run.replay_outcome = 'blocked'
        svc.audit(db, u, run.project_id, 'run.cancelled', str(run.id))
        return svc.public(run)

    @app.get('/api/bugs/{bug_id}')
    def bug_detail(bug_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        bug = svc.get(db, Bug, bug_id)
        svc.access(db, u, bug.project_id)
        return {'bug': svc.public(bug), 'occurrences': [svc.public(r) for r in db.scalars(select(Occurrence).where(Occurrence.bug_id==bug.id))],
                'replays': [svc.public(r) for r in db.scalars(select(Run).where(Run.replay_bug_id==bug.id).order_by(Run.id.desc()))]}

    @app.patch('/api/bugs/{bug_id}')
    def update_bug(bug_id: int, data: BugInput, u=Depends(user), db=Depends(db_session, scope='function')):
        bug = svc.get(db, Bug, bug_id)
        svc.access(db, u, bug.project_id, True)
        for k, v in data.model_dump().items():
            setattr(bug, k, v)
        svc.audit(db, u, bug.project_id, 'bug.updated', f'{bug.id}:{data.status}:{data.note}')
        return svc.public(bug)

    @app.post('/api/bugs/{bug_id}/replay', status_code=201)
    def replay(bug_id: int, data: ReplayInput, u=Depends(user), db=Depends(db_session, scope='function')):
        bug = svc.get(db, Bug, bug_id)
        svc.access(db, u, bug.project_id, True)
        query = select(Occurrence).where(Occurrence.bug_id == bug.id)
        if data.occurrence_id:
            query = query.where(Occurrence.id == data.occurrence_id)
        occurrence = db.scalar(query.order_by(Occurrence.id.desc()))
        if not occurrence:
            raise HTTPException(404, 'Occurrence not found')
        return svc.public(svc.replay(db, u, bug, occurrence, data.version_id, settings))

    @app.get('/api/runs/{run_id}/report.html', response_class=HTMLResponse)
    def html_report(run_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        context = svc.report(db, visible_run(db, u, run_id))
        images = {}
        budget = 20 * 1024 * 1024
        for artifact in db.scalars(select(Artifact).where(Artifact.run_id == run_id, Artifact.kind == 'screenshot')):
            if artifact.size <= budget:
                images[artifact.sequence] = 'data:image/png;base64,' + base64.b64encode(Path(artifact.path).read_bytes()).decode()
                budget -= artifact.size
        return templates.get_template('report.html').render(**context, images=images)

    @app.get('/api/runs/{run_id}/report.csv')
    def csv_report(run_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        context = svc.report(db, visible_run(db, u, run_id))
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(['run_id', 'case_key', 'status', 'expected', 'actual', 'rule'])
        def safe(value):
            value = str(value)
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value
        for r in context['results']:
            writer.writerow([run_id] + [safe(r[k]) for k in ('case_key', 'status', 'expected', 'actual', 'rule')])
        return Response('\ufeff'+stream.getvalue(), media_type='text/csv; charset=utf-8', headers={'Content-Disposition':f'attachment; filename="run-{run_id}.csv"'})

    @app.get('/api/artifacts/{artifact_id}')
    def artifact(artifact_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        row = svc.get(db, Artifact, artifact_id)
        visible_run(db, u, row.run_id)
        if not Path(row.path).is_file():
            raise HTTPException(404, '证据文件缺失；历史执行结果仍保留')
        media = {'screenshot':'image/png', 'hierarchy':'text/plain', 'log':'text/plain'}[row.kind]
        return FileResponse(row.path, media_type=media)

    @app.get('/api/artifacts/{artifact_id}/preview')
    def artifact_preview(artifact_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        row = svc.get(db, Artifact, artifact_id)
        visible_run(db, u, row.run_id)
        if row.kind not in {'hierarchy', 'log'}:
            raise HTTPException(422, '此证据使用图片预览')
        try:
            with Path(row.path).open('rb') as stream:
                raw = stream.read(65537)
        except FileNotFoundError:
            raise HTTPException(404, '证据文件缺失；历史执行结果仍保留')
        return {'id': row.id, 'kind': row.kind, 'sequence': row.sequence,
                'text': raw[:65536].decode('utf-8', errors='replace'),
                'truncated': len(raw) > 65536, 'size': row.size, 'sha256': row.sha256}

    @app.get('/api/projects/{project_id}/audit')
    def audit_log(project_id: int, u=Depends(user), db=Depends(db_session, scope='function')):
        svc.access(db, u, project_id)
        return [svc.public(r) for r in db.scalars(select(Audit).where(Audit.project_id==project_id).order_by(Audit.id.desc()).limit(200))]

    @app.post('/api/worker/register', dependencies=[Depends(worker)])
    def register(data: RegisterInput, db=Depends(db_session, scope='function')):
        for d in db.scalars(select(Device).where(Device.worker_id == data.worker_id)):
            d.online = False
        for item in data.devices:
            if item.kind == 'demo' and not settings.demo:
                raise HTTPException(422, 'Demo devices disabled in team mode')
            device = db.scalar(select(Device).where(Device.serial == item.serial))
            if device and device.worker_id != data.worker_id:
                raise HTTPException(409, 'Device is registered to another worker')
            if not device:
                device = Device(worker_id=data.worker_id, **item.model_dump())
                db.add(device)
            for k,v in item.model_dump().items():
                setattr(device, k, v)
            device.seen_at = time.time()
        return {'ok': True}

    @app.post('/api/worker/claim', dependencies=[Depends(worker)])
    def worker_claim(data: ClaimInput, db=Depends(db_session, scope='function')):
        return svc.claim(db, data.worker_id, settings)

    @app.post('/api/worker/runs/{run_id}/heartbeat')
    def heartbeat(run_id: int, pair=Depends(lease), db=Depends(db_session, scope='function')):
        run, device = pair
        device.lease_until, device.seen_at = time.time()+settings.lease_seconds, time.time()
        expired = time.time() > run.started_at + run.snapshot['config']['timeout_seconds']
        return {'cancel': run.cancel_requested, 'deadline_expired': expired}

    @app.get('/api/worker/runs/{run_id}/apk')
    def worker_apk(run_id: int, pair=Depends(lease), db=Depends(db_session, scope='function')):
        version = svc.get(db, Version, pair[0].version_id)
        if version.kind == 'demo':
            raise HTTPException(422, 'Demo has no APK')
        return FileResponse(version.path, media_type='application/vnd.android.package-archive')

    @app.post('/api/worker/runs/{run_id}/events', status_code=201)
    def worker_event(run_id: int, data: EventInput, pair=Depends(lease), db=Depends(db_session, scope='function')):
        run, _ = pair
        existing = db.scalar(select(Event).where(Event.run_id == run_id, Event.sequence == data.sequence))
        if existing:
            return svc.public(existing)
        value = redact(data.model_dump(), decrypt(run.secrets_encrypted, settings).values())
        if value['action'].get('action') == 'input':
            value['action']['value'] = '[REDACTED]'
        row = Event(run_id=run_id, **value)
        db.add(row)
        db.flush()
        return svc.public(row)

    @app.post('/api/worker/runs/{run_id}/artifacts', status_code=201)
    def worker_artifact(run_id: int, sequence: int = Form(...), kind: Literal['screenshot','hierarchy','log'] = Form(...),
                        file: UploadFile = File(...), pair=Depends(lease), db=Depends(db_session, scope='function')):
        content = file.file.read(settings.max_artifact_bytes+1)
        if len(content) > settings.max_artifact_bytes:
            raise HTTPException(413, 'Artifact exceeds 12 MiB')
        if not db.scalar(select(Event.id).where(Event.run_id == run_id, Event.sequence == sequence)):
            raise HTTPException(422, 'Upload an event before its artifacts')
        if kind == 'screenshot':
            from PIL import Image
            try:
                with Image.open(io.BytesIO(content)) as im:
                    if im.format != 'PNG' or im.width*im.height > 20000000:
                        raise ValueError('Expected bounded PNG')
                    im.verify()
            except Exception:
                raise HTTPException(422, 'Invalid PNG')
        else:
            content = redact(content.decode('utf-8', errors='replace'), decrypt(pair[0].secrets_encrypted, settings).values()).encode()
        sha = hashlib.sha256(content).hexdigest()
        old = db.scalar(select(Artifact).where(Artifact.run_id==run_id, Artifact.sequence==sequence, Artifact.kind==kind, Artifact.sha256==sha))
        if old:
            return svc.public(old)
        path = settings.storage / 'evidence' / str(run_id) / (uuid.uuid4().hex + ('.png' if kind=='screenshot' else '.txt'))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        row = Artifact(run_id=run_id, sequence=sequence, kind=kind, path=str(path), sha256=sha, size=len(content))
        db.add(row)
        db.flush()
        return svc.public(row)

    @app.post('/api/worker/runs/{run_id}/results', status_code=201)
    def worker_result(run_id: int, data: ResultInput, pair=Depends(lease), db=Depends(db_session, scope='function')):
        return svc.public(svc.result(db, pair[0], data, settings))

    @app.post('/api/worker/runs/{run_id}/finish')
    def worker_finish(run_id: int, data: FinishInput, pair=Depends(lease), db=Depends(db_session, scope='function')):
        note = redact(data.note, decrypt(pair[0].secrets_encrypted, settings).values())
        svc.finish(db, *pair, data.status, note)
        return svc.public(pair[0])

    @app.post('/api/demo/seed', status_code=201)
    def demo_seed(u=Depends(admin), db=Depends(db_session, scope='function')):
        if not settings.demo:
            raise HTTPException(404, 'Demo is disabled')
        from .demo import seed
        return seed(db, u)

    from .batches import register_routes
    register_routes(app, user, db_session, settings)
    return app
