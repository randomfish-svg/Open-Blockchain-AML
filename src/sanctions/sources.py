from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from .common import SanctionAddress
from .eu.parser import EU_SANCTIONS_URL, parse_eu_crypto_addresses
from .ofac.parser import OFAC_SDN_ADVANCED_URL, parse_ofac_crypto_addresses
from .uk.parser import UK_SANCTIONS_URL, parse_uk_crypto_addresses

MAX_DOWNLOAD_ATTEMPTS = 6


@dataclass(frozen=True)
class SanctionsSource:
    name: str
    url: str
    parse: Callable[..., tuple[list[SanctionAddress], dict]]

    def download(
        self, cancelled: Callable[[], bool] = lambda: False, **options,
    ) -> tuple[list[SanctionAddress], dict]:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sanctions.xml"
            download_xml(self.url, path, cancelled)
            return self.parse(path, **options)


def download_xml(url: str, path: Path, cancelled: Callable[[], bool]) -> None:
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
}
