"""S08 publication fencing and immutable result diagnostics.

Add nullable latest pointer and defaulted JSON diagnostics only. Existing jobs,
results, snapshots and confirmations are retained; no historical result is
relabelled or silently promoted. SQLite batch downgrade preserves remaining rows.
"""
from alembic import op
import sqlalchemy as sa
revision='0007_s08'
down_revision='0006_supplement_uniques'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('projects',sa.Column('latest_verification_job_id',sa.String(),nullable=True))
    op.add_column('check_results',sa.Column('diagnostics_json',sa.JSON(),nullable=False,server_default='{}'))

def downgrade():
    with op.batch_alter_table('check_results') as b:b.drop_column('diagnostics_json')
    with op.batch_alter_table('projects') as b:b.drop_column('latest_verification_job_id')
