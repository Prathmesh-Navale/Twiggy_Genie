"""Store completed Genie turns for idempotent retries."""
from alembic import op

from app.models import GenieTurn

revision = "0002_genie_turns"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    GenieTurn.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade():
    GenieTurn.__table__.drop(bind=op.get_bind(), checkfirst=True)
