"""S04 companion frozen PDF for Word page parsing.

The target environment may not have LibreOffice.  A Word upload can carry an
optional already-rendered PDF; page numbers then refer to that immutable PDF.
Historical files keep NULL and are never silently relabelled as page-bound.
"""
from alembic import op
import sqlalchemy as sa

revision = '0009_s04_layout_pdf'
down_revision = '0008_s09'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('files', sa.Column('layout_storage_key', sa.String(), nullable=True))
    op.add_column('files', sa.Column('layout_sha256', sa.String(), nullable=True))
    op.add_column('files', sa.Column('layout_original_name', sa.String(), nullable=True))


def downgrade():
    # The PDF is an input to page-bound citations. Dropping it would make the
    # association unrecoverable, so refuse when any file still references one.
    connection = op.get_bind()
    if connection.execute(sa.text('SELECT count(*) FROM files WHERE layout_storage_key IS NOT NULL')).scalar():
        raise RuntimeError('Preserve companion layout PDFs before downgrading S04')
    with op.batch_alter_table('files') as batch:
        batch.drop_column('layout_original_name')
        batch.drop_column('layout_sha256')
        batch.drop_column('layout_storage_key')
