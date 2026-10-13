"""Configuração explícita, sem credenciais padrão no código."""

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    auth_file: Path | str

    @classmethod
    def from_env(cls) -> "Settings":
        database_url = os.environ.get("DATABASE_URL")
        auth_file = os.environ.get("MINICIC_AUTH_FILE")
        if not database_url or not auth_file:
            raise RuntimeError("Defina DATABASE_URL e MINICIC_AUTH_FILE.")
        return cls(database_url=database_url, auth_file=Path(auth_file))
