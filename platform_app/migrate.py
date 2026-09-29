"""Explicit upgrades: stop services, then python -m platform_app.migrate."""
import argparse
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3
from sqlalchemy import create_engine, inspect
from alembic import command
from alembic.config import Config

HEAD = '0002'

def upgrade_database(engine, adopt=False):
    with engine.begin() as connection:
        cfg = Config()
        cfg.set_main_option('script_location', str(Path(__file__).resolve().parents[1] / 'migrations'))
        cfg.attributes['connection'] = connection
        tables = set(inspect(connection).get_table_names())
        if tables and 'alembic_version' not in tables:
            if not adopt:
                raise RuntimeError('Existing database needs a backup and explicit migration: python -m platform_app.migrate')
            from migrations.legacy_schema import Base
            expected = set(Base.metadata.tables)
            if tables != expected:
                raise RuntimeError('Unrecognized legacy schema; migration stopped')
            for name, table in Base.metadata.tables.items():
                actual = {c['name'] for c in inspect(connection).get_columns(name)}
                if actual != set(table.columns.keys()):
                    raise RuntimeError('Legacy column mismatch: ' + name)
            command.stamp(cfg, '0001')
        command.upgrade(cfg, 'head')

def ensure_database(engine):
    tables = inspect(engine).get_table_names()
    if not tables:
        upgrade_database(engine)
        return
    from sqlalchemy import text
    with engine.connect() as conn:
        revision = conn.execute(text('SELECT version_num FROM alembic_version')).scalar() if 'alembic_version' in tables else None
    if revision != HEAD:
        raise RuntimeError('Database upgrade required. Stop services, back up, and run python -m platform_app.migrate')

def main():
    from .config import Settings
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup-dir',type=Path,default=Path('../quality-lab-backups'))
    parser.add_argument('--postgres-backup-confirmed',action='store_true')
    args = parser.parse_args()
    settings = Settings()
    engine = create_engine(settings.database_url)
    if engine.url.get_backend_name() != 'sqlite' and not args.postgres_backup_confirmed:
        parser.error('Back up PostgreSQL, storage and the encryption key; then use --postgres-backup-confirmed')
    backup = args.backup_dir.resolve() / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    if backup.is_relative_to(settings.storage.resolve()):
        parser.error('Backup destination must be outside storage')
    backup.mkdir(parents=True)
    if settings.storage.exists():
        shutil.copytree(settings.storage, backup / 'storage')
    if engine.url.get_backend_name() == 'sqlite' and Path(engine.url.database).exists():
        with sqlite3.connect(engine.url.database) as source, sqlite3.connect(backup / 'database.sqlite3') as dest:
            source.backup(dest)
    print('Backup:',backup)
    upgrade_database(engine,adopt=True)
    print('Schema:',HEAD)
    engine.dispose()

if __name__ == '__main__':
    main()
