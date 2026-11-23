"""Additive synthetic biological/adoptive family graph.

Revision ID: 0003_family
Revises: 0002_partial3
"""
from alembic import op
import sqlalchemy as sa
revision='0003_family'
down_revision='0002_partial3'
branch_labels=depends_on=None


def upgrade():
    op.add_column('pessoas',sa.Column('nome_nascimento',sa.String(200),nullable=True))
    op.execute('UPDATE pessoas SET nome_nascimento = nome')
    op.drop_constraint('ck_atos_tipo','atos',type_='check')
    op.create_check_constraint('ck_atos_tipo','atos',"tipo IN ('nascimento','casamento','obito','uniao_estavel')")
    op.create_table('filiacoes',
        sa.Column('filho_id',sa.String(64),sa.ForeignKey('pessoas.id'),primary_key=True),
        sa.Column('responsavel_id',sa.String(64),sa.ForeignKey('pessoas.id'),primary_key=True),
        sa.Column('natureza',sa.String(16),primary_key=True),
        sa.Column('papel',sa.String(20),nullable=False),
        sa.Column('data_inicio',sa.Date(),nullable=False),
        sa.Column('ato_id',sa.String(64),sa.ForeignKey('atos.id'),nullable=False),
        sa.CheckConstraint('filho_id <> responsavel_id',name='ck_filiacao_distinta'),
        sa.CheckConstraint("(natureza = 'biologica' AND papel IN ('genitora','genitor')) OR (natureza = 'adotiva' AND papel IN ('adotante1','adotante2'))",name='ck_filiacao_natureza_papel'),
        sa.UniqueConstraint('filho_id','natureza','papel',name='uq_filiacao_papel'))
    op.create_index('ix_filiacoes_responsavel_id','filiacoes',['responsavel_id'])
    op.create_index('ix_filiacoes_ato_id','filiacoes',['ato_id'])
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='minicic_reader') THEN GRANT SELECT ON filiacoes TO minicic_reader; END IF; END $$")


def downgrade():
    # Do not silently destroy the new domain when reverting a migration.
    conn=op.get_bind()
    if conn.execute(sa.text("SELECT EXISTS(SELECT 1 FROM filiacoes) OR EXISTS(SELECT 1 FROM atos WHERE tipo='uniao_estavel')")).scalar_one():
        raise RuntimeError('Downgrade recusado: domínio familiar presente.')
    op.drop_table('filiacoes')
    op.drop_constraint('ck_atos_tipo','atos',type_='check')
    op.create_check_constraint('ck_atos_tipo','atos',"tipo IN ('nascimento','casamento','obito')")
    op.drop_column('pessoas','nome_nascimento')
