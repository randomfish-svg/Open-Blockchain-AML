import lzma
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from ..common import ParseResult, listed_addresses, stats_for_records

SECO_XML = (
    "https://www.sesam.search.admin.ch/sesam-search-web/pages/"
    "downloadXmlGesamtliste.xhtml?lang=de&action=downloadXmlGesamtlisteAction"
)


def parse_switzerland(path: Path) -> ParseResult:
    with path.open("rb") as stream:
        if stream.peek(6).startswith(b"\xfd7zXZ\x00"):
            with lzma.open(stream) as archive:
                data = archive.read(128 * 1024 * 1024 + 1)
            if len(data) > 128 * 1024 * 1024:
                raise ValueError("Unexpected SECO export size.")
            return read_targets(BytesIO(data))
        return read_targets(stream)


def read_targets(stream: BinaryIO) -> ParseResult:
    events = ET.iterparse(stream, events=("start", "end"))
    _, root = next(events)
    if root.tag != "swiss-sanctions-list" or root.get("list-type") != "whole-list":
        raise ValueError("Expected a complete SECO list.")
    records = {}
    depth = 0
    for event, target in events:
        if event == "start":
            depth += 1
            continue
        depth -= 1
        # The modification history contains previous copies of entire targets.
        if depth or target.tag != "target":
            continue
        reference = target.get("ssid")
        if not reference:
            raise ValueError("Missing SECO target ID.")
        for note in target.findall("./*/other-information"):
            text = note.text or ""
            if "wallet address" in text.lower():
                for record in listed_addresses(text, "CH", "ch:" + reference):
                    records[record.chain, record.address] = record
        target.clear()
    result = list(records.values())
    return result, stats_for_records(result)
