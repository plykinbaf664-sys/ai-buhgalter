"""Private, expiring checkpoints for unconfirmed catalogue input only."""
import os
from pathlib import Path
import secrets
import tempfile
import time

from pydantic import Field, ValidationError, model_validator

from app.domain import StrictModel
from app.invoice_builder import InvoiceBuilder


class Checkpoint(StrictModel):
    owner: int = Field(gt=0, lt=2**52)
    expires_at: float
    builder: InvoiceBuilder

    @model_validator(mode='after')
    def pending_quantity_has_service_and_price(self):
        builder = self.builder
        if builder.quantity is not None and (
            builder.selected is None or not 0 <= builder.selected < len(builder.catalog.services)
            or builder.price is None or builder.price.price is None
            or builder.price.line_number != len(builder.rows) + 1
        ):
            raise ValueError('Pending quantity requires a selected service and its explicit price')
        return self


class BuilderStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        if self.root.is_symlink():
            raise ValueError('Unsafe builder storage')
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != 'nt' and self.root.stat().st_mode & 0o077:
            raise ValueError('Builder storage must be private')

    def _path(self, owner):
        if type(owner) is not int or not 0 < owner < 2**52:
            raise ValueError('Invalid builder owner')
        return self.root / f'{owner}.json'

    def save(self, owner: int, builder: InvoiceBuilder):
        if builder.client_id is None:
            raise ValueError('Checkpoint requires an explicitly selected client')
        remaining = min(3600, builder.expires_at - time.monotonic())
        if remaining <= 0:
            self.delete(owner)
            return
        record = Checkpoint(owner=owner, expires_at=time.time()+remaining, builder=builder)
        content = record.model_dump_json().encode()
        if len(content) > 4_000_000:
            raise ValueError('Builder checkpoint exceeds limit')
        path = self._path(owner)
        fd, name = tempfile.mkstemp(dir=self.root, suffix='.tmp')
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content); stream.flush(); os.fsync(stream.fileno())
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def load(self):
        restored = {}
        for path in self.root.glob('*.json'):
            if path.is_symlink() or path.stat().st_size > 4_000_000:
                continue
            try:
                record = Checkpoint.model_validate_json(path.read_bytes())
                if path != self._path(record.owner) or record.builder.client_id is None:
                    continue
                remaining = min(3600, record.expires_at-time.time())
                if remaining <= 0:
                    path.unlink()
                    continue
                record.builder.expires_at = time.monotonic()+remaining
                record.builder.token = secrets.token_hex(16)
                restored[record.owner] = record.builder
            except (ValueError, ValidationError):
                continue  # A corrupt unconfirmed input never becomes write permission.
        return restored

    def delete(self, owner):
        self._path(owner).unlink(missing_ok=True)
