from .network import Network


ETHEREUM = Network(
    name="Ethereum",
    chain_id=1,
    chain="evm",
    label_chain="eth",
    native_symbol="ETH",
    provider="Etherscan",
    host="api.etherscan.io",
)
