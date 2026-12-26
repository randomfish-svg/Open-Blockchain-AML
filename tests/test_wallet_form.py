import os
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtGui import QIcon
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from src.core.first_hop import AssetFlow, WalletReport
from src.core.wallet import normalize_wallet
from src.desktop.pages.aml_check import AmlCheckPage
from src.desktop.pages.graph_intelligence import GraphIntelligencePage


WALLET = "0x" + "ab" * 20
PEER = "0x" + "cd" * 20


class WalletFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_network_icons_render_in_both_pickers(self):
        for page in (AmlCheckPage(), GraphIntelligencePage()):
            self.addCleanup(page.close)
            picker = page.network_picker
            for index in range(picker.count()):
                with self.subTest(page=type(page).__name__, network=picker.itemText(index)):
                    picker.setCurrentIndex(index)
                    for mode in (QIcon.Normal, QIcon.Selected):
                        icon = picker.itemIcon(index).pixmap(picker.iconSize(), mode).toImage()
                        self.assertFalse(icon.isNull())
                        self.assertEqual(icon.pixelColor(0, 0).alpha(), 0)
                        center = icon.rect().center()
                        self.assertEqual(icon.pixelColor(center).alpha(), 255)

    def test_wallet_address_limits_networks_without_hiding_them(self):
        page = AmlCheckPage()
        self.addCleanup(page.close)
        picker = page.network_picker
        field = page.inputs.widget(0)
        names = [picker.itemText(i) for i in range(picker.count())]
        evm = set(names) - {"Bitcoin", "TRON"}
        cases = [
            ("1Hb3KcXvKPsNPKRxipr99Y1ERonYM7fhPb", "Bitcoin", {"Bitcoin"}),
            ("  " + WALLET.upper() + "  ", "Ethereum", evm),
            ("T" + "A" * 33, "TRON", {"TRON"}),
            ("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", "Bitcoin", {"Bitcoin"}),
            ("BC1Q" + "A" * 38, "Bitcoin", {"Bitcoin"}),
            ("invalid", "Bitcoin", set(names)),
            (WALLET, "Ethereum", evm),
            ("", "Ethereum", set(names)),
        ]
        for address, selected, available in cases:
            with self.subTest(address=address):
                field.setText(address)
                self.assertEqual(picker.currentText(), selected)
                self.assertEqual([picker.itemText(i) for i in range(picker.count())], names)
                for index, name in enumerate(names):
                    item = picker.model().item(index)
                    self.assertEqual(item.isEnabled(), name in available)
                    self.assertEqual(item.isSelectable(), name in available)

    def test_wallet_picker_skips_disabled_networks_and_preserves_evm_choice(self):
        page = AmlCheckPage()
        self.addCleanup(page.close)
        page.resize(980, 750)
        page.show()
        picker = page.network_picker
        field = page.inputs.widget(0)
        QTest.keyClicks(field, WALLET)
        picker.showPopup()
        self.app.processEvents()
        view = picker.view()
        tron = picker.model().index(picker.findText("TRON"), 0)
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.visualRect(tron).center())
        self.assertEqual(picker.currentText(), "Ethereum")
        picker.hidePopup()
        QTest.keyClick(picker, Qt.Key_Down)
        self.assertEqual(picker.currentText(), "Polygon")
        field.setText(PEER)
        self.assertEqual(picker.currentText(), "Polygon")
        page.tabs.setCurrentIndex(1)
        self.assertTrue(tron.flags() & Qt.ItemIsEnabled)
        page.inputs.currentWidget().setText("0x" + "ab" * 32)
        page.tabs.setCurrentIndex(0)
        self.assertFalse(tron.flags() & Qt.ItemIsEnabled)
        self.assertEqual(picker.currentText(), "Polygon")

    def test_available_networks_match_wallet_check(self):
        page = AmlCheckPage()
        self.addCleanup(page.close)
        picker = page.network_picker
        field = page.inputs.widget(0)
        screen = self.enterContext(patch("src.services.aml_check._screen_wallet"))
        self.enterContext(patch("src.services.aml_check.save_check"))
        for address in (WALLET.upper(), "T" + "A" * 33, "BC1Q" + "A" * 38):
            field.setText(address)
            for index in range(picker.count()):
                network = picker.itemText(index)
                with self.subTest(address=address, network=network):
                    item = picker.model().item(index)
                    if not item.isEnabled():
                        with self.assertRaises(ValueError):
                            normalize_wallet(address, network)
                        continue
                    normalized, chain = normalize_wallet(address, network)
                    picker.setCurrentIndex(index)
                    screen.reset_mock()
                    screen.return_value = WalletReport(normalized)
                    page.check.click()
                    self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
                    self.app.processEvents()
                    screen.assert_called_once()
                    self.assertEqual(screen.call_args.args[:2], (normalized, chain))

    def test_alchemy_networks_in_both_pickers_and_chart(self):
        wallet = AmlCheckPage()
        graph = GraphIntelligencePage()
        self.addCleanup(wallet.close)
        self.addCleanup(graph.close)
        for page in (wallet, graph):
            for name in ("BNB Smart Chain", "Base", "Optimism", "Avalanche C-Chain"):
                page.network_picker.setCurrentText(name)
                self.assertEqual(page.network_picker.currentText(), name)
        wallet.show_result(WalletReport(
            WALLET, history_checked=True, history_provider="Alchemy",
            assets={"": AssetFlow("AVAX", 18, "", {PEER: 25})},
        ))
        self.assertEqual(wallet.flows.caption.text(), "Share of transferred volume · Alchemy")
