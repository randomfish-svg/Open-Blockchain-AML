from .network import Network


BASE = Network(
    name="Base",
    chain_id=8453,
    chain="base",
    label_chain="base",
    native_symbol="ETH",
    provider="Alchemy",
    host="base-mainnet.g.alchemy.com",
)
