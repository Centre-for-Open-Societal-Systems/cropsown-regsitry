import logging

from openg2p_registry_core.services import G2PRegisterDomainService

from .domain_compute_utils import compute_cluster_area, compute_season_parts

from .domain_validation_utils import as_float, as_int, validation_error, field_label
from .cluster_common import ClusterRecordMixin

_logger = logging.getLogger("g2p-register-domain-service")


class G2PRegisterDomainServiceCluster(ClusterRecordMixin, G2PRegisterDomainService):
    async def validate_domain_attributes(self, records: list[dict], session=None, **kwargs):
        from .domain_validation_utils import is_record_deleted
        active_records = [r for r in records if not is_record_deleted(r)]
        for record in active_records:

            from .domain_validation_utils import resolve_production_season
            prod_season = await resolve_production_season(record, session)
            if prod_season and not record.get("production_season"):
                record["production_season"] = prod_season

            season = record.get("season")
            if prod_season and season:
                p_clean = str(prod_season).replace("CROP_SEASON_", "").strip().upper()
                s_clean = str(season).replace("CROP_SEASON_", "").strip().upper()
                if p_clean != s_clean:
                    validation_error(
                        f"Season '{season}' in Cluster information details does not match the Production season '{prod_season}' specified in Farmer identity."
                    )
            from .domain_validation_utils import validate_water_source_for_season
            validate_water_source_for_season(record, prod_season)

            from .domain_compute_utils import compute_cluster_area, compute_season_parts

            compute_season_parts(record)
            compute_cluster_area(record)
            from .domain_validation_utils import validate_cluster_amounts, validate_date_in_window, validate_season_window
            validate_cluster_amounts(record)
            validate_season_window(record)
            validate_date_in_window(record, "establishing_date", "Establishing date")
            # Not running: core passes no session on save, so this never ran. Kept for reference.
            # if session:
            #     await self._validate_land_id_matches_planning(record, session=session)
        self._validate_no_duplicate_cluster(active_records)
