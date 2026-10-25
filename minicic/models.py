"""Modelo relacional do protótipo; migrações são executadas pelo operador."""

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, Float, Integer, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Pessoa(Base):
    __tablename__ = "pessoas"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    nome: Mapped[str] = mapped_column(String(200))
    nome_normalizado: Mapped[str] = mapped_column(String(200), index=True)
    data_nascimento: Mapped[date] = mapped_column(Date)


class Serventia(Base):
    __tablename__ = "serventias"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    nome: Mapped[str] = mapped_column(String(200))


class Ato(Base):
    __tablename__ = "atos"
    __table_args__ = (
        CheckConstraint(
            "tipo IN ('nascimento', 'casamento', 'obito')", name="ck_atos_tipo"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tipo: Mapped[str] = mapped_column(String(20))
    data_registro: Mapped[date] = mapped_column(Date)
    serventia_id: Mapped[str] = mapped_column(
        ForeignKey("serventias.id"), index=True
    )


class Participacao(Base):
    __tablename__ = "participacoes"

    ato_id: Mapped[str] = mapped_column(ForeignKey("atos.id"), primary_key=True)
    pessoa_id: Mapped[str] = mapped_column(
        ForeignKey("pessoas.id"), primary_key=True, index=True
    )
    papel: Mapped[str] = mapped_column(String(40))


class Evento(Base):
    __tablename__ = "eventos"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ato_id: Mapped[str] = mapped_column(ForeignKey("atos.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(40))
    data_evento: Mapped[date] = mapped_column(Date)
    descricao: Mapped[str] = mapped_column(String(500))


class Auditoria(Base):
    __tablename__ = "auditoria"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    horario: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ator_id: Mapped[str] = mapped_column(String(128))
    operacao: Mapped[str] = mapped_column(String(128))
    status: Mapped[int] = mapped_column(Integer)
    duracao_ms: Mapped[float] = mapped_column(Float)
    request_id: Mapped[str] = mapped_column(String(36))
    trace_id: Mapped[str] = mapped_column(String(32))
