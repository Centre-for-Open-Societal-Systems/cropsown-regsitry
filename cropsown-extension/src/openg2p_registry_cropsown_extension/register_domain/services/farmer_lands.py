"""A Planning row's Land ID is one of the farmer's lands in the Farmer Registry (G2R-926).

The Farmer Registry's signed answer about a farmer (its farmer_reference block) lists the farmer's lands:
Land ID, kebele, ownership type, size and area in hectares. At Submit, each Planning row whose plot is
registered ("Is plot registered?" Yes, or not answered) must name one of those Land IDs; the row then takes
the land's Total land area (hectares) and Ownership type from the Farmer Registry, written as the Farmer
Registry spells the Land ID, and its planned area is checked again against that area. A row whose plot is
not registered (answer No) is not checked.

Soil fertility is not copied: the Farmer Registry keeps it as free text, not as a SOIL_FERTILITY code.
Plots and Plot IDs are not in the answer, so they are not checked here.
"""
import asyncio

from sqlalchemy import select

from ...ingestion_pipeline.enricher_services.g2p_cropsown_enricher_services import (
    FarmerReferenceError,
    G2PFarmerRegistryEnricherService,
    explain,
)

_NOT_REGISTERED_HINT = ('or, if the plot is not registered in the Farmer Registry yet, answer No to '
                        '"Is plot registered?"')


def _key(land_id) -> str:
    return " ".join(str(land_id or "").split()).casefold()


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _get(row, key):
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def _set(row, key, value):
    if isinstance(row, dict):
        row[key] = value
    else:
        setattr(row, key, value)


def _not_registered(row) -> bool:
    value = _get(row, "is_plot_not_registered")
    return value is True or str(value).strip().lower() in ("true", "1", "yes")


def checks_land(row) -> bool:
    """A Planning row whose plot is registered (or not answered) and that names a Land ID."""
    return not _not_registered(row) and bool(_key(_get(row, "land_id")))


def land_problem_and_fill(rows, lands, farmer_id: str) -> str | None:
    """The sentence that stops Submit, or None after filling each checked row from its land.

    ``rows`` are the Planning rows (database rows, or the dicts a section save validates); ``lands`` the
    farmer_reference "lands" list."""
    checked = [row for row in rows if checks_land(row)]
    if not checked:
        return None
    by_key = {}
    for land in lands or []:
        if isinstance(land, dict) and _key(land.get("land_id")):
            by_key.setdefault(_key(land.get("land_id")), land)
    if not by_key:
        return (f"Farmer {farmer_id} has no land registered in the Farmer Registry, so the Land ID cannot be "
                f"checked. Register the land in the Farmer Registry first, {_NOT_REGISTERED_HINT}")
    known = ", ".join(sorted(str(land["land_id"]).strip() for land in by_key.values()))
    for row in checked:
        land = by_key.get(_key(_get(row, "land_id")))
        if land is None:
            return (f"Land ID '{str(_get(row, 'land_id')).strip()}' is not one of farmer {farmer_id}'s lands in the Farmer "
                    f"Registry ({known}). Correct the Land ID, {_NOT_REGISTERED_HINT}")
        _set(row, "land_id", str(land["land_id"]).strip())
        area = _number(land.get("area_in_hectare"))
        if area is not None:
            _set(row, "land_area", area)
        if str(land.get("ownership_type") or "").strip():
            _set(row, "ownership_type", str(land["ownership_type"]).strip())
    return area_problem(rows)


def area_problem(rows) -> str | None:
    """After the fill, the planned area is checked again against the Farmer Registry's land area: each row,
    then all rows of one Land ID together (the sentences the section save uses)."""
    by_land = {}
    for row in rows:
        planned, area = _number(_get(row, "planned_area")), _number(_get(row, "land_area"))
        if planned is not None and area is not None and area > 0 and planned > area:
            return f"Planned crop area ({planned:g} hectares) cannot be greater than Total land area ({area:g} hectares)."
        if _key(_get(row, "land_id")):
            by_land.setdefault(str(_get(row, "land_id")).strip(), []).append(row)
    for land_id, land_rows in by_land.items():
        total = sum(_number(_get(row, "planned_area")) or 0.0 for row in land_rows)
        area = next((_number(_get(row, "land_area")) for row in land_rows if (_number(_get(row, "land_area")) or 0) > 0), None)
        if area is not None and total > area + 1e-6:
            return (f"Total planned crop area ({total:g} hectares) across all records for Land ID '{land_id}' "
                    f"exceeds Total land area ({area:g} hectares).")
    return None


async def planning_rows(session, submission_id):
    from ..models import G2PIntakeFormPlanning
    return (await session.execute(select(G2PIntakeFormPlanning).where(
        G2PIntakeFormPlanning.submission_id == submission_id))).scalars().all()


async def planning_land_problem(session, submission_id, farmer_id: str, fayda_fan_id=None) -> str | None:
    """Check and fill this submission's Planning rows from the farmer's lands; the sentence that stops Submit,
    or None. Nothing is asked of the Farmer Registry when no row needs the check."""
    from .crop_intake_service import fetching_enabled

    rows = [row for row in await planning_rows(session, submission_id) if checks_land(row)]
    if not rows or not fetching_enabled():
        return None
    try:
        reference = await asyncio.to_thread(G2PFarmerRegistryEnricherService().search, farmer_id, fayda_fan_id)
    except FarmerReferenceError as error:
        return explain(str(error), {"farmer_id": farmer_id}, error.detail)
    return land_problem_and_fill(rows, reference.get("lands"), farmer_id)


async def section_land_check(session, rows, submission_id) -> None:
    """The same check when the Crop planning details section is saved (Next), so the user sees it at once.

    The farmer is the one this intake's farmer lookup saved. Only a clear answer stops Next: when the Farmer
    Registry cannot be reached or the farmer cannot be told yet, the section saves and Submit checks again."""
    from .crop_intake_service import fetching_enabled
    from .domain_validation_utils import validation_error
    from ..models import G2PIntakeFormCropSown

    checked = [row for row in rows if checks_land(row)]
    if not checked or not fetching_enabled():
        return
    root = (await session.execute(select(G2PIntakeFormCropSown.farmer_id, G2PIntakeFormCropSown.fayda_fan_id).where(
        G2PIntakeFormCropSown.submission_id == submission_id).limit(1))).first()
    farmer_id, fan = (str(value).strip() or None if value else None for value in (root or (None, None)))
    if not (farmer_id or fan):
        return
    try:
        reference = await asyncio.to_thread(G2PFarmerRegistryEnricherService().search, farmer_id, fan)
    except FarmerReferenceError:
        return
    problem = land_problem_and_fill(checked, reference.get("lands"), reference.get("farmer_id") or farmer_id)
    if problem:
        validation_error(problem)
