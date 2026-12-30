import argparse
import json
import sqlite3
from http.client import HTTPException
from pathlib import Path
from xml.etree.ElementTree import ParseError

from .sources import SOURCES
from .storage import DATABASE_PATH, save_addresses


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import crypto addresses from a sanctions list into SQLite.",
        epilog=(
            "Example: python -m src.sanctions jp --download. "
            "Set OPENAML_OPENSANCTIONS=0 to disable EU Official Journal, Israel NBCTF and the SECO mirror. "
            "Commercial users need an OpenSanctions license. See https://www.opensanctions.org/docs/bulk/"
        ),
    )
    sources = parser.add_subparsers(dest="source", required=True)
    for code, source in SOURCES.items():
        command = sources.add_parser(code.lower(), help=source.name)
        input_group = command.add_mutually_exclusive_group(required=True)
        input_group.add_argument("--file", "--xml", type=Path, help="Read a local source file.")
        input_group.add_argument(
            "--download", action="store_true", help="Download the latest source file.",
        )
        if code == "OFAC":
            command.add_argument(
                "--evm-mode", choices=("evm", "eth"), default="evm",
                help="Chain label for EVM addresses (default: evm).",
            )
            command.add_argument(
                "--drop-unknown", dest="keep_unknown", action="store_false",
                help="Skip addresses whose blockchain could not be identified.",
            )
        elif code in ("EU", "UK"):
            command.add_argument(
                "--strict", action="store_true",
                help="Check the checksum of supported Base58 addresses.",
            )

    args = parser.parse_args()
    code = args.source.upper()
    source = SOURCES[code]
    if code == "OFAC":
        options = {"evm_mode": args.evm_mode, "keep_unknown": args.keep_unknown}
    elif code in ("EU", "UK"):
        options = {"strict": args.strict}
    else:
        options = {}
    try:
        if args.download:
            records, stats = source.download(**options)
            save_addresses(records, snapshot_source=code)
        else:
            records, stats = source.read(args.file, **options)
            save_addresses(records)
    except (OSError, HTTPException, ParseError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Could not import {args.source} sanctions: {error}\n")

    print(json.dumps({"source": args.source, "database": str(DATABASE_PATH), **stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
