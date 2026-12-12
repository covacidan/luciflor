import enum
import re
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def phone_digits(phone: str | None) -> str:
    return re.sub(r"\D", "", phone or "")


class OrderStatus(str, enum.Enum):
    noua = "noua"
    in_executie = "in_executie"
    finalizata = "finalizata"
    anulata = "anulata"

    @property
    def label(self) -> str:
        return {
            "noua": "Nouă",
            "in_executie": "În execuție",
            "finalizata": "Finalizată",
            "anulata": "Anulată",
        }[self.value]


# Orders in these statuses are shown on "Lucrări în execuție".
ACTIVE_STATUSES = (OrderStatus.noua, OrderStatus.in_executie)


class WorkKind(str, enum.Enum):
    """Kinds of work in an order; each is also a step (2-5) of the "Comandă nouă" workflow."""

    lucrari_funerare = "lucrari_funerare"
    gravuri_funerare = "gravuri_funerare"
    montaje_funerare = "montaje_funerare"
    alte_lucrari = "alte_lucrari"

    @property
    def label(self) -> str:
        return {
            "lucrari_funerare": "Lucrări funerare",
            "gravuri_funerare": "Gravuri funerare",
            "montaje_funerare": "Montaje funerare",
            "alte_lucrari": "Alte lucrări",
        }[self.value]

    @property
    def slug(self) -> str:
        return self.value.replace("_", "-")

    @property
    def step(self) -> int:
        return list(WorkKind).index(self) + 2

    @classmethod
    def from_slug(cls, slug: str) -> "WorkKind | None":
        return next((k for k in cls if k.slug == slug), None)


class Material(str, enum.Enum):
    """Material of a suprastructură (lucrări funerare)."""

    mozaic = "mozaic"
    marmura = "marmura"
    granit = "granit"
    mix = "mix"

    @property
    def label(self) -> str:
        return {"mozaic": "Mozaic", "marmura": "Marmură", "granit": "Granit", "mix": "Mix"}[self.value]


# Workflow steps: 1 = client, 2-5 = WorkKind steps. WORKFLOW_DONE means the workflow was completed.
WORKFLOW_STEPS = [(1, "Client")] + [(k.step, k.label) for k in WorkKind]
WORKFLOW_DONE = len(WORKFLOW_STEPS) + 1


# Figura, parcela and loc identifiers are short alphanumeric codes (e.g. "12", "A3").
CODE_MAX_LEN = 20


def valid_code(value: str) -> bool:
    return bool(value) and len(value) <= CODE_MAX_LEN and value.isalnum()


def natural_key(value: str | None) -> list:
    """Sort "2" before "10" and "A2" before "A10"."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", value or "")]


class Figura(Base):
    """Top-level zone of the cemetery. Contains parcele."""

    __tablename__ = "figura"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(CODE_MAX_LEN), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    parcele: Mapped[list["Parcela"]] = relationship(
        back_populates="figura", cascade="all, delete-orphan", passive_deletes=True
    )


class Parcela(Base):
    """A parcela inside a figura; its name is unique within that figura. Orders reference a parcela + loc."""

    __tablename__ = "parcela"
    __table_args__ = (UniqueConstraint("figura_id", "name", name="uq_parcela_figura_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    figura_id: Mapped[int] = mapped_column(ForeignKey("figura.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(CODE_MAX_LEN), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    figura: Mapped[Figura] = relationship(back_populates="parcele")
    orders: Mapped[list["Order"]] = relationship(back_populates="parcela")

    @property
    def label(self) -> str:
        return f"Figura {self.figura.name} / Parcela {self.name}"


class Employee(Base):
    __tablename__ = "employee"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(50))
    job_title: Mapped[str | None] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # Step 1 of the "Comandă nouă" workflow: client details.
    client_name: Mapped[str] = mapped_column(String(200), nullable=False)
    client_phone: Mapped[str] = mapped_column(String(50), nullable=False)
    client_phone_digits: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    client_address: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    invoice_paid: Mapped[bool] = mapped_column(Boolean, nullable=False)

    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus, name="order_status"), default=OrderStatus.noua, nullable=False
    )
    # Furthest step reached in the new-order workflow (see WORKFLOW_STEPS). The workflow only moves
    # forward: steps before this one can no longer be opened from the workflow (only edited on the order page).
    workflow_step: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Location: figura / parcela (via parcela_id) / loc.
    parcela_id: Mapped[int | None] = mapped_column(ForeignKey("parcela.id", ondelete="SET NULL"), index=True)
    parcela: Mapped[Parcela | None] = relationship(back_populates="orders")
    loc: Mapped[str | None] = mapped_column(String(CODE_MAX_LEN))

    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    works: Mapped[list["OrderWork"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def number(self) -> str:
        return f"#{self.id:05d}"

    @property
    def works_by_kind(self) -> dict:
        return {w.kind: w for w in self.works}

    @property
    def workflow_done(self) -> bool:
        return self.workflow_step >= WORKFLOW_DONE

    @property
    def next_workflow_step(self) -> "WorkKind | None":
        """The workflow step to continue from, or None if the workflow is complete."""
        if self.workflow_done:
            return None
        return next(k for k in WorkKind if k.step >= max(self.workflow_step, 2))

    @property
    def location(self) -> str:
        """e.g. "Figura 3 / Parcela A2 / Loc 14"; empty when no parcela is set."""
        if not self.parcela:
            return ""
        return self.parcela.label + (f" / Loc {self.loc}" if self.loc else "")


class OrderWork(Base):
    """One kind of work of an order (at most one per kind), filled in a workflow step or on the order page."""

    __tablename__ = "order_work"
    __table_args__ = (UniqueConstraint("order_id", "kind", name="uq_order_work_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[WorkKind] = mapped_column(Enum(WorkKind, name="work_kind"), nullable=False)
    details: Mapped[str | None] = mapped_column(Text)

    # Lucrări funerare: cripte (substructură) and/or suprastructură of a given material.
    cripte: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    suprastructura: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    material: Mapped[Material | None] = mapped_column(Enum(Material, name="suprastructura_material"))

    # Gravuri funerare.
    page_reference: Mapped[str | None] = mapped_column(String(100))
    paid: Mapped[bool | None] = mapped_column(Boolean)

    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    order: Mapped[Order] = relationship(back_populates="works")
