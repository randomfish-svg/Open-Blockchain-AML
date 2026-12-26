from .arbitrum import ARBITRUM
from .avalanche import AVALANCHE
from .base import BASE
from .bsc import BSC
from .ethereum import ETHEREUM
from .optimism import OPTIMISM
from .polygon import POLYGON


NETWORKS = (ETHEREUM, POLYGON, ARBITRUM, BSC, BASE, OPTIMISM, AVALANCHE)
EVM_NETWORKS = {network.chain: network for network in NETWORKS}
