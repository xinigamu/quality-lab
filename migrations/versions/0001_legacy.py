"""Frozen original schema; existing databases are validated before adoption."""
from alembic import op
from migrations.legacy_schema import Base
revision = '0001'
down_revision = None

def upgrade():
    Base.metadata.create_all(op.get_bind())

def downgrade():
    raise RuntimeError('Restore the pre-upgrade backup for rollback')
