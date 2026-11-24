"""S09 durable staging ownership and operation audit; preserve all history.

Existing S07 published materials used pending files as current inputs. Backfill
only those exact file/hash/parse pins to active; untouched uploads remain pending.
This is input lifecycle migration, not evidence certification. New rule/config
hashes conservatively make old S08 results stale until explicitly recomputed.
"""
from alembic import op
import sqlalchemy as sa
revision='0008_s09'
down_revision='0007_s08'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('files',sa.Column('supplement_operation_id',sa.String(),nullable=True))
    op.add_column('supplement_operations',sa.Column('details_json',sa.JSON(),nullable=False,server_default='{}'))
    c=op.get_bind();m=sa.Table('materials',sa.MetaData(),autoload_with=c);f=sa.Table('files',sa.MetaData(),autoload_with=c)
    for material in c.execute(sa.select(m).where(m.c.artifact_state=='current')).mappings():
        for fid,pin in material['provenance_json'].get('pins',{}).items():
            if fid in material['file_ids_json']:
                c.execute(f.update().where(f.c.id==fid,f.c.project_id==material['project_id'],f.c.active_state=='pending',f.c.sha256==pin[0],f.c.current_parse_job_id==pin[1]).values(active_state='active'))


def downgrade():
    # Do not reverse active membership or delete historical materials/results.
    with op.batch_alter_table('supplement_operations') as b:b.drop_column('details_json')
    with op.batch_alter_table('files') as b:b.drop_column('supplement_operation_id')
