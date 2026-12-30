from ..blockchain.evm import EVM_NETWORKS
from ..blockchain.evm.indexers import Alchemy, Etherscan
from ..blockchain.tron import TRONGRID
from ..blockchain.tron.indexer import TronGrid
from .settings import get_api_key

CLIENTS = {"Etherscan": Etherscan, "Alchemy": Alchemy}


def get_indexer(chain: str) -> Etherscan | Alchemy | TronGrid:
    if chain == "tron":
        return TronGrid(get_api_key(TRONGRID))
    network = EVM_NETWORKS.get(chain)
    if network is None:
        raise ValueError(f"Unsupported chain: {chain}.")
    client = CLIENTS[network.provider]
    return client(network, get_api_key(network.provider))
