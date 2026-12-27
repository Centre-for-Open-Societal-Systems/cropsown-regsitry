"""Close the platform's gaps around what the ingestion pipeline does with a Farmer's messages.

A repeated notice (same event ID) is stored once: the platform stores every delivery
(install_farmer_ingest). And the platform's Celery worker (registry-platform 1.2.2-rc.625), when it turns an UPDATE from the pipeline into
a change request, has two gaps that this module closes for the Celery worker only:

* it never creates the section payload validator that creating the request calls, so every pipeline
  change request fails with "'NoneType' object has no attribute 'validate'";
* it creates the request but never starts its approval workflow, so the request waits for ever. Here the
  workflow is started with the service token, the same call a staff-created request makes, so the
  policy bound to the section (awe_policy_configurations) decides how many levels of approval it needs,
  including none. Every approval request (this one and a staff-made one) carries two facts for that policy,
  set on the server in memory: change_type, and source, which is "farmer-registry" only for a request raised
  here from the Farmer Registry's signed search answer on the Farmer identity or record status section.

Remove it when the platform does both itself.

A profile notice triggers a lookup of the Farmer Registry, and Crop's copy follows the answer of the
Farmer Registry. Identity and record status changes are raised one after the other so the platform
can approve them in sequence. Remove that when the platform can carry one message to two sections.
"""
import asyncio
import importlib
import logging
import re
from collections.abc import Mapping
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime

from sqlalchemy import event, func, or_, select, update
from sqlalchemy.orm import attributes

from .ingestion_pipeline.enricher_services.g2p_cropsown_enricher_services import (
    FarmerReferenceError,
    G2PFarmerRegistryEnricherService,
    KNOWN_STATUSES,
    _timestamp,
    explain,
    normalize_farmer_id,
)

_logger = logging.getLogger("cropsown-pipeline-change-request")

# Approval context facts are written in memory from the current step and never read from payloads or
# stored partner identifiers.
FARMER_REGISTRY_SOURCE = "farmer-registry"
FARMER_REGISTRY_ACTOR = "Farmer Registry"
IDENTITY_SECTION_ID = "cropsown_farmer_identity_section_01"
STATUS_SECTION_ID = "cropsown_farmer_record_header"
VERIFIED_SOURCE_SECTIONS = frozenset({IDENTITY_SECTION_ID, STATUS_SECTION_ID})
NAME_PARTS = ("first_name", "middle_name", "last_name")
WAITING_PREFIX = "Waiting for "
IGNORED_IDENTITY_KEYS = frozenset({"internal_record_id", "functional_record_id", "edit_action", "documents", "registration_date"})
STATUS_SECTION_SUFFIX = "farmer_record_header"
INACTIVE_REASON = "Farmer inactive in the Farmer Registry"
PROFILE_EVENT = "farmer-registry.farmer-profile.v1"
# The notice with the Farmer's profile, and the one that names the Farmer only.
PROFILE_MODEL = "FARMER_REGISTRY_FARMER_PROFILE_V1"
CHANGED_MODEL = "FARMER_REGISTRY_FARMER_PROFILE_CHANGED_V1"
IFARM_MODEL = "IFARM_TO_CROP_INTAKE"
_verified_source: ContextVar[tuple[str, str] | None] = ContextVar("cropsown_verified_source", default=None)


def drop_record_identifier(item) -> None:
    """A change never rewrites which record it is about. The answer's template carries functional_record_id
    for the ADD path (the Farmer's functional ID is its Farmer ID); on an UPDATE the section does not allow it."""
    if isinstance(item, dict):
        item.pop("functional_record_id", None)
        return
    (getattr(item, "__pydantic_extra__", None) or {}).pop("functional_record_id", None)
    getattr(item, "model_fields_set", set()).discard("functional_record_id")


def _norm_value(field: str, value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        if field == "fayda_fan_id":
            return "".join(cleaned.split())
        if field == "gender":
            return cleaned.casefold()
        if field == "mobile_number":
            digits = "".join(ch for ch in cleaned if ch.isdigit())
            if digits.startswith("251") and len(digits) == 12:
                return digits[3:]
            if digits.startswith("0") and len(digits) == 10:
                return digits[1:]
            return digits or cleaned
        return cleaned
    return value


def _identity_changed(row: dict, farmer) -> bool:
    """True when an incoming identity field differs from the stored Farmer record."""
    return any(
        key not in IGNORED_IDENTITY_KEYS
        and _norm_value(key, value) != _norm_value(key, getattr(farmer, key, None))
        for key, value in row.items()
    )


def _use_in_place_of(extension, base) -> None:
    """Idempotent: one instance of the extension, at the position of the platform's own service, so
    get_component() on the platform class (and on the extension) finds it first."""
    from openg2p_fastapi_common.context import component_registry

    if extension in component_registry:
        component_registry.remove(extension)
    first = next((index for index, item in enumerate(component_registry) if isinstance(item, base)),
                 len(component_registry))
    component_registry.insert(first, extension)


def install_farmer_ingest() -> bool:
    """The platform's ingest service, taking a repeated Farmer notice or iFarm activity once. Every process that ingests."""
    try:
        from openg2p_registry_core.errors import G2PRegistryErrorCodes, G2PRegistryException
        from openg2p_registry_core.models import DataModel, IncomingRawData, IncomingRawDataPayload
        from openg2p_registry_core.services import G2PIngestService
        from openg2p_registry_core.services.g2p_template_service import G2PTemplateService
    except ImportError:
        return False

    def refuse(message):
        raise G2PRegistryException(code=G2PRegistryErrorCodes.INVALID_REQUEST.value[1], message=message)

    class RepeatedDelivery(Exception):
        def __init__(self, correlation_id, template_store_id):
            self.result = correlation_id, template_store_id

    class FarmerIngestService(G2PIngestService):
        async def ingest_data(self, *args, **kwargs):
            try:
                return await super().ingest_data(*args, **kwargs)
            except RepeatedDelivery as delivery:
                return delivery.result

        # Overrides a private platform method because the platform has no hook between receiving a
        # message and storing it. Remove this when the platform ignores a repeated message ID itself.
        async def _match_model_signature_pattern(self, data_model_id, ingest_data, session):
            match = await super()._match_model_signature_pattern(data_model_id, ingest_data, session)
            model = await session.get(DataModel, data_model_id)
            if model.data_model_mnemonic not in (PROFILE_MODEL, CHANGED_MODEL, IFARM_MODEL):
                return match
            partner, _, notice, key_path = match
            message_id = self._match_message_id_pattern(ingest_data, key_path)
            if model.data_model_mnemonic == IFARM_MODEL:
                if not isinstance(message_id, str) or not message_id.strip():
                    refuse("The iFarm message must have a message ID.")
            else:
                notice = notice if isinstance(notice, Mapping) else {}
                farmer_ids = [notice.get("farmer_id")]
                if model.data_model_mnemonic == PROFILE_MODEL:
                    reference = notice.get("farmer_reference")
                    farmer_ids.append(reference.get("farmer_id") if isinstance(reference, Mapping) else None)
                if any(not isinstance(value, str) or not re.fullmatch(r"FR-[0-9]{10}", value) for value in farmer_ids):
                    refuse(explain("FARMER_REFERENCE_INVALID_FARMER_ID"))
                if len(set(farmer_ids)) != 1 or not isinstance(message_id, str) or not message_id.strip():
                    refuse("The Farmer notice must have an event ID and matching Farmer IDs.")

            # The platform uses this same transaction to insert and commit the raw row.
            # Concurrent deliveries wait here, then see the committed original.
            lock_key = f"farmer-ingest:{partner.partner_id}:{data_model_id}:{message_id}"
            await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))
            earlier = await session.scalar(
                select(IncomingRawData.ingest_correlation_id)
                .join(IncomingRawDataPayload, IncomingRawDataPayload.ingest_id == IncomingRawData.ingest_id)
                .where(
                    IncomingRawData.partner_id == partner.partner_id,
                    IncomingRawData.data_model_id == data_model_id,
                    # Also recognizes deliveries stored before the key path used the event ID.
                    or_(IncomingRawData.ingest_message_id == message_id,
                        IncomingRawDataPayload.raw_data_json[("body", "message", "payload", "event_id")]
                        .as_string() == message_id),
                )
                .order_by(IncomingRawData.receipt_date_time, IncomingRawData.ingest_id)
                .limit(1)
            )
            if earlier is not None:
                template_store_id = None
                if model.response_template_document_id:
                    template_store_id = await G2PTemplateService.get_component().resolve_template_store_id(
                        session, model.response_template_document_id)
                raise RepeatedDelivery(earlier, template_store_id)
            return match

    if type(G2PIngestService.get_component()).__name__ != FarmerIngestService.__name__:
        _use_in_place_of(FarmerIngestService(), G2PIngestService)
    return True


def _farmer_model():
    return importlib.import_module("openg2p_registry_extensions.register_domain.models").G2PRegisterFarmer


def _apply_answer_names(row: dict, reference: dict, farmer) -> None:
    """Empty name parts the answer holds as null or blank; preserve missing ones."""
    for part in NAME_PARTS:
        if part in reference:
            value = reference[part]
            if value is None or (isinstance(value, str) and not value.strip()):
                row[part] = None
    if any(part not in reference for part in NAME_PARTS):
        parts = [row[p] if p in row else getattr(farmer, p, None) for p in NAME_PARTS]
        joined = " ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
        if joined and len(joined) <= 100:
            row["farmer_name"] = joined


def _wake_waiting_notices(connection, internal_record_id: str | None = None) -> None:
    """Return notices set aside for a record with no pending change request back to PENDING."""
    from openg2p_registry_core.models import (ApprovalStatusEnum, G2PRegisterChangeRequest,
                                             IncomingClassifiedData, ProcessStatusEnum)
    still_pending = select(G2PRegisterChangeRequest.change_request_id).where(
        G2PRegisterChangeRequest.internal_record_id == IncomingClassifiedData.internal_record_id,
        G2PRegisterChangeRequest.approval_status == ApprovalStatusEnum.PENDING.value,
    )
    statement = update(IncomingClassifiedData).where(
        IncomingClassifiedData.ingestion_status == ProcessStatusEnum.NOT_APPLICABLE.value,
        IncomingClassifiedData.transformation_status == ProcessStatusEnum.PROCESSED.value,
        IncomingClassifiedData.ingestion_latest_error_code.like(WAITING_PREFIX + "%"),
        ~still_pending.exists(),
    )
    if internal_record_id is not None:
        statement = statement.where(IncomingClassifiedData.internal_record_id == internal_record_id)
    connection.execute(statement.values(
        ingestion_status=ProcessStatusEnum.PENDING.value,
        ingestion_latest_error_code=None,
    ))


def _on_change_request_update(_mapper, connection, target) -> None:
    if (target.approval_status == "PENDING"
            or not attributes.get_history(target, "approval_status").has_changes()):
        return
    try:
        with connection.begin_nested():
            _wake_waiting_notices(connection, target.internal_record_id)
    except Exception as error:  # noqa: BLE001 - the approval goes on; the next notice or start wakes them
        _logger.error("Waiting notices were not woken for record %s: %s",
                      target.internal_record_id, type(error).__name__)


def install_notice_waking() -> None:
    """Wake notices set aside for a Farmer when a change request leaves PENDING."""
    try:
        from openg2p_registry_core.models import G2PRegisterChangeRequest
    except ImportError:
        return
    if not event.contains(G2PRegisterChangeRequest, "after_update", _on_change_request_update):
        event.listen(G2PRegisterChangeRequest, "after_update", _on_change_request_update)


async def _wake_ready_notices(session_maker) -> None:
    """Take up every notice whose record has no open request, in a transaction of its own."""
    try:
        async with session_maker() as session:
            await session.run_sync(lambda s: _wake_waiting_notices(s.connection()))
            await session.commit()
    except Exception as error:  # noqa: BLE001 - it is tried again with the next notice
        _logger.error("Waiting notices were not looked through: %s", type(error).__name__)


async def _newest_applied_approved_at(session, internal_record_id: str):
    """The approval time of the newest Farmer Registry answer applied to this farmer, or None.

    Only the answers behind this module's own approved requests count; they alone name FARMER_REGISTRY_ACTOR."""
    from openg2p_registry_core.models import (ApprovalStatusEnum, ChangeRequestSourceEnum, G2PRegisterChangeRequest,
                                             IncomingClassifiedData, IncomingEnrichedTransformedData)
    answers = (await session.execute(
        select(IncomingEnrichedTransformedData.enriched_data_json)
        .join(IncomingClassifiedData, IncomingClassifiedData.ingest_id == IncomingEnrichedTransformedData.ingest_id)
        .join(G2PRegisterChangeRequest,
              G2PRegisterChangeRequest.change_request_id == IncomingClassifiedData.change_request_id)
        .where(G2PRegisterChangeRequest.internal_record_id == internal_record_id,
               G2PRegisterChangeRequest.approval_status == ApprovalStatusEnum.APPROVED.value,
               G2PRegisterChangeRequest.change_request_source == ChangeRequestSourceEnum.INGESTION_PIPELINE.value,
               G2PRegisterChangeRequest.created_by == FARMER_REGISTRY_ACTOR)
    )).scalars()
    return max((_timestamp(answer["farmer_reference"]["approved_at"]) for answer in answers), default=None)


async def _create_verified_change_request(session, classified, farmer, section_id: str, fields: dict) -> str:
    """Create a Farmer change request from the verified search answer with in-memory source proof."""
    from openg2p_registry_core.models import (ChangeRequestSourceEnum, G2PRegisterSection,
                                             G2PRegisterUITab, G2PRegisterUITabSection)
    from openg2p_registry_core.schemas import ChangePayload, ChangeRequestRequestPayload
    from openg2p_registry_core.services.g2p_change_request_worker_service import G2PChangeRequestWorkerService

    section = await session.get(G2PRegisterSection, section_id)
    if not section:
        raise RuntimeError(f"Farmer section {section_id} is not configured")
    tab_id = (await session.execute(
        select(G2PRegisterUITabSection.tab_id)
        .join(G2PRegisterUITab, G2PRegisterUITab.tab_id == G2PRegisterUITabSection.tab_id)
        .where(
            G2PRegisterUITabSection.register_id == classified.register_id,
            G2PRegisterUITabSection.section_id == section_id,
            G2PRegisterUITab.register_id == classified.register_id,
        )
        .order_by(G2PRegisterUITab.tab_order.asc(), G2PRegisterUITabSection.section_order.asc())
        .limit(1)
    )).scalar_one_or_none()
    if not tab_id:
        raise RuntimeError(f"No tab configured for farmer section {section_id}")
    row = deepcopy(fields)
    drop_record_identifier(row)
    row["edit_action"] = "UPDATE"
    row["internal_record_id"] = farmer.internal_record_id
    payload = ChangeRequestRequestPayload(
        register_id=classified.register_id, tab_id=tab_id, section_id=section_id,
        section_register_id=section.section_register_id,
        internal_record_id=farmer.internal_record_id,
        change_payload=[ChangePayload.model_validate(row)],
    )
    token = _verified_source.set((farmer.internal_record_id, section_id))
    try:
        cr = await G2PChangeRequestWorkerService.get_component().create_change_request(
            payload, session, source_partner_id=classified.partner_id,
            created_by=FARMER_REGISTRY_ACTOR,
            change_request_source=ChangeRequestSourceEnum.INGESTION_PIPELINE.value,
        )
    finally:
        _verified_source.reset(token)
    return cr.change_request_id


def _extensions():
    """The two component classes, built when the platform is there (a no-op on a platform without them)."""
    from openg2p_registry_core.services import G2PAweIntegrationService
    from openg2p_registry_core.services.change_request_payload_utils import domain_fields_from_change_payload
    from openg2p_registry_core.services.g2p_change_request_worker_service import G2PChangeRequestWorkerService

    class ApprovalFactsAweIntegrationService(G2PAweIntegrationService):
        """Writes change_type and source of every approval request in memory, never from a payload."""

        async def start_change_request_workflow(self, session, change_request, domain_fields, *args, **kwargs):
            section_id = getattr(change_request, "section_id", None)
            record_id = getattr(change_request, "internal_record_id", None)
            is_verified = (
                _verified_source.get() == (record_id, section_id)
                and section_id in VERIFIED_SOURCE_SECTIONS
            )
            facts = {"change_type": "UPDATE" if record_id else "ADD",
                     "source": FARMER_REGISTRY_SOURCE if is_verified else "unverified"}
            cleaned = [{**{key: value for key, value in (item or {}).items() if key not in facts}, **facts}
                       for item in domain_fields or []]
            return await super().start_change_request_workflow(session, change_request, cleaned, *args, **kwargs)

    class PipelineChangeRequestWorkerService(G2PChangeRequestWorkerService):
        """A change request raised by the pipeline starts its approval workflow."""

        async def create_change_request(self, payload, session, source_partner_id=None, created_by=None,
                                        change_request_source=None):
            for item in payload.change_payload or []:
                drop_record_identifier(item)
            change_request = await super().create_change_request(
                payload, session, source_partner_id, created_by, change_request_source)
            await G2PAweIntegrationService.get_component().start_change_request_workflow(
                session,
                change_request,
                [domain_fields_from_change_payload(item) for item in payload.change_payload or []],
                bearer_token=None,
                requester=created_by,
                skip_awe_when_token_missing=True,
            )
            return change_request

    return G2PAweIntegrationService, ApprovalFactsAweIntegrationService, \
        G2PChangeRequestWorkerService, PipelineChangeRequestWorkerService


def protect_approval_facts() -> bool:
    """Register approval facts and notice waking (every process: API start-up and install())."""
    install_notice_waking()
    try:
        base, extension, _, _ = _extensions()
    except ImportError:
        return False
    existing = base.get_component()
    if type(existing).__name__ != extension.__name__:
        _use_in_place_of(extension(), base)
    return True


async def _handle_profile_update(ingest_id: str, session_maker, mark_failure=None) -> bool:
    """Align a Farmer's copy with the Farmer Registry's signed search answer."""
    from openg2p_registry_core.models import (ApprovalStatusEnum, G2PRegisterChangeRequest,
                                             G2PRegisterSection, IncomingClassifiedData,
                                             IncomingEnrichedTransformedData, IncomingRawDataPayload,
                                             PipelineActionEnum, ProcessStatusEnum)

    def set_outcome(row, status, error=None, *, bump=False):
        if bump:
            row.ingestion_number_of_attempts = (row.ingestion_number_of_attempts or 0) + 1
        row.ingestion_status, row.ingestion_latest_error_code = status, error
        row.ingestion_date_time = datetime.now()

    created_id = None
    try:
        async with session_maker() as session:
            classified = await session.get(IncomingClassifiedData, ingest_id)
            if (not classified or classified.pipeline_action != PipelineActionEnum.UPDATE.value
                    or classified.section_id != IDENTITY_SECTION_ID):
                return False
            raw = await session.get(IncomingRawDataPayload, ingest_id)
            notice = raw.raw_data_json if raw else None
            for key in ("body", "message", "payload"):
                notice = notice.get(key) if isinstance(notice, dict) else None
            if not isinstance(notice, dict) or notice.get("event_type") != PROFILE_EVENT:
                return False

            await _wake_ready_notices(session_maker)
            farmer_id = normalize_farmer_id(notice.get("farmer_id"))
            await session.execute(
                select(func.pg_advisory_xact_lock(func.hashtextextended(f"farmer-profile:{farmer_id}", 0))))
            await session.refresh(classified)
            farmer = (await session.execute(select(_farmer_model()).where(
                _farmer_model().functional_record_id == farmer_id,
                _farmer_model().record_status.in_(KNOWN_STATUSES)))).scalars().first()
            if farmer is None:
                raise FarmerReferenceError("FARMER_REFERENCE_NOT_FOUND")
            if classified.internal_record_id and classified.internal_record_id != farmer.internal_record_id:
                raise FarmerReferenceError("FARMER_REFERENCE_IDENTITY_MISMATCH")
            classified.internal_record_id = farmer.internal_record_id

            async def set_aside():
                """Wait for an open request of the farmer on any section: the platform approves them in order only."""
                pending = (await session.execute(select(G2PRegisterChangeRequest.change_request_id).where(
                    G2PRegisterChangeRequest.internal_record_id == farmer.internal_record_id,
                    G2PRegisterChangeRequest.approval_status == ApprovalStatusEnum.PENDING.value,
                ).with_for_update())).scalars().all()
                if pending:
                    label = "its own" if classified.change_request_id in pending else "another"
                    set_outcome(classified, ProcessStatusEnum.NOT_APPLICABLE.value,
                                f"{WAITING_PREFIX}{label} request of farmer {farmer_id}")
                    await session.commit()
                return bool(pending)

            if await set_aside():
                return True
            own = (await session.get(G2PRegisterChangeRequest, classified.change_request_id)
                   if classified.change_request_id else None)
            if own is not None and own.approval_status != ApprovalStatusEnum.APPROVED.value:
                set_outcome(classified, ProcessStatusEnum.FAILED.value,
                            f"The change request for farmer {farmer_id} was {own.approval_status.lower()}")
                await session.commit()
                return True

            reference = await asyncio.to_thread(
                G2PFarmerRegistryEnricherService().search, farmer_id, allow_inactive=True)
            # A person may have asked for a change meanwhile, and an approval waited for has changed the farmer.
            if await set_aside():
                return True
            await session.refresh(farmer)
            newest_applied = await _newest_applied_approved_at(session, farmer.internal_record_id)
            answered = _timestamp(reference["approved_at"])
            if newest_applied is not None and answered < newest_applied:
                set_outcome(classified, ProcessStatusEnum.PROCESSED.value, bump=True)
                await session.commit()
                return True

            transform_fn = importlib.import_module(
                "openg2p_registry_celery_worker.tasks.ingest_data_transformation_worker"
            )._transform_enriched_data_json
            enriched_payload = {"event_type": PROFILE_EVENT, "farmer_id": farmer_id, "farmer_reference": reference}
            transformed = await session.run_sync(lambda s: transform_fn(classified, enriched_payload, s))
            stored = await session.get(IncomingEnrichedTransformedData, ingest_id)
            if stored is None:
                stored = IncomingEnrichedTransformedData(ingest_id=ingest_id)
                session.add(stored)
            stored.enriched_data_json, stored.transformed_data_json = enriched_payload, transformed

            section = await session.get(G2PRegisterSection, IDENTITY_SECTION_ID)
            rows = transformed.get(section.section_mnemonic) if isinstance(transformed, dict) and section else None
            if not (isinstance(rows, list) and rows and isinstance(rows[0], dict) and rows[0]):
                raise ValueError("SECTION_DATA_MISSING_IN_TRANSFORMED_PAYLOAD")
            row = deepcopy(rows[0])
            _apply_answer_names(row, reference, farmer)

            target_section = target_fields = None
            if _identity_changed(row, farmer):
                target_section, target_fields = IDENTITY_SECTION_ID, row
            elif reference.get("record_status") in KNOWN_STATUSES and farmer.record_status != reference["record_status"]:
                target_section, target_fields = STATUS_SECTION_ID, {"record_status": reference["record_status"]}
                reason = reference.get("record_status_reason")
                if isinstance(reason, str) and reason.strip():
                    target_fields["record_status_reason"] = reason.strip()

            # Its own request was approved and the same section still differs: only a newer answer or a person's later
            # change explains that. Anything else would ask for ever.
            stuck = own is not None and own.section_id == target_section and answered == newest_applied \
                and not await session.scalar(
                select(G2PRegisterChangeRequest.change_request_id).where(
                    G2PRegisterChangeRequest.internal_record_id == farmer.internal_record_id,
                    G2PRegisterChangeRequest.approval_status == ApprovalStatusEnum.APPROVED.value,
                    G2PRegisterChangeRequest.created_by != FARMER_REGISTRY_ACTOR,
                    G2PRegisterChangeRequest.approved_at > own.approved_at).limit(1))
            if target_section is None:
                set_outcome(classified, ProcessStatusEnum.PROCESSED.value, bump=True)
            elif stuck:
                set_outcome(classified, ProcessStatusEnum.FAILED.value,
                            f"Farmer {farmer_id} still differs on {target_section} after approved change request")
            else:
                created_id = await _create_verified_change_request(
                    session, classified, farmer, target_section, target_fields)
                classified.change_request_id = created_id
                set_outcome(classified, ProcessStatusEnum.NOT_APPLICABLE.value,
                            f"{WAITING_PREFIX}its own request of farmer {farmer_id}")
            await session.commit()
    except FarmerReferenceError as error:
        reason = explain(str(error), detail=error.detail)
        _logger.error("Profile update failed for ingest_id %s: %s", ingest_id, str(error))
        if callable(mark_failure):
            await mark_failure(ingest_id, reason, session_maker)
        raise RuntimeError(reason) from None
    except Exception as error:
        _logger.error("Profile update failed for ingest_id %s: %s", ingest_id, type(error).__name__)
        if callable(mark_failure):
            await mark_failure(ingest_id, type(error).__name__, session_maker)
        raise RuntimeError(f"Profile update failed: {type(error).__name__}") from None

    if created_id:
        try:
            from openg2p_registry_core.helpers.notification import NotificationHelper, NotificationWorkflow
            async with session_maker() as session:
                await NotificationHelper.dispatch_change_request_notification(
                    created_id, NotificationWorkflow.CHANGE_REQUEST_CREATED, session)
        except Exception as error:
            _logger.error("Notification failed for change request %s: %s", created_id, type(error).__name__)
    return True


def _install_profile_status_hook() -> bool:
    """Wrap the Celery change-request worker so profile notices follow the Farmer Registry answer."""
    try:
        worker = importlib.import_module("openg2p_registry_celery_worker.tasks.change_request_ingest_worker")
    except ImportError:
        return False
    original = getattr(worker, "_process_change_request_ingest_async", None)
    if not callable(original) or not hasattr(worker, "_session_maker"):
        _logger.error("Profile status hook skipped: %s lacks expected worker targets", worker)
        return False
    if getattr(original, "_cropsown_profile_status_hook", False):
        return True

    async def wrapped(ingest_id: str) -> None:
        mark_failure = getattr(worker, "_mark_change_request_ingest_failure", None)
        if not await _handle_profile_update(ingest_id, worker._session_maker, mark_failure):
            await original(ingest_id)

    wrapped._cropsown_profile_status_hook = True
    worker._process_change_request_ingest_async = wrapped
    try:
        from celery import signals
    except ImportError:
        return True

    def wake_on_start(**_kwargs):
        async def wake():
            await _wake_ready_notices(worker._session_maker)
            # This is the parent process: a pool process started later must not inherit its connection.
            await worker._session_maker.kw["bind"].dispose()
        worker._loop.run_until_complete(wake())

    # Celery keeps a weak reference otherwise, and this function would be gone at once.
    signals.worker_ready.connect(wake_on_start, weak=False)
    return True


def install() -> bool:
    """The Celery worker: the section payload validator exists, and a pipeline change request is approved."""
    try:
        from openg2p_registry_core.services import G2PChangeRequestSectionPayloadService
        _, _, base, extension = _extensions()
    except ImportError:
        return False
    protect_approval_facts()
    install_farmer_ingest()
    if G2PChangeRequestSectionPayloadService.get_component() is None:
        G2PChangeRequestSectionPayloadService()
    if type(base.get_component()).__name__ != extension.__name__:
        _use_in_place_of(extension(), base)
        _logger.info("Pipeline change requests start their approval workflow")
    _install_profile_status_hook()
    return True
