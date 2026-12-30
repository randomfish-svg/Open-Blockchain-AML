import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ..core.first_hop import CategoryMatch, TagMatch
from ..core.wallet import WALLET_NETWORKS, InvalidWalletError
from ..sanctions import SanctionsUnavailableError, storage
from ..services.aml_check import analyze_wallet
from ..services.first_hop import IndexerUnavailableError
from ..services.label_sync import LabelStatus, LabelSync
from ..services.sanctions_sync import ListStatus, SanctionsSync
from ..services.settings import indexer_key_overrides
from .config import KEY_HELP, NETWORK_KEY_VARIABLES, load_indexer_keys

logger = logging.getLogger("uvicorn.error")


def log_label_status(status: LabelStatus) -> None:
    if status.error:
        logger.warning("%s %s", status.message, status.error)
    elif status.percent is None:
        logger.info(status.message)
    elif status.percent % 10 == 0:
        logger.info("%s: %d%%", status.message, status.percent)


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.indexer_keys = load_indexer_keys()
    labels = LabelSync(log_label_status)
    sanctions = SanctionsSync(storage.DATABASE_PATH)
    application.state.label_sync = labels
    application.state.sanctions_sync = sanctions
    try:
        labels.start()
        sanctions.start()
        yield
    finally:
        del application.state.indexer_keys
        await asyncio.gather(asyncio.to_thread(labels.stop), asyncio.to_thread(sanctions.stop))


app = FastAPI(
    title="Open Blockchain AML",
    lifespan=lifespan,
    description=(
        "Local wallet screening. Checks are saved in the desktop history. "
        "Wallet labels and sanctions lists download automatically. Check /health for progress. "
        "OFAC, EU, UK, Japan, France and Switzerland refresh every six hours. "
        "Set OPENAML_OPENSANCTIONS=0 to disable EU Official Journal, NBCTF and the SECO mirror. "
        "Commercial use of these feeds requires an OpenSanctions license (https://www.opensanctions.org/docs/bulk/). "
        "Checks require wallet labels and at least one sanctions list. See limitations for missing lists and failed updates. "
        "\n\n### Transfer history\n"
        "Set indexer keys in the server environment or copy `.env.example` to `.env` in the project root. "
        "Restart the API after changes. Non-empty environment variables take priority over `.env`, "
        "then saved desktop keys. Keep keys out of API requests.\n\n"
        f"{KEY_HELP}\n\n"
        "TON Center works without a key. TON checks cover finalized TON and USDT transfer actions "
        "in up to three pages of 1,000 actions. Friendly and raw mainnet addresses are accepted. "
        "TRON works without a key. TronGrid checks confirmed direct TRX and USDT transfers "
        "in up to three requests. Internal transfers and other tokens are excluded. "
        "Bitcoin and Litecoin use "
        "public indexers without API keys. Litecoin Space returns up to 75 confirmed "
        "transactions per check. Private MWEB transfers are excluded."
    ),
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


class WalletRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    network: str = Field(
        description="Supported networks include " + ", ".join(WALLET_NETWORKS) + ".",
        examples=["Ethereum"],
    )
    address: str = Field(
        description="TON addresses are normalized to the non-bounceable, URL-safe mainnet form.",
        examples=["0x0330070fd38ec3bb94f58fa55d40368271e9e54a", "UQAYTKopJhRXyLLTaqWsRG1SRdTn-q0uAKP6OZaVH1nUsCdn"],
    )


class WalletResult(BaseModel):
    network: str
    address: str
    risk_score: int | None
    direct_risk_score: int | None
    first_hop_risk_score: int | None
    entity: str | None
    category: str | None
    category_risk_score: int | None = Field(
        description="Risk assigned to the checked wallet's category, if configured."
    )
    role: str | None
    tags: dict[str, int | None] = Field(description="Assigned entity tags and their default risk scores.")
    is_sanctioned: bool = Field(
        description=(
            "The checked wallet's entity has a sanctions tag. False means no such tag was found, "
            "including when the entity is unknown or labels are unavailable. See entity and labels_error."
        ),
    )
    sanctioned: bool = Field(description="The checked address appears on a loaded sanctions list.")
    nbctf_orders: list[str] = Field(
        description="Active Israeli seizure or forfeiture orders for this wallet. Review only, no score impact."
    )
    direct_sources: list[str]
    sanctions_note: str = Field(
        description="Indicates when the loaded lists contain no addresses for this network. Does not change the score."
    )
    first_hop_matches: dict[str, list[str]] = Field(description="Sanctions lists by counterparty address.")
    first_hop_category_matches: dict[str, CategoryMatch] = Field(
        description="Category risk by direct counterparty. Directions are relative to the wallet."
    )
    first_hop_tag_matches: dict[str, TagMatch] = Field(
        description="Scored entity tags by direct counterparty."
    )
    history_checked: bool
    history_provider: str
    history_note: str
    transaction_count: int | None = Field(
        ge=0,
        description=(
            "Unique transactions analyzed in this check across both directions. "
            "Counts confirmed Bitcoin and Litecoin transactions, confirmed direct TRX and USDT transfers "
            "on TRON and EVM transactions with eligible transfers. "
            "On TON, counts unique traces containing eligible transfers. One trace can include several actions. "
            "Zero means no qualifying transactions were found. Null means history was skipped, "
            "unavailable or missing transaction IDs. See limitations for partial history."
        ),
    )
    limitations: list[str]
    labels_error: str
    save_error: str


class Health(BaseModel):
    status: str
    labels: LabelStatus
    sanctions: dict[str, ListStatus] = Field(description="Last successful updates use Unix seconds.")


@app.get("/health", responses={503: {"model": Health, "description": "Screening data is not ready"}})
async def health(request: Request, response: Response) -> Health:
    labels = request.app.state.label_sync.status
    sanctions = request.app.state.sanctions_sync
    status = "ok"
    if not labels.ready or not sanctions.ready:
        response.status_code = 503
        labels_failed = not labels.ready and labels.error
        status = "error" if labels_failed or sanctions.failed else "loading"
    return Health(status=status, labels=labels, sanctions=sanctions.status.copy())


@app.post("/api/v1/labels/retry")
async def retry_labels(request: Request) -> LabelStatus:
    """Retry a failed label download without restarting the server."""
    sync = request.app.state.label_sync
    if sync.status.error:
        sync.start()
    return sync.status


@app.post("/api/v1/wallet/check", responses={503: {"description": "Screening unavailable"}})
def check_wallet(wallet: WalletRequest, request: Request) -> WalletResult:
    """Check the address and, when available, its first-hop counterparties.

    A direct sanctions match skips history lookup. Direct and first-hop sanctions
    matches score 100. The highest sanctions, category or tag score across the
    wallet and its direct senders and recipients wins. Inherited scores and
    possible multi-input links do not propagate. A positive score reflects known
    evidence even with partial data. Zero means no match in the available data.
    See sanctions_note for address coverage on this network. A null score means
    the check was incomplete or skipped. See limitations and labels_error.
    """
    labels = request.app.state.label_sync.status
    if not labels.ready:
        if labels.error:
            raise HTTPException(503, f"{labels.error} Retry with POST /api/v1/labels/retry.")
        raise HTTPException(
            503, "Wallet labels are loading. Check /health for progress.", headers={"Retry-After": "5"},
        )
    sanctions = request.app.state.sanctions_sync
    if not sanctions.ready:
        raise HTTPException(
            503, "Sanctions lists are unavailable. Check /health for progress.", headers={"Retry-After": "5"},
        )
    token = indexer_key_overrides.set(request.app.state.indexer_keys)
    try:
        report = analyze_wallet(wallet.address, wallet.network, sanctions_limitations=sanctions.limitations())
    except InvalidWalletError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except IndexerUnavailableError as error:
        variable = NETWORK_KEY_VARIABLES[wallet.network.lower()]
        raise HTTPException(
            status_code=503,
            detail=(
                f"Check {variable} in the server environment or .env and restart the API, "
                "or update the saved key in desktop Settings."
            ),
        ) from error
    except SanctionsUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    finally:
        indexer_key_overrides.reset(token)

    label = report.wallet_label
    return WalletResult(
        network=wallet.network,
        address=report.address,
        risk_score=report.score,
        direct_risk_score=report.direct_risk_score,
        first_hop_risk_score=report.first_hop_risk_score,
        entity=label.entity if label else None,
        category=label.category if label else None,
        category_risk_score=report.category_risk_score,
        role=label.role if label else None,
        tags=label.tags if label else {},
        is_sanctioned=report.is_sanctioned,
        sanctioned=bool(report.direct_sources),
        direct_sources=sorted(report.direct_sources),
        sanctions_note=report.sanctions_note,
        nbctf_orders=report.nbctf_orders,
        first_hop_matches={peer: sorted(names) for peer, names in report.matches.items()},
        first_hop_category_matches=report.category_matches,
        first_hop_tag_matches=report.tag_matches,
        history_checked=report.history_checked,
        history_provider=report.history_provider,
        history_note=report.history_note,
        transaction_count=report.transaction_count,
        limitations=report.limitations,
        labels_error=report.labels_error,
        save_error=report.save_error,
    )
