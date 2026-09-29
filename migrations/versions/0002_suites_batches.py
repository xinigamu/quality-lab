from alembic import op
import sqlalchemy as sa
revision = '0002'
down_revision = '0001'

def upgrade():
    op.create_table('suites',
        sa.Column('id',sa.Integer(),primary_key=True),
        sa.Column('project_id',sa.Integer(),sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('name',sa.String(160),nullable=False),
        sa.Column('description',sa.Text(),nullable=False),
        sa.Column('case_ids',sa.JSON(),nullable=False),
        sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('archived',sa.Boolean(),nullable=False))
    op.create_index('ix_suites_project_id','suites',['project_id'])
    op.create_table('run_batches',
        sa.Column('id',sa.Integer(),primary_key=True),
        sa.Column('project_id',sa.Integer(),sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('name',sa.String(160),nullable=False),
        sa.Column('suite_snapshot',sa.JSON(),nullable=False),
        sa.Column('source_batch_id',sa.Integer(),nullable=True),
        sa.Column('created_by',sa.Integer(),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('created_at',sa.Float(),nullable=False))
    op.create_index('ix_run_batches_project_id','run_batches',['project_id'])
    # SQLite supports nullable column ADD without rebuilding the evidence-bearing runs table.
    op.add_column('runs',sa.Column('batch_id',sa.Integer(),nullable=True))
    op.add_column('runs',sa.Column('source_run_id',sa.Integer(),nullable=True))
    op.create_index('ix_runs_batch_id','runs',['batch_id'])
    if op.get_bind().dialect.name != 'sqlite':
        op.create_foreign_key('fk_runs_batch','runs','run_batches',['batch_id'],['id'])

def downgrade():
    raise RuntimeError('Restore the pre-upgrade backup for rollback')
