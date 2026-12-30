import json
from dataclasses import asdict

from ..core.first_hop import (
    AssetFlow,
    CategoryMatch,
    TagMatch,
    UtxoTransaction,
    WalletLabel,
    WalletReport,
)
from ..database.history import CheckEntry, insert_check, list_checks, read_report

PAGE_SIZE = 20


def save_check(address: str, network: str, report: WalletReport | None) -> None:
    if report is None:
        insert_check(address, network, None, "failed", None)
        return

    snapshot: dict[str, object] = {
        "direct_sources": sorted(report.direct_sources),
        "sanctions_note": report.sanctions_note,
        "history_checked": report.history_checked,
        "history_provider": report.history_provider,
        "history_note": report.history_note,
        "transaction_count": report.transaction_count,
        "nbctf_orders": report.nbctf_orders,
        "matches": {peer: sorted(sources) for peer, sources in report.matches.items()},
        "category_matches": {peer: asdict(match) for peer, match in report.category_matches.items()},
        "tag_matches": {peer: asdict(match) for peer, match in report.tag_matches.items()},
        "assets": [asdict(asset) for asset in report.assets.values()],
        "limitations": report.limitations,
        "wallet_label": asdict(report.wallet_label) if report.wallet_label else None,
        "exchanges": report.exchanges,
        "labels_error": report.labels_error,
    }
    if report.shared_transactions:
        snapshot["shared_transactions"] = [
            [tx.txid, list(tx.inputs.items()), list(tx.outputs.items())]
            for tx in report.shared_transactions
        ]
        snapshot["participant_labels"] = {
            peer: asdict(label) for peer, label in report.participant_labels.items()
        }
        snapshot["participant_sanctions"] = report.participant_sanctions
    insert_check(address, network, report.score, report.status, json.dumps(snapshot))


def get_history(page: int = 0) -> tuple[list[CheckEntry], int]:
    return list_checks(PAGE_SIZE, page * PAGE_SIZE)


def get_report(entry: CheckEntry) -> WalletReport:
    try:
        data = json.loads(read_report(entry.id))
        return WalletReport(
            address=entry.address,
            direct_sources=set(data["direct_sources"]),
            sanctions_note=data.get("sanctions_note", ""),
            history_checked=data["history_checked"],
            history_provider=data.get("history_provider", "Etherscan" if data["history_checked"] else ""),
            history_note=data.get("history_note", ""),
            transaction_count=data.get("transaction_count"),
            nbctf_orders=data.get("nbctf_orders", []),
            shared_transactions=[
                UtxoTransaction(txid, dict(inputs), dict(outputs))
                for txid, inputs, outputs in data.get("shared_transactions", [])
            ],
            participant_labels={
                peer: WalletLabel(**label) for peer, label in data.get("participant_labels", {}).items()
            },
            participant_sanctions=data.get("participant_sanctions", {}),
            matches={peer: set(names) for peer, names in data["matches"].items()},
            category_matches={
                peer: CategoryMatch(**match) for peer, match in data.get("category_matches", {}).items()
            },
            tag_matches={peer: TagMatch(**match) for peer, match in data.get("tag_matches", {}).items()},
            assets={asset["contract"]: AssetFlow(**asset) for asset in data["assets"]},
            limitations=data["limitations"],
            wallet_label=WalletLabel(**data["wallet_label"]) if data.get("wallet_label") else None,
            exchanges=data.get("exchanges", {}),
            labels_error=data.get("labels_error", ""),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise RuntimeError("Cannot read this saved report. Run a new check.") from error
