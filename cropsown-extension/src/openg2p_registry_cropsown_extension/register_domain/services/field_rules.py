"""The two things the field rules still do on the server; the rules themselves are set in configuration.

The Farmer ID and FAN are stored as the lookup reads them, and attribute_messages reads the translations.
"""

import logging

from ...ingestion_pipeline.enricher_services.g2p_cropsown_enricher_services import (
    FarmerReferenceError, normalize_farmer_id, normalize_uid)


async def _translations():
    """Use registry language metadata; English remains available in pure probes."""
    from openg2p_fastapi_common.context import dbengine, get_async_session_maker
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    try:
        if dbengine.get() is None:
            return {}
        async with get_async_session_maker()() as session:
            value = (
                await session.execute(
                    text(
                        "SELECT domain_translation FROM registry_languages WHERE is_default LIMIT 1"
                    )
                )
            ).scalar_one_or_none()
        if isinstance(value, str):
            import json

            value = json.loads(value)
        return value if isinstance(value, dict) else {}
    except (LookupError, RuntimeError, SQLAlchemyError, OSError, ValueError):
        logging.getLogger(__name__).warning(
            "Registry field translations unavailable; using explained English defaults"
        )
        return {}


def normalize_identity(records):
    """"0012 3456 ..." is stored without spaces and a blank as nothing. A wrong value is left as typed:
    the form's own format rule refuses it."""
    for record in records or []:
        for field, normalizer in (("farmer_id", normalize_farmer_id), ("fayda_fan_id", normalize_uid)):
            value = record.get(field)
            if not isinstance(value, str):
                continue
            try:
                record[field] = normalizer(value) if value.strip() else None
            except FarmerReferenceError:
                pass
