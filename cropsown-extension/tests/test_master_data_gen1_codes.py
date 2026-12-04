"""Master Data codes follow the Gen1 codes of the ETH-OAN pack (openg2p-data PR #94): what Crop Sown
offers and writes is the new code, and 97s_master_data_gen1_codes.sql moves what it already holds."""

import csv
import importlib.util
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1] / "src" / "openg2p_registry_cropsown_extension"
REPO = pathlib.Path(__file__).resolve().parents[2]
ZZ_OAN = ROOT / "meta_data" / "zz-oan"
OVERLAY = ZZ_OAN / "97s_master_data_gen1_codes.sql"


def renamed():
    """list -> {old: new} from the overlay's codelist_renamed rows."""
    sql = OVERLAY.read_text(encoding="utf-8")
    block = sql.split("INSERT INTO codelist_renamed")[1].split("ON CONFLICT")[0]
    out = {}
    for list_id, old, new in re.findall(r"\('([A-Z_]+)', '((?:[^']|'')*)', '((?:[^']|'')*)'\)", block):
        out.setdefault(list_id, {})[old.replace("''", "'")] = new.replace("''", "'")
    return out


def test_the_overlay_moves_every_coded_column_and_keeps_the_dates_last():
    sql = OVERLAY.read_text(encoding="utf-8")
    for column, register in (("commodity", "cultivations"), ("disease_type", "infestations"),
                             ("ownership_type", "plannings"), ("water_source", "clusters"),
                             ("gender", "farmers"), ("farmer_gender", "crop_sowns")):
        assert f"('{column}', " in sql and f", '{register}')" in sql
    assert renamed()["CROP_COMMODITY"]["CROP_TEFF"] == "teff"
    assert renamed()["GENDER"] == {"MALE": "Male", "FEMALE": "Female"}
    names = sorted(p.name for p in ZZ_OAN.glob("*.sql"))
    assert names[-1] == "98_ethiopian_dates.sql" and len({n.split("_")[0] for n in names}) == len(names)


def test_the_odk_crop_list_offers_no_code_the_overlay_replaces():
    with open(REPO / "odk" / "media" / "mds" / "crop_name.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))[1:]
    crops, categories = {r[0] for r in rows}, {r[2] for r in rows}
    # The pack keeps CROP_KORARIMA next to the Gen1 korerima (no exact name match), so ODK still lists it;
    # the overlay moves it to korerima as the Farmer registry does.
    assert crops and crops & set(renamed()["CROP_COMMODITY"]) == {"CROP_KORARIMA"}
    assert not categories & set(renamed()["CROP_CATEGORY"])


def test_gender_is_the_gender_code_everywhere_crop_sown_sets_it():
    for path in (ROOT / "meta_data" / "register-metadata" / "zz_farmer_register.sql",
                 ZZ_OAN / "40_farmer_tab_layout.sql", ZZ_OAN / "97m_record_farmer_profile.sql"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r'"value": ?"(MALE|FEMALE)"', text), path.name
        assert re.search(r'"value": ?"Male"', text) and re.search(r'"value": ?"Female"', text), path.name
    spec = importlib.util.spec_from_file_location("claims", ROOT / "register_domain" / "identity_claims.py")
    claims = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(claims)
    assert set(claims.CLAIM_MAPPING["gender"]["values"].values()) == {"Male", "Female"}
