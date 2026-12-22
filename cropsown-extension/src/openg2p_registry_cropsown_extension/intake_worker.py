"""Loaded by the Celery worker's CELERY_IMPORTS.

ODK and the other ingested channels save intakes in the worker. Its intake service must
be the same as the API's (app.py), so their sections get the cross-section checks of the
web form: the Land ID of "Is planning record created?" in an earlier section, areas
within the land's total, dates after the earlier section's. Without it those checks find
no submission and pass everything.
"""
from .register_domain.services.attribute_messages import install_attribute_messages
from .register_domain.services.crop_intake_service import install



def unpool_worker_connections() -> None:
    """Each platform task module runs its own event loop, and an asyncpg connection only works on the loop that
    opened it. So neither engine of the worker keeps one. Remove when the platform's tasks share one loop."""
    try:
        from openg2p_registry_celery_worker.engine import Engine
    except ImportError:
        return
    from openg2p_fastapi_common.context import async_session_maker, dbengine
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    Engine._async_engine = create_async_engine(Engine.construct_async_db_datasource(), poolclass=NullPool)
    Engine.get_async_session_maker().configure(bind=Engine._async_engine)  # the task modules hold this maker
    if dbengine.get() is not None:  # the engine of this extension's own sessions
        dbengine.set(create_async_engine(dbengine.get().url, poolclass=NullPool))
        if async_session_maker.get() is not None:
            async_session_maker.get().configure(bind=dbengine.get())


unpool_worker_connections()
install()
install_attribute_messages()
# A change request raised by ingestion needs this in every worker process, including one that
# has not transformed a message yet.
from .pipeline_change_request import install as install_pipeline_change_request

install_pipeline_change_request()
