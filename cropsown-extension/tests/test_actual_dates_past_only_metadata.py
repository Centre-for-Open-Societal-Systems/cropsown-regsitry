"""Actual dates on the web forms stop at today; plans remain open-ended."""
from pathlib import Path
import re

META = (Path(__file__).resolve().parents[1] / "src/openg2p_registry_cropsown_extension"
        / "meta_data/register-metadata/g2p_register_sections.sql")
TEXT = META.read_text(encoding="utf-8")


def widget(field):
    match = re.search(r'\{(?:(?!\n        \}).)*"column-key": "' + re.escape(field) + r'"(?:(?!\n        \}).)*\n        \}', TEXT, re.S)
    assert match, field
    return match.group()


def test_actual_date_fields_are_past_only_in_gregorian_input():
    for field in ("actual_cultivation_date", "sowing_date", "observation_date",
                  "harvest_date", "cluster_harvest_date"):
        definition = widget(field)
        assert '"widget": "date"' in definition
        assert '"calendar": "gregory"' in definition
        assert '"dateConstraint": "past-only"' in definition


def test_planned_and_cluster_establishing_dates_remain_unconstrained():
    for field in ("planned_date", "establishing_date"):
        definition = widget(field)
        assert '"dateConstraint": "past-only"' not in definition
