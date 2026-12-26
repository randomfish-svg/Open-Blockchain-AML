from .network import Network


BSC = Network(
    name="BNB Smart Chain",
    chain_id=56,
    chain="bsc",
    label_chain="bsc",
    native_symbol="BNB",
    provider="Alchemy",
    host="bnb-mainnet.g.alchemy.com",
)
