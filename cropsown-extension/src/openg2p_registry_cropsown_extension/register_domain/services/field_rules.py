"""Registry translations for the code-list messages (attribute_messages).

The field rules that were here are now set in configuration.
"""

import logging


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
