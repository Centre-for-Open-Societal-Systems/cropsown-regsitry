import pytest
from seed_rows import sections, widgets


TABLES = [
    ("cropsown_cluster_details_section_01", "cs_cluster_details_table", 5),
    ("cropsown_cultivation_cluster_details_section_01", "cs_cultivation_cluster_details_table", 5),
    ("cropsown_sowing_details_section_01", "cs_sowing_details_table", 8),
]


@pytest.mark.parametrize(("section_id", "table_id", "visible_count"), TABLES)
def test_cluster_id_is_read_only_and_visible_on_the_record(section_id, table_id, visible_count):
    section = sections()[section_id]
    [table] = [widget for widget in widgets(section) if widget.get("widget-id") == table_id]
    [cluster_id] = [column for column in table["widget-data-columns"] if column.get("column-key") == "cluster_id"]
    visible = table["widget-data-visible-columns"]
    assert cluster_id["widget-label"] == "Cluster ID"
    assert cluster_id["widget-readonly"] is True
    assert "cluster_id" in visible
    assert visible[visible.index("cluster_name") + 1] == "cluster_id"
    assert len(visible) == visible_count
