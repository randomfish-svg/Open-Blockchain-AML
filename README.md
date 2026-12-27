![Open Blockchain AML — Wallet screening and transaction graphs](.github/assets/overview.svg)

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> &nbsp; · &nbsp;
  <a href="#networks">Networks</a> &nbsp; · &nbsp;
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

Choose [Desktop](#desktop) for the graphical app or [Local API](#local-api) for a server.

Both modes download [signed wallet labels](https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases) on first launch. Allow about **9 GB of free space** for the current archive and database. Later launches use the installed labels while checking for updates in the background.

### Desktop

```bash
python -m pip install -r src/desktop/requirements.txt
python -m src.sanctions ofac --download
python -m src.desktop
```

For desktop-only use, repeat the import command to refresh OFAC. Replace `ofac` with `eu` or `uk` to add another list. If the local API already manages these lists in the same project directory, skip the import.

**Try a check without an API key.** In **AML Check → Wallet Check**, select **Ethereum**, paste the example address below and click **Check**.

```text
0x0330070fd38ec3bb94f58fa55d40368271e9e54a
```

If the address appears in your OFAC snapshot, the result is **Direct sanctions · 100**. A direct sanctions match skips the transfer lookup.

## Networks

| Network | Transfer history | Setup |
| --- | --- | --- |
| Bitcoin | Blockchain.info and Blockstream Esplora | No key required |
| Ethereum, Polygon, Arbitrum One | Etherscan | Add a key in **Settings** |
| Base, Optimism, BNB Smart Chain, Avalanche C-Chain | Alchemy | Add a key in **Settings** |
| TRON | Direct address checks only | No key required |

Checks and reports are stored locally in SQLite. When you request transfer history, the indexer receives the wallet address. In **Graph Intelligence**, double-click a wallet to expand its connections. Drag nodes to rearrange the graph and scroll to zoom.

## Risk scores

The highest applicable sanctions, category or tag score wins. The **first hop** includes direct senders and recipients. A score inherited from a counterparty does not spread to the next hop.

| Result | How to read it |
| --- | --- |
| **100** | A sanctions match or a category or tag scored at 100. Check the reported source. |
| **1–99** | A scored category or tag matched the wallet or a direct counterparty. |
| **0** | No scored match in the data checked. This does not guarantee safety. |
| **Incomplete** | Missing data prevented a conclusion. The API returns `null` if no positive signal was found. |

A positive score can coexist with partial history. Review the limitations in the report. For Bitcoin, a shared transaction alone does not establish a payment between two addresses. Click the transaction count on a dashed link to inspect its inputs and outputs.

## Local API

After [creating the virtual environment](#quick-start), install the API dependencies and start the server. No desktop installation or manual sanctions import is required.

```bash
python -m pip install -r src/api/requirements.txt
python -m src.api
```

For later launches, activate the environment and run `python -m src.api`. The API shares settings and check history with the desktop app in the same project directory. It listens on `127.0.0.1:8000` without authentication. Keep it on localhost.

The server downloads missing OFAC, EU and UK lists at startup and refreshes each list every six hours while running. If an update fails, it keeps the last saved list and retries in five minutes.

**Check readiness** from a second terminal on the same machine.

```bash
curl -i http://127.0.0.1:8000/health
```

During initial setup, `/health` and wallet checks return `503` until wallet labels and at least one sanctions list are available. When `/health` returns `200`, check `sanctions` for each list's record count and any update errors.

If the label download fails, check `labels.error`, resolve the issue and run `curl -X POST http://127.0.0.1:8000/api/v1/labels/retry`.

**Run a wallet check** in [Swagger UI](http://127.0.0.1:8000/docs) or with curl. For client integration, use the [OpenAPI schema](http://127.0.0.1:8000/openapi.json).

```bash
curl -X POST http://127.0.0.1:8000/api/v1/wallet/check \
  -H 'Content-Type: application/json' \
  -d '{"network":"Ethereum","address":"0x0330070fd38ec3bb94f58fa55d40368271e9e54a"}'
```

If OFAC lists the example address, expect `risk_score: 100` and `OFAC` in `direct_sources`. This direct match skips the transfer lookup. Other Ethereum checks may require an Etherscan key for transfer history.

Read `direct_risk_score` and `first_hop_risk_score` alongside the final `risk_score`. Check `direct_sources`, `limitations` and `labels_error` for context.

---

[Apache 2.0 license](LICENSE) &nbsp; · &nbsp; [Wallet label releases](https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases) &nbsp; · &nbsp; [Report an issue](https://github.com/randomfish-svg/Open-Blockchain-AML/issues)
