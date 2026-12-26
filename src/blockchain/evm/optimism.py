from .network import Network


OPTIMISM = Network(
    name="Optimism",
    chain_id=10,
    chain="optimism",
    label_chain="op",
    native_symbol="ETH",
    provider="Alchemy",
    host="opt-mainnet.g.alchemy.com",
)
