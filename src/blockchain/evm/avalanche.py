from .network import Network


AVALANCHE = Network(
    name="Avalanche C-Chain",
    chain_id=43114,
    chain="avalanche",
    label_chain="avaxc",
    native_symbol="AVAX",
    provider="Alchemy",
    host="avax-mainnet.g.alchemy.com",
)
