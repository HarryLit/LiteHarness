"""Resolve Desktop provider credentials without exposing them to the UI."""

from liteharness.provider_adapter import load_providers_config


def provider_key(provider, identifier, credentials, environment):
    if provider.auth_mode == "none":
        return None
    saved = credentials.read("provider-" + identifier)
    if saved:
        return saved
    if provider.builtin_provider:
        name = load_providers_config()[provider.builtin_provider].get("api_key_env", "")
        return (environment.get(name) or "").strip() or None
    return None
