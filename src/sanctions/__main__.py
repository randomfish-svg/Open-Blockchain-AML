import argparse
import json
import shutil
import sqlite3
import tempfile
from contextlib import ExitStack
from pathlib import Path
from urllib.request import urlopen
from xml.etree.ElementTree import ParseError

from .eu.parser import EU_SANCTIONS_URL, parse_eu_crypto_addresses
from .ofac.parser import OFAC_SDN_ADVANCED_URL, parse_ofac_crypto_addresses
from .storage import DATABASE_PATH, save_addresses
from .uk.parser import UK_SANCTIONS_URL, parse_uk_crypto_addresses


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import crypto addresses from a sanctions list into SQLite.",
        epilog="Example: python -m src.sanctions ofac --xml SDN_ADVANCED.XML",
    )
    sources = parser.add_subparsers(dest="source", required=True)
    for source, label, url, parse_addresses in (
        ("ofac", "OFAC SDN Advanced", OFAC_SDN_ADVANCED_URL, parse_ofac_crypto_addresses),
        ("eu", "European Union", EU_SANCTIONS_URL, parse_eu_crypto_addresses),
        ("uk", "United Kingdom", UK_SANCTIONS_URL, parse_uk_crypto_addresses),
    ):
        command = sources.add_parser(source, help=label)
        command.set_defaults(url=url, parse_addresses=parse_addresses)
        input_group = command.add_mutually_exclusive_group(required=True)
        input_group.add_argument("--xml", type=Path, help="Read a local sanctions XML file.")
        input_group.add_argument(
            "--download", action="store_true", help="Download the source XML.",
        )
        if source == "ofac":
            command.add_argument(
                "--evm-mode", choices=("evm", "eth"), default="evm",
                help="Chain label for EVM addresses (default: evm).",
            )
            command.add_argument(
                "--drop-unknown", dest="keep_unknown", action="store_false",
                help="Skip addresses whose blockchain could not be identified.",
            )
        else:
            command.add_argument(
                "--strict", action="store_true",
                help="Check the checksum of supported Base58 addresses.",
            )

    args = parser.parse_args()
    try:
        with ExitStack() as resources:
            xml_path = args.xml
            if xml_path is None:
                directory = resources.enter_context(tempfile.TemporaryDirectory())
                xml_path = Path(directory) / "sanctions.xml"
                with urlopen(args.url, timeout=120) as response, xml_path.open("wb") as output:
                    shutil.copyfileobj(response, output)

            if args.source == "ofac":
                records, stats = args.parse_addresses(
                    xml_path, evm_mode=args.evm_mode, keep_unknown=args.keep_unknown,
                )
            else:
                records, stats = args.parse_addresses(xml_path, strict=args.strict)

        save_addresses(records)
    except (OSError, ParseError, sqlite3.Error) as error:
        parser.exit(1, f"Could not import {args.source} sanctions: {error}\n")

    print(json.dumps({"source": args.source, "database": str(DATABASE_PATH), **stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
