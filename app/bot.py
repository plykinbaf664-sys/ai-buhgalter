import asyncio
from collections.abc import Callable
import hmac
import inspect
from decimal import Decimal
import re
import secrets
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.ai import CommandInterpreter
from app.domain import (BackendFailure, ClientCandidate, ClientCandidates, ClientChoiceRequired, InvoiceCommand, OperationState,
                        PreparedInvoice, ResolvedClient,
                        ServiceCandidates, ServiceChoiceRequired,
                        InitialQuantityRequired, SourceMarkedForDeletion, ReadbackMismatch,
                        Label, PreviewLineOrigin, ServiceProblem, ServiceSelection, StrictModel, UserProblem, WorkflowFailure)
from app.http import ExternalFailure
from app.service import FIRSTBIT_SCHEMA_ERRORS, InvoiceService, event, safe_backend_error
from app.telegram import DeliveryFailure, Telegram
from app.telegram_models import CallbackQuery, InlineButton, InlineKeyboardMarkup, Message
from app.voice import SpeechToText, UncertainTranscript
from app.intent import (InvoiceDraft, InvoiceIntent, IntentPreviewChange, apply_draft_mutations,
                        merge_intent)
from app.domain import PreviewTaxRequest
from app.numbers import explicit_decimal, explicit_tax_rate, explicit_tax_treatment
from app.language import explicit_line_target, normalize_request_text, company_search_phrase, service_refinement_phrase
from app.operations import StoredOperation
from app.presentation import message_chunks, preview_text
from app.parser import HELP
from app.invoice_builder import InvoiceBuilder, InvoiceCatalog, visible_services
from app.builder_store import BuilderStore
from app.domain import PreviewLineOverride


_COMPLETION_RETRY_STAGES = frozenset({'post', 'tax_generate', 'tax_post', 'tax_refresh', 'tax_pdf', 'pdf'})
_PREFLIGHT_WAIT_STAGES = frozenset({'editing_lock', 'native_preflight_unavailable'})
_UNCERTAIN_PDF_DELIVERY = "Доставка PDF могла завершиться; проверьте чат. Автоматически повторять отправку нельзя."
_SEPARATE_INVOICE = re.compile(r"\b(?:(?:отдельный|другой|ещ[её]\s+один)\s+сч[её]т|"
                               r"(?:separate|another)\s+invoice)\b", re.I)


class Receipt(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", validate_assignment=True)
    attempts: int = 0
    done: bool = False
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    prepared: PreparedInvoice | None = None
    response_text: str | None = None
    response_markup: InlineKeyboardMarkup | None = None
    response_sent: int = 0
    progress_sent: bool = False
    failure_stage: str | None = None
    failure_state: str | None = None


class Pending(StrictModel):
    token: str = Field(pattern=r"^[a-f0-9]{32}$")
    prepared: PreparedInvoice
    expires_at: float


class PendingClientChoice(StrictModel):
    token: str = Field(pattern=r"^[a-f0-9]{32}$")
    command: InvoiceCommand | None = None
    draft: InvoiceDraft | None = None
    choices: ClientCandidates
    expires_at: float
    separate_invoice: bool = False

    @model_validator(mode="after")
    def one_request(self):
        if (self.command is None) == (self.draft is None):
            raise ValueError("Choice requires exactly one command or discovery draft")
        if self.draft is not None and self.draft.client is None:
            raise ValueError("Discovery requires a literal name query")
        return self


class PendingServiceChoice(StrictModel):
    token: str = Field(pattern=r"^[a-f0-9]{32}$")
    command: InvoiceCommand
    line_number: int = Field(ge=1, le=20)
    choices: ServiceCandidates
    expires_at: float


class PendingInitialQuantity(StrictModel):
    token: str = Field(pattern=r"^[a-f0-9]{32}$")
    command: InvoiceCommand
    line_number: int = Field(ge=1, le=20)
    expires_at: float


class CallbackAction(StrictModel):
    action: Literal["confirm", "edit", "cancel"]
    token: str = Field(pattern=r"^[a-f0-9]{32}$")


class ConfirmationPrompt(StrictModel):
    text: str
    reply_markup: InlineKeyboardMarkup | None = None


class SupplierReviewScope(StrictModel):
    client_id: Label
    contract_id: Label
    source_entity_id: Label
    contract_entity_id: Label

    @classmethod
    def from_prepared(cls, prepared: PreparedInvoice):
        source = prepared.preview.historical_proposal
        if source is None or source.contract_entity_id is None:
            return None
        return cls(client_id=prepared.request.client_id, contract_id=source.contract_id,
                   source_entity_id=source.entity_id, contract_entity_id=source.contract_entity_id)


class DraftContext(StrictModel):
    draft: InvoiceDraft
    command: InvoiceCommand | None = None
    prepared: PreparedInvoice | None = None
    selected_client_id: str | None = Field(default=None, min_length=1, max_length=200)
    supplier_review: SupplierReviewScope | None = None
    require_client_choice: bool = False
    separate_invoice: bool = False
    selected_service_ids: dict[int, str] = Field(default_factory=dict)
    line_ids: tuple[str, ...] = Field(default=(), max_length=20)
    line_origins: dict[str, PreviewLineOrigin] = Field(default_factory=dict)


class DeliveredInvoice(StrictModel):
    telegram_user_id: int = Field(gt=0)
    operation_id: str = Field(pattern=r"^[a-f0-9]{64}$")


def failure_text(exc: WorkflowFailure) -> str:
    if exc.stage == 'native_preflight_blocked':
        return "1С вернула неподтверждённую команду перед записью. Продолжение остановлено до проверки оператором."
    if exc.stage == 'editing_lock':
        return "Подтверждённый счёт занят другой сессией 1С. Продолжить можно после освобождения документа."
    if exc.stage == 'native_preflight_unavailable':
        return "Форма подтверждённого счёта в 1С временно недоступна."
    if exc.stage == 'readback_mismatch':
        return ("Invoice найден в 1С, но 1С изменила поля подтверждённого счёта при создании. "
                "Проводить его и создавать Tax Invoice автоматически нельзя. "
                "Этот документ требует проверки бухгалтером в 1С; новый счёт можно подготовить отдельно.")
    if exc.stage == 'source_deleted':
        return ("Этот ранее созданный Invoice помечен на удаление в 1С, поэтому его Tax Invoice завершить нельзя. "
                "Чтобы создать другой счёт на ту же дату, явно попросите отдельный счёт и подтвердите новый preview. "
                "Если восстановите прежний Invoice в 1С, его можно продолжить через /retry.")
    if exc.stage == 'tax_pdf':
        return ("Invoice и Tax Invoice уже проведены в 1С. Штатный PDF пока не получен. "
                "Отправьте /retry для повторной печати этого же Tax Invoice; новые документы не создаются.")
    if exc.stage.startswith('tax_'):
        return ('Invoice уже создан в 1С. Результат Tax Invoice пока не подтверждён. '
                '/retry проверит этот же счёт; повторно создавать документ вслепую бот не будет.')
    if exc.stage == "resolve":
        return "Не удалось получить данные 1С. Создание документа не запускалось. Повторите чтение командой /retry — наговаривать запрос заново не нужно."
    if exc.stage == "schema":
        if exc.operation_id is not None:
            return "1С вернула незнакомый формат данных. Сверка счёта остановилась."
        return "1С вернула незнакомый формат данных. Подготовка счёта прервалась до создания документа."
    if exc.stage == "write_disabled":
        return "Запись в настоящую 1С отключена. Обратитесь к оператору."
    if exc.stage == "stale":
        return "Данные 1С изменились. Запись остановлена; нужен разбор оператором. /retry проверит прежнюю операцию без нового поиска компании."
    if exc.state == "posted":
        return "Invoice проведён. PDF пока не доставлен; отправьте /retry, чтобы продолжить этот счёт."
    if exc.state == "draft":
        return "Invoice создан в 1С. Проведение ещё не подтверждено; /retry продолжит этот счёт."
    if exc.state == "not_started":
        return "1С подтвердила, что операция не началась. /retry сначала проверит её состояние заново."
    return ("1С пока не подтвердила результат. Отправьте /retry: бот проверит этот счёт и продолжит "
            "его, как только состояние станет известно. Новый запрос можно подготовить отдельно.")


class Bot:
    def __init__(self, service: InvoiceService, telegram: Telegram, interpreter: CommandInterpreter,
                 speech: SpeechToText | None = None, *, defer_financial: bool = False):
        self.service, self.telegram, self.interpreter = service, telegram, interpreter
        self.speech = speech
        self.defer_financial = defer_financial
        self._completion_tasks: dict[str, asyncio.Task] = {}
        self._completion_lock = asyncio.Lock()
        self._completion_retry_delay = 30
        # Confirmation tokens stay process-local. Catalogue input can checkpoint
        # beside the private financial journal without granting write permission.
        self.pending: dict[int, Pending] = {}
        self.client_choices: dict[int, PendingClientChoice] = {}
        self.service_choices: dict[int, PendingServiceChoice] = {}
        self.initial_quantities: dict[int, PendingInitialQuantity] = {}
        self.builders: dict[int, InvoiceBuilder] = {}
        self.supplier_reviews: dict[int, Pending] = {}
        self.contexts: dict[int, DraftContext] = {}
        self.last_contexts: dict[int, DraftContext] = {}
        self.recoveries: dict[int, dict[str, PreparedInvoice]] = {
            user_id: {item.operation_id: item for item in items}
            for user_id, items in (service.journal.pending_recoveries() if service.journal is not None else {}).items()}
        # The webhook receipt limit also bounds this set within one process.
        self.delivered: dict[DeliveredInvoice, PreparedInvoice] = {}
        self.delivery_attempted: set[DeliveredInvoice] = set()
        self.confirmed_tokens: dict[str, tuple[int, PreparedInvoice]] = {}
        self.builder_store = (BuilderStore(service.journal.path.parent / 'invoice-builders')
            if service.journal is not None and service.onec.is_fake is False
            and getattr(service.onec, 'write_capable', False) is True else None)
        if self.builder_store is not None:
            self.builders = self.builder_store.load()
            for uid, builder in self.builders.items():
                self.contexts[uid] = DraftContext(draft=InvoiceDraft.from_command(builder.command),
                    selected_client_id=builder.client_id)
                event(request_id='startup', user_id=uid, stage='builder_restore', status='success')

    def save_builder(self, uid):
        if self.builder_store is not None and uid in self.builders:
            self.builder_store.save(uid, self.builders[uid])

    def _queue_completion(self, uid: int, prepared: PreparedInvoice) -> bool:
        operation_id = prepared.operation_id
        if operation_id in self._completion_tasks:
            return False
        task = asyncio.create_task(self._run_completion(uid, prepared))
        self._completion_tasks[operation_id] = task
        return True

    async def _run_completion(self, uid: int, prepared: PreparedInvoice) -> None:
        operation_id = prepared.operation_id
        actor = Message.model_validate({"message_id": 1, "from": {"id": uid, "is_bot": False},
                                        "chat": {"id": uid, "type": "private"}, "text": "/retry"})
        updates = asyncio.create_task(self._completion_updates(uid, operation_id))
        journal = self.service.journal
        attempt = 0
        delay = self._completion_retry_delay
        try:
            while True:
                receipt = Receipt(fingerprint="0" * 64, prepared=prepared, progress_sent=True)
                try:
                    # OData reconciliation for another job can invalidate an active native form.
                    async with self._completion_lock:
                        if journal.delivery_status(operation_id, uid) != 'ready':
                            return
                        await self.handle(actor, receipt, f"completion-{operation_id[:16]}-{attempt}",
                                          background_attempt=attempt)
                except Exception as exc:
                    event(request_id='completion', user_id=uid, stage='background', status='error',
                          operation_id=operation_id, error=safe_backend_error(exc))
                    try:
                        if self.service.journal.delivery_status(operation_id, uid) == 'ready':
                            await self.telegram.send_text(uid,
                                'Не удалось завершить обработку счёта. Состояние документов сохранено; '
                                'проверю эту же операцию после перезапуска или по команде /retry.')
                    except Exception:
                        pass
                if receipt.failure_stage in _PREFLIGHT_WAIT_STAGES:
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 300)
                elif (attempt == 0 and receipt.failure_stage in _COMPLETION_RETRY_STAGES
                      and receipt.failure_state in ('draft', 'posted')):
                    await asyncio.sleep(self._completion_retry_delay)
                else:
                    return
                attempt += 1
        finally:
            updates.cancel()
            try:
                await updates
            except asyncio.CancelledError:
                pass
            self._completion_tasks.pop(operation_id, None)

    async def _completion_updates(self, uid: int, operation_id: str) -> None:
        previous = 0
        for elapsed in range(45, 646, 60):
            await asyncio.sleep(elapsed - previous)
            previous = elapsed
            try:
                stored = self.service.journal.get(operation_id)
                if stored is None or stored.pdf is not None:
                    return
                if stored.tax is not None and stored.tax.invoice is not None and stored.tax.invoice.posted:
                    message = "Invoice и Tax Invoice проведены. Ожидаю штатный PDF из 1С; пришлю его сюда."
                elif stored.tax is not None and stored.tax.phase == 'not_required':
                    message = "Invoice проведён. Ожидаю штатный PDF из 1С."
                elif stored.invoice is not None and stored.invoice.posted:
                    message = "Invoice проведён. Проверяю связанный Tax Invoice в 1С."
                else:
                    message = "Сверяю подтверждённый счёт с 1С. Результат пришлю сюда."
                await self.telegram.send_text(uid, message)
            except DeliveryFailure:
                pass  # Status delivery does not affect the accounting operation.
            except Exception as exc:
                event(request_id='completion', user_id=uid, stage='progress', status='error',
                      operation_id=operation_id, error=safe_backend_error(exc))
                return

    async def resume_pending(self) -> None:
        """After restart, resume only confirmed operations whose live state is readable."""
        if not self.defer_financial or self.service.journal is None:
            return
        for uid, items in tuple(self.recoveries.items()):
            for prepared in tuple(items.values()):
                if self.service.journal.delivery_status(prepared.operation_id, uid) != 'ready':
                    continue
                try:
                    async with self._completion_lock:
                        state = await self.service._read_state(prepared)
                except Exception:
                    continue
                if state.status != 'unknown':
                    self._queue_completion(uid, prepared)

    async def stop_completions(self) -> None:
        tasks = tuple(self._completion_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _remember_recovery(self, uid: int, prepared: PreparedInvoice) -> None:
        self.recoveries.setdefault(uid, {})[prepared.operation_id] = prepared

    def _forget_recovery(self, uid: int, operation_id: str) -> None:
        items = self.recoveries.get(uid)
        if items is not None:
            items.pop(operation_id, None)
            if not items:
                self.recoveries.pop(uid, None)

    def _forget_preview_for(self, uid: int, operation_id: str) -> DraftContext | None:
        pending = self.pending.get(uid)
        if pending is not None and pending.prepared.operation_id == operation_id:
            self.pending.pop(uid, None)
        context = self.contexts.get(uid)
        if context is not None and context.prepared is not None and context.prepared.operation_id == operation_id:
            return self.contexts.pop(uid)
        return None

    async def _read_state_for_recovery(self, prepared: PreparedInvoice) -> OperationState | None:
        if not self.defer_financial:
            return await self.service._read_state(prepared)
        if prepared.operation_id in self._completion_tasks:
            return None
        async with self._completion_lock:
            if prepared.operation_id in self._completion_tasks:
                return None
            return await self.service._read_state(prepared)

    async def _choose_recovery(self, uid: int, prefix: str) -> PreparedInvoice:
        matches = [item for key, item in self.recoveries.get(uid, {}).items() if key.startswith(prefix)]
        if len(matches) != 1:
            raise UserProblem("Эта операция уже недоступна для продолжения. Новый счёт можно сформировать обычным запросом.")
        prepared = matches[0]
        journal = self.service.journal
        if journal is not None:
            owned = journal.get_for_user(prepared.operation_id, uid)
            if owned is not None and owned[1] == 'sending':
                raise UserProblem(_UNCERTAIN_PDF_DELIVERY)
            if owned is None or owned[1] != 'ready':
                self._forget_recovery(uid, prepared.operation_id)
                raise UserProblem("Эта операция уже завершена или доставка PDF требует отдельной проверки чата.")
        try:
            state = await self._read_state_for_recovery(prepared)
        except SourceMarkedForDeletion:
            raise UserProblem("Ранее созданный Invoice удалён в 1С. Для новой операции на ту же дату попросите отдельный счёт.") from None
        except ReadbackMismatch:
            raise UserProblem("Invoice найден, но его учётные поля изменились при записи в 1С. "
                "Автоматическое проведение остановлено; новый счёт можно подготовить отдельно.") from None
        except Exception:
            raise UserProblem("1С пока не ответила на сверку этого счёта. Новый счёт можно подготовить отдельно; "
                "эту операцию проверю после восстановления связи.") from None
        if state is not None and state.status == 'unknown':
            raise UserProblem("Результат прежней записи ещё нельзя доказать по данным 1С. "
                "Новый счёт можно подготовить отдельно; повторно создавать прежний документ нельзя.")
        return prepared

    async def _retry_choice(self, uid: int) -> PreparedInvoice | ConfirmationPrompt | None:
        items = self.recoveries.get(uid, {})
        if not items:
            return None
        current = self.contexts.get(uid)
        if self.service.journal is None:
            selected = (items.get(current.prepared.operation_id)
                        if current is not None and current.prepared is not None else None)
            if selected is not None:
                return selected
            if len(items) == 1:
                return next(iter(items.values()))
            return ConfirmationPrompt(text="Есть несколько незавершённых тестовых операций. Выберите нужную.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineButton(text=f"Счёт {number}: {prepared.preview.invoice_date:%d.%m.%Y}",
                        callback_data=f"recovery:{prepared.operation_id[:16]}")]
                    for number, prepared in enumerate(items.values(), 1)]))
        rows = ["Есть несколько ранее подтверждённых счетов. Выберите, для какого получить Tax Invoice PDF:"]
        buttons = []
        available = []
        removed = 0
        unavailable = 0
        uncertain_delivery = False
        for prepared in tuple(items.values()):
            owned = self.service.journal.get_for_user(prepared.operation_id, uid)
            if owned is None:
                self._forget_recovery(uid, prepared.operation_id)
                continue
            stored, delivery = owned
            if delivery == 'sending':
                uncertain_delivery = True
                continue
            if delivery != 'ready':
                self._forget_recovery(uid, prepared.operation_id)
                continue
            try:
                state = await self._read_state_for_recovery(prepared)
            except SourceMarkedForDeletion:
                removed += 1
                continue
            except ReadbackMismatch:
                unavailable += 1
                continue
            except Exception:
                unavailable += 1
                continue
            if state is not None and state.status == 'unknown':
                unavailable += 1
                continue
            available.append((prepared, stored, state))
        if current is not None and current.prepared is not None:
            selected = next((prepared for prepared, _, _ in available
                             if prepared.operation_id == current.prepared.operation_id), None)
            if selected is not None:
                return selected
        if len(available) == 1:
            return available[0][0]
        for number, (prepared, stored, state) in enumerate(available, 1):
            invoice = stored.invoice
            status = ('счёт уже обрабатывается' if state is None
                      else 'Invoice проведён; завершаю Tax Invoice/PDF' if state.status == 'posted'
                      else 'Invoice создан; проверю проведение' if state.status == 'draft'
                      else 'проверю состояние в 1С')
            label = f"{prepared.preview.recipient.name} — {prepared.preview.invoice_date:%d.%m.%Y}"
            rows.append(f"{number}. {label}; " + (f"Invoice №{invoice.number}; " if invoice and invoice.number else "") + status)
            buttons.append([InlineButton(text=f"Получить PDF: вариант {number}",
                callback_data=f"recovery:{prepared.operation_id[:16]}")])
        if not buttons:
            if uncertain_delivery:
                return ConfirmationPrompt(text=_UNCERTAIN_PDF_DELIVERY)
            return ConfirmationPrompt(text=("Прежняя операция сейчас не подтверждена чтением 1С; повторную запись не запускаю. "
                "Новый счёт можно сформировать отдельно." if unavailable else
                "Ранее созданный Invoice удалён в 1С. Для новой операции на ту же дату попросите отдельный счёт."
                if removed else "Незавершённых операций для продолжения нет."))
        return ConfirmationPrompt(text="\n".join(rows),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

    def _existing_operation_prompt(self, uid: int, prepared: PreparedInvoice | None = None, *,
                                   confirmed_matches: list[tuple[StoredOperation, str]] | None = None) -> ConfirmationPrompt | None:
        journal = self.service.journal
        if journal is None:
            return None
        matches = confirmed_matches
        if matches is None:
            if prepared is None:
                return None
            direct = journal.get_for_user(prepared.operation_id, uid)
            candidates = ([prepared] if direct is not None else
                [item for item in self.recoveries.get(uid, {}).values()
                 if (item.request.client_id == prepared.request.client_id
                     and item.preview.invoice_date == prepared.preview.invoice_date
                     and item.preview.service_period == prepared.preview.service_period)])
            matches = []
            for item in candidates:
                owned = journal.get_for_user(item.operation_id, uid)
                if owned is not None:
                    matches.append(owned)
        if not matches:
            return None
        self.pending.pop(uid, None)
        if len(matches) > 1:
            rows = ["Для этой компании и даты есть несколько подтверждённых операций. Выберите нужный Invoice:"]
            buttons = []
            for number, (stored, delivery) in enumerate(matches, 1):
                invoice = stored.invoice
                rows.append(f"{number}. №{invoice.number or invoice.document_id if invoice else 'результат уточняется'}; "
                            f"{stored.prepared.preview.total} {stored.prepared.preview.currency}; "
                            f"{stored.prepared.preview.invoice_date:%d.%m.%Y}")
                if delivery == 'ready':
                    self._remember_recovery(uid, stored.prepared)
                    buttons.append([InlineButton(text=f"Продолжить {number}",
                        callback_data=f"recovery:{stored.prepared.operation_id[:16]}")])
            if not buttons:
                return ConfirmationPrompt(text="\n".join(rows) + "\nДоставка этих операций уже завершена или её результат неизвестен.")
            return ConfirmationPrompt(text="\n".join(rows) + "\nПеред продолжением сверю документ с 1С.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        stored, delivery = matches[0]
        frozen = stored.prepared
        invoice = stored.invoice
        if invoice is None:
            status = "Предыдущая операция подтверждена, но создание Invoice пока не доказано."
            action = "Сверить и продолжить"
        elif not invoice.posted:
            status = f"По журналу Invoice №{invoice.number or invoice.document_id} создан как черновик."
            action = "Сверить и продолжить"
        elif stored.tax is not None and stored.tax.phase == 'not_required':
            status = "Invoice проведён. Для Out of Scope доступен штатный Invoice PDF."
            action = "Получить PDF"
        elif stored.tax is None:
            status = f"По журналу Invoice №{invoice.number or invoice.document_id} уже проведён. Tax Invoice ещё не подтверждён."
            action = "Создать Tax Invoice"
        elif stored.tax.invoice is None:
            status = "Invoice проведён. Результат создания Tax Invoice пока неизвестен."
            action = "Сверить Tax Invoice"
        else:
            status = (f"Invoice проведён. Связанный Tax Invoice №"
                      f"{stored.tax.invoice.number or stored.tax.invoice.document_id} уже найден.")
            action = "Получить PDF"
        identity = "Новый Invoice не создаётся." if invoice is not None else "Проверю ту же подтверждённую операцию."
        text = (status + "\nПеред следующим действием сверю текущее состояние с 1С. " + identity
                + "\n\nРанее подтверждённые данные:\n"
                + preview_text(frozen.preview))
        if delivery == 'delivered':
            return ConfirmationPrompt(text=text + "\nPDF уже был доставлен. Повторно документы и файл не создаём.")
        if delivery == 'sending':
            return ConfirmationPrompt(text=text + "\n" + _UNCERTAIN_PDF_DELIVERY)
        if delivery == 'finalized':
            return ConfirmationPrompt(text=text + "\nОперация завершена без PDF; нужна отдельная проверка оператором.")
        self._remember_recovery(uid, frozen)
        if confirmed_matches is not None and self.defer_financial:
            self._queue_completion(uid, frozen)
            return ConfirmationPrompt(text=text + "\nРезультат проверки и PDF пришлю сюда автоматически.")
        text += ("\nСозданный Invoice нельзя изменить правкой preview в боте. "
                 "Для изменения записанного документа нужен отдельный проверенный workflow в 1С.") if invoice is not None else ""
        return ConfirmationPrompt(text=text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineButton(text=action, callback_data=f"recovery:{frozen.operation_id[:16]}")]]))

    def _matching_confirmed_invoices(self, uid: int, matches: Callable[[PreparedInvoice], bool]) -> list[tuple[StoredOperation, str]]:
        journal = self.service.journal
        if journal is None or getattr(self.service.onec, 'write_capable', False) is not True:
            return []
        results = []
        for confirmed in self.recoveries.get(uid, {}).values():
            if not matches(confirmed):
                continue
            owned = journal.get_for_user(confirmed.operation_id, uid)
            if owned is None:
                continue
            _, delivery = owned
            if delivery in ('ready', 'sending'):
                results.append(owned)
        return results

    def show_preview(self, uid: int, prepared: PreparedInvoice, command: InvoiceCommand,
                     notice: str = "") -> ConfirmationPrompt:
        # A visible new draft supersedes old confirmation callbacks. The durable
        # journal, not a Telegram button, owns recovery of a confirmed operation.
        for token, (owner, _) in tuple(self.confirmed_tokens.items()):
            if owner == uid:
                self.confirmed_tokens.pop(token, None)
        previous_context = self.contexts.get(uid)
        separate_invoice = previous_context is not None and previous_context.separate_invoice
        if prepared.basis.operation_nonce is None:
            existing = self._existing_operation_prompt(uid, prepared)
            if existing is not None:
                return existing
        elif not separate_invoice:
            confirmed = self._matching_confirmed_invoices(uid, lambda confirmed: (
                confirmed.request == prepared.request
                and confirmed.basis == prepared.basis.model_copy(update={'operation_nonce': confirmed.basis.operation_nonce})))
            existing = self._existing_operation_prompt(uid, confirmed_matches=confirmed)
            if existing is not None:
                return existing
        selected_id = (previous_context.selected_client_id if previous_context is not None
                       and previous_context.draft.client == command.client else None)
        supplier_review = (previous_context.supplier_review if previous_context is not None
                           and previous_context.draft.client == command.client else None)
        expected_ids = (previous_context.line_ids if previous_context is not None
                        and previous_context.draft.client == command.client else ())
        old_origins = (previous_context.line_origins if previous_context is not None
                       and previous_context.draft.client == command.client else {})
        old_by_origin = {(origin.source_id, origin.source_line_number, origin.service_id): line_id
                         for line_id, origin in old_origins.items()}
        line_ids = []
        line_origins = {}
        for index, line in enumerate(prepared.preview.lines):
            origin = (PreviewLineOrigin(service_id=line.service_id, source_id=line.source_id,
                source_line_number=line.source_line_number)
                if line.source_id is not None and line.source_line_number is not None else None)
            old_id = (old_by_origin.get((origin.source_id, origin.source_line_number, origin.service_id))
                      if origin is not None else None)
            if old_id is None and len(expected_ids) == len(prepared.preview.lines):
                old_id = expected_ids[index]
            if old_id is None and previous_context is not None and index < len(previous_context.line_ids):
                old_line = (previous_context.prepared.preview.lines[index]
                    if previous_context.prepared and index < len(previous_context.prepared.preview.lines) else None)
                if old_line is not None and old_line.service_id == line.service_id and old_line.description == line.description:
                    old_id = previous_context.line_ids[index]
            line_id = old_id or (f"source:{origin.source_id}:{origin.source_line_number}" if origin else "draft:" + secrets.token_hex(16))
            if line_id in line_ids:
                line_id = "draft:" + secrets.token_hex(16)
            line_ids.append(line_id)
            if origin is not None:
                line_origins[line_id] = origin
        command = InvoiceCommand.model_validate({**command.model_dump(),
            "initial_overrides": (),
            "preview_overrides": prepared.preview.user_overrides,
            "invoice_date": prepared.preview.invoice_date, "legacy_period": prepared.request.legacy_period,
            "service_period": prepared.request.service_period,
            "year": prepared.request.year, "month": prepared.request.month,
            "services": tuple(ServiceSelection(query=line.description, quantity=line.quantity)
                              for line in prepared.preview.lines)})
        self.contexts[uid] = DraftContext(draft=InvoiceDraft.from_command(command), command=command,
                                         prepared=prepared, selected_client_id=selected_id,
                                         separate_invoice=separate_invoice,
                                         supplier_review=supplier_review,
                                         selected_service_ids={i + 1: line.service_id for i, line in enumerate(prepared.preview.lines)},
                                         line_ids=tuple(line_ids), line_origins=line_origins)
        # The historical issuer is shown in the preview itself. Confirming that
        # exact preview is the user decision; a separate sample-review button
        # adds no financial evidence and interrupts ordinary invoice requests.
        self.supplier_reviews.pop(uid, None)
        pending = Pending(token=secrets.token_hex(16), prepared=prepared, expires_at=time.monotonic() + 300)
        self.pending[uid] = pending
        readonly = self.service.readonly_preview(prepared)
        mode = ("\nСоздание этого счёта заблокировано. Причина указана выше."
                if readonly and getattr(self.service.onec, "write_capable", False) is True else
                "\nREAD-ONLY: документ не создан. Запись, проведение и PDF отключены."
                if readonly else "\nTEST / MOCK: реальные счета в 1С не создаются." if self.service.onec.is_fake is True else "")
        same_recovery = prepared.operation_id in self.recoveries.get(uid, {})
        recovery_notice = ("\nДля этого основания уже есть подтверждённая операция. Новый документ не создаём; "
                           "отправьте /retry для её сверки и продолжения." if same_recovery else
                           "\nУ вас есть другая незавершённая операция. Её можно продолжить позже командой /retry."
                           if uid in self.recoveries else "")
        if getattr(self.service.onec, 'requires_tax_invoice', False) is True:
            # A new v2 preview is independent; unrelated older recoveries are
            # available through /retry and do not belong in this confirmation.
            recovery_notice = ""
        buttons = []
        if not same_recovery:
            buttons.append(InlineButton(
                text="\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c preview" if readonly else "\u0421\u043e\u0437\u0434\u0430\u0442\u044c \u0447\u0435\u0440\u043d\u043e\u0432\u0438\u043a \u0432 1\u0421"
                    if getattr(self.service.onec, "posting_enabled", True) is False else "\u041f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u044c",
                callback_data=f"invoice:confirm:{pending.token}"))
        buttons.extend([
            InlineButton(text="\u0418\u0437\u043c\u0435\u043d\u0438\u0442\u044c", callback_data=f"invoice:edit:{pending.token}"),
            InlineButton(text="\u041e\u0442\u043c\u0435\u043d\u0430", callback_data=f"invoice:cancel:{pending.token}"),
        ])
        return ConfirmationPrompt(text=notice + preview_text(prepared.preview) + mode + recovery_notice,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[buttons]))

    async def review_supplier(self, callback: CallbackQuery, request_id: str):
        uid = callback.sender.id
        match = re.fullmatch(r"supplier:([a-f0-9]{32}):(accept|cancel)", callback.data)
        pending = self.supplier_reviews.get(uid)
        if (not match or pending is None or time.monotonic() > pending.expires_at
                or not hmac.compare_digest(match[1], pending.token)):
            raise UserProblem("Эта кнопка относится к предыдущей версии preview. Используйте кнопки в последнем сообщении; запрос повторять не нужно.")
        self.supplier_reviews.pop(uid)
        if match[2] == "cancel":
            self.contexts.pop(uid, None)
            return "Запрос отменён. Документ не создавался."
        refreshed = await self.service.refresh(pending.prepared, request_id, uid)
        context = self.contexts[uid]
        if refreshed != pending.prepared:
            return self.show_preview(uid, refreshed, context.command, "Данные 1С изменились. Проверьте обновлённый источник.\n\n")
        scope = SupplierReviewScope.from_prepared(refreshed)
        self.contexts[uid] = DraftContext(**{**context.model_dump(), "supplier_review": scope})
        event(request_id=request_id, user_id=uid, stage="supplier_review", status="accepted")
        return self.show_preview(uid, refreshed, context.command)

    def show_client_choices(self, uid: int, command: InvoiceCommand | None, choices: ClientCandidates,
                            *, draft: InvoiceDraft | None = None) -> ConfirmationPrompt:
        context = self.contexts.get(uid)
        pending = PendingClientChoice(token=secrets.token_hex(16), command=command,
                                      draft=draft, choices=choices, expires_at=time.monotonic() + 300,
                                      separate_invoice=context is not None and context.separate_invoice)
        self.client_choices[uid] = pending
        self.pending.pop(uid, None)
        text = ["Выберите компанию из найденных вариантов:"]
        buttons = []
        for index, candidate in enumerate(choices.candidates, 1):
            text.append(f"{index}. {candidate.full_name} · {candidate.client_id[-8:]}"
                        + (f"\nTRN: {candidate.tax_number}" if candidate.tax_number else "\nTRN не заполнен"))
            buttons.append([InlineButton(text=f"{index}. {candidate.display_name[:40]} · {candidate.client_id[-8:]}",
                                          callback_data=f"client:{pending.token}:{index}")])
        text.append("Остальные параметры запроса сохранены. Состав и цена будут проверены после выбора. "
                    "Если нужной записи нет, напишите или наговорите другую часть названия.")
        buttons.append([InlineButton(text="Отмена", callback_data=f"client:{pending.token}:cancel")])
        return ConfirmationPrompt(text="\n\n".join(text), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

    async def choose_client(self, callback: CallbackQuery, request_id: str):
        uid = callback.sender.id
        match = re.fullmatch(r"client:([a-f0-9]{32}):([1-9]|1[0-9]|cancel)", callback.data)
        pending = self.client_choices.get(uid)
        if (not match or pending is None or time.monotonic() > pending.expires_at
                or not hmac.compare_digest(match[1], pending.token)):
            raise UserProblem("Выбор компании устарел или недействителен. Пришлите запрос заново.")
        if match[2] == "cancel":
            self.client_choices.pop(uid)
            self.contexts.pop(uid, None)
            return "Выбор компании отменён. Документ не создавался."
        index = int(match[2]) - 1
        return await self.select_client(uid, pending, index, request_id)

    async def select_client(self, uid: int, pending: PendingClientChoice, index: int, request_id: str):
        if (self.client_choices.get(uid) != pending or time.monotonic() > pending.expires_at
               ):
            raise UserProblem("Выбор компании устарел. Повторите поиск.")
        if index < 0:
            raise UserProblem("Кнопка выбора компании недействительна.")
        if index >= len(pending.choices.candidates):
            raise UserProblem("Кнопка выбора компании недействительна.")
        candidate = pending.choices.candidates[index]
        self.client_choices.pop(uid)
        draft = InvoiceDraft.from_command(pending.command) if pending.command is not None else pending.draft
        self.contexts[uid] = DraftContext(draft=draft,
                                         selected_client_id=candidate.client_id,
                                         separate_invoice=pending.separate_invoice)
        event(request_id=request_id, user_id=uid, stage="client_choice", status="selected")
        try:
            if pending.command is None:
                try:
                    fresh = ResolvedClient.model_validate(await asyncio.wait_for(
                        self.service.onec.resolve_client(draft.client, selected_id=candidate.client_id), self.service.timeout))
                    if fresh.client_id != candidate.client_id:
                        raise ValueError("Selected identity changed")
                except UserProblem:
                    self.contexts.pop(uid, None)
                    raise
                except Exception as exc:
                    self.contexts.pop(uid, None)
                    code = safe_backend_error(exc)
                    event(request_id=request_id, user_id=uid, stage="company_search", status="error", error=code)
                    raise WorkflowFailure("schema" if code in FIRSTBIT_SCHEMA_ERRORS else "resolve", None) from None
                if draft.invoice_date is None and draft.service_period is None:
                    return f"Компания выбрана: {fresh.display_name}. Укажите дату счёта или период услуг."
                try:
                    command = draft.command()
                except UserProblem:
                    return f"Компания выбрана: {fresh.display_name}. Укажите дату счёта или период услуг."
                return await self.prepare_command(uid, command, request_id)
            return await self.prepare_command(uid, pending.command, request_id)
        except UserProblem as exc:
            raise UserProblem("Компания выбрана. " + str(exc)) from None

    def show_service_choices(self, uid: int, command: InvoiceCommand, exc: ServiceChoiceRequired):
        pending = PendingServiceChoice(token=secrets.token_hex(16), command=command, line_number=exc.line_number,
            choices=exc.choices, expires_at=time.monotonic() + 300)
        self.service_choices[uid] = pending
        context = self.contexts[uid]
        # Preserve the complete attempted candidate draft, including any rows
        # added or replaced in the message that required this service choice.
        draft = InvoiceDraft(**{**InvoiceDraft.from_command(command).model_dump(),
            "unresolved_line": exc.line_number})
        self.contexts[uid] = DraftContext(**{**context.model_dump(), "draft": draft})
        buttons = [[InlineButton(text=(f"{i}. {item.display_name[:45]}" + (f" · {item.code}" if item.code else ""))[:64],
            callback_data=f"service:{pending.token}:{i}")] for i, item in enumerate(exc.choices.candidates, 1)]
        buttons.append([InlineButton(text="Отмена", callback_data=f"service:{pending.token}:cancel")])
        return ConfirmationPrompt(text=f"Выберите услугу для пункта {exc.line_number}:\n" + "\n".join(
            f"{i}. {item.display_name}" + (f" · код {item.code}" if item.code else f" · запись {item.service_id}")
            for i, item in enumerate(exc.choices.candidates, 1))
            + "\nСуммы и остальные параметры сохранены.", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

    async def choose_service(self, callback: CallbackQuery, request_id: str):
        uid = callback.sender.id
        match = re.fullmatch(r"service:([a-f0-9]{32}):([1-5]|cancel)", callback.data)
        pending = self.service_choices.get(uid)
        if (match is None or pending is None
                or time.monotonic() > pending.expires_at or not hmac.compare_digest(match[1], pending.token)):
            raise UserProblem("Выбор услуги устарел или недействителен. Повторите запрос.")
        if match[2] == "cancel":
            self.service_choices.pop(uid)
            self.contexts.pop(uid, None)
            return "Выбор услуги отменён. Документ не создавался."
        index = int(match[2]) - 1
        return await self.select_service(uid, pending, index, request_id)

    async def select_service(self, uid: int, pending: PendingServiceChoice, index: int, request_id: str):
        if (self.service_choices.get(uid) != pending
                or time.monotonic() > pending.expires_at):
            raise UserProblem("Выбор услуги устарел. Повторите запрос.")
        if index < 0 or index >= len(pending.choices.candidates):
            raise UserProblem("Недействительный номер услуги.")
        self.service_choices.pop(uid)
        context = self.contexts[uid]
        selected = {**context.selected_service_ids, pending.line_number: pending.choices.candidates[index].service_id}
        self.contexts[uid] = DraftContext(**{**context.model_dump(), "selected_service_ids": selected})
        event(request_id=request_id, user_id=uid, stage="service_choice", status="selected")
        return await self.prepare_command(uid, pending.command, request_id)

    async def search_company(self, uid: int, draft: InvoiceDraft, request_id: str):
        """Directory discovery before requiring a complete financial command."""
        self.pending.pop(uid, None)
        self.contexts[uid] = DraftContext(draft=draft)
        try:
            client = ResolvedClient.model_validate(await asyncio.wait_for(
                self.service.onec.resolve_client(draft.client), self.service.timeout))
            choices = ClientCandidates(candidates=(ClientCandidate(client_id=client.client_id,
                display_name=client.display_name, full_name=client.display_name),))
        except ClientChoiceRequired as exc:
            choices = exc.choices
        except UserProblem:
            raise
        except Exception as exc:
            code = safe_backend_error(exc)
            event(request_id=request_id, user_id=uid, stage="company_search", status="error", error=code)
            raise WorkflowFailure("schema" if code in FIRSTBIT_SCHEMA_ERRORS else "resolve", None) from None
        event(request_id=request_id, user_id=uid, stage="company_search", status="candidates")
        return self.show_client_choices(uid, None, choices, draft=draft)

    async def confirm(self, uid: int, pending: Pending, request_id: str):
        if pending.prepared.operation_id in self.recoveries.get(uid, {}):
            raise UserProblem("Для этого основания уже есть подтверждённый счёт. Отправьте /retry для его сверки и продолжения.")
        try:
            refreshed = await self.service.refresh(pending.prepared, request_id, uid)
        except UserProblem:
            self.pending.pop(uid, None)
            raise
        except WorkflowFailure as exc:
            if self.service.readonly_preview(pending.prepared):
                self.pending.pop(uid, None)
            elif exc.stage != "schema" and exc.state == "unknown":
                journal = self.service.journal
                if journal is None or journal.get_for_user(pending.prepared.operation_id, uid) is not None:
                    self.pending.pop(uid, None)
                    self._remember_recovery(uid, pending.prepared)
                else:
                    # Refresh failed before a durable mutation intent. Keep the
                    # current preview confirmable after a fresh provider read.
                    raise UserProblem("Не удалось проверить данные 1С перед созданием. Preview сохранён; "
                        "нажмите подтверждение ещё раз, когда 1С ответит.") from None
            raise
        if refreshed != pending.prepared:
            context = self.contexts[uid]
            return self.show_preview(uid, refreshed, context.command,
                                     "Данные 1С изменились. Проверьте обновлённый счёт и подтвердите заново.\n\n")
        self.pending.pop(uid, None)
        if self.service.readonly_preview(pending.prepared):
            if getattr(self.service.onec, "write_capable", False) is True:
                reason = pending.prepared.preview.write_blocker or "Учётные реквизиты не подтверждены для записи."
                return "Счёт не создан. Запись этого счёта заблокирована: " + reason
            return "Preview повторно проверен по данным FirstBit. Режим READ-ONLY: документ не создавался. Можно изменить запрос или отменить."
        self.confirmed_tokens[pending.token] = (uid, pending.prepared)
        return pending.prepared

    async def prepare_callback(self, callback: CallbackQuery, request_id: str):
        if callback.data.startswith("build:"):
            return await self.builder_callback(callback, request_id)
        if callback.data.startswith("recovery:"):
            match = re.fullmatch(r"recovery:([a-f0-9]{16})", callback.data)
            if match is None:
                raise UserProblem("Кнопка восстановления недействительна. Отправьте /retry.")
            return await self._choose_recovery(callback.sender.id, match[1])
        if callback.data.startswith("initialqty:"):
            uid = callback.sender.id
            match = re.fullmatch(r"initialqty:([a-f0-9]{32}):(one|edit|cancel)", callback.data)
            pending = self.initial_quantities.get(uid)
            if (not match or pending is None or time.monotonic() > pending.expires_at
                    or not hmac.compare_digest(match[1], pending.token)):
                raise UserProblem("Выбор количества устарел. Повторите запрос.")
            self.initial_quantities.pop(uid)
            if match[2] == "cancel":
                self.contexts.pop(uid, None)
                return "Запрос отменён. Документ не создавался."
            if match[2] == "edit":
                return f"Укажите количество для пункта {pending.line_number}, например «В пункте 2 количество 1». Остальные параметры сохранены."
            services = list(pending.command.services)
            selection = services[pending.line_number - 1]
            services[pending.line_number - 1] = ServiceSelection(query=selection.query, quantity=Decimal('1'))
            command = InvoiceCommand(**{**pending.command.model_dump(), "services": tuple(services)})
            context = self.contexts[uid]
            self.contexts[uid] = DraftContext(**{**context.model_dump(), "draft": InvoiceDraft.from_command(command)})
            return await self.prepare_command(uid, command, request_id)
        if callback.data.startswith("service:"):
            return await self.choose_service(callback, request_id)
        if callback.data.startswith("supplier:"):
            return await self.review_supplier(callback, request_id)
        if callback.data.startswith("client:"):
            return await self.choose_client(callback, request_id)
        uid = callback.sender.id
        parts = callback.data.split(":")
        try:
            if len(parts) != 3 or parts[0] != "invoice":
                raise ValueError("Unexpected callback")
            action = CallbackAction(action=parts[1], token=parts[2])
        except (ValueError, ValidationError):
            raise UserProblem("Кнопка недействительна. Пришлите команду заново.") from None
        pending = self.pending.get(uid)
        if (pending is None or time.monotonic() > pending.expires_at
                or not hmac.compare_digest(action.token, pending.token)):
            current = self.contexts.get(uid)
            remembered = (self.confirmed_tokens.get(action.token)
                          if action.action == 'confirm' and pending is None
                          and (current is None or current.prepared is None) else None)
            if remembered is not None and remembered[0] == uid:
                previous = remembered[1]
                owned = self.service.journal.get_for_user(previous.operation_id, uid) if self.service.journal else None
                if owned is not None and owned[1] == 'delivered':
                    return "Готовый Tax Invoice PDF уже отправлен в этот чат."
                if owned is not None and owned[1] == 'sending':
                    return "Отправка PDF уже началась. Проверьте чат; повторная отправка может дать два файла."
                return previous  # Same confirmed operation; reconciliation happens in execute.
            if current is not None and current.prepared is not None and current.command is not None:
                if self.service.journal is not None:
                    owned = self.service.journal.get_for_user(current.prepared.operation_id, uid)
                    if owned is not None:
                        return ("Готовый Tax Invoice PDF уже отправлен в этот чат." if owned[1] == 'delivered'
                            else "Этот счёт уже подтверждён. Обработка продолжается; результат пришлю сюда.")
                if pending is None or time.monotonic() > pending.expires_at:
                    self.pending.pop(uid, None)
                    return self.show_preview(uid, current.prepared, current.command,
                        "Кнопка прежнего preview больше не действует. Актуальный счёт:\n\n")
                return ConfirmationPrompt(text="Это кнопка прежнего preview. Актуальный счёт:\n\n"
                    + preview_text(pending.prepared.preview), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineButton(text="Подтвердить", callback_data=f"invoice:confirm:{pending.token}"),
                    InlineButton(text="Изменить", callback_data=f"invoice:edit:{pending.token}"),
                    InlineButton(text="Отмена", callback_data=f"invoice:cancel:{pending.token}")]]))
            return "Эта кнопка больше не действует. Для незавершённого счёта отправьте /retry; для нового — обычный запрос."
        if action.action == "cancel":
            self.pending.pop(uid)
            self.contexts.pop(uid, None)
            return "Команда отменена. Документ не создавался."
        if action.action == "edit":
            self.pending.pop(uid)
            return ("Напишите или наговорите правки обычными словами. Можно назвать услугу или номер пункта, "
                    "изменить количество, цену без НДС, налог, название, добавить или удалить несколько услуг сразу. "
                    "Например: «Удали Payroll services, у бухгалтерского обслуживания сделай 3 штуки». "
                    "Остальные параметры сохранены.")
        return await self.confirm(uid, pending, request_id)

    async def prepare(self, message: Message | CallbackQuery,
                      request_id: str) -> PreparedInvoice | ConfirmationPrompt | str:
        if isinstance(message, CallbackQuery):
            return await self.prepare_callback(message, request_id)
        uid = message.sender.id
        # A new message revokes selection buttons before parsing/downloading.
        previous_choice = self.client_choices.pop(uid, None)
        previous_service = self.service_choices.pop(uid, None)
        self.initial_quantities.pop(uid, None)
        self.supplier_reviews.pop(uid, None)
        pending = self.pending.get(uid)
        if pending is not None and time.monotonic() > pending.expires_at:
            self.pending.pop(uid)
        is_voice = message.voice is not None
        uncertain_voice = None
        if is_voice:
            if self.speech is None:
                raise UserProblem("Сейчас доступен только текст. Пришлите компанию и дату счёта.")
            if message.text is not None:
                raise UserProblem("Пришлите отдельно текст или голосовое сообщение.")
            try:
                event(request_id=request_id, user_id=uid, stage="download", status="started")
                audio = await self.telegram.download_voice(message.voice)
                event(request_id=request_id, user_id=uid, stage="stt", status="started")
                transcript = await self.speech.transcribe(audio)
                event(request_id=request_id, user_id=uid, stage="stt", status="success")
            except ExternalFailure as exc:
                event(request_id=request_id, user_id=uid, stage="voice", status="error", error=exc.code)
                raise
            except UncertainTranscript as exc:
                if getattr(self.service.onec, "preview_only", False) is not True:
                    event(request_id=request_id, user_id=uid, stage="voice", status="clarification")
                    raise
                uncertain_voice = exc
                transcript = exc.transcript
                event(request_id=request_id, user_id=uid, stage="voice", status="uncertain")
            except UserProblem:
                event(request_id=request_id, user_id=uid, stage="voice", status="clarification")
                raise
            text = transcript.text
        elif message.text is not None:
            text = message.text
        else:
            raise UserProblem("Пришлите текст или голосовое сообщение с командой создания счёта.")
        if len(text) <= 1000 and not any(ord(char) < 32 and not char.isspace() for char in text):
            text = normalize_request_text(text)
        if uid in self.builders:
            if text == "/cancel":
                self.builders.pop(uid, None)
                if self.builder_store is not None:
                    self.builder_store.delete(uid)
                self.contexts.pop(uid, None)
                return "Набор счёта отменён."
            if uncertain_voice is not None:
                raise uncertain_voice
            if self.builders[uid].expires_at < time.monotonic():
                self.builders.pop(uid)
                if self.builder_store is not None:
                    self.builder_store.delete(uid)
                raise UserProblem('Время набора счёта истекло. Пришлите компанию и дату заново.')
            if text.startswith('/'):
                if re.fullmatch(r'/retry(?:@[A-Za-z0-9_]+)?', text):
                    builder = self.builders[uid]
                    if builder.selected is not None:
                        if builder.quantity is not None:
                            return self.builder_tax_prompt(uid)
                        return ('Введите цену без НДС выбранной услуги.' if builder.price is None
                                else 'Введите количество выбранной услуги. Введённая цена сохранена.')
                    if builder.preview_failed:
                        return await self.finish_builder(uid, request_id)
                    return self.builder_menu(uid)
                if text not in ('/start', '/help'):
                    raise UserProblem('В меню услуг доступны /retry, /help и /cancel. Название услуги отправьте без /.')
            else:
                return self.builder_value(uid, text)
        if previous_choice is not None and not is_voice and re.fullmatch(r"[1-9]|1[0-9]", text):
            # The numeric reply is scoped to this user's current expiring prompt.
            self.client_choices[uid] = previous_choice
            return await self.select_client(uid, previous_choice, int(text) - 1, request_id)
        if previous_service is not None and not is_voice and re.fullmatch(r"[1-5]", text):
            self.service_choices[uid] = previous_service
            return await self.select_service(uid, previous_service, int(text) - 1, request_id)
        if not is_voice and text in ("/start", "/help"):
            return ("Подготовка счёта по данным 1С.\n"
                    "Например: Сформируй счёт Ромашке на 1 октября.\n"
                    "Выберите компанию, затем услуги кнопками. Для каждой услуги укажите цену и количество. Завершите набор кнопкой «Подтвердить состав → Preview».\n"
                    "Сначала покажем полный preview. До подтверждения документы не создаются.\n"
                    "Правки можно писать или наговаривать коротко: остальные поля сохраняются.\n"
                    "После preview: «Цена 1500», «НДС 5%», «Без НДС», «Назови услугу Бухгалтерское обслуживание». "
                    "Цена — за единицу без НДС в валюте preview. Услугу можно указать названием или номером пункта.\n"
                    "Если год/месяц даты не указан, используем текущий или дату из контекста — проверьте preview.\n"
                    + ("Сейчас TEST / MOCK: вымышленные данные и тестовый PDF, реальные счета не создаются."
                       if self.service.onec.is_fake is True else
                       "Сейчас READ-ONLY: только историческое предложение и проверка preview; запись и PDF отключены."
                       if (getattr(self.service.onec, "preview_only", False) is True
                           and getattr(self.service.onec, "write_capable", False) is not True) else
                       "После подтверждения используется штатная печатная форма 1С."))
        if not is_voice and text == "/cancel":
            self.pending.pop(uid, None)
            self.contexts.pop(uid, None)
            if uid in self.recoveries:
                return "\u041d\u043e\u0432\u044b\u0439 preview \u043e\u0442\u043c\u0435\u043d\u0451\u043d. \u041f\u0440\u0435\u0436\u043d\u044f\u044f \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043d\u043d\u0430\u044f \u043e\u043f\u0435\u0440\u0430\u0446\u0438\u044f \u043e\u0441\u0442\u0430\u0451\u0442\u0441\u044f \u043d\u0430 \u0441\u0432\u0435\u0440\u043a\u0435; \u043e\u0442\u043f\u0440\u0430\u0432\u044c\u0442\u0435 /retry \u0434\u043b\u044f \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0438."
            return "\u041e\u0436\u0438\u0434\u0430\u044e\u0449\u0430\u044f \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043d\u0438\u044f \u043a\u043e\u043c\u0430\u043d\u0434\u0430 \u043e\u0442\u043c\u0435\u043d\u0435\u043d\u0430; \u0434\u043e\u043a\u0443\u043c\u0435\u043d\u0442 \u043d\u0435 \u0441\u043e\u0437\u0434\u0430\u0432\u0430\u043b\u0441\u044f."
        if not is_voice and text.startswith("/retry"):
            retry = re.fullmatch(r"/retry(?: ([a-f0-9]{16}))?", text)
            if retry is None:
                raise UserProblem("Отправьте /retry и выберите операцию из списка.")
            if retry[1] is not None:
                return await self._choose_recovery(uid, retry[1])
            selected = await self._retry_choice(uid)
            if selected is None:
                context = self.contexts.get(uid)
                if getattr(self.service.onec, "preview_only", False) is True and context is not None:
                    self.pending.pop(uid, None)
                    if (context.draft.client is not None and context.draft.invoice_date is None
                            and context.draft.service_period is None):
                        return await self.search_company(uid, context.draft, request_id)
                    return await self.prepare_command(uid, context.draft.command(), request_id, context)
                return "Нет незавершённой операции для восстановления."
            return selected
        if not is_voice and text.startswith("/confirm"):
            match = re.fullmatch(r"/confirm ([a-f0-9]{32})", text)
            pending = self.pending.get(uid)
            if (not match or pending is None or time.monotonic() > pending.expires_at
                    or not hmac.compare_digest(match[1], pending.token)):
                current = self.contexts.get(uid)
                if current is not None and current.prepared is not None and current.command is not None:
                    return self.show_preview(uid, current.prepared, current.command,
                        "Подтверждение прежнего preview истекло. Проверьте актуальный счёт:\n\n")
                raise UserProblem("Это подтверждение больше не действует. Новый счёт можно сформировать обычным запросом.")
            return await self.confirm(uid, pending, request_id)
        event(request_id=request_id, user_id=uid, stage="interpret", status="started")
        context = self.contexts.get(uid)
        if (pending is None and context is not None and context.prepared is not None
                and context.prepared.operation_id in self.recoveries.get(uid, {})):
            # A confirmed operation is recoverable, but is no longer an editable
            # preview. A fresh message starts a separate draft.
            context = None
        prior_context = context
        prior_pending = self.pending.get(uid)
        if getattr(self.service.onec, "preview_only", False) is True:
            query = service_refinement_phrase(text) if previous_service is not None else company_search_phrase(text)
            if query is not None:
                if previous_service is not None:
                    services = list(previous_service.command.services)
                    original = services[previous_service.line_number - 1]
                    services[previous_service.line_number - 1] = ServiceSelection(query=query, quantity=original.quantity)
                    command = InvoiceCommand(**{**previous_service.command.model_dump(), "services": tuple(services)})
                    saved = self.contexts[uid]
                    selected = {number: key for number, key in saved.selected_service_ids.items()
                        if number != previous_service.line_number}
                    self.contexts[uid] = DraftContext(draft=InvoiceDraft.from_command(command),
                        selected_client_id=saved.selected_client_id, selected_service_ids=selected)
                    return await self.prepare_command(uid, command, request_id)
                if previous_choice is not None and previous_choice.command is not None:
                    command = InvoiceCommand.model_validate({**previous_choice.command.model_dump(), "client": query})
                    self.contexts[uid] = DraftContext(draft=InvoiceDraft.from_command(command))
                    return await self.prepare_command(uid, command, request_id)
                base = previous_choice.draft if previous_choice is not None and previous_choice.draft is not None else InvoiceDraft()
                return await self.search_company(uid, InvoiceDraft.model_validate({**base.model_dump(), "client": query}), request_id)
        language_context = context or self.last_contexts.get(uid)
        try:
            draft = language_context.draft if language_context else None
            if (isinstance(self.interpreter, CommandInterpreter) and context is not None
                    and context.prepared is not None
                    and "preview_ready" in inspect.signature(self.interpreter.interpret).parameters):
                interpretation = await self.interpreter.interpret(text, draft,
                    preview_ready=True)
            else:
                interpretation = await self.interpreter.interpret(text, draft)
        except ExternalFailure as exc:
            if is_voice and exc.code in ("openai_timeout", "openai_api_error"):
                event(request_id=request_id, user_id=uid, stage="interpret", status="error", error=exc.code)
                raise UserProblem("Голос распознан:\n«" + text + "»\n\n"
                    "Сервис разбора команды не ответил. Документ не создавался. "
                    "Этот текст можно отправить повторно, не записывая голос заново.") from None
            raise
        event(request_id=request_id, user_id=uid, stage="interpret", status="parsed")
        if uncertain_voice is not None:
            intent = interpretation.intent
            # Never apply uncertain speech as an edit or financial override. A new
            # readonly proposal must first pass an explicit company selection.
            if interpretation.command is None and (intent is None or intent.action != "create"
                    or intent.client is None or intent.preview_changes
                    or any(e.price is not None or e.amount is not None or e.tax is not None for e in intent.initial_overrides)):
                raise uncertain_voice
            if interpretation.command is not None and interpretation.command.preview_overrides:
                raise uncertain_voice
        if interpretation.command is not None:
            command = interpretation.command
            context = None
            self.pending.pop(uid, None)
        else:
            intent = interpretation.intent
            if intent.action == "cancel":
                self.pending.pop(uid, None)
                self.contexts.pop(uid, None)
                return "Команда отменена. Документ не создавался."
            if intent.action == "reject":
                raise UserProblem("Укажите запрос на счёт или изменение его полей. В готовом preview можно явно изменить цену, НДС или название услуги.")
            if context is None and intent.client is None:
                context = self.last_contexts.get(uid)
            if intent.draft_mutations:
                if (context is None or context.prepared is None or context.command is None
                        or intent.client is not None or intent.services or intent.invoice_date is not None
                        or intent.service_period is not None or intent.initial_overrides or intent.preview_changes):
                    raise UserProblem("Для изменения пунктов нужен текущий preview. Сначала сформируйте счёт, затем укажите пункты для правки.")
                command, line_ids, origins, selected_ids, issues = apply_draft_mutations(
                    context.prepared, context.command, context.line_ids,
                    context.line_origins, intent.draft_mutations)
                if command == context.command:
                    return "\n".join(issues) if issues else "В preview уже указаны эти значения. Подтверждение остаётся действительным."
                prior_pending = self.pending.get(uid)
                base = InvoiceDraft.from_command(command)
                self.contexts[uid] = DraftContext(draft=base, command=command, prepared=context.prepared,
                    selected_client_id=context.selected_client_id, supplier_review=context.supplier_review,
                    require_client_choice=context.require_client_choice, separate_invoice=context.separate_invoice,
                    selected_service_ids=selected_ids,
                    line_ids=line_ids, line_origins=origins)
                try:
                    result = await self.prepare_command(uid, command, request_id, self.contexts[uid])
                except (UserProblem, WorkflowFailure):
                    self.contexts[uid] = context
                    if prior_pending is not None:
                        self.pending[uid] = prior_pending
                    raise
                if issues:
                    notice = "Применил однозначные правки. Уточните только эту часть:\n" + "\n".join(issues) + "\n\n"
                    result = ConfirmationPrompt(text=notice + result.text, reply_markup=result.reply_markup) if isinstance(result, ConfirmationPrompt) else result
                return result
            new_scope = re.search(r"\b(?:нов\w*|друг\w*)\s+сч[её]т\b|"
                r"\b(?:сформир\w*|созд\w*|выстав\w*|подготов\w*|сдела\w*)\b.*\bсч[её]т\b|"
                r"\b(?:для|компани\w*|клиент\w*|контрагент\w*)\b|\b(?:new|another)\s+invoice\b", text, re.I)
            new_invoice = intent.action == "create" and (intent.client is not None or new_scope)
            if (intent.tax is not None and intent.tax.mode != "default" and context is not None and not new_invoice
                    and (context.prepared is not None or context.draft.initial_overrides)
                    and getattr(self.service.onec, "preview_only", False) is True):
                tax = intent.tax
                request = PreviewTaxRequest(mode=tax.mode, query=tax.query)
                rate_evidence = None
                treatment = explicit_tax_treatment(tax.evidence, source=text)
                literal_rate = explicit_tax_rate(tax.evidence) if not treatment else None
                if treatment:
                    request = PreviewTaxRequest(mode=treatment)
                elif literal_rate is not None:
                    rate, rate_evidence = literal_rate
                    request = PreviewTaxRequest(mode="rate", rate=rate)
                elif tax.mode == "without_tax" and not re.search(r"\bбез\s+(?:ндс|налог\w*)|\bno\s+vat\b", tax.evidence, re.I):
                    raise UserProblem("Укажите явно «Без НДС» или точную ставку, например «НДС 0%».")
                elif tax.mode == "profile" and tax.query is not None:
                    match = re.fullmatch(r"(?:НДС\s*)?([0-9]+(?:[.,][0-9]+)?)\s*%", tax.query, re.I)
                    if match:
                        rate_evidence = match[1]
                        request = PreviewTaxRequest(mode="rate", rate=explicit_decimal(rate_evidence, places=3))
                intent = InvoiceIntent.model_validate({**intent.model_dump(), "tax": None,
                    "preview_changes": intent.preview_changes + (IntentPreviewChange(tax=request,
                        line_number=explicit_line_target(text, text.casefold().index(tax.evidence.casefold())),
                        tax_evidence=tax.evidence, rate_evidence=rate_evidence),)})
            if intent.preview_changes:
                # The model may label an explicit field patch as "create" even with a
                # prepared local draft. Repair only the action, never values or scope.
                if (intent.action == "create" and intent.client is None and context is not None
                        and (context.prepared is not None or context.draft.initial_overrides) and not new_scope):
                    intent = InvoiceIntent.model_validate({**intent.model_dump(), "action": "edit"})
                if (context is None or context.prepared is None and not context.draft.initial_overrides or intent.action == "create"
                        or intent.client is not None and intent.client.casefold() != context.draft.client.casefold()):
                    raise UserProblem("Сначала подготовьте preview для нужной компании, затем измените его цену, НДС или название.")
                for change in intent.preview_changes:
                    if context.prepared is not None and change.currency is not None and change.currency != context.prepared.preview.currency:
                        raise UserProblem(f"В preview валюта {context.prepared.preview.currency}. Укажите цену в этой валюте; конвертация не выполняется.")
            base = context.draft if context else InvoiceDraft()
            if intent.action == "create" and intent.client is not None:
                self.pending.pop(uid, None)
                base, context = InvoiceDraft(), None
            draft = merge_intent(base, intent)
            same_lines = (context is not None and draft.client == context.draft.client
                and len(draft.services) == len(context.draft.services)
                and all(new.query == old.query for new, old in zip(draft.services, context.draft.services)))
            self.contexts[uid] = DraftContext(draft=draft, command=context.command if context else None,
                                            prepared=context.prepared if context else None,
                                            selected_client_id=context.selected_client_id if context
                                                and draft.client == context.draft.client else None,
                                            supplier_review=context.supplier_review if context
                                                and draft.client == context.draft.client else None,
                                            separate_invoice=bool(context and context.separate_invoice)
                                                or bool(_SEPARATE_INVOICE.search(text)),
                                            selected_service_ids=context.selected_service_ids if same_lines else {},
                                            line_ids=context.line_ids if same_lines else (),
                                            line_origins=context.line_origins if same_lines else {})
            if intent.action == "clarify":
                messages = {"client": "Уточните компанию.", "date": "Уточните дату счёта.",
                            "service": "Уточните название услуги.", "tax": "Уточните налоговый режим.",
                            "unsupported": "Уточните запрос на счёт."}
                known_locally = {"client": draft.client is not None,
                                 "date": draft.invoice_date is not None and draft.incomplete_date is None,
                                 "service": bool(draft.services)}
                if not known_locally.get(intent.clarification, False):
                    if (getattr(self.service.onec, "preview_only", False) is True and draft.client is not None
                            and self.contexts[uid].selected_client_id is None and intent.clarification == "date"):
                        return await self.search_company(uid, draft, request_id)
                    raise UserProblem(messages.get(intent.clarification, "Уточните недостающий параметр.") + " Остальные данные сохранены.")
            try:
                command = draft.command()
            except UserProblem:
                if prior_context is not None:
                    self.contexts[uid] = prior_context
                if (getattr(self.service.onec, "preview_only", False) is True and draft.client is not None
                        and draft.invoice_date is None and draft.service_period is None
                        and self.contexts[uid].selected_client_id is None and not draft.preview_overrides):
                    return await self.search_company(uid, draft, request_id)
                raise
        if context is None:
            self.contexts[uid] = DraftContext(draft=InvoiceDraft.from_command(command),
                                             separate_invoice=bool(_SEPARATE_INVOICE.search(text)))
        if uncertain_voice is not None:
            self.contexts[uid] = DraftContext.model_validate({**self.contexts[uid].model_dump(),
                "require_client_choice": True})
        try:
            result = await self.prepare_command(uid, command, request_id, context)
        except (UserProblem, WorkflowFailure):
            unresolved_service = (self.contexts.get(uid) is not None
                and self.contexts[uid].draft.unresolved_line is not None)
            if prior_context is not None and not unresolved_service:
                self.contexts[uid] = prior_context
            if prior_pending is not None and not unresolved_service:
                self.pending[uid] = prior_pending
            raise
        if uncertain_voice is not None and isinstance(result, ConfirmationPrompt):
            result = ConfirmationPrompt(text=("Я услышал неуверенно: «" + text + "»\n"
                "Выберите компанию ниже. Затем проверьте дату, количество и налог в preview.\n\n" + result.text),
                reply_markup=result.reply_markup)
        return result

    def builder_menu(self, uid: int):
        builder = self.builders[uid]
        builder.token = secrets.token_hex(16)
        builder.expires_at = time.monotonic() + 3600
        self.save_builder(uid)
        indexes = visible_services(builder)
        start = builder.page * 8
        buttons = [[InlineButton(text=builder.catalog.services[i].display_name[:64],
            callback_data=f"build:{builder.token}:item{i}")]
            for i in indexes[start:start + 8]]
        navigation = []
        if builder.page:
            navigation.append(InlineButton(text="← Назад", callback_data=f"build:{builder.token}:page{builder.page - 1}"))
        if start + 8 < len(indexes):
            navigation.append(InlineButton(text="Далее →", callback_data=f"build:{builder.token}:page{builder.page + 1}"))
        if navigation:
            buttons.append(navigation)
        buttons.append([InlineButton(text="Поиск услуги", callback_data=f"build:{builder.token}:search"),
                        InlineButton(text="Все услуги", callback_data=f"build:{builder.token}:all")])
        if builder.view != 'home':
            buttons.append([InlineButton(text="К частым услугам" if builder.catalog.frequent_ids else "К началу",
                                         callback_data=f"build:{builder.token}:home")])
        if builder.rows:
            buttons.append([InlineButton(text="Подтвердить состав → Preview", callback_data=f"build:{builder.token}:done")])
        buttons.append([InlineButton(text="Отмена", callback_data=f"build:{builder.token}:cancel")])
        summary = "\n".join(f"{i}. {row.query[:100]} — {row.quantity} × {edit.price} {builder.catalog.currency}, "
            f"{self.builder_tax_label(edit.tax or builder.command.tax.explicit_choice())}"
            for i, (row, edit) in enumerate(zip(builder.rows, builder.edits), 1))
        heading = (f"Поиск «{builder.query}»: найдено {len(indexes)}." if builder.query else "Поиск услуги."
                   ) if builder.view == 'search' else (
                   "Все услуги." if builder.view == 'all' else
                   "Часто используемые этой компанией услуги." if builder.catalog.frequent_ids else "Выберите услугу.")
        if builder.view == 'search' and builder.query and not indexes:
            heading += " Ничего не найдено. Попробуйте другое слово или откройте все услуги."
        if len(indexes) > 8:
            heading += f" Страница {builder.page + 1}/{(len(indexes) + 7) // 8}."
        return ConfirmationPrompt(text=(f"Счёт: {builder.command.client}, {builder.command.invoice_date or builder.command.period}.\n"
            + heading + "\nНапишите часть названия услуги, например cert, AML или сертификат, либо нажмите кнопку услуги.\n"
            + ("\nВыбрано:\n" + summary + "\n" if summary else "")
            + "\nУкажите цену, количество и налог для каждой услуги."),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

    @staticmethod
    def builder_tax_label(tax):
        if tax is None:
            return "Налог по умолчанию"
        if tax.mode == "rate":
            return f"VAT {tax.rate:f}%"
        if tax.mode == "profile":
            return tax.query
        return {"outside_scope": "Out of Scope", "export": "Export (0%)",
                "without_tax": "Без НДС", "with_tax": "С НДС"}[tax.mode]

    def builder_tax_choices(self, builder):
        choices = {"vat": PreviewTaxRequest(mode="rate", rate=Decimal("5")),
                   "outside": PreviewTaxRequest(mode="outside_scope"),
                   "export": PreviewTaxRequest(mode="export")}
        requested = builder.command.tax.explicit_choice()
        if requested is not None and requested not in choices.values():
            choices["requested"] = requested
        return choices

    def builder_tax_prompt(self, uid):
        builder = self.builders[uid]
        builder.token = secrets.token_hex(16)
        builder.expires_at = time.monotonic() + 3600
        self.save_builder(uid)
        buttons = [[InlineButton(text=self.builder_tax_label(tax)[:64],
            callback_data=f"build:{builder.token}:tax{key}")]
            for key, tax in self.builder_tax_choices(builder).items()]
        buttons.append([InlineButton(text="Отмена", callback_data=f"build:{builder.token}:cancel")])
        item = builder.catalog.services[builder.selected]
        return ConfirmationPrompt(text=f"{item.display_name}\n"
            f"{builder.quantity} × {builder.price.price} {builder.catalog.currency}\n"
            "Выберите налог для этой услуги.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

    async def builder_callback(self, callback, request_id):
        uid = callback.sender.id
        match = re.fullmatch(r"build:([a-f0-9]{32}):(item\d+|page\d+|done|cancel|search|all|home|tax(?:vat|outside|export|requested))", callback.data)
        builder = self.builders.get(uid)
        if (not match or builder is None or builder.expires_at < time.monotonic()
                or not hmac.compare_digest(match[1], builder.token)):
            raise UserProblem("Эта кнопка устарела. Используйте последнее меню услуг или /retry, чтобы восстановить сохранённый ввод.")
        action = match[2]
        if action == "cancel":
            self.builders.pop(uid)
            if self.builder_store is not None:
                self.builder_store.delete(uid)
            self.contexts.pop(uid, None)
            return "Набор счёта отменён."
        if action.startswith("tax"):
            tax = self.builder_tax_choices(builder).get(action[3:])
            if builder.selected is None or builder.price is None or builder.quantity is None or tax is None:
                raise UserProblem("Выбор налога сейчас недоступен.")
            item = builder.catalog.services[builder.selected]
            row = ServiceSelection(query=item.display_name, quantity=builder.quantity)
            edit = PreviewLineOverride(**{**builder.price.model_dump(), "tax": tax})
            builder.rows += (row,)
            builder.edits += (edit,)
            builder.ids += (item.service_id,)
            builder.selected = None
            builder.price = None
            builder.quantity = None
            builder.view = 'home'
            builder.query = ''
            builder.page = 0
            return self.builder_menu(uid)
        if builder.selected is not None:
            raise UserProblem("Сначала укажите цену, количество и налог выбранной услуги.")
        if action in ('search', 'all', 'home'):
            builder.view = action
            builder.query = ''
            builder.page = 0
            return self.builder_menu(uid)
        if action.startswith("page"):
            page = int(action[4:])
            if page * 8 >= len(visible_services(builder)):
                raise UserProblem("Страница услуг недоступна.")
            builder.page = page
            return self.builder_menu(uid)
        if action.startswith("item"):
            index = int(action[4:])
            if index not in visible_services(builder)[builder.page * 8:builder.page * 8 + 8]:
                raise UserProblem("Выберите услугу из последнего меню или воспользуйтесь поиском.")
            if len(builder.rows) >= 20:
                raise UserProblem("В счёте поддерживается до 20 услуг. Подтвердите текущий состав.")
            builder.selected = index
            self.save_builder(uid)
            return f"{builder.catalog.services[index].display_name}\nВведите цену за единицу без НДС в {builder.catalog.currency}, например 1500."
        return await self.finish_builder(uid, request_id)

    async def finish_builder(self, uid: int, request_id: str):
        builder = self.builders[uid]
        if builder.expires_at < time.monotonic():
            raise UserProblem('Время набора счёта истекло. Пришлите компанию и дату заново.')
        if not builder.rows:
            raise UserProblem("Выберите хотя бы одну услугу.")
        command = InvoiceCommand(**{**builder.command.model_dump(), "services": builder.rows,
            "initial_overrides": builder.edits, "catalog_pricing": True})
        previous = self.contexts[uid]
        self.contexts[uid] = DraftContext(draft=InvoiceDraft.from_command(command),
            selected_client_id=previous.selected_client_id,
            separate_invoice=builder.separate_invoice,
            selected_service_ids={i: key for i, key in enumerate(builder.ids, 1)})
        try:
            result = await self.prepare_command(uid, command, request_id)
        except Exception:
            self.contexts[uid] = previous
            builder.preview_failed = True
            self.save_builder(uid)
            raise
        self.builders.pop(uid, None)
        if self.builder_store is not None:
            self.builder_store.delete(uid)
        return result

    def builder_value(self, uid: int, text: str):
        builder = self.builders[uid]
        if builder.expires_at < time.monotonic():
            self.builders.pop(uid)
            if self.builder_store is not None:
                self.builder_store.delete(uid)
            raise UserProblem("Время набора счёта истекло. Пришлите компанию и дату заново.")
        if builder.selected is None:
            query = text.strip()
            if not 2 <= len(query) <= 200:
                raise UserProblem("Введите от 2 до 200 символов названия услуги.")
            builder.view = 'search'
            builder.query = query
            builder.page = 0
            return self.builder_menu(uid)
        if builder.quantity is not None:
            raise UserProblem("Выберите налог кнопкой или отправьте /retry.")
        number = explicit_decimal(text, places=2 if builder.price is None else 3)
        try:
            if builder.price is None:
                builder.price = PreviewLineOverride(line_number=len(builder.rows) + 1,
                    price=number, currency=builder.catalog.currency)
                self.save_builder(uid)
                return "Введите количество, например 1 или 2,5."
            item = builder.catalog.services[builder.selected]
            builder.quantity = ServiceSelection(query=item.display_name, quantity=number).quantity
        except ValidationError:
            raise UserProblem("Укажите допустимое число: цена неотрицательная, количество больше нуля.") from None
        return self.builder_tax_prompt(uid)

    async def prepare_command(self, uid: int, command: InvoiceCommand, request_id: str,
                              context: DraftContext | None = None) -> ConfirmationPrompt:
        if (not command.services and (context is None or context.prepared is None)
                and getattr(self.service.onec, "write_capable", False) is True
                and hasattr(self.service.onec, "invoice_catalog")):
            draft_context = self.contexts[uid]
            selected = draft_context.selected_client_id
            client = None
            if selected is None:
                try:
                    client = ResolvedClient.model_validate(await asyncio.wait_for(
                        self.service.onec.resolve_client(command.client), self.service.timeout))
                except ClientChoiceRequired as exc:
                    return self.show_client_choices(uid, command, exc.choices)
            if (not draft_context.separate_invoice
                    and (selected is not None or not draft_context.require_client_choice)
                    and command.invoice_date is not None and command.tax.mode == 'default'
                    and command.previous == 'none' and not command.preview_overrides):
                client_id = selected if selected is not None else client.client_id
                confirmed = self._matching_confirmed_invoices(uid, lambda confirmed: (
                    confirmed.request.client_id == client_id
                    and confirmed.preview.invoice_date == command.invoice_date
                    and (command.period is None or confirmed.preview.service_period == command.period)))
                if confirmed and selected is not None:
                    fresh = ResolvedClient.model_validate(await asyncio.wait_for(
                        self.service.onec.resolve_client(command.client, selected_id=selected), self.service.timeout))
                    if fresh.client_id != selected:
                        raise UserProblem("Компания изменилась в 1С. Выполните поиск заново.")
                existing = self._existing_operation_prompt(uid, confirmed_matches=confirmed)
                if existing is not None:
                    return existing
            if selected is None:
                return self.show_client_choices(uid, command, ClientCandidates(candidates=(
                    ClientCandidate(client_id=client.client_id, display_name=client.display_name,
                        full_name=client.display_name),)))
            catalog = InvoiceCatalog.model_validate(await asyncio.wait_for(
                self.service.onec.invoice_catalog(selected), self.service.timeout))
            if not catalog.services:
                raise UserProblem("В 1С нет доступных услуг.")
            self.pending.pop(uid, None)
            self.builders[uid] = InvoiceBuilder(token=secrets.token_hex(16), command=command,
                catalog=catalog, expires_at=time.monotonic() + 3600, client_id=selected,
                separate_invoice=draft_context.separate_invoice)
            return self.builder_menu(uid)
        try:
            prepared = await self.service.prepare(command, request_id, uid,
                existing=context.prepared if context else None, old_command=context.command if context else None,
                selected_client_id=self.contexts[uid].selected_client_id,
                require_client_choice=self.contexts[uid].require_client_choice,
                selected_service_ids=self.contexts[uid].selected_service_ids,
                selected_line_origins={index + 1: self.contexts[uid].line_origins[line_id]
                    for index, line_id in enumerate(self.contexts[uid].line_ids)
                    if line_id in self.contexts[uid].line_origins})
        except ClientChoiceRequired as exc:
            event(request_id=request_id, user_id=uid, stage="client_choice", status="required")
            return self.show_client_choices(uid, command, exc.choices)
        except ServiceChoiceRequired as exc:
            event(request_id=request_id, user_id=uid, stage="service_choice", status="required")
            return self.show_service_choices(uid, command, exc)
        except InitialQuantityRequired as exc:
            pending = PendingInitialQuantity(token=secrets.token_hex(16), command=command,
                line_number=exc.line_number, expires_at=time.monotonic() + 300)
            self.initial_quantities[uid] = pending
            return ConfirmationPrompt(text=(f"Пункт {exc.line_number}: указана сумма без НДС {exc.amount}. "
                f"В образце количество {exc.quantity} {exc.uom}; с ним цена до копейки не даёт точную сумму. "
                "Использовать количество 1? Сумма и налоговый запрос сохранятся."),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineButton(text="Количество 1", callback_data=f"initialqty:{pending.token}:one")],
                    [InlineButton(text="Уточнить текстом", callback_data=f"initialqty:{pending.token}:edit")],
                    [InlineButton(text="Отмена", callback_data=f"initialqty:{pending.token}:cancel")]]))
        except ServiceProblem as exc:
            saved = self.contexts[uid]
            draft = InvoiceDraft.model_validate({**InvoiceDraft.from_command(command).model_dump(),
                "unresolved_line": exc.line_number})
            self.contexts[uid] = DraftContext(**{**saved.model_dump(), "draft": draft})
            raise
        event(request_id=request_id, user_id=uid, stage="interpret", status="success")
        return self.show_preview(uid, prepared, command)

    async def handle(self, message: Message | CallbackQuery, receipt: Receipt, request_id: str,
                     *, background_attempt: int = -1) -> None:
        uid = message.sender.id
        stage = "interpret"
        try:
            if receipt.response_text is None:
                if receipt.prepared is None:
                    try:
                        prepared = await self.prepare(message, request_id)
                    except BackendFailure as exc:
                        code = safe_backend_error(exc)
                        if code not in FIRSTBIT_SCHEMA_ERRORS:
                            raise
                        event(request_id=request_id, user_id=uid, stage="resolve", status="error", error=code)
                        raise WorkflowFailure("schema", None) from None
                    if isinstance(prepared, ConfirmationPrompt):
                        receipt.response_text = prepared.text
                        receipt.response_markup = prepared.reply_markup
                    elif isinstance(prepared, str):
                        receipt.response_text = prepared
                    else:
                        # Freeze interpretation BEFORE any financial operation. A Telegram
                        # redelivery never runs STT/LLM again or selects a different command.
                        receipt.prepared = PreparedInvoice.model_validate(prepared)
                if receipt.prepared is not None:
                    delivery = DeliveredInvoice(telegram_user_id=uid,
                                                operation_id=receipt.prepared.operation_id)
                    journal = self.service.journal
                    durable_status = journal.delivery_status(delivery.operation_id, uid) if journal is not None else None
                    if (self.defer_financial and background_attempt < 0
                            and durable_status not in ('delivered', 'sending')
                            and delivery.operation_id in self._completion_tasks):
                        receipt.prepared = None
                        receipt.response_text = "Этот счёт уже обрабатывается. Результат и PDF пришлю сюда автоматически."
                        await self.telegram.send_text(uid, receipt.response_text)
                        receipt.response_sent = 1
                        return
                    if (self.defer_financial and background_attempt < 0
                            and durable_status not in ('delivered', 'sending') and journal is not None):
                        frozen = receipt.prepared
                        journal.reserve(frozen, uid)
                        self._remember_recovery(uid, frozen)
                        self._queue_completion(uid, frozen)
                        receipt.prepared = None
                        receipt.response_text = ("Подтверждение принято. Проверяю Invoice и Tax Invoice в 1С; "
                                                 "готовый PDF пришлю сюда автоматически.")
                        try:
                            await self.telegram.send_text(uid, receipt.response_text)
                        except DeliveryFailure:
                            pass  # The durable completion is already queued.
                        receipt.response_sent = 1
                        return
                    if delivery in self.delivered or durable_status == "delivered":
                        event(request_id=request_id, user_id=uid, stage="delivery", status="duplicate",
                              operation_id=delivery.operation_id)
                        old = self.delivered.get(delivery)
                        if old is None:
                            old = journal.get(delivery.operation_id).prepared
                        same = old.preview.digest == receipt.prepared.preview.digest
                        receipt.prepared = None
                        receipt.response_text = ("Этот счёт уже отправлен вам. Второй PDF не отправляем." if same else
                            "На это основание уже создан и отправлен счёт с другими данными. Новую версию не создаём. Обратитесь к оператору.")
                    elif delivery in self.delivery_attempted or durable_status == "sending":
                        event(request_id=request_id, user_id=uid, stage="delivery", status="unconfirmed",
                              operation_id=delivery.operation_id)
                        receipt.prepared = None
                        receipt.response_text = (
                            "Не удалось подтвердить доставку PDF: файл мог быть отправлен. "
                            "Второй раз автоматически не отправляем. Проверьте чат и обратитесь к оператору."
                        )
                    else:
                        stage = "invoice"
                        if (getattr(self.service.onec, 'requires_tax_invoice', False) is True
                                and not receipt.progress_sent):
                            receipt.progress_sent = True
                            try:
                                await self.telegram.send_text(uid,
                                    "Подтверждение принято. Проверяю Invoice в 1С и готовлю штатный PDF. Файл пришлю сюда.")
                            except DeliveryFailure:
                                pass  # Progress text never gates accounting or PDF.
                        try:
                            if background_attempt >= 0:
                                result = await self.service.execute(receipt.prepared, request_id, uid, resume_confirmed=True)
                            else:
                                result = await self.service.execute(receipt.prepared, request_id, uid)
                        except WorkflowFailure as first:
                            if (getattr(self.service.onec, 'requires_tax_invoice', False) is not True
                                    or first.state not in ('draft', 'posted')
                                    or first.stage not in _COMPLETION_RETRY_STAGES
                                    or background_attempt >= 0):
                                raise
                            # One bounded GET-first continuation of the same frozen
                            # operation. Journal claims still prohibit blind writes.
                            result = await self.service.execute(receipt.prepared, request_id, uid)
                        if result.pdf is None:
                            if result.invoice.posted:
                                if journal is not None:
                                    journal.finalized_without_pdf(delivery.operation_id, uid)
                                self._forget_recovery(uid, delivery.operation_id)
                                self._forget_preview_for(uid, delivery.operation_id)
                                receipt.response_text = (f"Счёт №{result.invoice.number or result.invoice.document_id} проведён в 1С и проверен чтением. "
                                    f"ID: {result.invoice.document_id}. Штатный PDF пока недоступен.")
                            else:
                                self._remember_recovery(uid, receipt.prepared)
                                receipt.response_text = (f"Черновик счёта №{result.invoice.number or result.invoice.document_id} создан в 1С и проверен чтением. "
                                    f"ID: {result.invoice.document_id}. Проведение заблокировано: нужна атомарная проверка в 1С. "
                                    "Повторная операция не создаст новый счёт. /retry проверит этот же документ.")
                            receipt.prepared = None
                            await self.telegram.send_text(uid, receipt.response_text)
                            receipt.response_sent = len(message_chunks(receipt.response_text))
                            return
                        stage = "delivery"
                        if journal is not None and not journal.claim_delivery(delivery.operation_id, uid):
                            raise UserProblem("Доставка уже начата или выполнена. Автоматически повторять PDF нельзя; проверьте чат.")
                        # Telegram has no idempotency key for sendDocument. A lost response
                        # leaves delivery unknown, so a retry must not send another PDF.
                        self.delivery_attempted.add(delivery)
                        if (getattr(self.service.onec, 'requires_tax_invoice', False) is True
                                and result.tax_invoice is None):
                            await self.telegram.send_pdf(uid, result.pdf.content, is_mock=False, ordinary_invoice=True)
                        else:
                            await self.telegram.send_pdf(uid, result.pdf.content, is_mock=self.service.onec.is_fake is True)
                        if journal is not None:
                            journal.delivered(delivery.operation_id, uid)
                        self.delivered[delivery] = receipt.prepared
                        self._forget_recovery(uid, delivery.operation_id)
                        context = self._forget_preview_for(uid, delivery.operation_id)
                        if context is not None:
                            self.last_contexts[uid] = context
                        event(request_id=request_id, user_id=uid, stage=stage, status="success",
                              document_id=result.invoice.document_id)
                        return
        except UserProblem as exc:
            unparsed = str(exc) == HELP
            event(request_id=request_id, user_id=uid, stage=stage, status="clarification",
                  error="request_not_understood" if unparsed else None)
            receipt.response_text = ("Не удалось разобрать запрос целиком. Напишите или произнесите название компании отдельно — "
                "я найду варианты. Дату и услуги можно уточнить после выбора."
                if unparsed and getattr(self.service.onec, "preview_only", False) is True else str(exc))
        except WorkflowFailure as exc:
            receipt.failure_stage = exc.stage
            receipt.failure_state = exc.state
            if exc.stage == "stale" and exc.state == "not_started" and receipt.prepared is not None:
                try:
                    refreshed = await self.service.refresh(receipt.prepared, request_id, uid)
                    context = self.contexts[uid]
                    prompt = self.show_preview(uid, refreshed, context.command,
                        "Данные изменились перед записью. Проверьте новый preview и подтвердите заново.\n\n")
                    receipt.prepared = None
                    receipt.response_text, receipt.response_markup = prompt.text, prompt.reply_markup
                except UserProblem as problem:
                    receipt.prepared = None
                    receipt.response_text = str(problem)
                except WorkflowFailure as failure:
                    self._remember_recovery(uid, receipt.prepared)
                    receipt.response_text = failure_text(failure)
            else:
                if receipt.prepared is not None:
                    self._remember_recovery(uid, receipt.prepared)
                if background_attempt >= 0 and exc.stage in _PREFLIGHT_WAIT_STAGES:
                    if background_attempt == 0:
                        receipt.response_text = ("Подтверждённый счёт занят другой сессией 1С."
                            if exc.stage == 'editing_lock' else "Форма подтверждённого счёта в 1С временно недоступна.")
                        receipt.response_text += " Я продолжу с этим же документом, когда смогу открыть его в 1С."
                elif (background_attempt == 0 and exc.stage in _COMPLETION_RETRY_STAGES
                      and exc.state in ('draft', 'posted')):
                    receipt.response_text = ("1С пока не подтвердила завершение операции. "
                        "Через короткую паузу автоматически сверю этот же счёт и продолжу; новый Invoice не создаю.")
                elif exc.stage == 'tax_pdf' and background_attempt >= 0:
                    receipt.response_text = (
                        "Invoice и Tax Invoice проведены в 1С, но 1С не выдала PDF после повторной попытки. "
                        "Документы сохранены; нужна проверка доступа к печати FirstBit.")
                elif background_attempt > 0 and exc.stage in _COMPLETION_RETRY_STAGES:
                    receipt.response_text = ("Автоматически завершить операцию пока не удалось. "
                        "Состояние сохранено; бухгалтерские действия не повторялись вслепую. "
                        "Команда /retry проверит состояние и продолжит этот же счёт.")
                else:
                    receipt.response_text = failure_text(exc)
        except DeliveryFailure:
            if receipt.prepared is not None:
                self._remember_recovery(uid, receipt.prepared)
            raise
        except ExternalFailure as exc:
            event(request_id=request_id, user_id=uid, stage=stage, status="error", error=exc.code)
            receipt.response_text = ("Не удалось безопасно распознать запрос. Документ не создавался. Повторите запрос позже."
                + (" Данные незавершённого счёта сохранены." if uid in self.contexts else ""))
        if receipt.response_text is not None:
            chunks = message_chunks(receipt.response_text)
            for index in range(receipt.response_sent, len(chunks)):
                await self.telegram.send_text(uid, chunks[index],
                    receipt.response_markup if index == len(chunks) - 1 else None)
                receipt.response_sent = index + 1
