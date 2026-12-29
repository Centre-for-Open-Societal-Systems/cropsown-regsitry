"""The Docker images must extend the platform bundled in the pinned central chart."""
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]

def test_rp_pin_is_in_lockstep():
    pin=json.loads((ROOT/'ci/deploy/oan-chart.json').read_text())['registry']['platformVersion']
    pins={path.relative_to(ROOT).as_posix():match[1] for path in (ROOT/'docker').glob('*/Dockerfile')
          if (match:=re.search(r'^ARG RP_VERSION=(\S+)',path.read_text(encoding='utf-8'),re.M))}
    assert pins
    assert set(pins.values())=={pin}, pins
    jenkins=(ROOT/'Jenkinsfile').read_text(encoding='utf-8') + (ROOT/'ci/pipelines/dev.groovy').read_text(encoding='utf-8')
    override=re.search(r"RP_VERSION\s*=\s*'([^']+)'",jenkins)
    assert not override or override[1]==pin, 'Jenkins overrides the central platform contract'


def test_staff_ui_uses_the_platform_1_3_2_tag_commit():
    deps=json.loads((ROOT/'ui/staff-ui/deps.json').read_text(encoding='utf-8'))
    assert deps['ref']=='18c49c01f2c376c17375cbccff38b06a8e0d65cc'


def test_platform_settings_use_garage_and_keep_validation_enabled():
    values=(ROOT/'helm/openg2p-cropsown-registry/values.yaml').read_text(encoding='utf-8')
    assert "s3ServiceName: 'garage." in values
    assert 'partnerSignatureValidationEnabled: true' in values
    assert 'consentEnforcementEnabled: true' in values
    assert 'minioHost:' not in values
    assert 'loadTemplates:' not in values
    seed=(ROOT/'docker/db-seed/Dockerfile').read_text(encoding='utf-8')
    assert 'ENV LOAD_AWE_POLICIES=true' in seed
