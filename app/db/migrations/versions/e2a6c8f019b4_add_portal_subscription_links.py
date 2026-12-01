"""Add independently revocable portal links and their subscription clients."""

import sqlalchemy as sa
from alembic import op

revision = "e2a6c8f019b4"
down_revision = "c63e9a0427bd"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "subscription_access_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("subscription_token", sa.String(43), nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("encrypted_token", sa.Text(), nullable=False),
        sa.Column("issued_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.Column("ttl_seconds", sa.Integer(), nullable=False),
    )
    op.create_index("ix_subscription_access_links_user_id", "subscription_access_links", ["user_id"])
    op.create_index("ix_subscription_access_links_token_digest", "subscription_access_links", ["token_digest"], unique=True)
    op.create_table(
        "subscription_access_clients",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("link_id", sa.Integer(), sa.ForeignKey("subscription_access_links.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("user_agent", sa.String(512), nullable=False),
        sa.Column("client_name", sa.String(80), nullable=False),
        sa.Column("client_type", sa.String(32), nullable=True),
        sa.Column("device_name", sa.String(128), nullable=True),
        sa.Column("device_os", sa.String(128), nullable=True),
        sa.Column("device_id", sa.String(128), nullable=True),
        sa.Column("last_ip", sa.String(45), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("link_id", "fingerprint", name="uq_subscription_link_client"),
    )
    op.create_index("ix_subscription_access_clients_link_id", "subscription_access_clients", ["link_id"])


def downgrade():
    op.drop_table("subscription_access_clients")
    op.drop_table("subscription_access_links")
