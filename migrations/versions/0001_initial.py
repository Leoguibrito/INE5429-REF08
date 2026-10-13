"""Modelo inicial de registros sintéticos.

Revision ID: 0001_initial
Revises: None
"""

from alembic import op
import sqlalchemy as sa


revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pessoas",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("nome", sa.String(200), nullable=False),
        sa.Column("nome_normalizado", sa.String(200), nullable=False),
        sa.Column("data_nascimento", sa.Date(), nullable=False),
    )
    op.create_index("ix_pessoas_nome_normalizado", "pessoas", ["nome_normalizado"])
    op.create_table(
        "serventias",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("nome", sa.String(200), nullable=False),
    )
    op.create_table(
        "atos",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tipo", sa.String(20), nullable=False),
        sa.Column("data_registro", sa.Date(), nullable=False),
        sa.Column("serventia_id", sa.String(64), sa.ForeignKey("serventias.id"), nullable=False),
        sa.CheckConstraint("tipo IN ('nascimento', 'casamento', 'obito')", name="ck_atos_tipo"),
    )
    op.create_index("ix_atos_serventia_id", "atos", ["serventia_id"])
    op.create_table(
        "participacoes",
        sa.Column("ato_id", sa.String(64), sa.ForeignKey("atos.id"), primary_key=True),
        sa.Column("pessoa_id", sa.String(64), sa.ForeignKey("pessoas.id"), primary_key=True),
        sa.Column("papel", sa.String(40), nullable=False),
    )
    op.create_index("ix_participacoes_pessoa_id", "participacoes", ["pessoa_id"])
    op.create_table(
        "eventos",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("ato_id", sa.String(64), sa.ForeignKey("atos.id"), nullable=False),
        sa.Column("tipo", sa.String(40), nullable=False),
        sa.Column("data_evento", sa.Date(), nullable=False),
        sa.Column("descricao", sa.String(500), nullable=False),
    )
    op.create_index("ix_eventos_ato_id", "eventos", ["ato_id"])


def downgrade() -> None:
    op.drop_table("eventos")
    op.drop_table("participacoes")
    op.drop_table("atos")
    op.drop_table("serventias")
    op.drop_table("pessoas")
