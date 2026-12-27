import os
import sqlite3
import unittest
from contextlib import closing
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QIcon, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from src.blockchain.evm import ETHEREUM
from src.blockchain.evm.indexers import Etherscan
from src.core.first_hop import AssetFlow, WalletLabel, WalletReport
from src.database.labels import LabelsUnavailableError
from src.desktop import ASSETS
from src.desktop.exchanges import exchange_icon
from src.desktop.pages.aml_check import AmlCheckPage
from src.desktop.pages.fund_flows import calculate_shares
from src.desktop.pages.graph_branch import GraphBranch
from src.desktop.pages.graph_intelligence import GraphIntelligencePage
from src.desktop.pages.interactive_graph import ROOT, InteractiveGraph
from src.sanctions import SanctionsUnavailableError
from src.services.first_hop import explore_wallet
from src.services.labels import find_exchanges, find_labels

WALLET = "0x" + "ab" * 20
PEER = "0x" + "cd" * 20


class ExchangeLookupTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "labels.db"
        self.enterContext(patch("src.database.labels.DATABASE_PATH", self.path))
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                PRAGMA user_version = 3;
                CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT, default_risk_score INTEGER);
                CREATE TABLE entity_tags (entity_id INTEGER, tag_id INTEGER);
                CREATE TABLE entities (id INTEGER PRIMARY KEY, name TEXT, category_id INTEGER);
                CREATE TABLE addresses (
                    address TEXT, chain TEXT, entity_id INTEGER, is_active INTEGER,
                    is_evm_shared INTEGER, role TEXT DEFAULT 'unknown'
                );
                INSERT INTO categories VALUES (1, 'exchange'), (2, 'bridge');
                INSERT INTO entities VALUES (1, 'binance', 1), (2, 'okx', 1), (3, 'bridge', 2);
            """)
            db.executemany("INSERT INTO addresses VALUES (?, ?, ?, ?, ?, ?)", [
                (WALLET, "eth", 1, 1, 1, "deposit"), (WALLET, "arb", 2, 1, 0, "unknown"),
                (PEER, "polygon", 1, 1, 0, "hot"), (PEER, "eth", 1, 0, 1, "hot"),
                (PEER, "arb", 3, 1, 0, "unknown"),
                ("TRXAddress", "trx", 1, 1, 0, "deposit"),
                ("BTCAddress", "btc", 1, 1, 0, "hot"),
            ])
            db.commit()

    def test_exact_network_precedes_shared_and_ignores_inactive_records(self):
        wallets = {WALLET, PEER}
        self.assertEqual(find_exchanges("evm", wallets), {WALLET: "binance"})
        self.assertEqual(find_exchanges("arbitrum", wallets), {WALLET: "okx"})
        self.assertEqual(find_exchanges("polygon", wallets), {WALLET: "binance", PEER: "binance"})

    def test_large_graph_checks_all_batches(self):
        wallets = {f"0x{i:040x}" for i in range(2000)}
        self.assertEqual(find_exchanges("evm", wallets | {WALLET}), {WALLET: "binance"})

    def test_tags_follow_resolved_entity_and_do_not_leak_between_chains(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                INSERT INTO tags VALUES (1, 'high_risk', 75), (2, 'no_kyc', 65), (3, 'info', NULL);
                INSERT INTO entity_tags VALUES (1, 1), (1, 2), (1, 3);
            """)
        label = find_labels("polygon", {WALLET})[WALLET]
        self.assertEqual(label.tags, {"high_risk": 75, "no_kyc": 65, "info": None})
        self.assertEqual(label.risk_score, 75)
        self.assertEqual(find_labels("arbitrum", {WALLET})[WALLET].tags, {})
        self.assertNotIn(PEER, find_labels("evm", {PEER}))

    def test_exact_bridge_blocks_shared_exchange_and_conflicts_have_no_logo(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("INSERT INTO addresses VALUES (?, 'polygon', ?, 1, 0, 'hot')", [
                (WALLET, 3), (PEER, 2),
            ])
            db.commit()
        self.assertEqual(find_exchanges("polygon", {WALLET, PEER}), {})
        self.assertEqual(find_exchanges("evm", {WALLET}), {WALLET: "binance"})

    def test_missing_database_is_not_created_by_lookup(self):
        path = self.path.with_name("absent.db")
        with (
            patch("src.database.labels.DATABASE_PATH", path),
            self.assertRaisesRegex(RuntimeError, "Wallet labels unavailable"),
        ):
            find_exchanges("evm", {WALLET})
        self.assertFalse(path.exists())

    def test_conflicting_shared_roles_preserve_the_exchange_only(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO addresses VALUES (?, 'bsc', 1, 1, 1, 'hot')", (WALLET,))
            db.commit()
        self.assertEqual(find_labels("polygon", {WALLET})[WALLET], WalletLabel(
            "binance", "exchange", "unknown",
        ))

    def test_roles_follow_the_selected_network(self):
        labels = find_labels("polygon", {WALLET, PEER})
        self.assertEqual(labels[WALLET], WalletLabel("binance", "exchange", "deposit"))
        self.assertEqual(labels[PEER].role, "hot")
        self.assertEqual(find_labels("arbitrum", {WALLET})[WALLET].role, "unknown")
        self.assertEqual(find_labels("tron", {"TRXAddress", WALLET}), {
            "TRXAddress": WalletLabel("binance", "exchange", "deposit"),
        })
        self.assertEqual(find_labels("btc", {"BTCAddress"})["BTCAddress"].role, "hot")


class GraphSearchTests(unittest.TestCase):
    def setUp(self):
        client = Etherscan(ETHEREUM, "test")
        self.enterContext(patch("src.services.first_hop.get_indexer", return_value=client))
        self.enterContext(patch("src.blockchain.evm.etherscan_history.sleep"))
        self.history = self.enterContext(patch.object(Etherscan, "get_history", side_effect=[
            [{"from": PEER, "to": WALLET, "value": "150"}],
            [],
            [{"from": WALLET, "to": PEER, "value": "35"}],
        ]))
        self.save = self.enterContext(patch("src.services.history.insert_check"))
        self.lookup = self.enterContext(patch("src.services.first_hop.find_labels", return_value={}))
        self.exchanges = {
            WALLET: WalletLabel("binance", "exchange", "deposit"),
            PEER: WalletLabel("okx", "exchange", "hot"),
        }

    def test_graph_looks_up_root_and_peers_without_affecting_risk(self):
        self.lookup.return_value = self.exchanges
        with patch("src.services.first_hop.load_sanctions", return_value={}):
            report = explore_wallet("0x" + "AB" * 20, "Ethereum")
        self.lookup.assert_called_once_with("evm", {WALLET, PEER})
        self.assertEqual(report.exchanges, {WALLET: "binance", PEER: "okx"})
        self.assertEqual(report.score, 0)

    def test_missing_labels_do_not_block_transfers(self):
        self.lookup.side_effect = LabelsUnavailableError("Exchange labels unavailable.")
        with patch("src.services.first_hop.load_sanctions", return_value={}):
            report = explore_wallet(WALLET, "Ethereum")
        self.assertTrue(report.assets)
        self.assertEqual(report.labels_error, "Exchange labels unavailable.")
        self.assertIsNone(report.score)

    def test_graph_uses_the_same_direct_category_as_wallet_screening(self):
        label = WalletLabel("example", "darknet_market", "unknown", 100)
        self.lookup.return_value = {WALLET: label}
        with patch("src.services.first_hop.load_sanctions", return_value={}):
            report = explore_wallet(WALLET, "Ethereum")
        self.assertEqual(report.wallet_label, label)
        self.assertEqual(report.score, 100)
        self.assertEqual(report.category_matches, {})

    def test_local_label_is_available_without_indexer(self):
        self.lookup.return_value = {WALLET: self.exchanges[WALLET]}
        with (
            patch("src.services.first_hop.load_sanctions", return_value={}),
            patch("src.services.first_hop.get_indexer", side_effect=RuntimeError("Missing API key.")),
        ):
            report = explore_wallet(WALLET, "Ethereum")
        self.assertEqual(report.exchanges[WALLET], "binance")
        self.assertFalse(report.assets)
        self.assertIn("Missing API key", report.limitations[0])

    def test_listed_wallet_still_has_a_graph(self):
        sanctions = {WALLET: {"OFAC"}, PEER: {"UK"}}
        self.lookup.return_value = self.exchanges
        with patch("src.services.first_hop.load_sanctions", return_value=sanctions):
            report = explore_wallet(WALLET, "Ethereum")
        self.assertEqual(report.score, 100)
        self.assertEqual(report.direct_sources, {"OFAC"})
        self.assertEqual(report.matches, {PEER: {"UK"}})
        self.assertEqual(report.assets[""].incoming, {PEER: 150})
        self.assertEqual(report.assets[""].outgoing, {PEER: 35})
        self.assertEqual(self.history.call_count, 3)
        self.save.assert_not_called()

    def test_missing_sanctions_are_disclosed(self):
        with patch("src.services.first_hop.load_sanctions", side_effect=SanctionsUnavailableError("No lists")):
            report = explore_wallet(WALLET, "Ethereum")
        self.assertIn("Sanctions data unavailable", report.limitations[0])
        self.assertIsNone(report.score)
        self.assertTrue(report.assets)

    def test_invalid_input_never_reaches_indexer(self):
        with self.assertRaises(ValueError):
            explore_wallet("invalid", "Ethereum")
        self.history.assert_not_called()
        self.save.assert_not_called()


class GraphInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.graph = InteractiveGraph()
        self.graph.resize(820, 450)
        shares = calculate_shares({f"0x{i:040x}": i for i in range(1, 11)}, {})
        self.graph.set_nodes([shares, shares])
        self.addCleanup(self.graph.close)

    def test_exchange_icons_follow_expansion_and_clear_on_network_change(self):
        page = GraphIntelligencePage()
        self.addCleanup(page.close)
        page.address.setText(WALLET)
        page.show_graph(WalletReport(
            WALLET, assets={"": AssetFlow("ETH", 18, "", {PEER: 25})},
            exchanges={WALLET: "binance", PEER: "okx"},
        ))
        self.assertEqual(page.address_icon.icon().cacheKey(), exchange_icon("binance").cacheKey())
        self.assertEqual(page.address_icon.toolTip(), "Binance")
        child = "0x" + "12" * 20
        page.reports[PEER] = WalletReport(
            PEER, assets={"": AssetFlow("ETH", 18, "", {child: 10})},
            exchanges={child: "binance"},
        )
        page.expand_wallet((PEER, 0))
        self.assertEqual(page.canvas.exchanges, {WALLET: "binance", PEER: "okx", child: "binance"})
        self.assertFalse(exchange_icon("okx").pixmap(20, 20).isNull())
        page.network_picker.setCurrentIndex(1)
        self.assertFalse(page.canvas.exchanges)
        self.assertEqual(page.address_icon.icon().cacheKey(), page.search_icon.cacheKey())

    def test_expansion_keeps_bitcoin_labels_separate_from_root_report(self):
        page = GraphIntelligencePage()
        self.addCleanup(page.close)
        page.network_picker.setCurrentText("Bitcoin")
        root = WalletReport(WALLET, assets={"": AssetFlow("BTC", 8, "", {PEER: 25})})
        page.show_graph(root)
        child = "bc1q" + "a" * 38
        label = WalletLabel("example", "darknet_market", "unknown", 100)
        page.reports[PEER] = WalletReport(
            PEER, assets={"": AssetFlow("BTC", 8, "", possible_senders={child: 1})},
            participant_labels={child: label},
        )
        page.expand_wallet((PEER, 0))
        self.assertEqual(page.canvas.participant_labels[child], label)
        self.assertFalse(root.participant_labels)
        page.clear_graph()
        self.assertFalse(page.canvas.participant_labels)

    def test_wallet_check_explains_category_risk_without_claiming_sanctions(self):
        page = AmlCheckPage()
        self.addCleanup(page.close)
        label = WalletLabel("example", "darknet_market", "unknown", 100)
        page.show_result(WalletReport(WALLET, wallet_label=label, history_checked=True))
        self.assertEqual(page.risk_card.source.text(), "Darknet market")
        self.assertEqual(page.risk_card.gauge.number.text(), "100")
        self.assertIn("Darknet market", page.message.text())

    def test_numeric_category_risk_is_not_shown_as_no_match(self):
        page = AmlCheckPage()
        self.addCleanup(page.close)
        label = WalletLabel("example", "example_category", "unknown", 75)
        page.show_result(WalletReport(WALLET, wallet_label=label))
        self.assertEqual(page.risk_card.gauge.number.text(), "75")
        self.assertEqual(page.risk_card.match.text(), "Match found")

    def test_wallet_check_shows_role_and_graph_icons_across_assets(self):
        page = AmlCheckPage()
        self.addCleanup(page.close)
        page.resize(960, 800)
        page.show()
        report = WalletReport(
            WALLET, history_checked=True,
            wallet_label=WalletLabel("binance", "exchange", "deposit"),
            exchanges={WALLET: "binance", PEER: "okx"},
            assets={"": AssetFlow("ETH", 18, "", {PEER: 25}),
                    "token": AssetFlow("USD", 6, "token", {}, {PEER: 10})},
        )
        page.show_result(report)
        self.app.processEvents()
        self.assertTrue(page.identity.isVisible())
        self.assertEqual(page.entity_name.text(), "Binance")
        self.assertEqual(page.wallet_role.text(), "Deposit wallet")
        self.assertEqual(page.entity_icon.pixmap().toImage().pixelColor(0, 0).alpha(), 0)
        page.flows.picker.show_unlisted.click()
        page.flows.picker.setCurrentIndex(1)
        self.assertEqual(page.flows.picker.currentData(), "token")
        with patch("src.desktop.pages.graph_canvas.exchange_icon", wraps=exchange_icon) as icon:
            page.graph.canvas.grab()
            icon.assert_any_call("binance")
            icon.assert_any_call("okx")
        page.show_result(WalletReport(WALLET, wallet_label=WalletLabel("okx", "exchange", "unknown")))
        self.assertEqual(page.entity_name.text(), "OKX")
        self.assertTrue(page.wallet_role.isHidden())
        page.inputs.currentWidget().setText(PEER)
        self.assertTrue(page.identity.isHidden())
        self.assertFalse(page.graph.canvas.exchanges)

    def test_failed_expansion_does_not_claim_there_are_no_transfers(self):
        page = GraphIntelligencePage()
        self.addCleanup(page.close)
        page.show_graph(WalletReport(
            WALLET, assets={"": AssetFlow("ETH", 18, "", {PEER: 25})},
            exchanges={PEER: "binance"},
        ))
        page.pending = (PEER, 0), page.canvas.sides
        page.finish_expansion(WalletReport(PEER, limitations=["Transfers unavailable."]))
        self.assertIn("Transfers unavailable", page.guide.text())
        self.assertNotIn("No transfers found", page.guide.text())
        self.assertEqual(page.canvas.exchanges[PEER], "binance")
        self.assertNotIn(PEER, page.reports)

    def test_zoomed_exchange_logo_matches_direct_svg_rendering(self):
        logo = QSvgRenderer(str(ASSETS / "exchanges" / "binance.svg"))
        self.assertTrue(logo.isValid())
        expected = QImage(60, 60, QImage.Format_ARGB32_Premultiplied)
        expected.fill(Qt.transparent)
        actual = expected.copy()
        with QPainter(expected) as painter:
            logo.render(painter, QRectF(expected.rect()))
        with QPainter(actual) as painter:
            painter.scale(3, 3)
            exchange_icon("binance").paint(painter, 0, 0, 20, 20)
        self.assertEqual(actual, expected)

    def test_expanded_exchange_icon_is_drawn_at_overview_and_normal_zoom(self):
        graph = self.graph
        parent = next(iter(graph.targets))
        graph.exchanges[PEER] = "binance"
        graph.add_branch(GraphBranch(parent, calculate_shares({PEER: 25}, {}), []))
        graph.show()
        self.app.processEvents()
        node = graph.targets[PEER, 0]
        for scale in (0.12, 0.3, 1.0):
            with self.subTest(scale=scale):
                graph.set_view(scale, QPointF(graph.rect().center()) - node.center() * scale)
                area = graph.transform.mapRect(node).toAlignedRect()
                rendered = graph.grab(area).toImage()
                with patch("src.desktop.pages.graph_canvas.exchange_icon", return_value=QIcon()):
                    self.assertNotEqual(rendered, graph.grab(area).toImage())

    def test_graph_shows_all_loaded_peers_and_expands_in_one_step(self):
        page = GraphIntelligencePage()
        self.addCleanup(page.close)
        page.resize(960, 780)
        page.show()
        incoming = {f"0x{i:040x}": i for i in range(1, 202)}
        outgoing = {f"0x{i:040x}": i for i in range(300, 555)}
        page.show_graph(WalletReport(
            WALLET, assets={"": AssetFlow("ETH", 18, "", incoming, outgoing)}
        ))
        self.app.processEvents()
        graph = page.canvas
        self.assertEqual(len(graph.targets), len(incoming) + len(outgoing))
        self.assertEqual(len(graph.links), len(graph.targets))
        self.assertEqual([len(row) for row in page.graph.controls], [1, 1])
        first = next(iter(graph.targets))
        branch_in = {f"0x{i:040x}": i for i in range(600, 800)}
        branch_out = {f"0x{i:040x}": i for i in range(900, 1100)}
        page.reports[first[0]] = WalletReport(
            first[0], assets={"": AssetFlow("ETH", 18, "", branch_in, branch_out)}
        )
        page.expand_wallet(first)
        total = len(incoming) + len(outgoing) + len(branch_in) + len(branch_out)
        self.assertEqual(len(graph.targets), total)
        self.assertEqual(len(graph.links), total)
        page.expand_wallet(first)
        self.assertEqual(len(graph.branches), 1)
        for rect in graph.node_rects().values():
            self.assertTrue(graph.rect().contains(graph.transform.mapRect(rect).toAlignedRect()))

    def test_moves_keep_nodes_separate_and_reset_restores_positions(self):
        graph = self.graph
        key = next(iter(graph.targets))
        original = graph.node_rects()
        graph.move_node(key, original[key].topLeft() + QPointF(100, 0))
        self.assertNotEqual(graph.targets[key], original[key])
        graph.move_node(ROOT, graph.targets[key].topLeft())
        graph.move_node(key, graph.node_rects()[ROOT].topLeft())
        for left, right in combinations(graph.node_rects().values(), 2):
            self.assertFalse(left.adjusted(-7, -7, 7, 7).intersects(right))
        graph.reset_layout()
        self.assertEqual(graph.node_rects(), original)

    def test_zoom_preserves_anchor_and_fit_shows_all_nodes(self):
        graph = self.graph
        anchor = QPointF(196, 105)
        point = graph.transform.inverted()[0].map(anchor)
        graph.zoom(1.5, anchor)
        self.assertLess((graph.transform.map(point) - anchor).manhattanLength(), 0.001)
        graph.fit()
        for rect in graph.node_rects().values():
            self.assertTrue(graph.rect().contains(graph.transform.mapRect(rect).toAlignedRect()))

    def test_double_click_requests_the_hit_wallet_and_cancels_copy(self):
        graph = self.graph
        graph.show()
        self.app.processEvents()
        graph.zoom(1.2)
        key = list(graph.targets)[3]
        point = graph.transform.map(graph.targets[key].center()).toPoint()
        requests = []
        graph.expand_requested.connect(requests.append)
        QTest.mouseClick(graph, Qt.LeftButton, Qt.NoModifier, point)
        self.assertTrue(graph.copy_timer.isActive())
        QTest.mouseDClick(graph, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(requests, [key])
        self.assertFalse(graph.copy_timer.isActive())

    def test_expansion_keeps_positions_and_reuses_known_addresses(self):
        graph = self.graph
        graph.address = WALLET
        parent = next(iter(graph.targets))
        graph.move_node(parent, graph.targets[parent].topLeft() + QPointF(30, 0))
        original = dict(graph.targets)
        incoming = calculate_shares({PEER: 25}, {PEER: {"UK"}})
        outgoing = calculate_shares({WALLET: 80, PEER: 20}, {})
        graph.add_branch(GraphBranch(parent, incoming, outgoing))
        child = (PEER, 0)
        self.assertEqual(len(graph.targets), len(original) + 1)
        self.assertEqual(len(graph.links), len(original) + 2)
        self.assertIn((child, parent), graph.links)
        self.assertIn((parent, child), graph.links)
        self.assertEqual(graph.peers[child].sources, "UK")
        for key, rect in original.items():
            self.assertEqual(graph.targets[key], rect)

        nested = calculate_shares({f"0x{i:040x}": i for i in range(20, 30)}, {})
        graph.add_branch(GraphBranch(child, nested, []))
        graph.reset_layout()
        self.assertEqual(len(graph.targets), len(original) + 11)
        for left, right in combinations(graph.node_rects().values(), 2):
            self.assertFalse(left.adjusted(-7, -7, 7, 7).intersects(right))

    def test_branch_grows_outward_and_keeps_both_shares(self):
        graph = self.graph
        graph.address = WALLET
        parent = next(iter(graph.targets))
        senders = [f"0x{i:040x}" for i in range(20, 25)]
        recipient = "0x" + "ef" * 20
        incoming = calculate_shares({PEER: 5, **dict.fromkeys(senders, 1)}, {})
        outgoing = calculate_shares({PEER: 1, recipient: 2, WALLET: 1}, {})
        branch = GraphBranch(parent, incoming, outgoing)
        graph.add_branch(branch)
        self.assertEqual(graph.branch_flows[PEER, 0][0].percentage, "50.00%")
        self.assertEqual(graph.branch_flows[PEER, 0][1].percentage, "25.00%")
        self.assertEqual(branch.flows[ROOT][1].percentage, "25.00%")
        for address in senders:
            self.assertLess(graph.targets[address, 0].right(), graph.targets[parent].left())
        self.assertLess(graph.targets[recipient, 1].right(), graph.targets[parent].left())
        for rect in graph.node_rects().values():
            self.assertTrue(graph.rect().contains(graph.transform.mapRect(rect).toAlignedRect()))

    def test_expanding_after_manual_zoom_keeps_the_view_and_existing_wallets(self):
        graph = self.graph
        parent = next(key for key in graph.targets if key[1] == 1)
        graph.zoom(1.6, QPointF(700, 200))
        view = graph.transform
        positions = graph.node_rects()
        graph.add_branch(GraphBranch(parent, [], calculate_shares({PEER: 25}, {})))
        self.assertEqual(graph.transform, view)
        self.assertGreater(graph.targets[PEER, 1].left(), graph.targets[parent].right())
        for key, rect in positions.items():
            self.assertEqual(graph.node_rects()[key], rect)
        graph.fit()
        for rect in graph.node_rects().values():
            self.assertTrue(graph.rect().contains(graph.transform.mapRect(rect).toAlignedRect()))
