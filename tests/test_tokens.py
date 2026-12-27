import json
import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

from PySide6.QtWidgets import QApplication

from src.blockchain.evm import NETWORKS
from src.core.first_hop import AssetFlow, WalletLabel, WalletReport
from src.database import tokens
from src.desktop.pages.aml_check import AmlCheckPage
from src.desktop.pages.graph_intelligence import GraphIntelligencePage
from src.services.history import get_history, get_report, save_check
from src.services.tokens import CHECK_INTERVAL, LIST_URL, get_flow_assets, update_tokens

CONTRACT = "0x" + "ab" * 20
OTHER = "0x" + "cd" * 20
WALLET = "0x" + "12" * 20
PEER = "0x" + "34" * 20


class TokenListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tokens, "DATABASE_PATH", folder / "tokens.db"))
        self.enterContext(patch("src.database.history.DATABASE_PATH", folder / "history.db"))
        self.clock = self.enterContext(patch("src.services.tokens.time.time", return_value=100))
        self.document = {
            "name": "Uniswap Labs Default",
            "version": {"major": 1, "minor": 0, "patch": 0},
            "tokens": [
                {"chainId": n.chain_id, "address": f"0x{n.chain_id:040x}", "symbol": "TEST"}
                for n in NETWORKS
            ],
        }
        self.document["tokens"].append({
            "chainId": 1, "address": "0x" + "Ab" * 20, "symbol": "USDT",
        })
        self.enterContext(patch("src.services.tokens.urlopen", self.response))

    def response(self, url, timeout):
        self.assertEqual(url, LIST_URL)
        stream = BytesIO(json.dumps(self.document).encode())
        stream.geturl = lambda: url
        return stream

    def test_refresh_replaces_contracts_only_after_expiry(self):
        update_tokens(self.assertTrue)
        self.document["version"]["minor"] += 1
        self.document["tokens"][-1]["address"] = OTHER
        self.clock.return_value += CHECK_INTERVAL - 1
        update_tokens(self.fail)
        self.assertIn(CONTRACT, tokens.load_symbols(1))
        self.clock.return_value += 1
        update_tokens(self.assertTrue)
        self.assertNotIn(CONTRACT, tokens.load_symbols(1))
        self.assertEqual(tokens.load_symbols(1)[OTHER], "USDT")

    def test_interrupted_first_download_and_retry(self):
        update_tokens(self.assertTrue, cancelled=lambda: True)
        self.assertFalse(tokens.DATABASE_PATH.exists())
        with (
            patch("src.services.tokens.download_token_list", return_value=b'{"tokens":['),
            self.assertRaisesRegex(RuntimeError, "Invalid"),
        ):
            update_tokens(self.assertTrue)
        self.assertFalse(tokens.DATABASE_PATH.exists())
        update_tokens(self.assertTrue)
        self.assertEqual(tokens.load_symbols(1)[CONTRACT], "USDT")

    def test_unchanged_release_refreshes_check_time(self):
        update_tokens(self.assertTrue)
        self.clock.return_value += CHECK_INTERVAL
        self.document["tokens"].reverse()
        update_tokens(self.assertTrue)
        self.assertEqual(tokens.last_check(), self.clock.return_value)
        update_tokens(self.fail)

    def test_invalid_updates_and_network_failure_preserve_cache(self):
        update_tokens(self.assertTrue)
        self.clock.return_value += CHECK_INTERVAL
        with (
            patch("src.services.tokens.urlopen", side_effect=URLError("offline")),
            self.assertRaisesRegex(RuntimeError, "connection"),
        ):
            update_tokens(self.assertTrue)
        rows = self.document["tokens"]
        for major, items in [
            (0, rows), (1, rows[:-1]), (2, rows[1:-1]),
            (2, [*rows, dict(rows[-1], address=CONTRACT)]),
            (2, [*rows[:-1], dict(rows[-1], address="0x1")]),
        ]:
            with self.subTest(major=major, size=len(items)):
                self.document["version"]["major"] = major
                self.document["tokens"] = items
                with self.assertRaisesRegex(RuntimeError, "Invalid"):
                    update_tokens(self.assertTrue)
                self.assertEqual(tokens.last_check(), 100)
                self.assertEqual(tokens.load_symbols(1)[CONTRACT], "USDT")

    def test_filter_uses_network_and_contract_and_keeps_sanctions_visible(self):
        update_tokens(self.assertTrue)
        flagged = "0x" + "ff" * 20
        report = WalletReport(WALLET, matches={PEER: {"OFAC"}}, assets={
            "": AssetFlow("ETH", 18, ""),
            CONTRACT: AssetFlow("Wrong", 6, CONTRACT),
            OTHER: AssetFlow("USDT", 6, OTHER),
            flagged: AssetFlow("USD", 6, flagged, outgoing={PEER: 22}),
        })
        assets = get_flow_assets(report, "Ethereum")
        self.assertEqual([a.contract for a in assets.visible], [flagged, "", CONTRACT])
        self.assertEqual(assets.visible[-1].symbol, "USDT")
        self.assertEqual([a.contract for a in assets.hidden], [OTHER])
        polygon = get_flow_assets(report, "Polygon")
        self.assertEqual([a.contract for a in polygon.visible], [flagged, ""])
        self.assertEqual(report.assets[CONTRACT].symbol, "Wrong")
        self.assertEqual(report.score, 100)

    def test_high_risk_category_stays_visible_on_an_unlisted_token(self):
        update_tokens(self.assertTrue)
        report = WalletReport(WALLET, history_checked=True, assets={
            "": AssetFlow("ETH", 18, ""),
            OTHER: AssetFlow("TOKEN", 6, OTHER, outgoing={PEER: 22}),
        })
        report.check_counterparty_labels({
            PEER: WalletLabel("example", "darknet_market", "unknown", 100),
        })
        aml = AmlCheckPage()
        self.addCleanup(aml.close)
        aml.show_result(report)
        self.assertEqual(aml.flows.picker.currentData(), OTHER)
        self.assertIn("Counterparty risk", aml.flows.picker.currentText())
        self.assertEqual(aml.graph.flows[1][0].sources, "Example")
        self.assertIn("1 counterparty", aml.message.text())

    def test_saved_report_and_graph_reveal_all_transfers_on_demand(self):
        update_tokens(self.assertTrue)
        report = WalletReport(WALLET, history_checked=True, assets={
            CONTRACT: AssetFlow("USDT", 6, CONTRACT, {PEER: 11}),
            OTHER: AssetFlow("USDT", 6, OTHER, outgoing={PEER: 22}),
        })
        save_check(WALLET, "Ethereum", report)
        entry = get_history()[0][0]
        aml = AmlCheckPage()
        graph = GraphIntelligencePage()
        self.addCleanup(aml.close)
        self.addCleanup(graph.close)
        aml.show_saved_report(entry, get_report(entry))
        graph.show_graph(report)
        for picker in (aml.flows.picker, graph.picker):
            self.assertEqual(picker.count(), 1)
            self.assertEqual(picker.currentData(), CONTRACT)
            picker.show_unlisted.click()
            self.assertEqual(picker.count(), 2)
            picker.setCurrentIndex(1)
            self.assertIn("Unlisted", picker.currentText())
            self.assertEqual(picker.selected_flows()[2][0].amount, 22)
            picker.show_unlisted.click()
            self.assertEqual(picker.currentData(), CONTRACT)
        self.assertEqual(get_report(entry).assets, report.assets)

    def test_only_unknown_tokens_without_cache(self):
        report = WalletReport(WALLET, history_checked=True, assets={
            OTHER: AssetFlow("USDT", 6, OTHER, {PEER: 10}),
        })
        aml = AmlCheckPage()
        graph = GraphIntelligencePage()
        self.addCleanup(aml.close)
        self.addCleanup(graph.close)
        aml.show_result(report)
        graph.show_graph(report)
        self.assertTrue(aml.graph.isHidden())
        for picker in (aml.flows.picker, graph.picker):
            self.assertIn("unavailable", picker.show_unlisted.text())
            self.assertEqual(picker.count(), 0)
            picker.show_unlisted.click()
            self.assertEqual(picker.currentData(), OTHER)
            picker.show_unlisted.click()
            self.assertEqual(picker.count(), 0)
        self.assertTrue(aml.graph.isHidden())
        self.assertEqual(graph.canvas.sides, [[], []])
