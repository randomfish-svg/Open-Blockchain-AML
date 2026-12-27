from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ..core.first_hop import CategoryMatch, TagMatch
from ..core.wallet import WALLET_NETWORKS, InvalidWalletError
from ..sanctions import SanctionsUnavailableError
from ..services.aml_check import analyze_wallet
from ..services.first_hop import IndexerUnavailableError

app = FastAPI(
    title="Open Blockchain AML",
    description=(
        "Local wallet screening. Checks are saved in the desktop history. "
        "Load a sanctions list with `python -m src.sanctions ofac --download` before "
        "your first check. EVM transfer history uses the indexer keys in Settings."
    ),
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


class WalletRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    network: str = Field(
        description="Supported networks include " + ", ".join(WALLET_NETWORKS) + ".",
        examples=["Ethereum"],
    )
    address: str = Field(examples=["0x0330070fd38ec3bb94f58fa55d40368271e9e54a"])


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
    sanctioned: bool = Field(description="The checked address appears on a loaded sanctions list.")
    direct_sources: list[str]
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
    limitations: list[str]
    labels_error: str
    save_error: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/wallet/check", responses={503: {"description": "Screening unavailable"}})
def check_wallet(wallet: WalletRequest) -> WalletResult:
    """Check the address and, when available, its first-hop counterparties.

    A direct sanctions match skips history lookup. Direct and first-hop sanctions
    matches score 100. The highest sanctions, category or tag score across the
    wallet and its direct senders and recipients wins. Inherited scores and
    possible Bitcoin links do not propagate. A positive score reflects known
    evidence even with partial data. Zero means no match. A null score means
    the check was incomplete or skipped. See limitations and labels_error.
    """
    try:
        report = analyze_wallet(wallet.address, wallet.network)
    except InvalidWalletError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except IndexerUnavailableError as error:
        raise HTTPException(
            status_code=503, detail="Check the indexer API key in desktop Settings and retry."
        ) from error
    except SanctionsUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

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
        sanctioned=bool(report.direct_sources),
        direct_sources=sorted(report.direct_sources),
        first_hop_matches={peer: sorted(names) for peer, names in report.matches.items()},
        first_hop_category_matches=report.category_matches,
        first_hop_tag_matches=report.tag_matches,
        history_checked=report.history_checked,
        history_provider=report.history_provider,
        history_note=report.history_note,
        limitations=report.limitations,
        labels_error=report.labels_error,
        save_error=report.save_error,
    )
