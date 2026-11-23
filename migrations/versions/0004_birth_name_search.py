"""Index the birth name without changing canonical population files/hashes."""
from alembic import op
import sqlalchemy as sa
from minicic.normalization import normalize_name

revision = '0004_birth_name_search'
down_revision = '0003_family'
branch_labels = depends_on = None


def upgrade():
    op.add_column('pessoas', sa.Column('nome_nascimento_normalizado', sa.String(200), nullable=True))
    connection = op.get_bind()
    people = connection.execute(sa.text('SELECT id, nome, nome_nascimento FROM pessoas')).mappings().all()
    if people:
        connection.execute(sa.text('UPDATE pessoas SET nome_nascimento_normalizado=:normalized WHERE id=:pid'),
            [{'pid': p['id'], 'normalized': normalize_name(p['nome_nascimento'] or p['nome'])} for p in people])
    op.create_index('ix_pessoas_nome_nascimento_normalizado', 'pessoas', ['nome_nascimento_normalizado'])
    op.create_index('ix_pessoas_nome_nascimento_trgm', 'pessoas', ['nome_nascimento_normalizado'],
        postgresql_using='gin', postgresql_ops={'nome_nascimento_normalizado': 'gin_trgm_ops'})


def downgrade():
    op.drop_index('ix_pessoas_nome_nascimento_trgm', table_name='pessoas')
    op.drop_index('ix_pessoas_nome_nascimento_normalizado', table_name='pessoas')
    op.drop_column('pessoas', 'nome_nascimento_normalizado')
