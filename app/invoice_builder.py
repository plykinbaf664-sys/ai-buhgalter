"""Typed, process-local collection of explicitly selected invoice lines."""
from pydantic import Field, ConfigDict
from app.domain import StrictModel, InvoiceCommand, ResolvedService, ServiceSelection, PreviewLineOverride


class InvoiceCatalog(StrictModel):
    currency: str
    services: tuple[ResolvedService, ...] = Field(max_length=5000)


class InvoiceBuilder(StrictModel):
    model_config = ConfigDict(frozen=False, validate_assignment=True)
    token: str
    command: InvoiceCommand
    catalog: InvoiceCatalog
    expires_at: float
    page: int = 0
    selected: int | None = None
    price: PreviewLineOverride | None = None
    rows: tuple[ServiceSelection, ...] = ()
    edits: tuple[PreviewLineOverride, ...] = ()
    ids: tuple[str, ...] = ()
