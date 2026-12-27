import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from src.blockchain.bitcoin import indexers
from src.core.wallet import normalize_wallet
from src.desktop.pages.aml_check import AmlCheckPage
from src.desktop.pages.bitcoin_transactions import BitcoinTransactions
from src.desktop.pages.fund_flows import graph_flows
from src.desktop.pages.graph_intelligence import GraphIntelligencePage
from src.services.aml_check import analyze_wallet
from src.services.first_hop import explore_wallet
from src.services.history import get_history, get_report

WALLET = "1BitcoinEaterAddressDontSendf59kuE"
PEER = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
OTHER = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"
LISTED = "bc1q" + "a" * 38


def blockstream_tx(number, inputs, outputs):
    return {
        "txid": f"{number:064x}",
        "status": {"confirmed": True},
        "vin": [
            {"prevout": {"scriptpubkey_address": address, "value": amount}}
            for address, amount in inputs
        ],
        "vout": [
            {"scriptpubkey_address": address, "value": amount}
            for address, amount in outputs
        ],
    }


def transaction(number, inputs, outputs):
    return {
        "hash": f"{number:064x}",
        "block_height": 1000,
        "vin_sz": len(inputs),
        "vout_sz": len(outputs),
        "fee": sum(value for _, value in inputs) - sum(value for _, value in outputs),
        "inputs": [{"prev_out": {"addr": addr, "value": value}} for addr, value in inputs],
        "out": [{"addr": addr, "value": value} for addr, value in outputs],
    }


def page(rows, total=None, address=WALLET):
    return json.dumps({
        "address": address, "n_tx": len(rows) if total is None else total, "txs": rows,
    })


class BitcoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("src.database.history.DATABASE_PATH", folder / "history.db"))
        for service in ("aml_check", "first_hop"):
            self.enterContext(patch(
                f"src.services.{service}.load_sanctions", return_value={LISTED: {"OFAC"}},
            ))
        self.labels = self.enterContext(patch("src.services.labels.load_labels", return_value=[]))
        self.indexer = self.enterContext(patch("src.services.first_hop.get_indexer"))
        self.http = self.enterContext(patch.object(indexers, "HTTPSConnection"))
        self.connection = self.http.return_value
        self.response = self.connection.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.read.return_value = page([])

    def test_direct_match_is_local_and_address_case_is_preserved(self):
        report = analyze_wallet(LISTED.upper(), "Bitcoin")
        self.assertEqual(report.score, 100)
        self.assertEqual(report.address, LISTED)
        self.assertEqual(normalize_wallet(WALLET, "Bitcoin")[0], WALLET)
        for address in ("tb1q" + "a" * 38, "bc1qA" + "a" * 37, "bc1q" + "a" * 90):
            with self.assertRaises(ValueError):
                analyze_wallet(address, "Bitcoin")
        self.http.assert_not_called()
        self.indexer.assert_not_called()

    def test_single_address_inputs_exact_values_and_change(self):
        self.response.read.return_value = page([
            transaction(1, [(PEER, 200), (PEER, 120)], [(WALLET, 40), (WALLET, 60), (PEER, 215)]),
            transaction(2, [(WALLET, 100)], [(WALLET, 10), (LISTED, 70), (OTHER, 15), (None, 0)]),
            transaction(3, [(WALLET, 10)], [(WALLET, 9)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.http.assert_called_once_with("blockchain.info", timeout=15)
        self.connection.request.assert_called_once_with("GET", f"/rawaddr/{WALLET}?limit=500&offset=0")
        self.indexer.assert_not_called()
        asset = report.assets[""]
        self.assertEqual((asset.symbol, asset.decimals), ("BTC", 8))
        self.assertEqual(asset.incoming, {PEER: 100})
        self.assertEqual(asset.outgoing, {LISTED: 70, OTHER: 15})
        self.assertEqual(report.matches, {LISTED: {"OFAC"}})
        self.assertEqual(report.score, 100)
        self.assertFalse(report.limitations)
        self.assertEqual(get_report(get_history()[0][0]), report)

    def test_high_risk_sender_or_recipient_is_enough(self):
        self.labels.return_value = [(PEER, "btc", "example", "darknet_market", "unknown", 100)]
        for incoming in (True, False):
            sender, recipient = (PEER, WALLET) if incoming else (WALLET, PEER)
            self.response.read.return_value = page([transaction(1, [(sender, 100)], [(recipient, 90)])])
            report = analyze_wallet(WALLET, "Bitcoin")
            self.assertEqual(report.score, 100)
            self.assertFalse(report.matches)
            self.assertEqual(report.category_matches[PEER].incoming, incoming)
            self.assertEqual(report.category_matches[PEER].outgoing, not incoming)
            self.assertEqual(get_report(get_history()[0][0]), report)

    def test_shared_payment_requires_a_contribution_but_does_not_assign_the_whole_amount(self):
        self.labels.return_value = [(PEER, "btc", "example", "darknet_market", "unknown", 100)]
        self.response.read.return_value = page([
            transaction(1, [(WALLET, 40), (OTHER, 60)], [(PEER, 95)]),
            transaction(2, [(PEER, 40), (OTHER, 60)], [(WALLET, 61), (OTHER, 30)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.score, 100)
        self.assertTrue(report.category_matches[PEER].incoming)
        self.assertTrue(report.category_matches[PEER].outgoing)
        self.assertFalse(report.direct_sources or report.matches)
        asset = report.assets[""]
        self.assertFalse(asset.incoming or asset.outgoing)
        self.assertEqual(asset.linked_recipients[PEER], f"{1:064x}")
        self.assertEqual(asset.linked_senders[PEER], f"{2:064x}")
        entry = get_history()[0][0]
        self.assertEqual(get_report(entry), report)
        aml = AmlCheckPage()
        self.addCleanup(aml.close)
        aml.show_saved_report(entry, get_report(entry))
        self.assertEqual(aml.risk_card.source.text(), "First-hop risk")
        self.assertIn("Example", aml.message.text())
        for shares in aml.graph.flows:
            self.assertEqual(shares[0].address, PEER)
            self.assertEqual(shares[0].sources, "Example")
            self.assertEqual(shares[0].graph_label, "1 tx")
        aml.graph.canvas.grab()

    def test_shared_input_alone_is_not_a_counterparty(self):
        self.labels.return_value = [(PEER, "btc", "example", "darknet_market", "unknown", 100)]
        self.response.read.return_value = page([
            transaction(1, [(WALLET, 40), (PEER, 60)], [(OTHER, 95)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertFalse(report.category_matches)
        self.assertEqual(report.score, 0)

    def test_ambiguous_high_risk_payment_requires_review(self):
        self.labels.return_value = [(PEER, "btc", "example", "darknet_market", "unknown", 100)]
        self.response.read.return_value = page([
            transaction(1, [(WALLET, 40), (OTHER, 60)], [(PEER, 60), (OTHER, 35)]),
            transaction(2, [(PEER, 40), (OTHER, 60)], [(WALLET, 60)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIsNone(report.score)
        self.assertFalse(report.category_matches)
        self.assertIn("example", " ".join(report.limitations))

    def test_required_contribution_to_sanctioned_output_is_a_match(self):
        self.response.read.return_value = page([
            transaction(1, [(WALLET, 40), (OTHER, 60)], [(LISTED, 95)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.matches, {LISTED: {"OFAC"}})
        self.assertEqual(report.score, 100)
        self.assertFalse(report.category_matches)

    def test_direct_tag_score_survives_history_and_ambiguous_link_does_not_override_it(self):
        self.labels.return_value = [
            (PEER, "btc", "example", "exchange", "hot", None, {"high_risk": 75}),
            (OTHER, "btc", "other", "service", "unknown", None, {"scam": 95}),
        ]
        self.response.read.return_value = page([
            transaction(1, [(WALLET, 40), (OTHER, 60)], [(PEER, 95)]),
            transaction(2, [(OTHER, 40), (PEER, 60)], [(WALLET, 30), (PEER, 65)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.score, 75)
        self.assertEqual(set(report.tag_matches), {PEER})
        self.assertFalse(report.tag_matches[PEER].incoming)
        self.assertIn("other", " ".join(report.limitations))
        entry = get_history()[0][0]
        self.assertEqual(get_report(entry), report)
        aml = AmlCheckPage()
        self.addCleanup(aml.close)
        aml.show_saved_report(entry, get_report(entry))
        self.assertEqual(aml.risk_card.gauge.number.text(), "75")
        self.assertIn("Outgoing · Risk 75", aml.message.text())
        self.assertIn("high risk", aml.message.text())
        self.assertNotIn("Risk 100", aml.message.text())

    def test_multiple_senders_do_not_create_false_payments_or_scores(self):
        self.response.read.return_value = page([
            transaction(1, [(LISTED, 40), (OTHER, 60)], [(WALLET, 30), (PEER, 65)]),
            transaction(2, [(WALLET, 30), (OTHER, 60)], [(LISTED, 15), (PEER, 70)]),
            transaction(3, [(PEER, 100)], [(LISTED, 35), (WALLET, 60)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIsNone(report.score)
        self.assertFalse(report.matches)
        self.assertEqual(report.assets[""].incoming, {PEER: 60})
        self.assertFalse(report.assets[""].outgoing)
        for shares in graph_flows(report.assets[""], report):
            self.assertEqual(shares[0].address, LISTED)
            self.assertEqual(shares[0].sources, "OFAC")
            self.assertEqual(shares[0].graph_label, "1 tx")
        self.assertIn(LISTED, " ".join(report.limitations))
        self.assertIn("OFAC", " ".join(report.limitations))
        self.assertEqual(get_history()[0][0].status, "incomplete")

    def test_shared_spends_show_candidate_outputs_without_claiming_their_values(self):
        self.response.read.return_value = page([
            transaction(1, [(WALLET, 40), (WALLET, 10), (PEER, 200)], [(OTHER, 240)]),
            transaction(2, [(WALLET, 90), (PEER, 100)], [(WALLET, 20), (OTHER, 160)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.score, 0)
        self.assertEqual(get_report(get_history()[0][0]), report)
        btc = report.assets[""]
        self.assertEqual(btc.unassigned_outgoing, 120)
        self.assertFalse(btc.outgoing)
        self.assertEqual(btc.possible_recipients, {OTHER: 2})
        aml = AmlCheckPage()
        graph = GraphIntelligencePage()
        self.addCleanup(aml.close)
        self.addCleanup(graph.close)
        aml.network_picker.setCurrentText("Bitcoin")
        aml.show_result(report)
        aml.flows.direction.setCurrentIndex(1)
        self.assertEqual(aml.flows.donut.total, "0.0000012")
        self.assertEqual(aml.flows.rows[0][1].text(), "Unassigned")
        self.assertEqual(aml.graph.flows[1][0].graph_label, "2 tx")
        graph.network_picker.setCurrentText("Bitcoin")
        graph.show_graph(report)
        self.assertEqual(graph.canvas.sides[1][0].address, OTHER)
        self.assertIn("Output addresses", graph.graph.controls[1][0].text())
        graph.canvas.grab()

    def test_shared_receipts_use_the_wallet_output_once(self):
        self.response.read.return_value = page([
            transaction(1, [(PEER, 600), (OTHER, 400)], [(WALLET, 70), (OTHER, 920)]),
            transaction(2, [(PEER, 50)], [(WALLET, 30)]),
        ])
        report = explore_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.score, 0)
        btc = report.assets[""]
        self.assertEqual(btc.incoming, {PEER: 30})
        self.assertEqual(btc.possible_senders, {PEER: 1, OTHER: 1})
        self.assertEqual(btc.unassigned_incoming, 70)
        graph = GraphIntelligencePage()
        self.addCleanup(graph.close)
        graph.network_picker.setCurrentText("Bitcoin")
        graph.show_graph(report)
        self.assertEqual([s.graph_label for s in graph.canvas.sides[0]], ["30.00%", "1 tx"])

    def test_shared_transaction_drill_down_from_saved_graph(self):
        self.response.read.return_value = page([
            transaction(1, [(PEER, 60), (OTHER, 50)], [(WALLET, 40), (LISTED, 65)]),
            transaction(2, [(WALLET, 40), (OTHER, 60)], [(PEER, 95)]),
            transaction(3, [(OTHER, 75)], [(WALLET, 70)]),
        ])
        with patch("src.services.labels.load_labels", return_value=[
            (PEER, "btc", "bitfinex", "exchange", "hot", None),
        ]):
            report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.score, 0)
        self.assertFalse(report.matches)
        entry = get_history()[0][0]
        saved = get_report(entry)
        self.assertEqual(saved, report)
        aml = AmlCheckPage()
        self.addCleanup(aml.close)
        aml.resize(960, 820)
        aml.show()
        aml.show_saved_report(entry, saved)
        self.app.processEvents()
        graph = aml.graph
        self.assertIn("1 with amounts", graph.legend.text())
        graph.filter.setCurrentIndex(1)
        self.assertEqual([s.address for s in graph.flows[0]], [OTHER])
        graph.filter.setCurrentIndex(2)
        self.assertEqual([s.address for s in graph.flows[0]], [PEER])
        rect = graph.canvas.targets[PEER, 0]
        point = rect.center().toPoint()
        point.setX(round(rect.right() - 30))
        QTest.mouseClick(graph.canvas, Qt.LeftButton, pos=point)
        dialog = self.app.activeModalWidget()
        self.assertIsInstance(dialog, BitcoinTransactions)
        self.assertEqual(dialog.picker.count(), 1)
        self.assertEqual(dialog.txid.text(), f"{1:064x}")
        inputs, outputs = [table for _, _, table in dialog.tables]
        self.assertEqual(inputs.topLevelItem(0).text(1), "Bitfinex")
        self.assertEqual(outputs.topLevelItem(0).data(0, Qt.UserRole), WALLET)
        self.assertEqual(outputs.topLevelItem(1).text(2), "OFAC")
        dialog.close()
        aml.flows.direction.setCurrentIndex(1)
        aml.flows.details.click()
        dialog = self.app.activeModalWidget()
        self.assertEqual(dialog.txid.text(), f"{2:064x}")
        dialog.close()
        graph.details.click()
        dialog = self.app.activeModalWidget()
        self.assertEqual(dialog.picker.count(), 2)
        dialog.close()
        self.assertEqual(self.http.call_count, 1)

    def test_old_report_offers_a_new_check_to_open_transaction_details(self):
        self.response.read.return_value = page([
            transaction(1, [(PEER, 60), (OTHER, 50)], [(WALLET, 90)]),
        ])
        analyze_wallet(WALLET, "Bitcoin")
        entry = get_history()[0][0]
        with patch("src.services.history.read_report", return_value=json.dumps({
            "direct_sources": [], "history_checked": True, "matches": {}, "limitations": [],
            "assets": [{"symbol": "BTC", "contract": "", "decimals": 8,
                        "possible_senders": {PEER: 1, OTHER: 1}, "unassigned_incoming": 90}],
        })):
            report = get_report(entry)
        aml = AmlCheckPage()
        self.addCleanup(aml.close)
        aml.resize(960, 820)
        aml.show()
        aml.show_saved_report(entry, report)
        self.app.processEvents()
        self.assertIn("Run a new check", aml.graph.legend.text())
        self.assertTrue(aml.graph.details.isHidden())
        self.assertTrue(aml.flows.details.isHidden())
        canvas = aml.graph.canvas
        rect = canvas.targets[PEER, 0]
        point = rect.center().toPoint()
        point.setX(round(rect.right() - 30))
        QTest.mouseClick(canvas, Qt.LeftButton, pos=point)
        prompt = self.app.activeModalWidget()
        self.assertIsInstance(prompt, QMessageBox)
        self.assertEqual(self.http.call_count, 1)
        retry = next(b for b in prompt.buttons() if b.text() == "Run a new check")
        QTest.mouseClick(retry, Qt.LeftButton)
        self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
        self.app.processEvents()
        dialog = self.app.activeModalWidget()
        self.assertIsInstance(dialog, BitcoinTransactions)
        self.assertEqual(dialog.peer, PEER)
        self.assertEqual(dialog.txid.text(), f"{1:064x}")
        self.assertEqual(get_history()[1], 2)
        self.assertEqual(self.http.call_count, 2)
        dialog.close()

    def test_graph_tx_click_uses_zoom_and_expanded_wallet(self):
        self.response.read.return_value = page([
            transaction(1, [(PEER, 60), (OTHER, 50)], [(WALLET, 90)]),
        ])
        graph = GraphIntelligencePage()
        self.addCleanup(graph.close)
        graph.resize(1100, 850)
        graph.show()
        graph.network_picker.setCurrentText("Bitcoin")
        graph.show_graph(explore_wallet(WALLET, "Bitcoin"))
        self.app.processEvents()
        canvas = graph.canvas
        canvas.zoom(1.15)
        rect = canvas.targets[PEER, 0]
        point = rect.center()
        point.setX(rect.right() - 30)
        QTest.mouseClick(canvas, Qt.LeftButton, pos=canvas.transform.map(point).toPoint())
        dialog = self.app.activeModalWidget()
        self.assertIsInstance(dialog, BitcoinTransactions)
        self.assertEqual(dialog.peer, PEER)
        self.assertEqual(dialog.report.address, WALLET)
        self.assertFalse(canvas.copy_timer.isActive())
        dialog.close()

        self.response.read.return_value = page([
            transaction(2, [(LISTED, 10), (OTHER, 45)], [(PEER, 50)]),
            transaction(3, [(PEER, 50), (OTHER, 35)], [(LISTED, 80)]),
        ], address=PEER)
        graph.reports[PEER] = explore_wallet(PEER, "Bitcoin")
        graph.expand_wallet((PEER, 0))
        canvas.fit()
        rect = canvas.targets[LISTED, 0]
        for offset, tx in [(-7, 2), (7, 3)]:
            point = rect.center()
            point.setX(rect.right() - 20)
            point.setY(point.y() + offset)
            QTest.mouseClick(canvas, Qt.LeftButton, pos=canvas.transform.map(point).toPoint())
            dialog = self.app.activeModalWidget()
            self.assertIsInstance(dialog, BitcoinTransactions)
            self.assertEqual(dialog.report.address, PEER)
            self.assertEqual(dialog.peer, LISTED)
            self.assertEqual(dialog.txid.text(), f"{tx:064x}")
            self.assertFalse(canvas.copy_timer.isActive())
            dialog.close()
        self.assertEqual(self.http.call_count, 2)

    def test_missing_peer_in_shared_transaction_still_limits_screening(self):
        self.response.read.return_value = page([
            transaction(1, [(WALLET, 60), (PEER, 100)], [(None, 150)]),
        ])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIsNone(report.score)
        self.assertEqual(report.assets[""].unassigned_outgoing, 60)
        self.assertIn("Unidentified", report.limitations[0])

    def test_coinbase_and_unidentified_output(self):
        reward = blockstream_tx(1, [], [(WALLET, 50)])
        reward["vin"] = [{"is_coinbase": True, "prevout": None}]
        self.response.read.side_effect = [TimeoutError(), json.dumps([
            reward, blockstream_tx(2, [(WALLET, 50)], [(OTHER, 25), (None, 20)]),
        ])]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIn("Mining rewards", report.history_note)
        self.assertIsNone(report.score)
        self.assertEqual(report.assets[""].outgoing, {OTHER: 25})
        self.assertFalse(report.assets[""].incoming)

    def test_primary_mining_reward_has_no_sender(self):
        reward = transaction(1, [(None, 0)], [(WALLET, 50)])
        reward["inputs"][0]["prev_out"].update(n=4294967295, tx_index=0)
        reward["fee"] = 0
        reward["block_height"] = 0
        self.response.read.return_value = page([reward])
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIn("Mining rewards", report.history_note)
        self.assertFalse(report.assets)
        self.assertEqual(report.score, 0)

    def test_three_full_pages_use_distinct_offsets_and_known_total(self):
        rows = [transaction(i, [(PEER, 40)], [(WALLET, 30)]) for i in range(1500)]
        for total in (1500, 1501):
            with self.subTest(total=total):
                self.connection.request.reset_mock()
                self.response.read.side_effect = [
                    page(rows[i:i + 500], total) for i in (0, 500, 1000)
                ]
                report = analyze_wallet(WALLET, "Bitcoin")
                self.assertEqual(report.assets[""].incoming[PEER], 1500 * 30)
                self.assertEqual(report.score, 0 if total == 1500 else None)
                self.assertEqual(report.history_provider, "Blockchain.info")
                self.assertIn("1500 confirmed", report.history_note)
                paths = [call.args[1] for call in self.connection.request.call_args_list]
                base = f"/rawaddr/{WALLET}?limit=500&offset="
                self.assertEqual(paths, [base + str(i) for i in (0, 500, 1000)])

    def test_short_pages_skip_pending_and_never_count_duplicates_twice(self):
        rows = [transaction(i, [(PEER, 40)], [(WALLET, 30)]) for i in range(3)]
        rows[0]["block_height"] = None
        self.response.read.side_effect = [page(rows[:2], 4), page(rows[1:], 4)]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIsNone(report.score)
        self.assertEqual(report.assets[""].incoming, {PEER: 60})
        self.assertIn("repeated", report.limitations[0])
        self.assertTrue(self.connection.request.call_args.args[1].endswith("offset=2"))

    def test_fallback_shares_request_budget_and_uses_blockstream_cursor(self):
        rows = [blockstream_tx(i, [(PEER, 40)], [(WALLET, 30)]) for i in range(50)]
        self.response.read.side_effect = [TimeoutError(), json.dumps(rows[:25]), json.dumps(rows[25:])]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.history_provider, "Blockstream Esplora")
        self.assertEqual(report.assets[""].incoming[PEER], 50 * 30)
        self.assertIsNone(report.score)
        self.assertIn("three-request", report.limitations[0])
        self.assertEqual(self.http.call_count, 3)
        paths = [call.args[1] for call in self.connection.request.call_args_list]
        base = f"/api/address/{WALLET}/txs/chain"
        self.assertEqual(paths[1:], [base, base + "/" + rows[24]["txid"]])

    def test_fallback_resumes_after_last_confirmed_transaction(self):
        first = transaction(1, [(PEER, 40)], [(WALLET, 30)])
        last = blockstream_tx(2, [(OTHER, 50)], [(WALLET, 42)])
        self.response.read.side_effect = [page([first], 2), TimeoutError(), json.dumps([last])]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.history_provider, "Blockchain.info + Blockstream Esplora")
        self.assertEqual(report.assets[""].incoming, {PEER: 30, OTHER: 42})
        self.assertEqual(report.score, 0)
        self.assertEqual(self.http.call_count, 3)
        self.assertTrue(self.connection.request.call_args.args[1].endswith("/" + first["hash"]))
        self.assertEqual(get_report(get_history()[0][0]), report)

    def test_overlapping_providers_do_not_double_count_or_hide_gaps(self):
        first = transaction(1, [(PEER, 40)], [(WALLET, 30)])
        backup = [blockstream_tx(i, [(PEER, 40)], [(WALLET, 30)]) for i in (1, 2)]
        self.response.read.side_effect = [page([first], 3), TimeoutError(), json.dumps(backup)]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIsNone(report.score)
        self.assertEqual(report.assets[""].incoming, {PEER: 60})
        self.assertIn("repeated", report.limitations[0])
        self.assertIn("recover", report.limitations[1])

    def test_last_request_failure_never_starts_a_fourth_request(self):
        rows = [transaction(i, [(PEER, 40)], [(WALLET, 30)]) for i in (1, 2)]
        self.response.read.side_effect = [page(rows[:1], 3), page(rows[1:], 3), TimeoutError()]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(self.http.call_count, 3)
        self.assertIsNone(report.score)
        self.assertEqual(report.assets[""].incoming, {PEER: 60})

    def test_history_change_during_pagination_is_reported(self):
        rows = [transaction(i, [(PEER, 40)], [(WALLET, 30)]) for i in (1, 2, 3)]
        self.response.read.side_effect = [page(rows[:1], 2), page(rows[1:], 3)]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertIsNone(report.score)
        self.assertIn("changed", report.limitations[0])

    def test_hit_signaled_once_and_preserved_on_second_page_error(self):
        rows = [transaction(i, [(LISTED, 40)], [(WALLET, 30)]) for i in range(25)]
        self.response.read.side_effect = [page(rows, 26), TimeoutError(), TimeoutError()]
        hits = []
        report = analyze_wallet(WALLET, "Bitcoin", lambda: hits.append(self.http.call_count))
        self.assertEqual(hits, [1])
        self.assertEqual(self.http.call_count, 3)
        self.assertEqual(report.score, 100)
        self.assertTrue(report.limitations)

    def test_inconsistent_primary_data_triggers_fallback(self):
        row = transaction(1, [(PEER, 40)], [(WALLET, 30)])
        valid = blockstream_tx(1, [(PEER, 40)], [(WALLET, 30)])
        for body in [
            page([row], address=OTHER), page([], 1), page([dict(row, fee=1)]),
            page([dict(row, vin_sz=2)]), page([dict(row, vout_sz=2)]), "{}",
        ]:
            with self.subTest(body=body):
                self.response.read.side_effect = [body, json.dumps([valid])]
                report = analyze_wallet(WALLET, "Bitcoin")
                self.assertEqual(report.history_provider, "Blockstream Esplora")
                self.assertEqual(report.assets[""].incoming, {PEER: 30})
                self.assertEqual(report.score, 0)

    def test_empty_primary_page_preserves_known_total_for_fallback(self):
        tx = blockstream_tx(1, [(PEER, 40)], [(WALLET, 30)])
        self.response.read.side_effect = [page([], 10), json.dumps([tx])]
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(report.assets[""].incoming, {PEER: 30})
        self.assertIsNone(report.score)
        self.assertIn("recover", report.limitations[0])

    def test_failed_or_invalid_page_never_reports_zero_risk(self):
        invalid = blockstream_tx(1, [(PEER, 20)], [(WALLET, 30)])
        unconfirmed = blockstream_tx(2, [(PEER, 40)], [(WALLET, 30)])
        unconfirmed["status"]["confirmed"] = False
        for status, data in [
            (429, ""), (400, ""), (502, ""), (200, "{}"), (200, "bad"),
            (200, json.dumps([None, invalid, unconfirmed])),
        ]:
            with self.subTest(status=status, data=data):
                self.response.status = status
                self.response.read.return_value = data
                report = analyze_wallet(WALLET, "Bitcoin")
                self.assertIsNone(report.score)
                self.assertFalse(report.assets)
                self.assertTrue(report.limitations)

    def test_empty_confirmed_history(self):
        report = analyze_wallet(WALLET, "Bitcoin")
        self.assertEqual(report.score, 0)
        self.assertFalse(report.assets)
        self.assertIn("0 confirmed", report.history_note)

    def test_saved_wallet_and_graph_expansion(self):
        self.response.read.return_value = page([
            transaction(1, [(PEER, 120)], [(WALLET, 100)]),
        ])
        with patch("src.services.labels.load_labels", return_value=[
            (PEER, "btc", "binance", "exchange", "hot", None),
        ]):
            analyze_wallet(WALLET, "Bitcoin")
            root = explore_wallet(WALLET, "Bitcoin")
        self.assertEqual(root.exchanges, {PEER: "binance"})
        entry = get_history()[0][0]
        aml = AmlCheckPage()
        graph = GraphIntelligencePage()
        self.addCleanup(aml.close)
        self.addCleanup(graph.close)
        aml.show_saved_report(entry, get_report(entry))
        self.assertEqual(aml.network_picker.currentText(), "Bitcoin")
        self.assertEqual(aml.flows.donut.unit, "BTC")
        self.assertIn("Blockchain.info", aml.message.text())
        graph.network_picker.setCurrentText("Bitcoin")
        graph.show_graph(root)
        self.assertEqual(graph.picker.currentText(), "BTC")
        self.assertEqual(graph.canvas.sides[0][0].address, PEER)
        self.response.read.return_value = page([
            transaction(2, [(OTHER, 125)], [(PEER, 120)]),
        ], address=PEER)
        graph.reports[PEER] = explore_wallet(PEER, "Bitcoin")
        graph.expand_wallet((PEER, 0))
        self.assertIn(OTHER, {key[0] for key in graph.canvas.peers})
