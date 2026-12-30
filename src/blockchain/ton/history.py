import re
from collections.abc import Iterator

from ...core.first_hop import Transfer
from . import USDT_MASTER
from .address import ton_address
from .indexer import PAGE_SIZE, IndexerError, TonCenter

MAX_REQUESTS = 3
USDT_ACCOUNT = ton_address(USDT_MASTER)


def parse_transfer(action: dict, address: str) -> Transfer | None:
    if action["success"] is False:
        return None
    if action["success"] is not True or action["finality"] != "finalized":
        raise ValueError("Unconfirmed TON action.")
    details = action["details"]
    if action["type"] == "ton_transfer":
        sender = ton_address(details["source"])
        recipient = ton_address(details["destination"])
        value = details["value"]
        symbol, decimals, contract = "TON", 9, ""
    elif action["type"] == "jetton_transfer":
        if ton_address(details["asset"]) != USDT_ACCOUNT:
            return None
        # Jetton transfers run through separate token contracts owned by the sender and receiver.
        sender = ton_address(details["sender"])
        recipient = ton_address(details["receiver"])
        value = details["amount"]
        symbol, decimals, contract = "USDT", 6, USDT_MASTER
    else:
        return None

    if not re.fullmatch(r"[0-9]{1,78}", str(value)):
        raise ValueError("Invalid TON transfer amount.")
    amount = int(value)
    if not amount or sender == recipient or address not in (sender, recipient):
        return None
    incoming = recipient == address
    peer = sender if incoming else recipient
    trace = action.get("trace_id")
    txid = trace if isinstance(trace, str) and trace.strip() else None
    return Transfer(peer, incoming, amount, symbol, decimals, contract, txid)


def load_ton_history(client: TonCenter, address: str) -> Iterator[tuple[list[Transfer], str]]:
    seen = set()
    end_lt = None
    for page in range(MAX_REQUESTS):
        try:
            actions = client.get_actions(address, page * PAGE_SIZE, end_lt)
        except IndexerError as error:
            yield [], f"TON history incomplete. {error}"
            return

        transfers = []
        invalid = 0
        previous_count = len(seen)
        for action in actions:
            try:
                action_id = action["action_id"]
                if not isinstance(action_id, str) or not action_id.strip():
                    raise ValueError("Missing TON action ID.")
                if action_id in seen:
                    continue
                transfer = parse_transfer(action, address)
                seen.add(action_id)
            except (KeyError, TypeError, ValueError):
                invalid += 1
                continue
            if transfer:
                transfers.append(transfer)

        issues = []
        if invalid:
            issues.append(f"Skipped {invalid} invalid or unconfirmed TON actions.")
        if any(transfer.txid is None for transfer in transfers):
            issues.append("Missing TON trace IDs.")
        if actions and not invalid and len(seen) == previous_count:
            yield [], "TON Center returned no new readable actions. Older transfers may be missing."
            return
        yield transfers, " ".join(issues)
        if len(actions) < PAGE_SIZE:
            return
        if page == 0:
            # Fix the upper bound so incoming transfers cannot shift subsequent offsets.
            try:
                boundary = actions[0]["trace_end_lt"]
                if not re.fullmatch(r"[0-9]{1,19}", str(boundary)):
                    raise ValueError("Invalid history boundary.")
                end_lt = int(boundary)
            except (KeyError, TypeError, ValueError):
                yield [], "TON Center omitted the history boundary. Older transfers may be missing."
                return

    yield [], "Reached the three-request limit. Older TON and USDT transfers may be missing."
