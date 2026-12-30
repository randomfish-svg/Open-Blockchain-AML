import csv
import lzma
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from .ch.parser import SECO_XML, parse_switzerland
from .common import ParseResult
from .eu.parser import EU_SANCTIONS_URL, parse_eu_crypto_addresses
from .eu_oj import parser as eu_oj
from .fr.parser import FRENCH_REGISTER, parse_france
from .jp.parser import MOF_INDEX, current_csv, parse_japan
from .nbctf import parser as nbctf
from .ofac.parser import OFAC_SDN_ADVANCED_URL, parse_ofac_crypto_addresses
from .opensanctions import BASE_URL, OPENSANCTIONS_ENABLED, verify_export
from .uk.parser import UK_SANCTIONS_URL, parse_uk_crypto_addresses

MAX_DOWNLOAD_ATTEMPTS = 6


@dataclass(frozen=True)
class SanctionsSource:
    name: str
    url: str
    parse: Callable[..., ParseResult]
    dataset: str | None = None
    resolve_url: Callable[[Path], str] | None = None

    def read(self, path: Path, **options) -> ParseResult:
        try:
            return self.parse(path, **options)
        except (csv.Error, EOFError, lzma.LZMAError, zlib.error) as error:
            raise ValueError(f"Invalid {self.name} file.") from error

    def download(
        self, cancelled: Callable[[], bool] = lambda: False, **options,
    ) -> ParseResult:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "addresses"
            url = self.url
            if self.resolve_url:
                download_file(url, path, cancelled)
                url = self.resolve_url(path)
            index = Path(folder) / "index.json"
            if self.dataset:
                download_file(f"{BASE_URL}/{self.dataset}/index.json", index, cancelled)
            download_file(url, path, cancelled)
            if self.dataset:
                verify_export(path, index, self.dataset, url.rsplit("/", 1)[-1])
            return self.read(path, **options)


def download_file(url: str, path: Path, cancelled: Callable[[], bool]) -> None:
    request = Request(url)
    size = None
    etag = ""
    with path.open("wb") as output:
        for attempt in range(MAX_DOWNLOAD_ATTEMPTS):
            if cancelled():
                raise InterruptedError
            offset = output.tell()
            with urlopen(request, timeout=30) as response:
                if attempt == 0:
                    if response.status != 200:
                        raise OSError("Expected a complete sanctions list.")
                    etag = response.headers.get("ETag", "")
                    length = response.headers.get("Content-Length")
                    size = int(length) if length is not None else None
                elif (
                    size is None or response.status != 206 or response.headers.get("ETag") != etag
                    or response.headers.get("Content-Range") != f"bytes {offset}-{size - 1}/{size}"
                ):
                    raise OSError("Cannot resume the same sanctions list.")
                while chunk := response.read(1024 * 1024):
                    if cancelled():
                        raise InterruptedError
                    if output.tell() + len(chunk) > 256 * 1024 * 1024:
                        raise ValueError("The sanctions download exceeds 256 MiB.")
                    output.write(chunk)
            if size is None or output.tell() == size:
                return
            if output.tell() <= offset or output.tell() > size or not etag.startswith('"'):
                break
            request = Request(url, headers={"Range": f"bytes={output.tell()}-", "If-Range": etag})
        raise OSError(f"Incomplete download: received {output.tell()} of {size} bytes.")


SOURCES = {
    "OFAC": SanctionsSource("OFAC SDN", OFAC_SDN_ADVANCED_URL, parse_ofac_crypto_addresses),
    "EU": SanctionsSource("European Union", EU_SANCTIONS_URL, parse_eu_crypto_addresses),
    "UK": SanctionsSource("United Kingdom", UK_SANCTIONS_URL, parse_uk_crypto_addresses),
    "JP": SanctionsSource("Japan MOF", MOF_INDEX, parse_japan, resolve_url=current_csv),
    "FR": SanctionsSource("France asset freeze register", FRENCH_REGISTER, parse_france),
    "CH": SanctionsSource("Switzerland SECO", SECO_XML, parse_switzerland),
}

if OPENSANCTIONS_ENABLED:
    SOURCES.update({
        "CH": SanctionsSource(
            "Switzerland SECO",
            f"{BASE_URL}/ch_seco_sanctions/source.xml.xz", parse_switzerland, "ch_seco_sanctions",
        ),
        "EU_OJ": SanctionsSource(
            "EU Official Journal",
            f"{BASE_URL}/{eu_oj.DATASET}/entities.ftm.json", eu_oj.parse_eu_journal, eu_oj.DATASET,
        ),
        "NBCTF": SanctionsSource(
            "Israel NBCTF (review only)",
            f"{BASE_URL}/{nbctf.DATASET}/entities.ftm.json", nbctf.parse_nbctf, nbctf.DATASET,
        ),
    })
