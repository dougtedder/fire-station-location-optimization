from __future__ import annotations

import argparse
import logging
from pathlib import Path

from fire_station_etl.logging_utils import configure_logging
from fire_station_etl.pipeline import extract_and_combine
from fire_station_etl.pipeline import extract_and_build_master, extract_and_combine


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fire Station Location Optimizer command line interface.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract_parser = subparsers.add_parser(
        "extract",
        help="Extract, standardize, and combine raw source files.",
    )
    extract_parser.add_argument(
        "--input-dir",
        type=Path,
        default=None,
        help="Directory containing raw input files.",
    )
    extract_parser.add_argument(
        "--output-file",
        type=Path,
        default=None,
        help="Path to the combined output CSV.",
    )

    # add command to build the incident master dataset
    master_parser = subparsers.add_parser(
        "build-master",
        help="Extract, combine, and build the one-row-per-incident master dataset.",
    )
    master_parser.add_argument(
        "--input-dir",
        type=Path,
        default=None,
        help="Directory containing raw input files.",
    )
    master_parser.add_argument(
        "--combined-output-file",
        type=Path,
        default=None,
        help="Path to the intermediate combined staging CSV.",
    )
    master_parser.add_argument(
        "--master-output-file",
        type=Path,
        default=None,
        help="Path to the final incident master CSV.",
    )

    return parser



def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "extract":
        extract_and_combine(
            input_dir=args.input_dir,
            output_file=args.output_file,
        )

    # handle the new build-master command
    elif args.command == "build-master":
        extract_and_build_master(
            input_dir=args.input_dir,
            combined_output_file=args.combined_output_file,
            master_output_file=args.master_output_file,
        )

if __name__ == "__main__":
    main()
