"""Approximate search and append-only application audit."""
from alembic import op
import sqlalchemy as sa
revision = "0002_partial3"
down_revision = "0001_initial"
branch_labels = depends_on = None

def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE INDEX ix_pessoas_trgm ON pessoas USING gin (nome_normalizado gin_trgm_ops)")
    op.create_table("auditoria",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("horario", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ator_id", sa.String(128), nullable=False),
        sa.Column("operacao", sa.String(128), nullable=False),
        sa.Column("status", sa.Integer, nullable=False),
        sa.Column("duracao_ms", sa.Float, nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("trace_id", sa.String(32), nullable=False))
    op.create_index("ix_auditoria_horario", "auditoria", ["horario"])

def downgrade():
    op.drop_table("auditoria")
    op.drop_index("ix_pessoas_trgm", table_name="pessoas")
