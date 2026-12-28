from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


class UniqueKeyLoader(yaml.SafeLoader):
    pass


def _unique_mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping
)


def test_crop_dev_values_are_valid_and_render_with_132_chart(tmp_path):
    script = (ROOT / "ci/deploy-crop-dev.sh").read_text(encoding="utf-8")
    start = script.index("VALUE_FILES=()")
    end = script.index('\necho "hooks:', start)
    write_values = script[start:end]
    shell = r"C:\Program Files\Git\bin\bash.exe"
    generated = tmp_path / "write-values.sh"
    generated.write_text(
        "\n".join(
            [
                "set -euo pipefail",
                f"WORK={str(tmp_path)!r}",
                "TAG=made-up-tag",
                "AWS_ACCOUNT_ID=fake-account",
                "AWS_REGION=ap-south-1",
                "DASHBOARD_API_ECR=dashboard-api",
                "DASHBOARD_API_DIGEST=''",
                "DASHBOARD_API=false",
                "RUN_DB_SEED=true",
                "RUN_SANITY=false",
                "RUN_IAM_REGISTER=false",
                "HELM_RELEASE=cropsown-registry",
                "HELM_NAMESPACE=crop",
                "BASE_DOMAIN=values-test.invalid",
                "REGISTRY_HOST=crop-registry.development.oanstaging.com",
                "STAFF_API_HOST=staff-crop.development.oanstaging.com",
                "PARTNER_API_HOST=partner-crop.development.oanstaging.com",
                "FARMER_STAFF_API_URL=http://farmer-registry-staff-portal-api.farmer.svc.cluster.local",
                "KEYCLOAK_URL=https://keycloak.development.oanstaging.com",
                "S3_SERVICE_NAME=garage.development.oanstaging.com",
                "STAFF_IAM_URL=https://staff-iam.development.oanstaging.com",
                "COOKIE_DOMAIN=.development.oanstaging.com",
                "USE_PULL_SECRET=false",
                "declare -A IMAGE=([staff-api]=fake/staff [staff-ui]=fake/ui [partner-api]=fake/partner [celery]=fake/celery [db-seed]=fake/seed [sanity-tests]=fake/sanity)",
                write_values,
            ]
        ),
        encoding="utf-8",
    )
    subprocess.run([shell, str(generated)], check=True, cwd=ROOT, env=os.environ.copy())

    public = yaml.load((tmp_path / "ci-public.yaml").read_text(), Loader=UniqueKeyLoader)
    values = yaml.load((tmp_path / "ci-values.yaml").read_text(), Loader=UniqueKeyLoader)
    assert public["global"]["registryHostname"] == "crop-registry.development.oanstaging.com"
    assert public["registry"]["staffApi"]["hostname"] == "staff-crop.development.oanstaging.com"
    assert public["registry"]["partnerApi"]["hostname"] == "partner-crop.development.oanstaging.com"
    assert public["global"]["farmerStaffApiUrl"] == (
        "http://farmer-registry-staff-portal-api.farmer.svc.cluster.local"
    )
    assert public["global"]["s3ServiceName"] == "garage.development.oanstaging.com"
    assert public["global"]["s3Secret"] == "commons-s3"
    assert public["global"]["s3SecretKey"] == "root-password"
    assert public["global"]["s3Port"] == "443"
    assert public["global"]["s3Secure"] is True
    assert values["registry"]["dbSeed"]["loadImages"] is False
    assert values["registry"]["dbSeed"]["image"] == {
        "repository": "fake/seed",
        "tag": "made-up-tag",
    }

    rendered_values = tmp_path / "all-values.yaml"
    rendered_values.write_text(
        (tmp_path / "ci-public.yaml").read_text()
        + "\n"
        + (tmp_path / "ci-values.yaml").read_text(),
        encoding="utf-8",
    )
    subprocess.run(
        [
            "helm",
            "template",
            "cropsown-registry",
            str(ROOT / "helm/openg2p-cropsown-registry"),
            "--namespace",
            "crop",
            "-f",
            str(rendered_values),
        ],
        check=True,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
