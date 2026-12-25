"""The crop record's Enumeration tab: who entered and approved each row of each stage, read-only."""

import json
from pathlib import Path

import pytest
from seed_rows import rows, translations, widgets

CROP_SOWN = "6b06a95a-9a6c-5a33-a33d-c1625716c59c"
TAB = "cropsown_enumeration_tab"
DOMAIN = Path(__file__).resolve().parents[2] / "translation" / "domain.json"
# The registers with a surveyor (da_name), in crop stage order; Sowing and Harvest keep their cluster on the row.
STAGES = ["Planning", "Cluster", "Cultivation", "CultivationCluster", "Sowing", "Harvest"]
# What tells the rows apart: a clustered Sowing or Harvest row has its land in cluster_land_id, a cluster table its
# crop in primary_commodity.
ROW = {
    "Planning": {"land_id": "Land ID", "commodity": "Crop"},
    "Cluster": {"land_id": "Land ID", "primary_commodity": "Crop"},
    "Cultivation": {"land_id": "Land ID", "commodity": "Crop"},
    "CultivationCluster": {"land_id": "Land ID", "primary_commodity": "Crop"},
    "Sowing": {"land_id": "Land ID", "cluster_land_id": "Land ID (cluster)", "commodity": "Crop"},
    "Harvest": {"land_id": "Land ID", "cluster_land_id": "Land ID (cluster)", "commodity": "Crop"},
}
COLUMNS = {"created_by": "Entered by", "created_at": "Entered on", "last_approved_by": "Approved by",
           "last_approved_at": "Approved on", "da_name": "Collected by"}


def bound(tab_id):
    wanted = {r["section_id"]: r["section_order"] for r in rows("g2p_register_ui_tab_sections") if r["tab_id"] == tab_id}
    found = [r for r in rows("g2p_register_sections") if r["section_id"] in wanted]
    assert len(found) == len(wanted), sorted(set(wanted) - {r["section_id"] for r in found})
    return sorted(found, key=lambda r: wanted[r["section_id"]])


def table(section):
    [found] = [w for w in widgets(json.loads(section["section_ui_schema"])) if w.get("widget") == "dialog-table"]
    return found


def test_the_tab_is_the_last_of_the_crop_record_and_not_for_new_intake():
    tabs = {r["tab_id"]: r for r in rows("g2p_register_ui_tabs") if r["register_id"] == CROP_SOWN}
    tab = tabs[TAB]
    assert (tab["tab_label"], tab["is_active"], tab["used_for_new_intake_form"]) == (TAB, True, False)
    assert tab["tab_order"] == max(t["tab_order"] for t in tabs.values())


def test_every_stage_and_cluster_register_has_one_section_in_stage_order():
    names = {r["register_id"]: r["register_mnemonic"] for r in rows("g2p_register_definitions")}
    sections = bound(TAB)
    assert [names[s["section_register_id"]] for s in sections] == STAGES
    for section in sections:
        assert (section["register_id"], section["is_list"]) == (CROP_SOWN, True)
        assert table(section)["widget-data-path"] == section["section_register_id"] + ".records"


def test_the_columns_and_their_labels():
    for stage, section in zip(STAGES, bound(TAB), strict=True):
        shown = [(c["column-key"], c["widget-label"]) for c in table(section)["widget-data-columns"]]
        assert shown == [*ROW[stage].items(), *COLUMNS.items()], stage


def test_the_crop_is_shown_by_its_name_from_the_list_of_the_stage_tab():
    stages = {r["section_register_id"]: r for r in rows("g2p_register_sections") if r["section_mnemonic"].endswith("_details")}
    for section in bound(TAB):
        [crop] = [c for c in table(section)["widget-data-columns"] if c["widget-label"] == "Crop"]
        [entered] = [c for c in table(stages[section["section_register_id"]])["widget-data-columns"]
                     if c["column-key"] == crop["column-key"]]
        assert crop["widget"] == entered["widget"] == "select"  # the only read-only cell that shows a list's words
        assert crop["widget-data-source"] == entered["widget-data-source"]


def test_nothing_in_the_tab_can_be_edited():
    """section-editable false makes the server refuse a change request for the section, too."""
    for section in bound(TAB):
        schema, found = json.loads(section["section_ui_schema"]), table(section)
        assert schema["section-editable"] is False
        assert found["widget-readonly"] is True and found["widget-required"] is False
        assert found["widget-data-operations"] == {"add": False, "edit": False, "remove": False}
        assert all(c["widget-readonly"] is True for c in found["widget-data-columns"])
        assert section["section_weightage"] == 0  # no part in the completion score


def test_the_sections_are_in_no_intake_form_and_leave_its_history_alone():
    ours = {s["section_id"] for s in bound(TAB)}
    registered = [r["section_id"] for r in rows("g2p_register_ui_tab_sections")]
    # The platform reads the one tab of a section; a section in two tabs is an error there.
    assert len(registered) == len(set(registered))
    by_id = {r["section_id"]: r for r in rows("g2p_register_sections")}
    ours_registers = {by_id[s]["section_register_id"] for s in ours}
    for row in rows("g2p_intake_form_ui_tab_sections"):
        assert row["section_id"] not in ours
        # An intake section without a register tab of its own is matched by its register: two
        # candidates would leave its rows without history.
        if by_id[row["section_id"]]["section_register_id"] in ours_registers:
            assert row["section_id"] in registered, row["section_id"]


@pytest.mark.parametrize("column", ["created_by", "last_approved_by"])
def test_the_stored_word_system_is_shown_in_words(column):
    for section in bound(TAB):
        [found] = [c for c in table(section)["widget-data-columns"] if c["column-key"] == column]
        assert found["widget"] == "select"
        [option] = found["widget-data-source"]["options"]
        assert option["value"] == "system"
        assert translations()[option["label"]] == option["label"] != "system"


def test_every_text_of_the_tab_is_translated():
    keys = {TAB}
    for section in bound(TAB):
        keys |= {section["section_mnemonic"], json.loads(section["section_ui_schema"])["section-title"]}
        for column in table(section)["widget-data-columns"]:
            keys |= {column["widget-label"]}
            keys |= {o["label"] for o in column.get("widget-data-source", {}).get("options", [])}
    english = json.loads(DOMAIN.read_text(encoding="utf-8"))
    for language in rows("registry_languages"):
        messages = json.loads(language["domain_translation"])
        assert not [k for k in sorted(keys) if not messages.get(k)], language["language_code"]
    assert not [k for k in sorted(keys) if not english.get(k)]
    assert english[TAB] == "Enumeration"
