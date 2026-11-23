"""Repair S02's duplicate jobs constraint names without dropping either guarantee.

SQLite physically enforces both old unique indexes, but SQLAlchemy/Alembic can
collapse constraints sharing one name during reflection/autogeneration. This
makes check() vary with process/hash ordering even when the data are identical.
Rebuild from a complete reflected table with TWO explicitly distinct names;
retain rows, indexes, all FK/check constraints and job idempotency. Run while
API/workers are stopped, as for all SQLite batch migrations. No data is deleted.
"""
from alembic import op
import sqlalchemy as sa

revision = '0005_job_uniques'
down_revision = '0004_s07'
branch_labels = None
depends_on = None


def upgrade():
    bind=op.get_bind()
    table=sa.Table('jobs',sa.MetaData(),autoload_with=bind)
    # Do not drop by the ambiguous old name: that could drop the wrong unique.
    # copy_from replaces only the constraint definitions in the reconstruction.
    for constraint in list(table.constraints):
        if isinstance(constraint,sa.UniqueConstraint):table.constraints.remove(constraint)
    table.append_constraint(sa.UniqueConstraint('project_id','id',name='uq_jobs_project_id_id'))
    table.append_constraint(sa.UniqueConstraint('project_id','request_key',name='uq_jobs_project_id_request_key'))
    with op.batch_alter_table('jobs',copy_from=table,recreate='always'):
        pass


def downgrade():
    # Names alone carry no business data. Keep both distinct names on downgrade;
    # restoring the collision would reintroduce nondeterminism and risk data loss.
    # Older migrations can still drop the entire table on an empty/base rollback.
    pass
