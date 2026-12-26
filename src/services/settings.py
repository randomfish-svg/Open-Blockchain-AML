from ..blockchain.evm import NETWORKS
from ..database import settings


PROVIDER_NETWORKS: dict[str, list[str]] = {}
for network in NETWORKS:
    PROVIDER_NETWORKS.setdefault(network.provider, []).append(network.name)


def configured_providers() -> set[str]:
    return settings.configured_providers()


def save_api_key(provider: str, api_key: str) -> None:
    if provider not in PROVIDER_NETWORKS:
        raise ValueError("Select a supported indexer.")
    api_key = api_key.strip()
    if not api_key or not api_key.isascii() or not all(c.isalnum() or c in "_-" for c in api_key):
        raise ValueError(f"Enter the {provider} API key only, without the URL or spaces.")
    settings.write_api_key(provider, api_key)


def remove_api_key(provider: str) -> None:
    if provider not in PROVIDER_NETWORKS:
        raise ValueError("Select a supported indexer.")
    settings.delete_api_key(provider)


def get_api_key(provider: str) -> str:
    if provider not in PROVIDER_NETWORKS:
        raise ValueError("Select a supported indexer.")
    api_key = settings.read_api_key(provider)
    if not api_key:
        raise RuntimeError(f"Add your {provider} API key in Settings.")
    return api_key
