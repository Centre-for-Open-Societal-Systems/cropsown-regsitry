# ruff: noqa: E402
"""Domain initialization using the upstream Farmer 1.2 extension pattern."""
import asyncio
import logging
from .config import Settings
_config = Settings.get_config()
from openg2p_fastapi_common.app import Initializer as BaseInitializer
from openg2p_fastapi_common.context import dbengine
from openg2p_registry_core.app import Initializer as CoreInitializer
from .register_domain import models, services
from pathlib import Path
from sqlalchemy import text

MODEL_NAMES = ['G2PRegisterFarmer', 'G2PRegisterHistoryFarmer', 'G2PIntakeFormFarmer', 'G2PRegisterCropSown', 'G2PRegisterHistoryCropSown', 'G2PIntakeFormCropSown', 'G2PRegisterPlanning', 'G2PRegisterHistoryPlanning', 'G2PIntakeFormPlanning', 'G2PRegisterCultivation', 'G2PRegisterHistoryCultivation', 'G2PIntakeFormCultivation', 'G2PRegisterSowing', 'G2PRegisterHistorySowing', 'G2PIntakeFormSowing', 'G2PRegisterProduction', 'G2PRegisterHistoryProduction', 'G2PIntakeFormProduction', 'G2PRegisterHarvest', 'G2PRegisterHistoryHarvest', 'G2PIntakeFormHarvest', 'G2PRegisterInfestation', 'G2PRegisterHistoryInfestation', 'G2PIntakeFormInfestation', 'G2PRegisterCluster', 'G2PRegisterHistoryCluster', 'G2PIntakeFormCluster', 'G2PRegisterCultivationCluster', 'G2PRegisterHistoryCultivationCluster', 'G2PIntakeFormCultivationCluster']
SERVICE_NAMES = ['G2PRegisterDomainServiceCluster', 'G2PRegisterDomainServiceCropSown', 'G2PRegisterDomainServiceCultivation', 'G2PRegisterDomainServiceCultivationCluster', 'G2PRegisterDomainServiceFarmer', 'G2PRegisterDomainServiceHarvest', 'G2PRegisterDomainServiceInfestation', 'G2PRegisterDomainServicePlanning', 'G2PRegisterDomainServiceProduction', 'G2PRegisterDomainServiceSowing']


_logger = logging.getLogger("oan-data-migrations")


class Initializer(BaseInitializer):
    def initialize(self, **kwargs):
        super().initialize()
        CoreInitializer().initialize()
        for name in SERVICE_NAMES:
            getattr(services, name)()
        from .awe_proxy import install as install_scoped_awe_tasks
        install_scoped_awe_tasks()
        from .register_domain.services.identity_verification import install_identity_verification
        install_identity_verification()
        from .history_change_request_source import install as install_history_change_request_source
        install_history_change_request_source()
        from .history_without_change_request import install as install_history_without_change_request
        install_history_without_change_request()
        from .register_domain.services.attribute_messages import install_attribute_messages
        install_attribute_messages()
        from .register_domain.services.crop_intake_service import install as install_crop_intake
        install_crop_intake()
        from .pipeline_change_request import protect_approval_facts
        protect_approval_facts()

    async def fastapi_app_startup(self, app):
        await super().fastapi_app_startup(app)
        from importlib.util import find_spec
        if find_spec("openg2p_registry_staff_api"):
            from .controllers import OANIdentityVerificationController
            OANIdentityVerificationController().post_init()

    def migrate_database(self, args):
        async def migrate():
            # Native table creation followed by add-only mapped columns.
            # Existing types/constraints/data are never altered or dropped.
            for name in MODEL_NAMES:
                await getattr(models, name).create_migrate()
            from .schema_migration import add_missing_mapped_columns
            await add_missing_mapped_columns(dbengine.get(),
                [getattr(models,name) for name in MODEL_NAMES])
            from .schema_compat import migrate_existing_schema
            await migrate_existing_schema(dbengine.get())
            await run_data_migrations()
        # OAN Farmer's migration-loop boundary: don't reuse connections from
        # the core migration's already-closed event loop.
        dbengine.get().sync_engine.dispose(close=False)
        asyncio.run(migrate())


async def run_data_migrations() -> None:
    """Move what earlier releases stored to the current shape (data_migrations/*.sql, in name order).

    Every file is safe to run again. Each runs in one transaction on its own connection (some
    make temporary tables), one pod at a time; a file that fails is logged and the next one runs.
    What a file reports with RAISE NOTICE or WARNING goes to the application log.
    """
    for path in sorted((Path(__file__).parent / "data_migrations").glob("*.sql")):

        def report(_connection, message, name=path.name):
            _logger.warning("%s: %s: %s", name, message.severity, message.message)

        try:
            async with dbengine.get().connect() as connection:
                async with connection.begin():
                    await connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('oan_data_migrations'))"))
                    # asyncpg itself: a file holds several statements.
                    raw = await connection.get_raw_connection()
                    raw.driver_connection.add_log_listener(report)
                    await raw.driver_connection.execute(path.read_text(encoding="utf-8"))
                await connection.invalidate()
        except Exception:
            _logger.exception("Data migration %s failed", path.name)
