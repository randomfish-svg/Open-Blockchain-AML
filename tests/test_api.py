import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from src.api.app import app
from src.core.first_hop import Transfer
from src.database.labels import LabelsUnavailableError
from src.sanctions import SanctionsUnavailableError
from src.services.history import get_history, get_report

CHECK = "/api/v1/wallet/check"
WALLET = "0x" + "ab" * 20
LISTED = "0x" + "cd" * 20


class WalletApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("src.database.history.DATABASE_PATH", Path(directory) / "history.db"))
        self.enterContext(patch(
            "src.services.aml_check.load_sanctions", return_value={LISTED: {"UK", "OFAC"}}
        ))
        self.labels = self.enterContext(patch("src.services.labels.load_labels", return_value=[]))
        self.key = self.enterContext(patch("src.services.indexers.get_api_key", return_value="test"))
        self.transfers = self.enterContext(patch("src.services.first_hop.load_history"))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000",
        ))

    async def test_health_and_local_hosts(self):
        response = await self.client.get("http://localhost:8000/health")
        self.assertEqual(response.json(), {"status": "ok"})
        response = await self.client.get("http://example.org/health")
        self.assertEqual(response.status_code, 400)

    async def test_direct_match_without_credentials(self):
        self.labels.return_value = [(LISTED, "eth", "example", "exchange", "deposit", None)]
        response = await self.client.post(CHECK, json={"address": LISTED, "network": "Ethereum"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["risk_score"], 100)
        self.assertTrue(data["sanctioned"])
        self.assertEqual(data["direct_sources"], ["OFAC", "UK"])
        self.assertEqual(data["entity"], "example")
        self.assertEqual(data["role"], "deposit")
        self.assertFalse(data["history_checked"])
        self.key.assert_not_called()
        self.assertEqual(get_history()[0][0].status, "direct")

    async def test_category_risk_survives_partial_history_and_is_not_a_sanction(self):
        self.labels.return_value = [(WALLET, "eth", "example", "darknet_market", "unknown", 100)]
        self.transfers.return_value = [([], "Incomplete transfer history.")]
        response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["category"], "darknet_market")
        self.assertEqual(data["category_risk_score"], 100)
        self.assertEqual(data["risk_score"], 100)
        self.assertFalse(data["sanctioned"])
        self.assertEqual(data["direct_sources"], [])
        self.assertEqual(data["first_hop_matches"], {})
        self.assertEqual(data["limitations"], ["Incomplete transfer history."])
        entry = get_history()[0][0]
        self.assertEqual(entry.status, "category")
        self.assertEqual(get_report(entry).category_risk_score, 100)
        self.assertEqual(get_report(entry).score, 100)

    async def test_first_hop_match_distinguishes_the_counterparty(self):
        self.transfers.return_value = [([Transfer(LISTED, True, 1, "ETH", 18)], "")]
        response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        data = response.json()
        self.assertEqual(data["risk_score"], 100)
        self.assertFalse(data["sanctioned"])
        self.assertEqual(data["first_hop_matches"], {LISTED: ["OFAC", "UK"]})

    async def test_incomplete_check_preserves_null_score(self):
        self.transfers.return_value = [([], "Incomplete transfer history.")]
        response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["risk_score"])
        self.assertEqual(response.json()["limitations"], ["Incomplete transfer history."])

    async def test_single_high_risk_recipient_is_reported_separately_from_sanctions(self):
        peer = "0x" + "12" * 20
        self.labels.side_effect = [[], [(peer, "eth", "example", "darknet_market", "unknown", 100)]]
        self.transfers.return_value = [([
            Transfer("0x" + "34" * 20, True, 900, "ETH", 18),
            Transfer(peer, False, 1, "ETH", 18),
        ], "")]
        response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["risk_score"], 100)
        self.assertFalse(result["sanctioned"])
        self.assertIsNone(result["category"])
        self.assertEqual(result["first_hop_matches"], {})
        self.assertEqual(result["first_hop_category_matches"], {
            peer: {"entity": "example", "category": "darknet_market", "risk_score": 100,
                   "incoming": False, "outgoing": True},
        })

    async def test_missing_labels_never_produce_a_clean_result(self):
        for result in ([LabelsUnavailableError("No wallet labels.")], [[], LabelsUnavailableError("No peer labels.")]):
            self.labels.side_effect = result
            self.transfers.return_value = [([Transfer(WALLET, True, 1, "ETH", 18)], "")]
            response = await self.client.post(CHECK, json={"address": "0x" + "12" * 20, "network": "Ethereum"})
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.json()["risk_score"])
            self.assertIn("labels", response.json()["labels_error"])
            entry = get_history()[0][0]
            self.assertEqual(entry.status, "incomplete")
            self.assertIsNone(get_report(entry).score)

    async def test_maximum_risk_across_the_wallet_and_both_directions(self):
        sender, recipient = "0x" + "12" * 20, "0x" + "34" * 20
        self.labels.side_effect = [
            [(WALLET, "eth", "wallet", "service", "unknown", 25, {"no_kyc": 65})],
            [
                (sender, "eth", "sender", "exchange", "hot", None, {"high_risk": 75}),
                (recipient, "eth", "recipient", "mixer", "unknown", 90, {"no_kyc": 65}),
            ],
        ]
        self.transfers.return_value = [([
            Transfer(sender, True, 900, "ETH", 18),
            Transfer(recipient, False, 1, "ETH", 18),
        ], "Partial history.")]
        response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["direct_risk_score"], 65)
        self.assertEqual(data["first_hop_risk_score"], 90)
        self.assertEqual(data["risk_score"], 90)
        self.assertEqual(data["tags"], {"no_kyc": 65})
        self.assertFalse(data["sanctioned"])
        self.assertEqual(data["first_hop_matches"], {})
        self.assertEqual(data["first_hop_tag_matches"][sender], {
            "entity": "sender", "tags": {"high_risk": 75}, "risk_score": 75,
            "incoming": True, "outgoing": False,
        })
        self.assertTrue(data["first_hop_category_matches"][recipient]["outgoing"])
        self.assertEqual(data["limitations"], ["Partial history."])
        saved = get_report(get_history()[0][0])
        self.assertEqual(saved.score, 90)
        self.assertEqual(saved.tag_matches[sender].risk_score, 75)
        self.assertEqual(self.labels.call_count, 2)

    async def test_unscored_tags_do_not_raise_risk(self):
        self.labels.return_value = [(WALLET, "eth", "wallet", "service", "unknown", None,
                                     {"unscored": None, "zero": 0})]
        self.transfers.return_value = [([], "")]
        response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(response.json()["risk_score"], 0)
        self.assertEqual(response.json()["tags"], {"unscored": None, "zero": 0})

    async def test_unavailable_sanctions_return_a_recoverable_error(self):
        with patch("src.services.aml_check.load_sanctions", side_effect=SanctionsUnavailableError("No lists")):
            response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "No lists"})
        self.transfers.assert_not_called()

    async def test_internal_failures_are_not_client_or_provider_errors(self):
        for error in (ValueError("internal detail"), RuntimeError("internal detail")):
            self.transfers.side_effect = error
            with self.assertRaisesRegex(type(error), "internal detail"):
                await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
            self.assertEqual(get_history()[0][0].status, "failed")

    async def test_unexpected_label_failure_is_not_saved_as_partial_data(self):
        self.labels.side_effect = RuntimeError("Internal label failure")
        with self.assertRaisesRegex(RuntimeError, "Internal label failure"):
            await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(get_history()[0][0].status, "failed")

    async def test_invalid_input_never_reaches_indexer(self):
        for network, address in (("Bitcoin", WALLET), ("Unknown", WALLET), ("Ethereum", "")):
            response = await self.client.post(CHECK, json={"address": address, "network": network})
            self.assertEqual(response.status_code, 422)
        self.key.assert_not_called()
        self.assertEqual(get_history()[1], 0)

    async def test_indexer_error_does_not_expose_secrets(self):
        self.key.side_effect = RuntimeError("test-secret")
        response = await self.client.post(CHECK, json={"address": WALLET, "network": "Ethereum"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("test-secret", response.text)
