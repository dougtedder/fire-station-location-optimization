from pathlib import Path

import pandas as pd
from decimal import Decimal, InvalidOperation



from fire_station_etl import config
from fire_station_etl.extraction.base import BaseFileProcessor
from fire_station_etl.extraction.transforms import (
    derive_incident_temporal_fields,
    standardize_columns,
    maybe_drop_header_like_first_row,
)

def excel_value_to_string(value):
    if pd.isna(value):
        return ""

    return str(value).strip()


def normalize_scaled_coordinate(value):
    if pd.isna(value):
        return pd.NA

    text = str(value).strip()

    if text == "":
        return pd.NA

    # remove Excel thousands separators
    text = text.replace(",", "")

    try:
        number = Decimal(text)
    except InvalidOperation:
        return pd.NA

    # handle dispatch coordinates stored as scaled integers
    # Example: -70436080 -> -70.436080
    if abs(number) > 1000:
        number = number / Decimal("1000000")

    # preserve six decimal places as a string
    return f"{number:.6f}"

class HeaderlessDispatchProcessor(BaseFileProcessor):
    def process(self, df: pd.DataFrame, source_path: Path) -> pd.DataFrame:
        
        df = maybe_drop_header_like_first_row(
            df,
            header_signature=self.source_config.get("optional_header_signature"),
        ) 
        
        out = standardize_columns(
            df,
            self.source_config.get("column_mapping", {}),
        )

        # Normalize scaled X/Y coordinates after positional column mapping
        for coord_col in ["longitude", "latitude"]:
            if coord_col in out.columns:
                out[coord_col] = out[coord_col].map(normalize_scaled_coordinate).astype("string")
        
        temporal = derive_incident_temporal_fields(out["incident_datetime"])
        out["incident_datetime"] = temporal["incident_datetime"]
        out["incident_date"] = temporal["incident_date"]
        out["incident_time"] = temporal["incident_time"]

        apparatus_config = self.source_config.get("apparatus_config")
        if apparatus_config:
            start_index = apparatus_config["start_index"]
            primary_prefixes = tuple(apparatus_config.get("primary_prefixes", ["GO"]))

            apparatus_block = df.iloc[:, start_index:]

            primary_values = []
            external_values = []
            all_values = []

            metadata_cols = {"source_sheet"}
            
            for _, row in apparatus_block.iterrows():
                #print(row)
                primary_jurisdiction = []
                external = []
                all_units = []

                apparatus_values = row.drop(labels=metadata_cols, errors="ignore").dropna()
                #for value in row.dropna():
                for value in apparatus_values:
                    unit = str(value).strip()
                    if not unit:
                        continue

                    all_units.append(unit)

                    if unit.startswith(primary_prefixes):
                        primary_jurisdiction.append(unit)
                    else:
                        external.append(unit)
                        #print(unit)

                primary_values.append(", ".join(primary_jurisdiction) if primary_jurisdiction else pd.NA)
                external_values.append(", ".join(external) if external else pd.NA)
                all_values.append(", ".join(all_units) if all_units else pd.NA)

            out[apparatus_config["primary_output_col"]] = primary_values
            out[apparatus_config["external_output_col"]] = external_values
            out[apparatus_config["all_output_col"]] = all_values

        out["call_type_standard"] = out["call_type_raw"]
        out["source_file"] = source_path.name
        out["source_name"] = self.source_config.get("source_name", "unknown_source")

        for column in config.CANONICAL_COLUMNS:
            if column not in out.columns:
                out[column] = pd.NA

        return out[config.CANONICAL_COLUMNS].copy()