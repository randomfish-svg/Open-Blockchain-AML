from .network import Network


ARBITRUM = Network(
    name="Arbitrum One",
    chain_id=42161,
    chain="arbitrum",
    label_chain="arb",
    native_symbol="ETH",
    provider="Etherscan",
    host="api.etherscan.io",
)
