from __future__ import annotations

from pathlib import Path

import pandas as pd

from fire_station_etl import config
from fire_station_etl.extraction.base import BaseFileProcessor
from fire_station_etl.extraction.transforms import (
    apply_coordinate_normalization,
    split_datetime_parts,
    standardize_columns,
    maybe_drop_header_like_first_row
)


class StandardColumnsProcessor(BaseFileProcessor):
    """Processor for files that already include a header row."""

    def process(self, df: pd.DataFrame, source_path: Path) -> pd.DataFrame:
        mapping = self.source_config.get("column_mapping", {})
        # drop row 0 if it appears to be a real header row
        out = standardize_columns(df, mapping)

        #print("POST-STANDARDIZE COLUMNS:")
        #print(out.columns.tolist())

        #print(out.head(5))

        out = maybe_drop_header_like_first_row(
            out,
            header_signature=self.source_config.get("optional_header_signature"),
        )
        out = split_datetime_parts(out, column="incident_datetime")
        out = apply_coordinate_normalization(out)

        out["source_file"] = source_path.name
        out["source_name"] = self.source_config.get("source_name", "unknown_source")

        for column in config.CANONICAL_COLUMNS:
            if column not in out.columns:
                out[column] = pd.NA

        return out[config.CANONICAL_COLUMNS].copy()
