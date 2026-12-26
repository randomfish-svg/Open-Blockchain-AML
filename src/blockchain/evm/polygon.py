from .network import Network


POLYGON = Network(
    name="Polygon",
    chain_id=137,
    chain="polygon",
    label_chain="polygon",
    native_symbol="POL",
    provider="Etherscan",
    host="api.etherscan.io",
)
