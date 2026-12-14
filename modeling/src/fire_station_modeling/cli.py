"""Command-line entry point for the modeling pipeline.

Usage::

    python -m fire_station_modeling.cli run [--no-cache]

The ``run`` subcommand invokes :func:`fire_station_modeling.pipeline.run_full_analysis`
and writes every shipped output under ``Results/``. Pass ``--no-cache`` to
force a fresh computation of the drive-time matrix even when a cached copy
exists.
"""
from __future__ import annotations

import argparse

from fire_station_modeling.pipeline import run_full_analysis


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fire_station_modeling.cli",
        description="Fire station location optimization pipeline.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run",
        help="Run the full modeling pipeline end-to-end.",
    )
    run_parser.add_argument(
        "--no-cache",
        action="store_true",
        help=(
            "Force re-computation of the drive-time matrix even if a cached "
            "copy is on disk."
        ),
    )

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "run":
        run_full_analysis(use_cache=not args.no_cache)


if __name__ == "__main__":
    main()
