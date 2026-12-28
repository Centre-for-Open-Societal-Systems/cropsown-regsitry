from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
if os.name == "nt":
    path_entries = [Path(entry) for entry in os.environ.get("PATH", "").split(os.pathsep)]
    git_bash = next(
        (
            entry / "bash.exe"
            for entry in path_entries
            if "git" in str(entry).lower() and (entry / "bash.exe").is_file()
        ),
        None,
    )
    if git_bash is None:
        default_git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
        if default_git_bash.is_file():
            git_bash = default_git_bash
    if git_bash is not None:
        BASH = str(git_bash)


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


class CropDeployValuesTests(unittest.TestCase):
    @unittest.skipUnless(BASH, "bash is required (Git Bash on Windows)")
    def test_values_writer_rejects_duplicate_keys_and_renders_chart(self):
        script = (ROOT / "ci/deploy-crop-dev.sh").read_text(encoding="utf-8")
        start = script.index("VALUE_FILES=()")
        end = script.index('\necho "hooks:', start)
        write_values = script[start:end]

        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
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
            subprocess.run([BASH, str(generated)], check=True, cwd=ROOT, env=os.environ.copy())

            hosts = yaml.load(
                (tmp_path / "ci-hosts.yaml").read_text(), Loader=UniqueKeyLoader
            )
            public = yaml.load(
                (tmp_path / "ci-public.yaml").read_text(), Loader=UniqueKeyLoader
            )
            values = yaml.load(
                (tmp_path / "ci-values.yaml").read_text(), Loader=UniqueKeyLoader
            )
            self.assertEqual(
                hosts["global"]["idGeneratorHostname"],
                "idgenerator-{{ .Release.Name }}.values-test.invalid",
            )
            self.assertEqual(
                public["global"]["registryHostname"],
                "crop-registry.development.oanstaging.com",
            )
            self.assertEqual(
                public["registry"]["staffApi"]["hostname"],
                "staff-crop.development.oanstaging.com",
            )
            self.assertEqual(
                public["registry"]["partnerApi"]["hostname"],
                "partner-crop.development.oanstaging.com",
            )
            self.assertEqual(
                public["global"]["farmerStaffApiUrl"],
                "http://farmer-registry-staff-portal-api.farmer.svc.cluster.local",
            )
            self.assertEqual(
                public["global"]["s3ServiceName"],
                "garage.development.oanstaging.com",
            )
            self.assertEqual(values["registry"]["dbSeed"]["loadImages"], False)
            self.assertEqual(
                values["registry"]["dbSeed"]["image"],
                {"repository": "fake/seed", "tag": "made-up-tag"},
            )

            rendered = subprocess.run(
                [
                    "helm",
                    "template",
                    "cropsown-registry",
                    str(ROOT / "helm/openg2p-cropsown-registry"),
                    "--namespace",
                    "crop",
                    "-f",
                    str(tmp_path / "ci-hosts.yaml"),
                    "-f",
                    str(tmp_path / "ci-public.yaml"),
                    "-f",
                    str(tmp_path / "ci-values.yaml"),
                ],
                check=True,
                cwd=ROOT,
                capture_output=True,
                text=True,
            ).stdout
            for expected in (
                "crop-registry.development.oanstaging.com",
                "staff-crop.development.oanstaging.com",
                "partner-crop.development.oanstaging.com",
                "http://farmer-registry-staff-portal-api.farmer.svc.cluster.local",
                "garage.development.oanstaging.com",
                "fake/seed:made-up-tag",
            ):
                with self.subTest(expected=expected):
                    self.assertIn(expected, rendered)
