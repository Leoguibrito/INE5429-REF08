"""Changing native/container transport must not rotate or overwrite credentials."""
import pytest
from urllib.parse import urlsplit
from scripts.bootstrap import compose_transport

@pytest.mark.parametrize('suffix', ['@db:5432/minicic', '@/minicic?host=%2Fprivate%2Fsocket&port=55517'])
def test_container_transport_preserves_credentials_and_input(suffix):
    original = {'DATABASE_URL':'postgresql+psycopg://reader:opaque%2Bvalue'+suffix,
                'ADMIN_DATABASE_URL':'postgresql+psycopg://admin:other%2Bvalue'+suffix,
                'EQUIPE':'a'}
    snapshot = original.copy()
    result = compose_transport(original)
    assert original == snapshot and result['EQUIPE'] == 'a'
    for key in ('DATABASE_URL','ADMIN_DATABASE_URL'):
        assert urlsplit(result[key]).hostname == 'db'
        assert urlsplit(result[key]).port == 5432
        assert not urlsplit(result[key]).query
        assert urlsplit(result[key]).username == urlsplit(original[key]).username
        assert urlsplit(result[key]).password == urlsplit(original[key]).password
