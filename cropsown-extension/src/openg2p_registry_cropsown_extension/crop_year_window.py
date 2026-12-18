"""The crop years a record may carry: the current year, some years before it and some after it.

The window is in crop_year_window.json (the ODK form builder reads the same file) and can be
set per deployment with REGISTRY_CROP_YEAR_YEARS_BEFORE and REGISTRY_CROP_YEAR_YEARS_AFTER.
"""
import json
import os
from datetime import date
from pathlib import Path

DEFAULTS = json.loads(Path(__file__).with_name("crop_year_window.json").read_text(encoding="utf-8"))


def refusal(year, today=None):
    """The staff-readable reason a crop year is outside the window, or None when it is accepted."""
    current = (today or date.today()).year
    first = current - int(os.environ.get("REGISTRY_CROP_YEAR_YEARS_BEFORE", DEFAULTS["years_before"]))
    last = current + int(os.environ.get("REGISTRY_CROP_YEAR_YEARS_AFTER", DEFAULTS["years_after"]))
    if first <= year <= last:
        return None
    return f"Crop year {year} is not accepted: enter a year from {first} to {last}."
