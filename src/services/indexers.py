from ..blockchain.evm import NETWORKS
from ..blockchain.evm.indexers import Alchemy, Etherscan
from .settings import get_api_key


CLIENTS = {"Etherscan": Etherscan, "Alchemy": Alchemy}


def get_indexer(chain_id: int) -> Etherscan | Alchemy:
    for network in NETWORKS:
        if network.chain_id == chain_id:
            client = CLIENTS[network.provider]
            return client(network, get_api_key(network.provider))
    raise ValueError(f"Unsupported EVM chain ID: {chain_id}.")
