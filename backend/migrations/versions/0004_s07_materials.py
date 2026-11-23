"""S07 immutable artifacts and human-confirmed relationships.

Append columns with neutral defaults so S02 rows/facts/hashes remain intact;
legacy rows are not automatically activated or confirmed. Nullable extraction_job
supports honest manual-group provenance, never a fabricated AI run. Downgrade
refuses to discard S07 history. Constraint-name repair is a separate revision.
"""
from alembic import op
import sqlalchemy as sa

revision = '0004_s07'
down_revision = '0003_s06'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('files', sa.Column('latest_material_job_id', sa.String(), nullable=True))
    with op.batch_alter_table('materials') as batch:
        batch.alter_column('extraction_job_id', existing_type=sa.String(), nullable=True)
        for name,typ,default in [('title',sa.String(),'历史材料'),('labels_json',sa.JSON(),'[]'),
            ('source_block_ids_json',sa.JSON(),'[]'),('visual_asset_ids_json',sa.JSON(),'[]'),
            ('questions_json',sa.JSON(),'[]'),('relation_kind',sa.String(),'atomic'),
            ('group_members_json',sa.JSON(),'[]'),('provenance_json',sa.JSON(),'{}')]:
            batch.add_column(sa.Column(name,typ,nullable=False,server_default=default))
        batch.add_column(sa.Column('canonical_member_id',sa.String(),nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM materials WHERE provenance_json != '{}'" )).scalar():
        raise RuntimeError('S07 contains immutable material history; archive before downgrade')
    with op.batch_alter_table('materials') as batch:
        for name in ['title','labels_json','source_block_ids_json','visual_asset_ids_json','questions_json','relation_kind','group_members_json','canonical_member_id','provenance_json']:
            batch.drop_column(name)
        batch.alter_column('extraction_job_id', existing_type=sa.String(), nullable=False)
    op.drop_column('files','latest_material_job_id')
