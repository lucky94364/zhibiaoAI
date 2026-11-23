"""S06 requirement generations, provenance and V2.1 business attributes."""
from alembic import op
import sqlalchemy as sa

revision = '0003_s06'
down_revision = '0002_s04'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('projects', sa.Column('latest_requirement_job_id', sa.String(), nullable=True))
    op.add_column('projects', sa.Column('current_requirement_job_id', sa.String(), nullable=True))
    with op.batch_alter_table('requirements') as batch:
        batch.add_column(sa.Column('requirement_domain', sa.String(), nullable=False, server_default='unknown'))
        batch.add_column(sa.Column('handling_type', sa.String(), nullable=False, server_default='unknown'))
        batch.add_column(sa.Column('proof_forms_json', sa.JSON(), nullable=False, server_default='[]'))
        batch.add_column(sa.Column('extraction_job_id', sa.String(), nullable=True))
        batch.add_column(sa.Column('provenance_json', sa.JSON(), nullable=False, server_default='{}'))
        batch.create_foreign_key('fk_requirements_project_id_jobs', 'jobs', ['project_id','extraction_job_id'], ['project_id','id'])
        batch.create_index('ix_requirements_extraction', ['project_id','extraction_job_id'])


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM requirements WHERE extraction_job_id IS NOT NULL')).scalar():
        raise RuntimeError('S06 contains immutable requirement history; archive before downgrade')
    with op.batch_alter_table('requirements') as batch:
        batch.drop_index('ix_requirements_extraction')
        batch.drop_constraint('fk_requirements_project_id_jobs', type_='foreignkey')
        for name in ['provenance_json','extraction_job_id','proof_forms_json','handling_type','requirement_domain']:
            batch.drop_column(name)
    op.drop_column('projects','current_requirement_job_id')
    op.drop_column('projects','latest_requirement_job_id')
