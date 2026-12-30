import os
from pathlib import Path

from dotenv import dotenv_values

from ..services.settings import OPTIONAL_KEYS, PROVIDER_NETWORKS

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
KEY_VARIABLES = {
    provider: f"OPENAML_{provider.replace(' ', '').upper()}_API_KEY" for provider in PROVIDER_NETWORKS
}
NETWORK_KEY_VARIABLES = {
    name.lower(): KEY_VARIABLES[provider] for provider, networks in PROVIDER_NETWORKS.items() for name in networks
}
KEY_HELP = "\n".join(
    f"- `{KEY_VARIABLES[provider]}` for {', '.join(networks)}" + (" (optional)" if provider in OPTIONAL_KEYS else "")
    for provider, networks in PROVIDER_NETWORKS.items()
)


def load_indexer_keys() -> dict[str, str]:
    try:
        with ENV_FILE.open(encoding="utf-8-sig") as stream:
            values = dotenv_values(stream=stream, interpolate=False)
    except FileNotFoundError:
        values = {}
    except (OSError, UnicodeError):
        raise RuntimeError("Cannot read .env. Check file permissions and UTF-8 encoding.") from None

    keys = {}
    for provider, variable in KEY_VARIABLES.items():
        value = os.getenv(variable, "").strip() or (values.get(variable) or "").strip()
        if value:
            keys[provider] = value
    return keys
