"""Add knowledge document review lifecycle."""
from alembic import op
import sqlalchemy as sa

revision = "0027_knowledge_review"
down_revision = "0026_extract_diag"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("knowledge_documents")}
    if "lifecycle_status" not in columns:
        op.add_column("knowledge_documents", sa.Column("lifecycle_status", sa.String(length=24), nullable=False, server_default=sa.text("'pending_review'")))
    else:
        op.alter_column("knowledge_documents", "lifecycle_status", server_default=sa.text("'pending_review'"))
    if "reviewed_by_user_id" not in columns:
        op.add_column("knowledge_documents", sa.Column("reviewed_by_user_id", sa.Uuid(), nullable=True))
        op.create_foreign_key("fk_knowledge_documents_reviewer", "knowledge_documents", "users", ["reviewed_by_user_id"], ["id"], ondelete="SET NULL")
    if "reviewed_at" not in columns:
        op.add_column("knowledge_documents", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    if "review_note" not in columns:
        op.add_column("knowledge_documents", sa.Column("review_note", sa.String(length=1000), nullable=True))


def downgrade():
    op.drop_constraint("fk_knowledge_documents_reviewer", "knowledge_documents", type_="foreignkey")
    op.drop_column("knowledge_documents", "review_note")
    op.drop_column("knowledge_documents", "reviewed_at")
    op.drop_column("knowledge_documents", "reviewed_by_user_id")
    op.drop_column("knowledge_documents", "lifecycle_status")
