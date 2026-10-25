"""Autenticação local por credenciais opacas e hashes SHA-256."""

from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError


class Actor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ator_id: str = Field(min_length=1, max_length=128)
    token_hash: str = Field(pattern=r"^[0-9a-fA-F]{64}$", repr=False)
    papeis: list[Literal["consulta", "auditoria"]] = Field(min_length=1)


def load_actors(auth_file: Path | str) -> tuple[Actor, ...]:
    """Fail closed without including file contents in errors."""
    try:
        actors = TypeAdapter(list[Actor]).validate_json(
            Path(auth_file).read_text(encoding="utf-8")
        )
        if not actors:
            raise ValueError("Empty credentials")
        if len({actor.ator_id for actor in actors}) != len(actors):
            raise ValueError("Duplicate actors")
        if len({actor.token_hash.lower() for actor in actors}) != len(actors):
            raise ValueError("Duplicate credentials")
    except (OSError, UnicodeError, ValueError, ValidationError):
        raise RuntimeError("Arquivo de autenticação ausente ou inválido.") from None
    return tuple(actors)


bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="CredencialLocal",
    description="Token Bearer opaco de laboratório; não é JWT.",
)


def authenticate(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
) -> Actor:
    if credentials is None:
        raise HTTPException(401, "credencial_invalida", headers={"WWW-Authenticate": "Bearer"})
    digest = sha256(credentials.credentials.encode("utf-8")).hexdigest()
    matched = None
    # Compare every configured hash, rather than returning on the first match.
    for actor in request.app.state.actors:
        if compare_digest(digest, actor.token_hash.lower()):
            matched = actor
    if matched is None:
        raise HTTPException(401, "credencial_invalida", headers={"WWW-Authenticate": "Bearer"})
    request.state.actor_id = matched.ator_id
    retry = request.app.state.limiter.check(matched.ator_id)
    if retry:
        raise HTTPException(429, "limite_excedido", headers={"Retry-After": str(retry)})
    return matched


def require_consulta(actor: Annotated[Actor, Depends(authenticate)]) -> Actor:
    if "consulta" not in actor.papeis:
        raise HTTPException(403, "acesso_negado")
    return actor


def require_auditoria(actor: Annotated[Actor, Depends(authenticate)]) -> Actor:
    if "auditoria" not in actor.papeis:
        raise HTTPException(403, "acesso_negado")
    return actor
