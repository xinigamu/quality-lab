from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from .models import Base, User
from .security import digest


def init_database(settings):
    args = {'check_same_thread': False, 'timeout': 30} if settings.database_url.startswith('sqlite') else {}
    engine = create_engine(settings.database_url, connect_args=args, pool_pre_ping=True)
    if settings.database_url.startswith('sqlite'):
        @event.listens_for(engine, 'connect')
        def configure_sqlite(connection, record):
            connection.execute('PRAGMA foreign_keys=ON')
            connection.execute('PRAGMA journal_mode=WAL')
    from .migrate import ensure_database
    ensure_database(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as db:
        admin = db.scalar(select(User).where(User.name == 'admin'))
        if admin:
            admin.token_hash = digest(settings.admin_token)
        else:
            db.add(User(name='admin', token_hash=digest(settings.admin_token), admin=True))
    return engine, factory
