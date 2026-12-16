import logging
import re
from datetime import date, datetime
from sqlalchemy import text, select
from openg2p_registry_core.errors import G2PRegistryErrorCodes, G2PRegistryException
from openg2p_registry_core.models import RegisterPurposeEnum
from .calendar_utils import ethiopian_date_text
from .domain_validation_utils import is_record_deleted

_logger = logging.getLogger("cropsown-intake-validation")


def validation_error(message: str) -> None:
    raise G2PRegistryException(
        code=G2PRegistryErrorCodes.REQUEST_VALIDATION_ERROR.value[1],
        message=message,
    )


def clean_season(season_val: str | None) -> str:
    if not season_val:
        return ""
    return str(season_val).replace("CROP_SEASON_", "").strip().upper()


def clean_commodity(comm_val: str | None) -> str:
    if not comm_val:
        return ""
    return str(comm_val).replace("CROP_COMMODITY_", "").strip().upper()


def commodity_matches(comm1: str | None, comm2: str | None) -> bool:
    if not comm1 or not comm2:
        return False
    c1 = clean_commodity(comm1)
    c2 = clean_commodity(comm2)
    if c1 == c2:
        return True
    # In case one is a name and other is code, or prefix variants
    c1_raw = str(comm1).strip().upper()
    c2_raw = str(comm2).strip().upper()
    return c1_raw == c2_raw


def season_matches(season1: str | None, season2: str | None) -> bool:
    if not season1 or not season2:
        return True
    s1 = clean_season(season1)
    s2 = clean_season(season2)
    return s1 == s2


def parse_date_flexible(val) -> date | None:
    if not val:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()

    val_str = str(val).strip()
    if not val_str:
        return None

    # Handle ISO formats
    if "T" in val_str:
        val_str = val_str.split("T")[0]

    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(val_str, fmt).date()
        except ValueError:
            pass

    match_slash = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", val_str)
    if match_slash:
        try:
            return date(int(match_slash.group(3)), int(match_slash.group(2)), int(match_slash.group(1)))
        except ValueError:
            pass

    match_dash = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", val_str)
    if match_dash:
        try:
            return date(int(match_dash.group(1)), int(match_dash.group(2)), int(match_dash.group(3)))
        except ValueError:
            pass

    return None


def is_clustered_row(row: dict) -> bool:
    cs = row.get("cluster_status")
    if isinstance(cs, (list, tuple, set)):
        items = []
        for x in cs:
            if isinstance(x, dict):
                items.append(str(x.get("value") or x.get("label") or ""))
            else:
                items.append(str(x))
        cs_str = " ".join(items).upper()
    elif isinstance(cs, dict):
        cs_str = str(cs.get("value") or cs.get("label") or "").upper()
    else:
        cs_str = str(cs or "").upper()

    if "INDEPENDENT" in cs_str or "NON_CLUSTER" in cs_str or "NON-CLUSTER" in cs_str:
        return False
    if "CLUSTERED" in cs_str or "CLUSTER_STATUS_CLUSTERED" in cs_str or cs_str == "CLUSTER":
        return True
    if "CLUSTER" in cs_str:
        return True
    if row.get("cluster_name") and not row.get("commodity") and not row.get("crop_type_affected"):
        return True
    return False


def cluster_sides(row: dict) -> tuple[bool, bool]:
    """(Clustered ticked, Independent ticked) in a row's Cluster status."""
    cs = row.get("cluster_status")
    items = cs if isinstance(cs, (list, tuple, set)) else ([cs] if cs else [])
    names = [str((x.get("value") or x.get("label")) if isinstance(x, dict) else x or "").upper() for x in items]
    independent = any("INDEPENDENT" in n or "NON_CLUSTER" in n or "NON-CLUSTER" in n for n in names)
    cluster = any("CLUSTER" in n and "NON_CLUSTER" not in n and "NON-CLUSTER" not in n for n in names)
    return cluster, independent


def row_lands(row: dict) -> tuple[str, str]:
    """(cluster land, independent land) of a Sowing / Harvest row; "" where not ticked.

    Clustered uses Land ID (cluster) (cluster_land_id), Independent uses Land ID
    (land_id); a row with both ticked has both. A row without a Cluster status
    (ODK, file import, older rows) keeps its one Land ID on the side is_clustered_row picks.
    """
    cluster, independent = cluster_sides(row)
    land_id = str(row.get("land_id") or "").strip()
    cluster_land_id = str(row.get("cluster_land_id") or "").strip()
    if not independent and not cluster:
        return (cluster_land_id or land_id, "") if is_clustered_row(row) else ("", land_id)
    return (cluster_land_id if cluster else "", land_id if independent else "")


# "Is planning record created?" on Sowing and Harvest rows: the answer's key, the Land ID
# it is about, the earlier sections that may hold that land (Cultivation first), what they
# are called, the earlier section's total area column, the row's own total area column (a
# Clustered Sowing row keeps its Total cultivated area; it may not be more than the earlier
# one either), the row's areas that may not exceed the total, and the total's name.
LAND_RECORDED = (
    ("is_land_recorded", "land_id", "Land ID", ("cultivations", "plannings"),
     "planning or cultivation record", "land_area", None,
     (("area_sown", "Area sown"), ("area_harvested", "Area harvested")), "Total land area"),
    ("is_cluster_land_recorded", "cluster_land_id", "Land ID (cluster)", ("cultivation_clusters", "clusters"),
     "cluster planning or cultivation cluster record", "cluster_area_hectare", "cluster_area_hectare",
     (("cluster_area_sown", "Area sown, cluster"), ("cluster_area_harvested", "Area harvested, cluster")),
     "Total cultivated area"),
)
SECTION_NAMES = {"cultivations": "Cultivation", "plannings": "Planning",
                 "cultivation_clusters": "Cultivation cluster", "clusters": "Planning cluster"}


async def recorded_land_total(record: dict, spec: tuple, session) -> tuple[float | None, str] | None:
    """The earlier land of a Yes to "Is planning record created?" (one LAND_RECORDED entry):
    (its total area or None, the section it came from). None when the answer is not Yes,
    there is no Land ID, or neither the intake nor the crop record can be told. Refuses a
    Land ID that is in no earlier section of this farmer, crop year and season."""
    answer_key, land_key, land_label, tables, what, total_column = spec[:6]
    answer = record.get(answer_key)
    if not (answer is True or str(answer).strip().lower() in ("true", "yes")):
        return None
    land_id = str(record.get(land_key) or "").strip()
    if not land_id:
        return None
    submission_id = record.get("submission_id")
    record_ids: list[str] = []
    found = None  # (total area or None, the section it came from)
    if submission_id:
        found = await _earlier_land(session, tables, total_column, "g2p_intake_form_",
                                    "submission_id = :sid", {"sid": str(submission_id), "land": land_id})
        if not found or found[0] is None:
            record_ids, _, _, _ = await get_master_records_for_submission(session, str(submission_id))
    if record.get("link_internal_record_id"):
        record_ids = [*record_ids, str(record["link_internal_record_id"])]
    if not found and not submission_id and not record_ids:
        return None
    if (not found or found[0] is None) and record_ids:
        # Not in this intake, or there without a total area: the farmer's crop records.
        registered = await _earlier_land(session, tables, total_column, "g2p_register_",
                                         "link_internal_record_id = ANY(:ids) AND record_status = 'ACTIVE'",
                                         {"ids": record_ids, "land": land_id}, newest_first=True)
        if registered and (not found or registered[0] is not None):
            found = registered
    if not found:
        validation_error(
            f"No {what} found for {land_label} '{land_id}' for this farmer in this crop year and season. "
            "Check the Land ID, or choose No for \"Is planning record created?\" and enter the land details."
        )
    return found


async def validate_land_recorded(record: dict, session) -> None:
    """Yes to "Is planning record created?": the Land ID is in an earlier section of the
    same farmer, crop year and season (this intake's rows, else the farmer's matching crop
    records, or the crop record being edited). When neither the intake nor the record
    can be told, nothing is refused.

    The land's total area is then taken from that earlier row, Cultivation first, else
    Planning (Clustered: Cultivation cluster, else Planning cluster). The row's Area sown
    or Area harvested may not be more than it, and neither may a Clustered Sowing row's own
    Total cultivated area. The land is matched by Land ID only, not crop: the plot's size
    does not depend on what is grown on it."""
    if session is None:
        return
    from .domain_validation_utils import as_float

    for spec in LAND_RECORDED:
        land_key, land_label, row_total, areas, total_label = spec[1], spec[2], spec[6], spec[7], spec[8]
        found = await recorded_land_total(record, spec, session)
        if not found:
            continue
        total, section = found
        if total is None or total <= 0:
            continue
        land_id = str(record.get(land_key) or "").strip()
        earlier = f"in {SECTION_NAMES[section]} for {land_label} '{land_id}'"
        own_total = as_float(record.get(row_total)) if row_total else None
        if own_total is not None and own_total > total + 1e-6:
            validation_error(
                f"{total_label} ({own_total:g} hectares) cannot be more than the {total_label} "
                f"({total:g} hectares) {earlier}."
            )
        for area_key, area_label in areas:
            value = as_float(record.get(area_key))
            if value is not None and value > total + 1e-6:
                validation_error(
                    f"{area_label} ({value:g} hectares) cannot be more than {total_label} ({total:g} hectares) "
                    f"{earlier}."
                )


async def validate_area_sown_per_land(records: list[dict], session) -> None:
    """Independent Sowing rows of one Land ID together: their Area sown may not add up to more
    than the land's Total land area, as Planning and Cultivation add up their crop areas. The
    total is a row's own Total land area ("Is planning record created?" No) or, with a Yes,
    the earlier land's (Cultivation first, else Planning). Rows are grouped by Land ID and
    season; a land without a known total is not added up."""
    from .domain_validation_utils import as_bool, as_float

    by_land: dict[tuple[str, str], list[dict]] = {}
    for record in records:
        _, land_id = row_lands(record)
        if land_id and as_float(record.get("area_sown")) is not None:
            season = clean_season(record.get("season") or record.get("production_season"))
            by_land.setdefault((land_id, season), []).append(record)
    for (land_id, _), rows in by_land.items():
        if len(rows) < 2:
            continue  # one row is checked on its own (same row, or validate_land_recorded)
        sown = sum(as_float(r.get("area_sown")) for r in rows)
        total = next((as_float(r.get("land_area")) for r in rows
                      if as_bool(r.get("is_land_recorded")) is not True
                      and (as_float(r.get("land_area")) or 0) > 0), None)
        where = ""
        if total is None and session is not None:
            for row in rows:
                found = await recorded_land_total(row, LAND_RECORDED[0], session)
                if found and found[0] is not None and found[0] > 0:
                    total, where = found[0], f" in {SECTION_NAMES[found[1]]}"
                    break
        if total is not None and sown > total + 1e-6:
            validation_error(
                f"Total area sown ({sown:g} hectares) across all crops for Land ID '{land_id}' "
                f"cannot be more than Total land area ({total:g} hectares){where}."
            )


async def _earlier_land(session, tables, total_column, prefix, where, params, newest_first=False):
    """The land's earlier rows, `tables` in order (Cultivation first): (total area, table) of the
    first one with a total area; when none has one, (None, the first table that has the land).
    Registered rows newest first. None when no table has the land."""
    order = f"{total_column} IS NULL" + (", created_at DESC" if newest_first else "")
    first_with_land = None
    for table in tables:
        row = (await session.execute(
            text(f"SELECT {total_column} FROM {prefix}{table} WHERE {where} AND TRIM(land_id) = :land "
                 f"ORDER BY {order} LIMIT 1"),
            params)).first()
        if not row:
            continue
        try:
            total = float(row[0]) if row[0] is not None else None
        except (TypeError, ValueError):
            total = None
        if total is not None and total > 0:
            return total, table
        first_with_land = first_with_land or (None, table)
    return first_with_land


async def get_master_records_for_submission(session, submission_id: str | None) -> tuple[list[str], str, str, str]:
    """
    Returns (matched_master_ids, fayda_id, crop_year, prod_season).
    """
    if not submission_id:
        return [], "", "", ""

    res_hdr = await session.execute(
        # The farmer's FAN (16 digits) or, without one, FIN (12 digits).
        text("SELECT COALESCE(NULLIF(TRIM(fayda_fan_id), ''), NULLIF(TRIM(fayda_fin), '')), crop_year, production_season, farmer_id "
             "FROM g2p_intake_form_crop_sowns WHERE submission_id = :sid "
             "AND COALESCE(NULLIF(TRIM(fayda_fan_id), ''), NULLIF(TRIM(fayda_fin), '')) IS NOT NULL LIMIT 1"),
        {"sid": submission_id}
    )
    hdr_row = res_hdr.fetchone()
    if not hdr_row or not hdr_row[0]:
        return [], "", "", ""

    fayda = str(hdr_row[0]).strip()
    fayda_nospaces = fayda.replace(" ", "")
    crop_year = str(hdr_row[1] or "").strip()
    prod_season = str(hdr_row[2] or "").strip()
    farmer_id = str(hdr_row[3] or "").strip()
    season_clean = clean_season(prod_season)

    # Parent key = 4 values (Farmer ID + Fayda ID + Crop Year + Production Season).
    # A record is the same parent only when ALL four match; any one mismatch means
    # a different parent (so a new one may be created downstream).
    query_master = text("""
        SELECT internal_record_id, crop_year, production_season, farmer_id
        FROM g2p_register_crop_sowns
        WHERE (REPLACE(COALESCE(fayda_fan_id, ''), ' ', '') = :fayda_nospaces
               OR REPLACE(COALESCE(fayda_fin, ''), ' ', '') = :fayda_nospaces)
          AND record_status = 'ACTIVE'
    """)
    res_m = await session.execute(query_master, {"fayda": fayda, "fayda_nospaces": fayda_nospaces})
    master_rows = res_m.fetchall()

    matched_master_ids = []
    for r_id, r_year, r_season, r_farmer in master_rows:
        farmer_matches = not farmer_id or str(r_farmer or "").strip() == farmer_id
        year_matches = not crop_year or str(r_year or "").strip() == crop_year
        season_matches = not season_clean or clean_season(r_season) == season_clean
        if farmer_matches and year_matches and season_matches:
            matched_master_ids.append(str(r_id))

    return matched_master_ids, fayda, crop_year, prod_season


_FARMER_ID_PATTERN = re.compile(r"^FR-[0-9]{10}$")


async def validate_sowing_against_cultivation(session, section_payload: list[dict], submission_id: str | None):
    """
    Rule 2 & 5: In Sowing Intake Form:
    - For Independent: Cross-check against Cultivation using Land ID, Crop Name (commodity), and Season.
    - For Cluster: Cross-check against Cultivation Cluster using FPC Name (cluster_name) and Land ID.
    - Date validation: Sowing Date must be equal to or after Cultivation Date.
    """
    master_ids, fayda, crop_year, prod_season = await get_master_records_for_submission(session, submission_id)

    # Sowing may be submitted WITHOUT a prior record (parent / cultivation). When a
    # matching previous-section record exists we still validate the date; when it does
    # not, we bypass instead of blocking.
    # if not master_ids:
    #     validation_error(
    #         f"No active Crop Sown record found for Fayda ID '{fayda}'. Cannot add sowing details."
    #     )

    # 1. Independent Cultivations
    res_ind = await session.execute(
        text("""
            SELECT land_id, commodity, season, actual_cultivation_date, start_gc
            FROM g2p_register_cultivations
            WHERE link_internal_record_id = ANY(:m_ids) AND record_status = 'ACTIVE'
        """),
        {"m_ids": master_ids}
    )
    cult_ind_rows = list(res_ind.fetchall())

    if submission_id:
        res_iind = await session.execute(
            text("""
                SELECT land_id, commodity, season, actual_cultivation_date, start_gc
                FROM g2p_intake_form_cultivations
                WHERE submission_id = :sid
            """),
            {"sid": submission_id}
        )
        cult_ind_rows.extend(res_iind.fetchall())

    # 2. Clustered Cultivations
    res_cls = await session.execute(
        text("""
            SELECT land_id, cluster_name, start_gc, establishing_date
            FROM g2p_register_cultivation_clusters
            WHERE link_internal_record_id = ANY(:m_ids) AND record_status = 'ACTIVE'
        """),
        {"m_ids": master_ids}
    )
    cult_cls_rows = list(res_cls.fetchall())

    if submission_id:
        res_icls = await session.execute(
            text("""
                SELECT land_id, cluster_name, start_gc, establishing_date
                FROM g2p_intake_form_cultivation_clusters
                WHERE submission_id = :sid
            """),
            {"sid": submission_id}
        )
        cult_cls_rows.extend(res_icls.fetchall())

    # 3. Planning: the sowing date of an Independent row with no matching Cultivation is
    #    checked against the Planned date instead.
    res_plan = await session.execute(
        text("""
            SELECT land_id, commodity, season, planned_date
            FROM g2p_register_plannings
            WHERE link_internal_record_id = ANY(:m_ids) AND record_status = 'ACTIVE'
        """),
        {"m_ids": master_ids}
    )
    plan_rows = list(res_plan.fetchall())
    if submission_id:
        res_iplan = await session.execute(
            text("""
                SELECT land_id, commodity, season, planned_date
                FROM g2p_intake_form_plannings
                WHERE submission_id = :sid
            """),
            {"sid": submission_id}
        )
        plan_rows.extend(res_iplan.fetchall())

    for row in section_payload or []:
        if is_record_deleted(row):
            continue

        # Clustered: Land ID (cluster) against Cultivation cluster; Independent: Land ID
        # against Cultivation. A row with both ticked is checked on both sides.
        cluster_land_id, land_id = row_lands(row)
        sow_date = parse_date_flexible(row.get("sowing_date"))

        if cluster_land_id:
            cluster_name = str(row.get("cluster_name") or "").strip()
            if not cluster_name:
                validation_error("Farmers Production Cluster Name is required for clustered Sowing.")

            matched_cluster = None
            for c_land, c_cname, c_start, c_est in cult_cls_rows:
                if str(c_land or "").strip() == cluster_land_id and str(c_cname or "").strip().upper() == cluster_name.upper():
                    matched_cluster = (c_start, c_est)
                    break

            # Validate date only when a matching Cultivation Cluster exists; otherwise bypass.
            if matched_cluster:
                cult_date = parse_date_flexible(matched_cluster[0] or matched_cluster[1])
                if sow_date and cult_date and sow_date < cult_date:
                    validation_error(
                        f"Sowing Date ({ethiopian_date_text(sow_date)}) cannot be earlier than "
                        f"Cultivation Cluster Date ({ethiopian_date_text(cult_date)}) for Farmers Production Cluster Name '{cluster_name}' and Land ID (cluster) '{cluster_land_id}'."
                    )
        if land_id:
            commodity = str(row.get("commodity") or "").strip()
            season = str(row.get("season") or row.get("cluster_season") or prod_season or "").strip()

            land_matched = False
            full_matched_row = None

            for c_land, c_comm, c_season, c_act_date, c_start in cult_ind_rows:
                if str(c_land or "").strip() == land_id:
                    land_matched = True
                    if commodity_matches(commodity, c_comm) and season_matches(season, c_season):
                        full_matched_row = (c_act_date, c_start)
                        break

            # Validate date only when a matching Cultivation exists (Land ID + Crop +
            # Season); otherwise bypass — Sowing may be submitted without a prior record.
            if full_matched_row:
                cult_date = parse_date_flexible(full_matched_row[0] or full_matched_row[1])
                if sow_date and cult_date and sow_date < cult_date:
                    validation_error(
                        f"Sowing Date ({ethiopian_date_text(sow_date)}) cannot be earlier than "
                        f"Cultivation Date ({ethiopian_date_text(cult_date)}) for Land ID '{land_id}' and Crop '{commodity}'."
                    )
            else:
                # No matching Cultivation: the matching Planning row's Planned date, if any.
                for p_land, p_comm, p_season, p_date in plan_rows:
                    if (str(p_land or "").strip() == land_id and commodity_matches(commodity, p_comm)
                            and season_matches(season, p_season)):
                        plan_date = parse_date_flexible(p_date)
                        if sow_date and plan_date and sow_date < plan_date:
                            validation_error(
                                f"Sowing Date ({ethiopian_date_text(sow_date)}) cannot be earlier than "
                                f"Planned Date ({ethiopian_date_text(plan_date)}) in Planning for Land ID '{land_id}' and Crop '{commodity}'."
                            )
                        break


async def validate_harvest_against_sowing(session, section_payload: list[dict], submission_id: str | None):
    """
    Rule 1, 2, 5: Harvest Details validation against Sowing:
    - For Independent: Cross-check against Sowing using Land ID, Crop Name (commodity), and Season.
    - For Cluster: Cross-check against Sowing using FPC Name (cluster_name) and Land ID.
    - Date validation: Harvest Date must be equal to or after Sowing Date.
    """
    master_ids, fayda, crop_year, prod_season = await get_master_records_for_submission(session, submission_id)

    # Harvest may be submitted WITHOUT a prior record (parent / sowing). When a matching
    # Sowing exists we still validate the date; when it does not, we bypass.
    # if not master_ids:
    #     validation_error(
    #         f"No active Crop Sown record found for Fayda ID '{fayda}'. Cannot add harvest details."
    #     )

    sowings = []
    if master_ids:
        res_s = await session.execute(
            text("""
                SELECT land_id, commodity, cluster_name, season, cluster_season, sowing_date, cluster_status, cluster_land_id
                FROM g2p_register_sowings
                WHERE link_internal_record_id = ANY(:m_ids) AND record_status = 'ACTIVE'
            """),
            {"m_ids": master_ids}
        )
        sowings.extend(res_s.fetchall())

    if submission_id:
        res_is = await session.execute(
            text("""
                SELECT land_id, commodity, cluster_name, season, cluster_season, sowing_date, cluster_status, cluster_land_id
                FROM g2p_intake_form_sowings
                WHERE submission_id = :sid
            """),
            {"sid": submission_id}
        )
        sowings.extend(res_is.fetchall())

    # An Independent row with no matching Sowing is checked against the matching
    # Cultivation's date, then the matching Planning row's Planned date.
    earlier = {}
    for name, table, date_sql in (("Cultivation Date", "cultivations", "COALESCE(actual_cultivation_date, start_gc)"),
                                  ("Planned Date in Planning", "plannings", "planned_date")):
        rows = []
        if master_ids:
            rows += (await session.execute(
                text(f"SELECT land_id, commodity, season, {date_sql} FROM g2p_register_{table} "
                     "WHERE link_internal_record_id = ANY(:m_ids) AND record_status = 'ACTIVE'"),
                {"m_ids": master_ids})).fetchall()
        if submission_id:
            rows += (await session.execute(
                text(f"SELECT land_id, commodity, season, {date_sql} FROM g2p_intake_form_{table} WHERE submission_id = :sid"),
                {"sid": submission_id})).fetchall()
        earlier[name] = rows

    for row in section_payload or []:
        if is_record_deleted(row):
            continue

        # Clustered: Land ID (cluster) against the clustered Sowing; Independent: Land ID
        # against the independent Sowing. A row with both ticked is checked on both sides.
        cluster_land_id, land_id = row_lands(row)

        if cluster_land_id:
            cluster_name = str(row.get("cluster_name") or "").strip()
            harvest_date = parse_date_flexible(row.get("cluster_harvest_date") or row.get("harvest_date"))

            if not cluster_name:
                validation_error("Farmers Production Cluster Name is required for clustered Harvest.")

            cluster_matched = False
            matched_sowing_date = None
            for s_land, s_comm, s_cname, s_season, s_cseason, s_date, s_cstatus, s_cland in sowings:
                if str(s_cland or "").strip() == cluster_land_id and str(s_cname or "").strip().upper() == cluster_name.upper():
                    cluster_matched = True
                    matched_sowing_date = s_date
                    break

            # Validate date only when a matching Sowing cluster exists; otherwise bypass.
            if cluster_matched:
                sow_date = parse_date_flexible(matched_sowing_date)
                if harvest_date and sow_date and harvest_date <= sow_date:
                    validation_error(
                        f"Harvest Date ({ethiopian_date_text(harvest_date)}) must be after "
                        f"Sowing Date ({ethiopian_date_text(sow_date)}) for Farmers Production Cluster Name '{cluster_name}' and Land ID (cluster) '{cluster_land_id}'."
                    )
        if land_id:
            commodity = str(row.get("commodity") or "").strip()
            harvest_date = parse_date_flexible(row.get("harvest_date"))
            season = str(row.get("season") or prod_season or "").strip()

            land_matched = False
            sowing_matched = False
            matched_sowing_date = None

            for s_land, s_comm, s_cname, s_season, s_cseason, s_date, s_cstatus, s_cland in sowings:
                if str(s_land or "").strip() == land_id:
                    land_matched = True
                    s_sn = s_season or s_cseason
                    if commodity_matches(commodity, s_comm) and season_matches(season, s_sn):
                        sowing_matched = True
                        matched_sowing_date = s_date
                        break

            # A Land ID that earlier sections of this farmer, year and season already hold
            # (Sowing first, else Cultivation, else Planning) may only harvest a crop recorded
            # for it there. A land no earlier section holds is not refused.
            if commodity and not sowing_matched:
                land_crops = [
                    ("Sowing", [s[1] for s in sowings if str(s[0] or "").strip() == land_id
                                and season_matches(season, s[3] or s[4])]),
                    ("Cultivation", [r[1] for r in earlier["Cultivation Date"]
                                     if str(r[0] or "").strip() == land_id and season_matches(season, r[2])]),
                    ("Planning", [r[1] for r in earlier["Planned Date in Planning"]
                                  if str(r[0] or "").strip() == land_id and season_matches(season, r[2])]),
                ]
                for stage, crops in land_crops:
                    crops = sorted({str(c).strip() for c in crops if c and str(c).strip()})
                    if not crops:
                        continue
                    if not any(commodity_matches(commodity, c) for c in crops):
                        validation_error(
                            f"Crop '{commodity}' is not recorded for Land ID '{land_id}' in {stage}. "
                            f"Harvest a crop recorded for this land ({', '.join(crops)}), or check the Land ID."
                        )
                    break

            # Validate date only when a matching Sowing exists (Land ID + Crop + Season);
            # otherwise bypass — Harvest may be submitted without a prior Sowing record.
            if sowing_matched:
                sow_date = parse_date_flexible(matched_sowing_date)
                if harvest_date and sow_date and harvest_date <= sow_date:
                    validation_error(
                        f"Harvest Date ({ethiopian_date_text(harvest_date)}) must be after "
                        f"Sowing Date ({ethiopian_date_text(sow_date)}) for Land ID '{land_id}' and Crop '{commodity}'."
                    )
            else:
                # No matching Sowing: the first of Cultivation, then Planning, that matches.
                for stage, rows in earlier.items():
                    match = next((r for r in rows if str(r[0] or "").strip() == land_id
                                  and commodity_matches(commodity, r[1]) and season_matches(season, r[2])), None)
                    if match is None:
                        continue
                    earlier_date = parse_date_flexible(match[3])
                    if harvest_date and earlier_date and harvest_date <= earlier_date:
                        validation_error(
                            f"Harvest Date ({ethiopian_date_text(harvest_date)}) must be after "
                            f"{stage} ({ethiopian_date_text(earlier_date)}) for Land ID '{land_id}' and Crop '{commodity}'."
                        )
                    break
