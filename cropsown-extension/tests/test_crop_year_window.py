"""The crop year is accepted from the year before to the year after the current year: on save,
on file import, and in the ODK forms. The window is read from crop_year_window.json."""
import importlib
import importlib.util
import json
import os
from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

PACKAGE = os.environ.get('REGISTRY_EXTENSION_MODULE', 'openg2p_registry_cropsown_extension')
pytestmark = pytest.mark.skipif('cropsown' not in PACKAGE, reason='crop year window')

ROOT = Path(importlib.import_module(PACKAGE).__file__).parent
REPO = ROOT.parents[2]
THIS_YEAR = date.today().year
ACCEPTED = [THIS_YEAR - 1, THIS_YEAR, THIS_YEAR + 1]
REFUSED = [THIS_YEAR - 2, THIS_YEAR + 2]
window = importlib.import_module(PACKAGE + '.crop_year_window')


def test_the_default_window_is_one_year_back_and_one_ahead():
    assert json.loads((ROOT / 'crop_year_window.json').read_text(encoding='utf-8')) == {'years_before': 1, 'years_after': 1}


@pytest.mark.parametrize('year', ACCEPTED)
def test_last_this_and_next_year_are_accepted(year):
    assert window.refusal(year) is None


@pytest.mark.parametrize('year', REFUSED)
def test_two_years_back_and_two_ahead_are_refused_with_the_years_to_enter(year):
    message = window.refusal(year)
    assert f'{THIS_YEAR - 1} to {THIS_YEAR + 1}' in message and str(year) in message


def test_the_window_follows_the_setting(monkeypatch):
    monkeypatch.setenv('REGISTRY_CROP_YEAR_YEARS_BEFORE', '0')
    monkeypatch.setenv('REGISTRY_CROP_YEAR_YEARS_AFTER', '2')
    assert window.refusal(THIS_YEAR - 1) is not None
    assert window.refusal(THIS_YEAR + 2) is None


@pytest.mark.parametrize('year', ACCEPTED)
def test_the_save_check_accepts_the_window(year):
    pytest.importorskip('openg2p_registry_core')
    service = importlib.import_module(PACKAGE + '.register_domain.services.g2p_register_domain_service_crop_sown')
    service.G2PRegisterDomainServiceCropSown._validate_crop_year({'crop_year': str(year)})


@pytest.mark.parametrize('year', REFUSED)
def test_the_save_check_refuses_outside_the_window(year):
    pytest.importorskip('openg2p_registry_core')
    errors = importlib.import_module('openg2p_registry_core.errors')
    service = importlib.import_module(PACKAGE + '.register_domain.services.g2p_register_domain_service_crop_sown')
    with pytest.raises(errors.G2PRegistryException) as refused:
        service.G2PRegisterDomainServiceCropSown._validate_crop_year({'crop_year': str(year)})
    assert 'enter a year from' in refused.value.message


def _import_schema(year):
    # Run in a clean process: the platform enables extension models only under their alias.
    import subprocess
    import sys
    code = """
import importlib, sys
sys.modules['openg2p_registry_extensions'] = importlib.import_module('openg2p_registry_cropsown_extension')
importlib.import_module('openg2p_registry_staff_api.config').Settings.get_config()
importlib.import_module('openg2p_registry_extensions.app').Initializer()
schema = importlib.import_module('openg2p_registry_extensions.register_domain.schemas.crop_sown').G2PIntakeFormSchemaCropSown
print(schema(crop_year=sys.argv[1]).crop_year)
"""
    return subprocess.run([sys.executable, '-c', code, str(year)], capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize('year', ACCEPTED)
def test_the_file_import_check_accepts_the_window(year):
    pytest.importorskip('openg2p_registry_core')
    result = _import_schema(year)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == str(year)


@pytest.mark.parametrize('year', REFUSED)
def test_the_file_import_check_refuses_outside_the_window(year):
    pytest.importorskip('openg2p_registry_core')
    result = _import_schema(year)
    assert result.returncode != 0 and 'enter a year from' in result.stderr


def _builder():
    spec = importlib.util.spec_from_file_location('build_mds_forms', REPO / 'odk/tools/build_mds_forms.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('form', ['plan', 'prep', 'sown', 'harvest'])
def test_the_built_odk_form_carries_the_window_constraint(form):
    constraint, message = _builder().crop_year_rule()
    sheet = load_workbook(REPO / f'odk/forms/crop_sown_registry_{form}.xlsx')['survey']
    columns = [cell.value for cell in sheet[1]]
    rows = [dict(zip(columns, [cell.value for cell in row])) for row in sheet.iter_rows(min_row=2)]
    year = next(row for row in rows if row['name'] == 'crop_year')
    assert year['constraint'] == constraint and year['constraint_message'] == message
    assert ". >= number(format-date(today(), '%Y')) - 1" in constraint
    assert ". <= number(format-date(today(), '%Y')) + 1" in constraint


def test_the_odk_rule_follows_the_window_file():
    constraint, _ = _builder().crop_year_rule({'years_before': 0, 'years_after': 3})
    assert constraint.endswith("- 0 and . <= number(format-date(today(), '%Y')) + 3")
