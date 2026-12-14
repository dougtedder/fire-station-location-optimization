from __future__ import annotations

import logging
from pathlib import Path
from collections import defaultdict
import pandas as pd

from fire_station_etl import config
from fire_station_etl.extraction.registry import get_processor_for_file
from fire_station_etl.extraction.transforms import apply_imputation_rules
from fire_station_etl.io.excel_loader import load_tabular_file
from fire_station_etl.io.file_discovery import discover_input_files
from fire_station_etl.extraction.transforms import apply_imputation_rules, add_apparatus_count_columns
from fire_station_etl.extraction.incident_master import build_incident_master
from fire_station_etl.config import SOURCE_FILE_CONFIGS

logger = logging.getLogger(__name__)



def extract_and_combine(
    input_dir: Path | None = None,
    output_file: Path | None = None,
) -> pd.DataFrame:
    input_dir = input_dir or config.RAW_INPUT_DATA_DIR
    output_file = output_file or (config.MODEL_INPUT_DATA_DIR / config.OUTPUT_FILE_NAME)

    files = discover_input_files(input_dir)
    if not files:
        raise FileNotFoundError(f"No supported input files found in: {input_dir}")

    logger.info("Discovered %s input files", len(files))

    processed_sources = defaultdict(list)
    frames: list[pd.DataFrame] = []
    for path in files:
        processor, source_config = get_processor_for_file(path)

        # skip files that do not match a configured source
        if source_config["source_name"] == "unknown_source":
            print(f"Skipping unmatched file: {path.name}")
            continue

        logger.info(
            "Processing file '%s' using source '%s'",
            path.name,
            source_config.get("source_name", "unknown_source"),
        )
        raw_df = load_tabular_file(path, reader_config=source_config.get("reader", {}))
        df = load_tabular_file(path, source_config.get("reader"))

        processed_df = processor.process(raw_df, path)
        processed_sources[source_config["source_name"]].append(processed_df)
        frames.append(processed_df)

    combined = pd.concat(frames, ignore_index=True)

    # derive apparatus-related count columns after all rows are assembled
    combined = add_apparatus_count_columns(combined)

    combined = apply_imputation_rules(combined, config.IMPUTATION_RULES)

    source_tables = {}
    for source_name, frames in processed_sources.items():
        if frames:
            # Keep a normalized dataframe per source file type
            source_tables[source_name] = pd.concat(frames, ignore_index=True)

    output_file.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output_file, index=False)
    logger.info("Wrote combined dataset to %s", output_file)

    return combined, source_tables

def enrich_incident_response_detail_output(detail_df: pd.DataFrame, master_df: pd.DataFrame) -> pd.DataFrame:
    detail = detail_df.copy()
    main = master_df.copy()

    # normalize join key on both sides
    detail["incident_number"] = detail["incident_number"].astype("string").str.strip()
    main["incident_number"] = main["incident_number"].astype("string").str.strip()

    # select incident-level fields to bring from main output
    enrich_cols = [
        "incident_number",
        "incident_date",
        "incident_time",
        "dispatch_run_number",
    ]

    enrich_cols = [col for col in enrich_cols if col in main.columns]

    # ensure one row per incident before joining to apparatus-level detail
    main_lookup = (
        main.loc[:, enrich_cols]
        .drop_duplicates(subset=["incident_number"])
    )

    # remove local versions so main values become authoritative
    cols_to_replace = [
        "incident_date",
        "incident_time",
        "dispatch_run_number",
    ]

    detail = detail.drop(
        columns=[col for col in cols_to_replace if col in detail.columns],
        errors="ignore",
    )

    # bring incident-level fields onto the detail rows
    detail = detail.merge(
        main_lookup,
        on="incident_number",
        how="left",
    )

    # stable row id within each incident
    detail = detail.sort_values(
        ["incident_number", "apparatus", "dispatch_datetime"],
        na_position="last",
    ).reset_index(drop=True)

    detail["response_detail_row_id"] = (
        detail.groupby("incident_number")
        .cumcount()
        .add(1)
    )

    return detail

def output_supporting_files(source_tables, master_df):
    source_config_by_name = {
        cfg["source_name"]: cfg
        for cfg in SOURCE_FILE_CONFIGS
    }


    for source_name, source_df in source_tables.items():
        source_config = source_config_by_name.get(source_name, {})
        output_config = source_config.get("output", {})

        if not output_config.get("enabled", False):
            continue

        output_name = output_config.get("name", source_name)

        # Make a copy so export shaping does not affect source_tables
        output_df = source_df.copy()

        # optionally enrich source-specific output before column trimming
        if source_name == "incident_response_detail":
            output_df = enrich_incident_response_detail_output(
                detail_df=output_df,
                master_df=master_df,
            )

        # restrict this output to the configured columns
        output_columns = output_config.get("columns")

        if output_columns:
            # only keep columns that exist after enrichment
            existing_columns = [col for col in output_columns if col in output_df.columns]
            output_df = output_df.loc[:, existing_columns]

        output_df.to_csv(
            config.MODEL_INPUT_DATA_DIR / f"{output_name}.csv",
            index=False,
        )


def extract_and_build_master(
    input_dir: Path | None = None,
    combined_output_file: Path | None = None,
    master_output_file: Path | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    input_dir = input_dir or config.RAW_INPUT_DATA_DIR
    combined_output_file = combined_output_file or (config.MODEL_INPUT_DATA_DIR / "combined_staging.csv")
    master_output_file = master_output_file or (config.MODEL_INPUT_DATA_DIR / "incident_master.csv")

    combined, source_tables = extract_and_combine(
        input_dir=input_dir,
        output_file=combined_output_file,
    )

    master = build_incident_master(combined)

    output_supporting_files(source_tables, master_df=master)

    master_output_file.parent.mkdir(parents=True, exist_ok=True)
    master.to_csv(master_output_file, index=False, float_format="%.8g")
    logger.info("Wrote incident master dataset to %s", master_output_file)

    return combined, master