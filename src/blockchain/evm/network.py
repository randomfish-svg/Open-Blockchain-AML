from dataclasses import dataclass


@dataclass(frozen=True)
class Network:
    name: str
    chain_id: int
    chain: str
    label_chain: str
    native_symbol: str
    provider: str
    host: str
