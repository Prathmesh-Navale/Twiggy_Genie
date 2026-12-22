"""Add explicit spice preference and collaborative carts."""
import sqlalchemy as sa
from alembic import op

from app.models.groups import GroupCart, GroupEdit, GroupInvite, GroupItem, GroupMember

revision = "0003_preferences_and_groups"
down_revision = "0002_genie_turns"
branch_labels = None
depends_on = None

TABLES = (GroupCart, GroupMember, GroupItem, GroupInvite, GroupEdit)


def upgrade():
    bind = op.get_bind()
    if "prefer_spicy" not in {column["name"] for column in sa.inspect(bind).get_columns("user_profiles")}:
        op.add_column("user_profiles", sa.Column("prefer_spicy", sa.Boolean(), nullable=True))
    for model in TABLES:
        model.__table__.create(bind=bind, checkfirst=True)


def downgrade():
    for model in reversed(TABLES):
        model.__table__.drop(bind=op.get_bind(), checkfirst=True)
    with op.batch_alter_table("user_profiles") as batch:
        batch.drop_column("prefer_spicy")
