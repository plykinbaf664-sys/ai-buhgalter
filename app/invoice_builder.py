"""Typed, process-local collection of explicitly selected invoice lines."""
from difflib import SequenceMatcher
from typing import Literal
from pydantic import Field, ConfigDict, model_validator
from app.company_names import tokens
from app.domain import StrictModel, InvoiceCommand, ResolvedService, ServiceSelection, PreviewLineOverride, Quantity


class InvoiceCatalog(StrictModel):
    currency: str
    services: tuple[ResolvedService, ...] = Field(max_length=5000)
    frequent_ids: tuple[str, ...] = Field(default=(), max_length=8)

    @model_validator(mode='after')
    def known_frequent_services(self):
        ids = {item.service_id for item in self.services}
        if len(ids) != len(self.services) or len(set(self.frequent_ids)) != len(self.frequent_ids) or not set(self.frequent_ids) <= ids:
            raise ValueError('Catalogue identities must be unique and frequent services must exist')
        return self


class InvoiceBuilder(StrictModel):
    model_config = ConfigDict(frozen=False, validate_assignment=True)
    token: str
    command: InvoiceCommand
    catalog: InvoiceCatalog
    expires_at: float
    client_id: str | None = None
    separate_invoice: bool = False
    preview_failed: bool = False
    page: int = 0
    view: Literal['home', 'all', 'search'] = 'home'
    query: str = Field(default='', max_length=200)
    selected: int | None = None
    price: PreviewLineOverride | None = None
    quantity: Quantity | None = None
    rows: tuple[ServiceSelection, ...] = ()
    edits: tuple[PreviewLineOverride, ...] = ()
    ids: tuple[str, ...] = ()


# Local vocabulary suggests actual catalogue entries, never provider IDs.
_SYNONYMS = {
    'сертификат': ('certificate',), 'бухгалтер': ('accounting', 'bookkeeping'),
    'бухучет': ('accounting', 'bookkeeping'), 'зарплат': ('payroll',),
    'пейрол': ('payroll',), 'консалтинг': ('consulting', 'consultancy'),
    'консультац': ('consulting', 'consultancy'), 'лиценз': ('license', 'licence'),
    'регистрац': ('registration',), 'аудит': ('audit',),
    'виза': ('visa',), 'визы': ('visa',), 'ндс': ('vat',), 'амл': ('aml',),
}


def search_services(catalog: InvoiceCatalog, query: str) -> tuple[int, ...]:
    terms = tokens(query)
    if not terms:
        return ()
    ranked = []
    for index, item in enumerate(catalog.services):
        name = tokens(item.display_name)
        candidates = (*name, *tokens(item.code or ''))
        scores = []
        for term in terms:
            aliases = tuple(alias for stem, values in _SYNONYMS.items() if term.startswith(stem) for alias in values)
            score = 0
            for variant in (term, *aliases):
                for word in candidates:
                    if variant == word:
                        match = 100 if variant == term else 85
                    elif variant in word:
                        match = 90 if variant == term else 80
                    elif len(variant) >= 4 and len(word) >= 4:
                        ratio = SequenceMatcher(None, variant, word).ratio()
                        match = int(ratio * 70) if ratio >= .78 else 0
                    else:
                        match = 0
                    score = max(score, match)
            scores.append(score)
        if all(scores):
            exact = int(terms == name)
            ranked.append((-exact, -sum(scores), item.display_name.casefold(), item.service_id, index))
    return tuple(row[-1] for row in sorted(ranked))


def visible_services(builder: InvoiceBuilder) -> tuple[int, ...]:
    if builder.view == 'all':
        return tuple(range(len(builder.catalog.services)))
    if builder.view == 'search':
        return search_services(builder.catalog, builder.query)
    if builder.catalog.frequent_ids:
        indexes = {item.service_id: i for i, item in enumerate(builder.catalog.services)}
        return tuple(indexes[key] for key in builder.catalog.frequent_ids)
    return tuple(range(min(8, len(builder.catalog.services))))
