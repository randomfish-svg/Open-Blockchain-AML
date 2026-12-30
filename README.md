![Open Blockchain AML — Wallet screening and transaction graphs](.github/assets/overview.svg)

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> &nbsp; · &nbsp;
  <a href="#networks">Networks</a> &nbsp; · &nbsp;
  <a href="#indexer-keys">Indexer keys</a> &nbsp; · &nbsp;
  <a href="#risk-scores">Risk scores</a> &nbsp; · &nbsp;
  <a href="#local-api">Local API</a> &nbsp; · &nbsp;
  <a href="https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases">Wallet labels</a>
</p>

**Open Blockchain AML** is a free Python toolkit for screening crypto wallets. Check addresses against sanctions lists and known entities, trace transfers in the desktop app, or run checks through the local REST API.

![Desktop wallet check showing a score of 75, outgoing ETH shares and the first-hop graph](.github/assets/wallet-check.png)

*Demo with fictional transfers. The highlighted recipient received 17.91% of outgoing ETH. Its high-risk tag sets the wallet's score to 75/100.*

## Quick start

Use **Python 3.14** and Git. On Linux or macOS, clone the repository and activate a virtual environment.

```bash
git clone https://github.com/randomfish-svg/Open-Blockchain-AML.git
cd Open-Blockchain-AML
python3.14 -m venv .venv
source .venv/bin/activate
```

On **Windows PowerShell**, replace the last two commands with `py -3.14 -m venv .venv` and `.\.venv\Scripts\Activate.ps1`.

Choose **[Desktop](#desktop)** for the graphical app or **[Local API](#local-api)** for a headless server. Each runs independently.

On first launch, both modes automatically download [signed wallet labels](https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases) and sanctions lists. Allow about **9 GB of free space** for the current archive and database. Later launches use the installed labels while checking for updates in the background.

### Desktop

```bash
python -m pip install -r src/desktop/requirements.txt
python -m src.desktop
```

Wait for the wallet labels to finish downloading. Open **Sanctions** to see which lists are ready. For the example below, wait for **OFAC SDN** to load.

**Try a check without an API key.** In **AML Check → Wallet Check**, select **Ethereum**, paste the example address below and click **Check**.

```text
0x0330070fd38ec3bb94f58fa55d40368271e9e54a
```

If the address appears in your OFAC snapshot, the result is **Direct sanctions · 100**. A direct sanctions match skips the transfer lookup.

## Networks

| Network | Transfer history | Indexer key |
| --- | --- | --- |
| Bitcoin | Blockchain.info with Blockstream Esplora as a fallback | None |
| Litecoin | Litecoin Space, up to 75 confirmed transactions | None |
| TRON | TronGrid, confirmed direct TRX and USDT transfers | Optional |
| TON | TON Center, finalized TON and USDT transfers | Optional |
| Ethereum, Polygon, Arbitrum One | Etherscan | Required for history |
| Base, Optimism, BNB Smart Chain, Avalanche C-Chain | Alchemy | Required for history |

Bitcoin and Litecoin checks cover confirmed transactions only. Private Litecoin MWEB transfers are outside the scope of the check. TRON excludes internal transfers. TON accepts friendly and raw mainnet addresses and reads up to three pages of 1,000 actions each.

Checks and reports are stored locally in SQLite. When you request transfer history, the indexer receives the wallet address. In **Graph Intelligence**, double-click a wallet to expand its connections. Drag nodes to rearrange the graph and scroll to zoom.

## Indexer keys

**Desktop** users can save keys in **Settings**. For the **local API**, set environment variables or copy [`.env.example`](.env.example) to `.env` in the project root. If you already have a `.env` file, edit it in place. Fill in only the keys you need, then restart the API.

| Variable | Provider |
| --- | --- |
| `OPENAML_ETHERSCAN_API_KEY` | Etherscan |
| `OPENAML_ALCHEMY_API_KEY` | Alchemy |
| `OPENAML_TRONGRID_API_KEY` | TronGrid (optional) |
| `OPENAML_TONCENTER_API_KEY` | TON Center (optional) |

The API uses the first non-empty key it finds for each provider, checking the process environment, then `.env`, then saved desktop settings. Keep `.env` private and leave keys out of wallet check requests.

## Sanctions updates

Both modes refresh lists every six hours while running. If a download fails, the app keeps the last saved list and retries in five minutes.

Sources include OFAC SDN, the EU, the UK, Japan MOF, France, Switzerland SECO and the EU Official Journal. Israeli NBCTF orders appear for review only and do not affect the score.

By default, the EU Official Journal, NBCTF and the SECO mirror use OpenSanctions feeds. Review the [feed usage terms](https://www.opensanctions.org/docs/bulk/) before deployment. To disable these downloads, set `OPENAML_OPENSANCTIONS=0` in the **process environment** before starting either mode. SECO then downloads directly from the Swiss source.

## Risk scores

The highest applicable sanctions, category or tag score wins. The **first hop** includes direct senders and recipients. A score inherited from a counterparty does not spread to the next hop.

| Result | How to read it |
| --- | --- |
| **100** | A sanctions match or a category or tag scored at 100. Check the reported source. |
| **1–99** | A scored category or tag matched the wallet or a direct counterparty. |
| **0** | No scored match in the data checked. This does not guarantee safety. |
| **Incomplete** | Missing data prevented a conclusion. The API returns `null` if no positive signal was found. |

A positive score can coexist with partial history. Review the limitations in the report. For Bitcoin and Litecoin, a shared transaction alone does not establish a payment between two addresses. Click the transaction count on a dashed link to inspect its inputs and outputs.

## Local API

After [creating the virtual environment](#quick-start), install the API dependencies and start the server. No desktop installation or manual sanctions import is required.

```bash
python -m pip install -r src/api/requirements.txt
python -m src.api
```

For later launches, activate the environment and run `python -m src.api`. The API shares settings and check history with the desktop app in the same project directory. It listens on `127.0.0.1:8000` without authentication. Keep it on localhost.

For networks that require a key, see [Indexer keys](#indexer-keys).

**Check readiness** from a second terminal on the same machine.

```bash
curl -i http://127.0.0.1:8000/health
```

During initial setup, `/health` and wallet checks return `503` until wallet labels and at least one sanctions list are available. When `/health` returns `200`, check `sanctions` for each list's record count and any update errors.

If the label download fails, check `labels.error`, resolve the issue and run `curl -X POST http://127.0.0.1:8000/api/v1/labels/retry`.

**Run a wallet check** in [Swagger UI](http://127.0.0.1:8000/docs) or use the Bash example below. For client integration, use the [OpenAPI schema](http://127.0.0.1:8000/openapi.json).

```bash
curl -X POST http://127.0.0.1:8000/api/v1/wallet/check \
  -H 'Content-Type: application/json' \
  -d '{"network":"Ethereum","address":"0x0330070fd38ec3bb94f58fa55d40368271e9e54a"}'
```

If OFAC lists the example address, expect `risk_score: 100` and `OFAC` in `direct_sources`. This direct match skips the transfer lookup. Other Ethereum checks may require an Etherscan key for transfer history.

### Reading the response

| Field | Meaning |
| --- | --- |
| `risk_score` | Highest score found across the wallet and its first hop. See [Risk scores](#risk-scores). |
| `direct_risk_score`, `first_hop_risk_score` | Scores for the wallet itself and its direct counterparties, respectively. |
| `direct_sources`, `first_hop_matches` | Sanctions lists matching the wallet or its counterparties. |
| `transaction_count` | Unique qualifying transactions analyzed in this check. On TON, multiple transfers in one trace count once. |
| `history_provider`, `history_note` | Where the history came from and which transfers the check covers. |
| `sanctions_note` | Indicates when the loaded lists contain no TON addresses. This alone does not make the score incomplete. |
| `limitations`, `labels_error` | Missing data, partial history or label lookup errors that affect the result. |

A `transaction_count` of `0` means the check found no qualifying transactions. It does not prove the address has never been used. A count of `null` means the lookup was skipped, history was unavailable or transaction IDs were missing.

---

[Apache 2.0 license](LICENSE) &nbsp; · &nbsp; [Wallet label releases](https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases) &nbsp; · &nbsp; [Report an issue](https://github.com/randomfish-svg/Open-Blockchain-AML/issues)
