import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from src.blockchain.evm.indexers import Etherscan, IndexerError
from src.core.first_hop import Transfer, WalletLabel
from src.database.labels import LabelsUnavailableError
from src.sanctions.common import SanctionAddress
from src.sanctions.storage import load_sanctions, save_addresses
from src.services.aml_check import analyze_wallet, check_wallet
from src.services.history import PAGE_SIZE, get_history, get_report

WALLET = "0x" + "ab" * 20
LISTED = "0x" + "cd" * 20
PEER = "0x" + "12" * 20
TOKEN = "0x" + "34" * 20


def transfer(sender, recipient, value, **fields):
    return {"from": sender, "to": recipient, "value": str(value), **fields}


class WalletTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / "sanctions.db"
        self.history_path = database.with_name("history.db")
        self.enterContext(patch("src.database.history.DATABASE_PATH", self.history_path))
        save_addresses([
            SanctionAddress("evm", LISTED.upper(), "OFAC", "sanctions", 100, 100, "", {}),
            SanctionAddress("eth", LISTED, "UK", "sanctions", 100, 100, "", {}),
        ], database)
        self.enterContext(patch(
            "src.services.aml_check.load_sanctions", partial(load_sanctions, database_path=database)
        ))
        self.key = self.enterContext(patch("src.services.indexers.get_api_key", return_value="test"))
        self.labels = self.enterContext(patch("src.services.labels.load_labels", return_value=[]))
        self.enterContext(patch("src.blockchain.evm.etherscan_history.sleep"))
        self.enterContext(patch.object(Etherscan, "_request", side_effect=self.respond))
        self.requests = []
        self.history = {}

    def respond(self, path):
        query = parse_qs(urlsplit(path).query)
        action = query["action"][0]
        self.requests.append(action)
        self.assertEqual(query["address"], [WALLET])
        self.assertEqual(query["page"], ["1"])
        self.assertEqual(query["offset"], ["1000"])
        self.assertLessEqual(len(self.requests), 3)
        rows = self.history.get(action, [])
        if isinstance(rows, Exception):
            raise rows
        if not rows:
            return {"status": "0", "message": "No transactions found", "result": []}
        return {"status": "1", "result": rows}

    def test_direct_match_skips_indexer_and_key(self):
        self.labels.return_value = [(LISTED, "eth", "binance", "exchange", "hot", None)]
        report = analyze_wallet(LISTED, "Ethereum")
        self.assertEqual(report.wallet_label, WalletLabel("binance", "exchange", "hot"))
        self.assertEqual(report.direct_sources, {"OFAC", "UK"})
        self.assertEqual(report.score, 100)
        self.assertEqual(check_wallet(LISTED, "Polygon"), 100)
        self.key.assert_not_called()
        self.assertEqual(self.requests, [])

    def test_direct_label_precedes_transfers_and_peer_labels_are_saved(self):
        def lookup(chain, addresses, *, include_shared_evm):
            self.assertEqual(chain, "eth")
            self.assertTrue(include_shared_evm)
            if addresses == {WALLET}:
                self.assertEqual(self.requests, [])
                return [(WALLET, chain, "binance", "exchange", "deposit", None)]
            self.assertEqual(addresses, {LISTED, PEER})
            return [(PEER, chain, "okx", "exchange", "unknown", None)]

        self.labels.side_effect = lookup
        self.history["txlist"] = [transfer(PEER, WALLET, 5)]
        self.history["tokentx"] = [transfer(
            WALLET, LISTED, 1, contractAddress=TOKEN, tokenSymbol="USD", tokenDecimal="6"
        )]
        report = analyze_wallet(WALLET, "Ethereum")
        self.assertEqual(report.wallet_label, WalletLabel("binance", "exchange", "deposit"))
        self.assertEqual(report.exchanges, {WALLET: "binance", PEER: "okx"})
        self.assertEqual(report.score, 100)
        self.assertEqual(get_report(get_history()[0][0]), report)
        self.assertEqual(self.labels.call_count, 2)

    def test_known_wallet_does_not_change_risk(self):
        self.labels.return_value = [(WALLET, "eth", "binance", "exchange", "hot", None)]
        report = analyze_wallet(WALLET, "Ethereum")
        self.assertEqual(report.score, 0)
        self.assertTrue(report.history_checked)
        self.assertEqual(len(self.requests), 3)

    def test_direct_counterparty_risk_survives_partial_history(self):
        self.labels.side_effect = [[], [(PEER, "eth", "example", "darknet_market", "unknown", 100)]]
        self.history["txlist"] = [transfer(PEER, WALLET, 5)]
        self.history["tokentx"] = [transfer(
            WALLET, PEER, 1, contractAddress=TOKEN, tokenSymbol="USD", tokenDecimal="6"
        )]
        self.history["txlistinternal"] = IndexerError("Timeout")
        notifications = []
        report = analyze_wallet(WALLET, "Ethereum", lambda: notifications.append(True))
        self.assertEqual(notifications, [True])
        self.assertTrue(report.limitations)
        self.assertTrue(report.category_matches[PEER].incoming)
        self.assertTrue(report.category_matches[PEER].outgoing)
        self.assertFalse(report.matches)
        self.assertIsNone(report.category_risk_score)
        self.assertEqual(report.score, 100)
        entry = get_history()[0][0]
        self.assertEqual(entry.status, "first_hop")
        self.assertEqual(get_report(entry), report)

    def test_incoming_category_score_is_inherited_without_a_false_100_notification(self):
        self.labels.side_effect = [[], [(PEER, "eth", "example", "exchange", "hot", 75)]]
        self.history["txlist"] = [transfer(PEER, WALLET, 5)]
        report = analyze_wallet(WALLET, "Ethereum", self.fail)
        self.assertEqual(report.score, 75)
        self.assertEqual(report.first_hop_risk_score, 75)
        self.assertEqual(get_history()[0][0].status, "first_hop")

    def test_direct_tag_wins_over_smaller_peer_risk(self):
        self.labels.side_effect = [
            [(WALLET, "eth", "example", "exchange", "hot", 25, {"high_risk": 75, "no_kyc": 65})],
            [(PEER, "eth", "other", "exchange", "hot", 65)],
        ]
        self.history["txlist"] = [transfer(WALLET, PEER, 5)]
        report = analyze_wallet(WALLET, "Ethereum")
        self.assertEqual((report.direct_risk_score, report.first_hop_risk_score), (75, 65))
        self.assertEqual(report.score, 75)
        self.assertEqual(report.status, "tag")
        self.assertEqual(get_report(get_history()[0][0]), report)

    def test_peer_inherited_risk_does_not_spread_to_a_second_hop(self):
        self.history["txlist"] = [transfer(LISTED, WALLET, 5)]
        self.assertEqual(analyze_wallet(WALLET, "Ethereum").score, 100)
        with patch("src.services.first_hop.load_history", return_value=[
            ([Transfer(WALLET, True, 5, "ETH", 18)], ""),
        ]) as history:
            report = analyze_wallet(PEER, "Ethereum")
        self.assertEqual(report.score, 0)
        history.assert_called_once()

    def test_known_wallet_without_indexer_keeps_label_and_reports_incomplete(self):
        self.key.side_effect = RuntimeError("test-secret")
        self.labels.return_value = [(WALLET, "eth", "binance", "exchange", "deposit", None)]
        report = analyze_wallet(WALLET, "Ethereum")
        self.assertIsNone(report.score)
        self.assertEqual(report.wallet_label.role, "deposit")
        self.assertNotIn(b"test-secret", self.history_path.read_bytes())

    def test_missing_labels_preserve_sanctions_check(self):
        self.labels.side_effect = LabelsUnavailableError("Wallet labels unavailable.")
        self.history["txlist"] = [transfer(LISTED, WALLET, 5)]
        report = analyze_wallet(WALLET, "Ethereum")
        self.assertEqual(report.labels_error, "Wallet labels unavailable.")
        self.assertEqual(report.score, 100)
        self.assertEqual(get_report(get_history()[0][0]), report)

    def test_incoming_hit_is_signaled_before_remaining_requests(self):
        self.history["txlist"] = [transfer(LISTED.upper(), WALLET, 1)]
        self.history["txlistinternal"] = [transfer(WALLET, LISTED, 7)]
        notifications = []
        report = analyze_wallet(WALLET, "Ethereum", lambda: notifications.append(len(self.requests)))
        self.assertEqual(notifications, [1])
        self.assertEqual(self.requests, ["txlist", "tokentx", "txlistinternal"])
        self.assertEqual(report.matches, {LISTED: {"OFAC", "UK"}})
        self.assertEqual(report.score, 100)

    def test_outgoing_token_hit_survives_partial_history(self):
        self.history["txlist"] = IndexerError("Timeout")
        self.history["tokentx"] = [transfer(
            WALLET, LISTED, 1, contractAddress=TOKEN, tokenSymbol="USD", tokenDecimal="6"
        )]
        report = analyze_wallet(WALLET, "Arbitrum One")
        self.assertEqual(report.score, 100)
        self.assertEqual(report.matches, {LISTED: {"OFAC"}})
        self.assertEqual(report.assets[TOKEN].outgoing, {LISTED: 1})
        self.assertTrue(report.limitations)

    def test_internal_transfer_is_screened(self):
        self.history["txlistinternal"] = [transfer(WALLET, LISTED, 1)]
        self.assertEqual(check_wallet(WALLET, "Ethereum"), 100)

    def test_aggregation_separates_assets_and_directions(self):
        value = 10**30 + 1
        self.history["txlist"] = [
            transfer(PEER, WALLET, value, hash="a"),
            transfer(PEER, WALLET, value, hash="a"),
            transfer(WALLET, PEER, 5),
            transfer(LISTED, WALLET, 1, isError="1"),
            transfer(LISTED, WALLET, 1, txreceipt_status="0"),
            transfer(WALLET, LISTED, 0),
            transfer(WALLET, WALLET, 3),
            transfer(LISTED, PEER, 2),
        ]
        self.history["txlistinternal"] = [transfer(PEER, WALLET, 4)]
        self.history["tokentx"] = [
            transfer(PEER, WALLET, 3, contractAddress=contract, tokenSymbol="USD", hash="b")
            for contract in (TOKEN, TOKEN, PEER)
        ]
        report = analyze_wallet(WALLET.upper(), "Polygon")
        self.assertEqual(report.score, 0)
        self.assertEqual(report.assets[""].symbol, "POL")
        self.assertEqual(report.assets[""].incoming, {PEER: value + 4})
        self.assertEqual(report.assets[""].outgoing, {PEER: 5})
        self.assertEqual(report.assets[TOKEN].incoming, {PEER: 6})
        self.assertEqual(report.assets[PEER].incoming, {PEER: 3})

    def test_truncated_history_is_not_scored_as_clean(self):
        self.history["tokentx"] = [transfer(WALLET, PEER, 1, contractAddress=TOKEN)] * 1000
        result = analyze_wallet(WALLET, "Ethereum")
        self.assertIsNone(result.score)
        self.assertTrue(result.limitations)
        self.assertEqual(len(self.requests), 3)

    def test_failed_or_malformed_history_blocks_numeric_score(self):
        self.history["txlist"] = IndexerError("Timeout")
        self.history["txlistinternal"] = [{"value": "invalid"}]
        with self.assertRaisesRegex(RuntimeError, "Incomplete history"):
            check_wallet(WALLET, "Ethereum")

    def test_repeated_provider_error_is_reported_once(self):
        self.history = {
            action: IndexerError("Quota exceeded")
            for action in ("txlist", "tokentx", "txlistinternal")
        }
        report = analyze_wallet(WALLET, "Ethereum")
        self.assertIsNone(report.score)
        self.assertEqual(len(report.limitations), 1)
        self.assertIn("Quota exceeded", report.limitations[0])

    def test_empty_history(self):
        self.assertEqual(check_wallet(WALLET, "Ethereum"), 0)
        self.assertEqual(len(self.requests), 3)

    def test_invalid_address_never_leaves_device(self):
        with self.assertRaises(ValueError):
            analyze_wallet("bad address", "Ethereum")
        self.key.assert_not_called()
        self.assertEqual(get_history(), ([], 0))

    def test_repeat_checks_are_saved_once_per_call_newest_first(self):
        for _ in range(PAGE_SIZE + 1):
            check_wallet(LISTED, "Ethereum")
        entries, total = get_history()
        self.assertEqual(total, PAGE_SIZE + 1)
        self.assertEqual(len(entries), PAGE_SIZE)
        self.assertEqual(entries[0].id, total)
        self.assertEqual(entries[0].score, 100)
        self.assertEqual(entries[0].status, "direct")
        self.assertEqual(get_history(1)[0][0].id, 1)
        self.assertEqual(get_report(entries[0]).direct_sources, {"OFAC", "UK"})

    def test_stored_report_keeps_flows_and_warnings_without_a_new_request(self):
        self.history["txlist"] = [transfer(LISTED, WALLET, 10**31 + 1)]
        self.history["tokentx"] = [transfer(
            WALLET, PEER, 42, contractAddress=TOKEN, tokenSymbol="USD", tokenDecimal="6"
        )]
        self.history["txlistinternal"] = IndexerError("Timeout")
        original = analyze_wallet(WALLET, "Ethereum")
        entries, total = get_history()
        self.assertEqual(total, 1)
        self.assertEqual(entries[0].status, "first_hop")
        self.assertEqual(get_report(entries[0]), original)
        self.assertEqual(get_history()[1], 1)
        self.assertEqual(len(self.requests), 3)

    def test_failed_checks_have_no_score_or_sensitive_error_details(self):
        self.key.side_effect = RuntimeError("test-secret")
        with self.assertRaises(RuntimeError):
            analyze_wallet(WALLET, "Ethereum")
        entries, total = get_history()
        self.assertEqual(total, 1)
        self.assertEqual(entries[0].status, "failed")
        self.assertIsNone(entries[0].score)
        self.assertNotIn(b"test-secret", self.history_path.read_bytes())

    def test_storage_error_preserves_result_and_warns_user(self):
        self.history_path.mkdir()
        result = analyze_wallet(LISTED, "Ethereum")
        self.assertEqual(result.score, 100)
        self.assertIn("not saved", result.save_error)
