import time
from sqlalchemy import String, Text, Integer, Float, Boolean, JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    admin: Mapped[bool] = mapped_column(Boolean, default=False)


class LoginSession(Base):
    __tablename__ = 'login_sessions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    csrf_hash: Mapped[str] = mapped_column(String(64))
    expires: Mapped[float] = mapped_column(Float)


class Project(Base):
    __tablename__ = 'projects'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Member(Base):
    __tablename__ = 'members'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default='editor')


class Version(Base):
    __tablename__ = 'versions'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    package: Mapped[str] = mapped_column(String(250))
    version_name: Mapped[str] = mapped_column(String(120))
    version_code: Mapped[str] = mapped_column(String(40))
    sha256: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(250))
    path: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20), default='apk')
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Requirement(Base):
    __tablename__ = 'requirements'
    __table_args__ = (UniqueConstraint('project_id', 'code'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    code: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(250))
    module: Mapped[str] = mapped_column(String(100), default='通用')
    purpose: Mapped[str] = mapped_column(Text, default='')
    expected: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(4), default='P1')
    revision: Mapped[int] = mapped_column(Integer, default=1)


class Case(Base):
    __tablename__ = 'cases'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey('requirements.id'))
    title: Mapped[str] = mapped_column(String(250))
    spec: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer, default=1)


class Credential(Base):
    __tablename__ = 'credentials'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'))
    name: Mapped[str] = mapped_column(String(120))
    encrypted: Mapped[str] = mapped_column(Text)


class Device(Base):
    __tablename__ = 'devices'
    id: Mapped[int] = mapped_column(primary_key=True)
    serial: Mapped[str] = mapped_column(String(160), unique=True)
    worker_id: Mapped[str] = mapped_column(String(120))
    model: Mapped[str] = mapped_column(String(120))
    android: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20), default='adb')
    online: Mapped[bool] = mapped_column(Boolean, default=True)
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False)
    seen_at: Mapped[float] = mapped_column(Float, default=time.time)
    busy_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[float | None] = mapped_column(Float, nullable=True)


class Run(Base):
    __tablename__ = 'runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey('run_batches.id'), nullable=True, index=True)
    source_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey('versions.id'))
    device_id: Mapped[int] = mapped_column(ForeignKey('devices.id'))
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    status: Mapped[str] = mapped_column(String(30), default='queued', index=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    secrets_encrypted: Mapped[str] = mapped_column(Text, default='')
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str] = mapped_column(Text, default='')
    replay_bug_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    replay_outcome: Mapped[str | None] = mapped_column(String(30), nullable=True)


class Event(Base):
    __tablename__ = 'events'
    __table_args__ = (UniqueConstraint('run_id', 'sequence'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('runs.id'), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    case_key: Mapped[str] = mapped_column(String(80))
    action: Mapped[dict] = mapped_column(JSON)
    state_hash: Mapped[str] = mapped_column(String(64), default='')
    message: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Artifact(Base):
    __tablename__ = 'artifacts'
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('runs.id'), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)


class CaseResult(Base):
    __tablename__ = 'case_results'
    __table_args__ = (UniqueConstraint('run_id', 'case_key'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('runs.id'), index=True)
    case_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(30))
    actual: Mapped[str] = mapped_column(Text)
    expected: Mapped[str] = mapped_column(Text, default='')
    rule: Mapped[str] = mapped_column(String(250), default='')


class Bug(Base):
    __tablename__ = 'bugs'
    __table_args__ = (UniqueConstraint('project_id', 'package', 'fingerprint'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    package: Mapped[str] = mapped_column(String(250))
    fingerprint: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(250))
    kind: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(4), default='P1')
    status: Mapped[str] = mapped_column(String(30), default='open')
    note: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Occurrence(Base):
    __tablename__ = 'occurrences'
    __table_args__ = (UniqueConstraint('bug_id', 'result_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    bug_id: Mapped[int] = mapped_column(ForeignKey('bugs.id'), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('runs.id'))
    result_id: Mapped[int] = mapped_column(ForeignKey('case_results.id'))
    case_key: Mapped[str] = mapped_column(String(80))


class Audit(Base):
    __tablename__ = 'audit'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(120))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Suite(Base):
    __tablename__ = 'suites'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default='')
    case_ids: Mapped[list] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class RunBatch(Base):
    __tablename__ = 'run_batches'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    name: Mapped[str] = mapped_column(String(160))
    suite_snapshot: Mapped[dict] = mapped_column(JSON)
    source_batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
