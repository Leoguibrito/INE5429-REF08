"""Configuração explícita, sem credenciais padrão no código."""

from dataclasses import dataclass
import os
import re
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    auth_file: Path | str

    similarity_threshold: float = 0.30
    telemetry_dir: Path | str | None = None
    instance: str = "local"

    def __post_init__(self):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", self.instance):
            raise ValueError("Identificador de instância inválido.")
        if not 0.05 <= self.similarity_threshold <= 1.0:
            raise ValueError("Limiar fora do intervalo permitido.")

    @classmethod
    def from_env(cls) -> "Settings":
        database_url = os.environ.get("DATABASE_URL")
        auth_file = os.environ.get("MINICIC_AUTH_FILE")
        if not database_url or not auth_file:
            raise RuntimeError("Defina DATABASE_URL e MINICIC_AUTH_FILE.")
        return cls(database_url=database_url, auth_file=Path(auth_file),
                   similarity_threshold=float(os.environ.get("MINICIC_THRESHOLD", "0.30")),
                   telemetry_dir=os.environ.get("MINICIC_TELEMETRY_DIR"),
                   instance=os.environ.get("MINICIC_INSTANCE", "local"))
