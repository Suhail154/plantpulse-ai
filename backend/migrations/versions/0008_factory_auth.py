"""Add authentication and factory isolation to maintenance knowledge."""

import uuid

from alembic import op
import sqlalchemy as sa

revision = "0008_factory_auth"
down_revision = "0007_document_versioning"
branch_labels = None
depends_on = None

LEGACY_FACTORY_ID = "00000000-0000-0000-0000-000000000001"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("factories"):
        op.create_table(
            "factories",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("slug", sa.String(100), nullable=False, unique=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_factories_slug", "factories", ["slug"], unique=True)

    if not inspector.has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("factory_id", sa.Uuid(), sa.ForeignKey("factories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("email", sa.String(255), nullable=False, unique=True),
            sa.Column("full_name", sa.String(160), nullable=False),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("role", sa.String(40), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_users_factory_id", "users", ["factory_id"])
        op.create_index("ix_users_email", "users", ["email"], unique=True)

    bind.execute(
        sa.text(
            "INSERT INTO factories (id, name, slug, is_active) "
            "VALUES (:id, 'Legacy unassigned data', 'legacy-unassigned', TRUE) "
            "ON CONFLICT (id) DO NOTHING"
        ),
        {"id": uuid.UUID(LEGACY_FACTORY_ID)},
    )

    for table in ("knowledge_documents", "knowledge_ingestion_jobs"):
        if not inspector.has_table(table):
            continue
        columns = {column["name"] for column in sa.inspect(bind).get_columns(table)}
        if "factory_id" not in columns:
            op.add_column(table, sa.Column("factory_id", sa.Uuid(), nullable=True))
            op.create_foreign_key(
                f"fk_{table}_factory_id",
                table,
                "factories",
                ["factory_id"],
                ["id"],
                ondelete="CASCADE",
            )
            op.execute(
                sa.text(f"UPDATE {table} SET factory_id = :factory_id WHERE factory_id IS NULL")
                .bindparams(factory_id=uuid.UUID(LEGACY_FACTORY_ID))
            )
            op.alter_column(table, "factory_id", nullable=False)
            op.create_index(f"ix_{table}_factory_id", table, ["factory_id"])

    if inspector.has_table("knowledge_documents"):
        unique_constraints = sa.inspect(bind).get_unique_constraints("knowledge_documents")
        legacy_hash_constraint = next(
            (item["name"] for item in unique_constraints if item.get("column_names") == ["content_sha256"]),
            None,
        )
        if legacy_hash_constraint:
            op.drop_constraint(legacy_hash_constraint, "knowledge_documents", type_="unique")
        if not any(
            item.get("column_names") == ["factory_id", "content_sha256"]
            for item in sa.inspect(bind).get_unique_constraints("knowledge_documents")
        ):
            op.create_unique_constraint(
                "uq_knowledge_document_factory_hash",
                "knowledge_documents",
                ["factory_id", "content_sha256"],
            )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("knowledge_ingestion_jobs", "knowledge_documents"):
        if inspector.has_table(table):
            columns = {column["name"] for column in inspector.get_columns(table)}
            if "factory_id" in columns:
                op.drop_index(f"ix_{table}_factory_id", table_name=table)
                op.drop_constraint(f"fk_{table}_factory_id", table, type_="foreignkey")
                op.drop_column(table, "factory_id")
    if inspector.has_table("users"):
        op.drop_index("ix_users_email", table_name="users")
        op.drop_index("ix_users_factory_id", table_name="users")
        op.drop_table("users")
    if inspector.has_table("factories"):
        op.drop_index("ix_factories_slug", table_name="factories")
        op.drop_table("factories")
