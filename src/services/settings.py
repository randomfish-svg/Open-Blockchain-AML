from contextvars import ContextVar

from ..blockchain.evm import NETWORKS
from ..blockchain.ton import TON_CENTER
from ..blockchain.tron import TRONGRID
from ..database import settings

indexer_key_overrides: ContextVar[dict[str, str] | None] = ContextVar("indexer_key_overrides", default=None)

PROVIDER_NETWORKS: dict[str, list[str]] = {}
for network in NETWORKS:
    PROVIDER_NETWORKS.setdefault(network.provider, []).append(network.name)
PROVIDER_NETWORKS[TRONGRID] = ["TRON"]
PROVIDER_NETWORKS[TON_CENTER] = ["TON"]
OPTIONAL_KEYS = {TRONGRID, TON_CENTER}


def configured_providers() -> set[str]:
    return settings.configured_providers()


def valid_api_key(api_key: str) -> bool:
    return bool(api_key) and api_key.isascii() and all(c.isalnum() or c in "_-" for c in api_key)


def save_api_key(provider: str, api_key: str) -> None:
    if provider not in PROVIDER_NETWORKS:
        raise ValueError("Select a supported indexer.")
    api_key = api_key.strip()
    if not valid_api_key(api_key):
        raise ValueError(f"Enter the {provider} API key only, without the URL or spaces.")
    settings.write_api_key(provider, api_key)


def remove_api_key(provider: str) -> None:
    if provider not in PROVIDER_NETWORKS:
        raise ValueError("Select a supported indexer.")
    settings.delete_api_key(provider)


def get_api_key(provider: str) -> str:
    if provider not in PROVIDER_NETWORKS:
        raise ValueError("Select a supported indexer.")
    overrides = indexer_key_overrides.get()
    if overrides and provider in overrides:
        api_key = overrides[provider]
        if not valid_api_key(api_key):
            raise RuntimeError(f"Invalid {provider} API key format.")
        return api_key
    api_key = settings.read_api_key(provider)
    if not api_key and provider not in OPTIONAL_KEYS:
        raise RuntimeError(f"Add your {provider} API key in Settings.")
    return api_key or ""
