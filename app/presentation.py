"""Formatting only. All financial values are already validated in InvoicePreview."""
from decimal import Decimal

from app.domain import InvoicePreview


def money(value: Decimal) -> str:
    return f"{value:,.2f}".replace(",", " ")


def quantity(value: Decimal) -> str:
    return format(value, "f").rstrip("0").rstrip(".") if "." in format(value, "f") else str(value)


def preview_text(preview: InvoicePreview) -> str:
    preview = InvoicePreview.model_validate(preview)
    if preview.historical_proposal is not None:
        return historical_preview_text(preview)
    parts = ["Счёт к формированию", f"Компания: {preview.recipient.name}",
             f"Поставщик: {preview.issuer.name}", f"Дата счёта: {preview.invoice_date:%d.%m.%Y}",
             "Дата оказания услуги: " + (f"{preview.supply_date:%d.%m.%Y}" if preview.supply_date else "не определена")]
    if preview.service_period:
        parts.append(f"Период услуги: {preview.service_period.month:02d}.{preview.service_period.year}")
    if preview.historical_proposal:
        source = preview.historical_proposal
        parts.extend((f"Договор: {source.contract_name} ({source.contract_id})",
            f"Источник предложения: posted invoice {source.source_number} от {source.source_date:%d.%m.%Y}",
            f"ID источника: {source.source_id}",
            "Исторические цены, количества и НДС — предложение, а не действующий тариф. Проверьте каждую строку.",
            "Банковские реквизиты, условия оплаты, дата оказания и налоговые реквизиты поставщика не определены для нового счёта. Запись заблокирована."))
    elif preview.previous_reference:
        parts.append(f"Подсказка из предыдущего счёта: {preview.previous_reference}. Цены проверены заново в 1С.")
    for i, line in enumerate(preview.lines, 1):
        parts.extend(("", f"Пункт {i}. Услуга: {line.description}", f"Количество: {quantity(line.quantity)} {line.uom}",
            f"Цена {'с НДС' if line.price_includes_tax else 'без НДС'}: {money(line.price)} {preview.currency}",
            f"Сумма без НДС: {money(line.subtotal)} {preview.currency}",
            f"Налог: {line.tax.label}; ставка {quantity(line.tax.rate)}%",
            f"НДС: {money(line.tax_amount)} {preview.currency}", f"Сумма пункта: {money(line.total)} {preview.currency}"))
    parts.extend(("", f"Всего без НДС: {money(preview.subtotal)} {preview.currency}",
                  f"Всего НДС: {money(preview.tax_amount)} {preview.currency}",
                  f"Итого: {money(preview.total)} {preview.currency}",
                  f"Налоговый номер клиента: {preview.recipient.tax_number or 'не указан'}",
                  *([f"Банк: {preview.bank.bank}", f"IBAN: {preview.bank.iban}",
                     f"SWIFT: {preview.bank.swift or 'не определён'}", f"Получатель платежа: {preview.bank.beneficiary}"]
                    if preview.bank else []),
                  *([f"Условия оплаты: {preview.terms.payment}"] if preview.terms else []),
                  "", "Подтвердите, измените текстом/голосом или отмените. Подтверждение действует 5 минут."))
    if preview.user_overrides:
        parts.extend(("", manual_changes_text(preview)))
    return "\n".join(parts)


def historical_preview_text(preview: InvoicePreview) -> str:
    source = preview.historical_proposal
    parts = ["Предварительный счёт", f"Компания: {preview.recipient.name}",
             f"Поставщик: {preview.issuer.name}", f"Дата счёта: {preview.invoice_date:%d.%m.%Y}"]
    if preview.service_period:
        parts.append(f"Период услуги: {preview.service_period.month:02d}.{preview.service_period.year}")
    parts.append(f"Договор: {source.contract_name}")
    if preview.price_includes_tax:
        parts.append("Цены образца включают НДС")
    if source.contract_entity_id is not None:
        parts.append(f"Организация договора: {source.contract_entity_name}. Проверьте поставщика выше перед подтверждением.")
    for i, line in enumerate(preview.lines, 1):
        price_mode = "с НДС" if line.price_includes_tax else "без НДС"
        tax_text = (f"НДС {quantity(line.tax.rate)}%: {money(line.tax_amount)} {preview.currency}"
                    if line.tax.rate else f"{line.tax.label}: {money(line.tax_amount)} {preview.currency}")
        parts.extend(("", f"Пункт {i}. {line.description}",
            f"{quantity(line.quantity)} {line.uom} × {money(line.price)} {preview.currency} ({price_mode})",
            f"{tax_text}; итого: {money(line.total)} {preview.currency}"))
    parts.extend(("", f"Всего без НДС: {money(preview.subtotal)} {preview.currency}",
                  f"НДС: {money(preview.tax_amount)} {preview.currency}",
                  f"Итого: {money(preview.total)} {preview.currency}", "",
                  ("Цена и количество заданы вами. Проверьте услуги и итоговую сумму."
                   if preview.reference == "CATALOG user prices" else
                   "Основа — указанный счёт. Ручные изменения отмечены ниже; проверьте значения."
                   if preview.user_overrides else
                   "Цена и количество взяты из указанного счёта. Проверьте их актуальность.")))
    if preview.user_overrides:
        parts.append(manual_changes_text(preview))
    if preview.execution_review is None and preview.write_blocker:
        parts.append("Создание пока недоступно: не все обязательные данные подтверждены в 1С.")
    return "\n".join(parts)

def manual_changes_text(preview: InvoicePreview) -> str:
    changes = []
    for edit in preview.user_overrides:
        fields = [label for field, label in (("price", "цена без НДС"), ("amount", "сумма без НДС"), ("tax", "налог"), ("description", "название"))
                  if getattr(edit, field) is not None]
        changes.append(f"пункт {edit.line_number}: {', '.join(fields)}")
    return "Изменено пользователем — " + "; ".join(changes) + (
        '. Изменения включены в подтверждаемый план черновика.' if preview.execution_review is not None else
        ". Только preview; это не изменение данных 1С.")


def message_chunks(text: str) -> tuple[str, ...]:
    chunks, current = [], ""
    for line in text.splitlines():
        if len(line) > 4000:
            raise ValueError("Unbounded response line")
        if len(current) + len(line) + 1 > 4000:
            chunks.append(current); current = ""
        current += ("\n" if current else "") + line
    if current:
        chunks.append(current)
    return tuple(chunks)
