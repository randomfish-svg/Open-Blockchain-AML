import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from http.client import HTTPException
from urllib.request import urlopen

from ..blockchain.addresses import RE_EVM
from ..blockchain.evm import NETWORKS
from ..blockchain.ton import USDT_MASTER
from ..blockchain.tron import USDT_CONTRACT
from ..core.first_hop import AssetFlow, WalletReport
from ..database import tokens

LIST_URL = "https://tokens.uniswap.org/"
LIST_NAME = "Uniswap Labs Default"
CHAIN_IDS = {network.name: network.chain_id for network in NETWORKS}
MAX_SIZE = 4 * 1024 * 1024
CHECK_INTERVAL = 24 * 60 * 60


def parse_token_list(data: bytes) -> tuple[tuple[int, int, int], list[tuple[int, str, str]]]:
    if len(data) > MAX_SIZE:
        raise ValueError("Token list is too large.")
    document = json.loads(data)
    if document["name"] != LIST_NAME or not isinstance(document["tokens"], list):
        raise ValueError("Unexpected token list.")
    version = document["version"]
    release = (version["major"], version["minor"], version["patch"])
    if any(type(part) is not int or not 0 <= part < 2**63 for part in release):
        raise ValueError("Invalid token list version.")

    contracts = {}
    supported = set(CHAIN_IDS.values())
    for item in document["tokens"]:
        chain = item["chainId"]
        if type(chain) is not int:
            raise ValueError("Invalid chain ID.")
        if chain not in supported:
            continue
        address = item["address"]
        symbol = item["symbol"]
        if not RE_EVM.fullmatch(address) or int(address, 16) == 0:
            raise ValueError("Invalid token contract.")
        if (not isinstance(symbol, str) or not 1 <= len(symbol) <= 16
                or not symbol.isprintable() or symbol.strip() != symbol):
            raise ValueError("Invalid token symbol.")
        key = (chain, address.lower())
        if key in contracts:
            raise ValueError("Duplicate token contract.")
        contracts[key] = symbol
    if {chain for chain, _ in contracts} != supported:
        raise ValueError("Missing token list for a supported network.")
    return release, [(chain, address, symbol) for (chain, address), symbol in contracts.items()]


def download_token_list() -> bytes:
    try:
        with urlopen(LIST_URL, timeout=8) as response:
            if response.geturl() != LIST_URL:
                raise RuntimeError("Unexpected token list location. Retry later.")
            return response.read(MAX_SIZE + 1)
    except (OSError, HTTPException) as error:
        raise RuntimeError(
            "Cannot download the token list. Check your connection and retry."
        ) from error


def update_tokens(
    progress: Callable[[str], None] = print,
    cancelled: Callable[[], bool] = lambda: False,
) -> None:
    try:
        now = int(time.time())
        checked = tokens.last_check()
        if checked is not None and 0 <= now - checked < CHECK_INTERVAL:
            return
        progress("Updating the Uniswap token list…")
        data = download_token_list()
        if cancelled():
            return
        try:
            version, rows = parse_token_list(data)
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            raise RuntimeError("Invalid Uniswap token list. Retry later.") from error
        tokens.save_tokens(version, rows, now)
    except ValueError as error:
        raise RuntimeError("Invalid Uniswap token list version. Retry later.") from error
    except (OSError, sqlite3.Error) as error:
        raise RuntimeError("Cannot update tokens.db. Check permissions and disk space.") from error


@dataclass
class FlowAssets:
    visible: list[AssetFlow]
    hidden: list[AssetFlow]
    symbols: dict[str, str]
    list_name: str

    def listed_symbol(self, contract: str) -> str | None:
        if contract.startswith(("0x", "0X")):
            contract = contract.lower()
        return self.symbols.get(contract)


def get_flow_assets(report: WalletReport, network: str) -> FlowAssets:
    chain_id = CHAIN_IDS.get(network)
    try:
        symbols = tokens.load_symbols(chain_id) if chain_id else {}
    except (OSError, sqlite3.Error):
        symbols = {}

    list_name = LIST_NAME
    if network == "TRON":
        symbols = {USDT_CONTRACT: "USDT"}
        list_name = "Tether USD on TRON"
    elif network == "TON":
        symbols = {USDT_MASTER: "USDT"}
        list_name = "Tether USD on TON"

    risky_peers = report.matches.keys() | report.counterparty_labels.keys()
    assets = FlowAssets([], [], symbols, list_name)
    for asset in report.assets.values():
        symbol = assets.listed_symbol(asset.contract)
        if symbol:
            assets.visible.append(replace(asset, symbol=symbol))
        elif not asset.contract or asset.has_match(risky_peers):
            assets.visible.append(asset)
        else:
            assets.hidden.append(asset)
    assets.visible.sort(key=lambda a: (
        not a.has_match(risky_peers), bool(a.contract), a.symbol.lower(), a.contract,
    ))
    assets.hidden.sort(key=lambda a: (a.symbol.lower(), a.contract))
    return assets
