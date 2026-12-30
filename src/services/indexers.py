from ..blockchain.evm import EVM_NETWORKS
from ..blockchain.evm.indexers import Alchemy, Etherscan
from ..blockchain.ton import TON_CENTER
from ..blockchain.ton.indexer import TonCenter
from ..blockchain.tron import TRONGRID
from ..blockchain.tron.indexer import TronGrid
from .settings import get_api_key

CLIENTS = {"Etherscan": Etherscan, "Alchemy": Alchemy}


def get_indexer(chain: str) -> Etherscan | Alchemy | TronGrid | TonCenter:
    if chain == "ton":
        return TonCenter(get_api_key(TON_CENTER))
    if chain == "tron":
        return TronGrid(get_api_key(TRONGRID))
    network = EVM_NETWORKS.get(chain)
    if network is None:
        raise ValueError(f"Unsupported chain: {chain}.")
    client = CLIENTS[network.provider]
    return client(network, get_api_key(network.provider))
