"""The running 1.3.2 process settings class owns AWE configuration resolution."""

import importlib
import sys
import types

import pytest


@pytest.mark.parametrize(
    ("module_name", "prefix"),
    [
        ("openg2p_registry_partner_api.config", "REGISTRY_PARTNER_API_"),
        ("openg2p_registry_celery_worker.config", "REGISTRY_CELERY_WORKERS_"),
    ],
)
def test_awe_settings_uses_the_running_process_prefix(monkeypatch, module_name, prefix):
    # The test image is based on staff-api but also includes the platform's
    # partner-api and worker packages. Prevent imports from silently resolving
    # process configuration through the unrelated staff API.
    monkeypatch.setitem(sys.modules, "openg2p_registry_staff_api", None)

    from openg2p_fastapi_common.context import config_registry
    from openg2p_registry_core.config import Settings as CoreSettings

    config_registry.set([])
    extension = types.ModuleType("openg2p_registry_extensions")
    extension_config = types.ModuleType("openg2p_registry_extensions.config")

    class ExtensionSettings(CoreSettings):
        pass

    extension_config.Settings = ExtensionSettings
    extension.config = extension_config
    monkeypatch.setitem(sys.modules, "openg2p_registry_extensions", extension)
    monkeypatch.setitem(sys.modules, "openg2p_registry_extensions.config", extension_config)

    for suffix, value in {
        "AWE_ENABLED": "true",
        "AWE_BASE_URL": "http://process-awe.example.invalid",
        "AWE_DEFAULT_CALLBACK_URL": "http://process-api.example.invalid/awe/webhooks/decision",
        "AWE_CALLBACK_SECRET_ID": "process-callback",
    }.items():
        monkeypatch.setenv(prefix + suffix, value)
    for suffix, value in {
        "AWE_ENABLED": "false",
        "AWE_BASE_URL": "http://core-awe.example.invalid",
        "AWE_DEFAULT_CALLBACK_URL": "http://core-api.example.invalid/callback",
        "AWE_CALLBACK_SECRET_ID": "core-callback",
    }.items():
        monkeypatch.setenv("REGISTRY_CORE_" + suffix, value)
    monkeypatch.setenv("REGISTRY_STAFF_PORTAL_API_AWE_ENABLED", "false")
    monkeypatch.setenv("REGISTRY_STAFF_PORTAL_API_AWE_BASE_URL", "")
    monkeypatch.setenv("REGISTRY_STAFF_PORTAL_API_AWE_DEFAULT_CALLBACK_URL", "")
    monkeypatch.setenv("REGISTRY_STAFF_PORTAL_API_AWE_CALLBACK_SECRET_ID", "")
    monkeypatch.setenv(prefix + "VALIDATE_ATTRIBUTE_VALUES", "true")
    monkeypatch.setenv("REGISTRY_CORE_VALIDATE_ATTRIBUTE_VALUES", "false")

    process_config = importlib.import_module(module_name).Settings.get_config()
    from openg2p_registry_core.helpers import get_awe_settings

    resolved = get_awe_settings()
    assert resolved.awe_enabled is True
    assert resolved.awe_base_url == "http://process-awe.example.invalid"
    assert resolved.awe_default_callback_url == "http://process-api.example.invalid/awe/webhooks/decision"
    assert resolved.awe_callback_secret_id == "process-callback"
    assert process_config.validate_attribute_values is True
