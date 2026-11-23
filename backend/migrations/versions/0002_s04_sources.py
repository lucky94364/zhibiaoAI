"""S04 source anchors and page metadata."""
from alembic import op
import sqlalchemy as sa
revision = '0002_s04'
down_revision = '0001_s02'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('files', sa.Column('page_count', sa.Integer(), nullable=True))
    with op.batch_alter_table('source_blocks') as batch:
        batch.alter_column('page_index', existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column('document_artifact_id', sa.String(), nullable=True))
        batch.add_column(sa.Column('native_anchor_json', sa.JSON(), nullable=True))
        batch.add_column(sa.Column('visual_asset_id', sa.String(), nullable=True))

def downgrade():
    # Native-only anchors cannot safely be relabelled as physical pages.
    connection = op.get_bind()
    if connection.execute(sa.text('SELECT count(*) FROM source_blocks WHERE page_index IS NULL')).scalar():
        raise RuntimeError('Preserve native-only sources before downgrading S04')
    with op.batch_alter_table('source_blocks') as batch:
        batch.drop_column('visual_asset_id')
        batch.drop_column('native_anchor_json')
        batch.drop_column('document_artifact_id')
        batch.alter_column('page_index', existing_type=sa.Integer(), nullable=False)
    op.drop_column('files', 'page_count')
