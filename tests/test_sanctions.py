import json
import sys
import unittest
from contextlib import redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.sanctions import __main__ as importer
from src.sanctions.common import find_addresses_in_text
from src.sanctions.storage import load_sanctions, save_addresses
from src.services.sanctions import get_sanctions_summary

EVM = "0x" + "ab" * 20
BTC = "bc1q7z5p3lmjns4jv6aprxf5lhusp99j3synmhcpzs"


class SanctionsImportTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.database = folder / "sanctions.db"
        self.xml = folder / "source.xml"
        self.enterContext(patch.object(importer, "DATABASE_PATH", self.database))
        self.enterContext(patch.object(
            importer, "save_addresses", partial(save_addresses, database_path=self.database),
        ))

    def import_xml(self, source, xml, *options):
        self.xml.write_text(xml, encoding="utf-8")
        args = ["src.sanctions", source, "--xml", str(self.xml), *options]
        with patch.object(sys, "argv", args), redirect_stdout(StringIO()) as output:
            self.assertEqual(importer.main(), 0)
        return json.loads(output.getvalue())

    def test_importers_share_normalization_and_preserve_sources(self):
        ofac = f"""
            <Sanctions xmlns="urn:example">
              <Feature ID="1" FeatureTypeID="2">
                <VersionDetail DetailTypeID="1432">{BTC.upper()}</VersionDetail>
                <VersionDetail DetailTypeID="1432">{BTC}</VersionDetail>
              </Feature>
              <FeatureType ID="2">Digital Currency Address - BTC</FeatureType>
              <FeatureType ID="3">Virtual Currency Address - ETH</FeatureType>
              <Feature ID="4" FeatureTypeID="3">
                <VersionDetail DetailTypeID="1432">{EVM.upper()}</VersionDetail>
              </Feature>
            </Sanctions>
        """
        stats = self.import_xml("ofac", ofac)
        self.assertEqual(stats["written"], 2)
        self.assertEqual(stats["dedup_dropped"], 1)
        self.import_xml("eu", f"""
            <List><sanctionEntity euReferenceNumber="ref">
              <remark>{BTC} {EVM.upper()}</remark>
            </sanctionEntity></List>
        """)
        uk = f"""
            <List><Entry><UniqueID>123</UniqueID>
              <Details address="{EVM}">{BTC.upper()}</Details>
            </Entry></List>
        """
        self.import_xml("uk", uk)
        self.import_xml("uk", uk)
        sources = {"OFAC", "UK", "EU"}
        self.assertEqual(load_sanctions("btc", self.database), {BTC: sources})
        self.assertEqual(load_sanctions("polygon", self.database), {EVM: sources})
        summary = get_sanctions_summary(self.database)
        self.assertEqual((summary.loaded_lists, summary.total_records), (3, 6))

    def test_strict_filter_keeps_valid_base58_and_rejects_bad_checksum(self):
        valid = "1BitcoinEaterAddressDontSendf59kuE"
        invalid = valid[:-1] + "F"
        text = f"{valid} {invalid}"
        self.assertEqual(find_addresses_in_text(text, strict=True), [("btc", valid)])
        self.assertEqual(find_addresses_in_text(text, strict=False), [("btc", valid), ("btc", invalid)])
