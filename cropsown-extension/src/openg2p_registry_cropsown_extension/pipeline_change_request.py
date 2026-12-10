"""Make a change request raised by the ingestion pipeline go through approval.

The platform's Celery worker (registry-platform 1.2.2-rc.625), when it turns an UPDATE from the pipeline into
a change request, has two gaps that this module closes for the Celery worker only:

* it never creates the section payload validator that creating the request calls, so every pipeline
  change request fails with "'NoneType' object has no attribute 'validate'";
* it creates the request but never starts its approval workflow, so the request waits for ever. Here the
  workflow is started with the service token, the same call a staff-created request makes, so the
  policy bound to the section (awe_policy_configurations) decides how many levels of approval it needs,
  including none.

Remove it when the platform does both itself.
"""
import logging

_logger = logging.getLogger("cropsown-pipeline-change-request")


def install() -> bool:
    try:
        from openg2p_registry_core.services import G2PAweIntegrationService, G2PChangeRequestSectionPayloadService
        from openg2p_registry_core.services.change_request_payload_utils import domain_fields_from_change_payload
        from openg2p_registry_core.services.g2p_change_request_worker_service import G2PChangeRequestWorkerService
    except ImportError:
        return False
    if getattr(G2PChangeRequestWorkerService.create_change_request, "_cropsown_starts_approval", False):
        return True
    if G2PChangeRequestSectionPayloadService.get_component() is None:
        G2PChangeRequestSectionPayloadService()
    create = G2PChangeRequestWorkerService.create_change_request

    async def create_change_request(self, payload, session, source_partner_id=None, created_by=None,
                                    change_request_source=None):
        change_request = await create(self, payload, session, source_partner_id, created_by, change_request_source)
        await G2PAweIntegrationService.get_component().start_change_request_workflow(
            session,
            change_request,
            [domain_fields_from_change_payload(item) for item in payload.change_payload or []],
            bearer_token=None,
            requester=created_by,
            skip_awe_when_token_missing=True,
        )
        return change_request

    create_change_request._cropsown_starts_approval = True
    G2PChangeRequestWorkerService.create_change_request = create_change_request
    _logger.info("Pipeline change requests start their approval workflow")
    return True
