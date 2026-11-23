"""Repair the other S02 first-column naming collision, preserving all operations.

The same hash-order reflection ambiguity as jobs also affects supplement_operations.
Both old uniqueness rules remain enforced; only their names change. Copy all
reflected columns/indexes/FKs/checks. No historical operation or material is lost.
Run with API/workers stopped, as for existing SQLite batch migrations.
"""
from alembic import op
import sqlalchemy as sa

revision='0006_supplement_uniques'
down_revision='0005_job_uniques'
branch_labels=None
depends_on=None


def upgrade():
    table=sa.Table('supplement_operations',sa.MetaData(),autoload_with=op.get_bind())
    for constraint in list(table.constraints):
        if isinstance(constraint,sa.UniqueConstraint):table.constraints.remove(constraint)
    for columns in [('project_id','id'),('project_id','request_key')]:
        table.append_constraint(sa.UniqueConstraint(*columns,name='uq_supplement_operations_'+'_'.join(columns)))
    with op.batch_alter_table('supplement_operations',copy_from=table,recreate='always'):
        pass


def downgrade():
    # Keep both names distinct; restoring the collision would restore nondeterminism.
    # No schema/data semantics changed; base downgrade can still drop the table.
    pass
