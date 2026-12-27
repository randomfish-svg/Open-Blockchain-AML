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

Use **Python 3.14** and Git. The commands below run on Linux and macOS.

```bash
git clone https://github.com/randomfish-svg/Open-Blockchain-AML.git
cd Open-Blockchain-AML
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r src/desktop/requirements.txt
python -m src.sanctions ofac --download
python -m src.desktop
```

**Windows PowerShell** users can replace the two environment commands with `py -3.14 -m venv .venv` and `.\.venv\Scripts\Activate.ps1`. Then continue from the `pip install` step.

**Try a check without an API key.** In **AML Check → Wallet Check**, select **Ethereum**, paste the example address below and click **Check**.

```text
0x0330070fd38ec3bb94f58fa55d40368271e9e54a
```

If the address appears in your OFAC snapshot, the result is **Direct sanctions · 100**. A direct sanctions match skips the transfer lookup.

The desktop app downloads [signed wallet labels](https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases) on first launch. Allow several gigabytes of free space for the archive and database. Sanctions lists are separate. Repeat the import command to refresh OFAC, or replace `ofac` with `eu` or `uk` to add another list.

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

Open a second terminal in the project directory, activate the same virtual environment, then start the API.

```bash
python -m pip install -r src/api/requirements.txt
python -m src.api
```

The API listens on `127.0.0.1:8000` without authentication and shares the desktop app's settings and history. Keep it on localhost. Open the [interactive API docs](http://127.0.0.1:8000/docs) or run a check with curl.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/wallet/check \
  -H 'Content-Type: application/json' \
  -d '{"network":"Ethereum","address":"0x0330070fd38ec3bb94f58fa55d40368271e9e54a"}'
```

Read `direct_risk_score` and `first_hop_risk_score` alongside the final `risk_score`. Check `direct_sources`, `limitations` and `labels_error` for context.

---

[Apache 2.0 license](LICENSE) &nbsp; · &nbsp; [Wallet label releases](https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases) &nbsp; · &nbsp; [Report an issue](https://github.com/randomfish-svg/Open-Blockchain-AML/issues)
