import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.blockchain.evm.indexers import Alchemy, IndexerError
from src.sanctions.common import SanctionAddress
from src.sanctions.storage import load_sanctions, save_addresses
from src.services.aml_check import analyze_wallet
from src.services.first_hop import explore_wallet
from src.services.history import get_history, get_report

WALLET = "0x" + "ab" * 20
PEER = "0x" + "cd" * 20
LISTED = "0x" + "ef" * 20
TOKEN = "0x" + "de" * 20


def event(sender, recipient, amount, category="external", event_id=None):
    token = category == "erc20"
    return {
        "from": sender, "to": recipient, "category": category, "uniqueId": event_id,
        "asset": "USDC" if token else "ETH",
        "rawContract": {
            "value": hex(amount), "decimal": "0x6" if token else "0x12",
            "address": TOKEN.upper() if token else None,
        },
    }


def page(*rows, cursor=None):
    result = {"transfers": list(rows)}
    if cursor:
        result["pageKey"] = cursor
    return {"result": result}


class AlchemyTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("src.database.history.DATABASE_PATH", root / "history.db"))
        sanctions = root / "sanctions.db"
        save_addresses([
            SanctionAddress("evm", LISTED.upper(), "OFAC", "sanctions", 100, 100, "", {}),
            SanctionAddress("op", PEER.upper(), "UK", "sanctions", 100, 100, "", {}),
        ], sanctions)
        for service in ("aml_check", "first_hop"):
            self.enterContext(patch(
                f"src.services.{service}.load_sanctions",
                partial(load_sanctions, database_path=sanctions),
            ))
        self.enterContext(patch("src.blockchain.evm.alchemy_history.sleep"))
        self.key = self.enterContext(patch("src.services.indexers.get_api_key", return_value="test"))
        self.labels = self.enterContext(patch("src.services.labels.load_labels", return_value=[]))
        self.api = self.enterContext(patch.object(Alchemy, "_request", autospec=True))

    def test_networks_use_their_own_provider_host_labels_and_native_asset(self):
        for name, prefix, chain, symbol in [
            ("BNB Smart Chain", "bnb", "bsc", "BNB"), ("Base", "base", "base", "ETH"),
            ("Optimism", "opt", "op", "ETH"), ("Avalanche C-Chain", "avax", "avaxc", "AVAX"),
        ]:
            with self.subTest(network=name):
                self.api.reset_mock()
                self.api.side_effect = [page(event(PEER, WALLET, 5)), page()]
                report = analyze_wallet(WALLET.upper(), name)
                self.assertEqual(report.assets[""].symbol, symbol)
                self.assertEqual(report.score, 100 if chain == "op" else 0)
                self.labels.assert_called_with(chain, {PEER}, include_shared_evm=True)
                self.key.assert_called_with("Alchemy")
                self.assertEqual(self.api.call_count, 2)
                for call, field in zip(self.api.call_args_list, ("toAddress", "fromAddress"), strict=True):
                    client, _, body = call.args
                    self.assertEqual(client.network.host, f"{prefix}-mainnet.g.alchemy.com")
                    self.assertEqual(body["method"], "alchemy_getAssetTransfers")
                    params = body["params"][0]
                    self.assertEqual(params[field], WALLET)
                    self.assertEqual(params["category"], ["external", "internal", "erc20"])
                    self.assertNotIn("pageKey", params)

    def test_direct_hit_never_requests_history(self):
        report = analyze_wallet(LISTED, "Base")
        self.assertEqual(report.direct_sources, {"OFAC"})
        self.assertEqual(report.score, 100)
        self.key.assert_not_called()
        self.api.assert_not_called()

    def test_internal_hit_signals_immediately_and_history_preserves_precise_amounts(self):
        value = 10**32 + 1
        self.api.side_effect = [
            page(event(LISTED, WALLET, value, "internal"), event(PEER, WALLET, 4)),
            page(event(WALLET, LISTED, 1, "erc20")),
        ]
        notifications = []
        report = analyze_wallet(WALLET, "Base", lambda: notifications.append(self.api.call_count))
        self.assertEqual(notifications, [1])
        self.assertEqual(report.assets[""].incoming, {LISTED: value, PEER: 4})
        self.assertEqual(report.assets[TOKEN].outgoing, {LISTED: 1})
        self.assertEqual(report.assets[TOKEN].decimals, 6)
        self.assertEqual(report.score, 100)
        entry = get_history()[0][0]
        self.assertEqual(entry.network, "Base")
        self.assertEqual(report.history_provider, "Alchemy")
        self.assertEqual(get_report(entry), report)

    def test_outgoing_cursor_and_deduplication_by_event_id(self):
        first = event(WALLET, PEER, 7, "erc20", "tx:log:1")
        second = event(WALLET, PEER, 7, "erc20", "tx:log:2")
        self.api.side_effect = [page(), page(first, cursor="out"), page(first, second)]
        report = analyze_wallet(WALLET, "BNB Smart Chain")
        self.assertEqual(report.score, 0)
        self.assertEqual(report.assets[TOKEN].outgoing, {PEER: 14})
        params = self.api.call_args.args[2]["params"][0]
        self.assertEqual((params["fromAddress"], params["pageKey"]), (WALLET, "out"))

    def test_both_directions_are_checked_before_pagination(self):
        self.api.side_effect = [
            page(cursor="in"), page(cursor="out"), page(event(PEER, WALLET, 2), cursor="more"),
        ]
        report = analyze_wallet(WALLET, "Base")
        self.assertEqual(self.api.call_count, 3)
        params = self.api.call_args.args[2]["params"][0]
        self.assertEqual((params["toAddress"], params["pageKey"]), (WALLET, "in"))
        self.assertEqual(report.assets[""].incoming, {PEER: 2})
        self.assertIsNone(report.score)
        self.assertIn("incoming and outgoing", report.limitations[0])
        self.assertEqual(get_history()[0][0].status, "incomplete")

    def test_graph_uses_labels_and_keeps_outgoing_hit_after_incoming_failure(self):
        self.labels.return_value = [
            (WALLET, "eth", "binance", "exchange", "deposit", None),
            (LISTED, "avaxc", "okx", "exchange", "hot", None),
        ]
        self.api.side_effect = [IndexerError("Timeout"), page(event(WALLET, LISTED, 5, "erc20"))]
        report = explore_wallet(WALLET, "Avalanche C-Chain")
        self.assertEqual(report.score, 100)
        self.assertEqual(report.exchanges, {WALLET: "binance", LISTED: "okx"})
        self.assertTrue(report.limitations)
        self.assertEqual(get_history(), ([], 0))

    def test_bad_rows_and_provider_errors_prevent_a_zero_score(self):
        self.api.side_effect = [
            page({}, None, event(WALLET, PEER, 1), event(PEER, WALLET, 3)),
            {"error": {"message": "sensitive details"}},
        ]
        report = analyze_wallet(WALLET, "Base")
        self.assertIsNone(report.score)
        self.assertEqual(report.assets[""].incoming, {PEER: 3})
        self.assertEqual(len(report.limitations), 2)
        self.assertNotIn("sensitive details", str(report.limitations))

    def test_empty_zero_and_self_transfers(self):
        self.api.side_effect = [page(event(PEER, WALLET, 0)), page(event(WALLET, WALLET, 12))]
        report = analyze_wallet(WALLET, "Base")
        self.assertEqual(report.assets, {})
        self.assertEqual(report.score, 0)

    def test_bad_cursor_preserves_matches_and_checks_the_other_direction(self):
        self.api.side_effect = [
            page(event(LISTED, WALLET, 1), cursor=123), page(event(WALLET, PEER, 2)),
        ]
        report = analyze_wallet(WALLET, "Base")
        self.assertEqual(self.api.call_count, 2)
        self.assertEqual(report.matches, {LISTED: {"OFAC"}})
        self.assertEqual(report.assets[""].outgoing, {PEER: 2})
        self.assertEqual(report.score, 100)
        self.assertIn("older incoming", report.limitations[0])
        self.assertEqual(get_report(get_history()[0][0]), report)

    def test_bad_cursor_without_a_match_leaves_the_score_unknown(self):
        self.api.side_effect = [page(), page(event(WALLET, PEER, 8), cursor=" ")]
        report = explore_wallet(WALLET, "Base")
        self.assertIsNone(report.score)
        self.assertEqual(report.assets[""].outgoing, {PEER: 8})
        self.assertIn("older outgoing", report.limitations[0])

    def test_unexpected_error_is_propagated_and_never_saved_as_partial_data(self):
        self.api.side_effect = RuntimeError("Unexpected internal error")
        with self.assertRaisesRegex(RuntimeError, "Unexpected internal error"):
            analyze_wallet(WALLET, "Base")
        self.assertEqual(get_history()[0][0].status, "failed")
