import json
from pathlib import Path

import yaml
import importlib
import os
import sys


ROOT = Path(__file__).resolve().parents[2]


def test_partner_search_columns_exist_on_the_crop_register():
    values = yaml.safe_load((ROOT / "helm/openg2p-cropsown-registry/values.yaml").read_text())
    env = values["registry"]["partnerApi"]["envVars"]
    id_columns = json.loads(env["REGISTRY_PARTNER_API_DCI_ID_TYPE_COLUMNS"])
    allowed = json.loads(env["REGISTRY_PARTNER_API_DCI_ALLOWED_SEARCH_FIELDS"])
    assert id_columns["UIN"] == "fayda_fan_id"
    assert id_columns["FARMER_ID"] == "farmer_id"
    assert {"fayda_fan_id", "farmer_id"} <= set(allowed)
    package = os.environ.get("REGISTRY_EXTENSION_MODULE", "openg2p_registry_cropsown_extension")
    sys.modules.setdefault("openg2p_registry_extensions", importlib.import_module(package))
    model = importlib.import_module(package + ".register_domain.models").G2PRegisterCropSown
    assert set(allowed) <= set(model.__table__.columns.keys())
