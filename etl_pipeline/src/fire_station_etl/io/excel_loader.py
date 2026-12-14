from __future__ import annotations

from pathlib import Path

import pandas as pd
from copy import deepcopy
from io import StringIO
from pathlib import Path

def _normalize_header_value(value) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip().upper()


def _find_header_row(preview_df: pd.DataFrame, required_headers: set[str]) -> int:
    normalized_required = {header.strip().upper() for header in required_headers}

    for row_idx in range(len(preview_df)):
        row_values = {
            _normalize_header_value(value)
            for value in preview_df.iloc[row_idx].tolist()
            if _normalize_header_value(value)
        }

        if normalized_required.issubset(row_values):
            return row_idx

    raise ValueError(
        f"Could not find header row containing required headers: {sorted(required_headers)}"
    )


def is_legacy_xls(path) -> bool:
    """
    Returns True if the file has the legacy OLE .xls signature.

    Legacy .xls files usually start with:
    D0 CF 11 E0 A1 B1 1A E1
    """

    path = Path(path)

    with open(path, "rb") as file:
        header = file.read(8)

    return header.startswith(bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1"))


def read_excel_from_config(path, reader_config=None):
    """
    Reads an Excel file using the existing reader_config pattern.

    For legacy .xls files, this forces xlrd and suppresses common xlrd
    structural warnings such as:

        WARNING *** file size (...) not 512 + multiple of sector size (512)

    Existing reader_config values are preserved.
    """

    path = Path(path)

    # copy config so we do not mutate the original config object
    config = deepcopy(reader_config or {})

    # only apply special handling to true legacy .xls files
    if is_legacy_xls(path):
        # xlrd is the correct engine for old-style .xls files
        config.setdefault("engine", "xlrd")

        # engine_kwargs are passed to xlrd.open_workbook(...)
        engine_kwargs = deepcopy(config.get("engine_kwargs", {}) or {})

        # capture xlrd warnings instead of printing them repeatedly
        engine_kwargs.setdefault("logfile", StringIO())

        # tolerate minor workbook structure issues when xlrd supports it
        engine_kwargs.setdefault("ignore_workbook_corruption", True)

        config["engine_kwargs"] = engine_kwargs

    loaded = pd.read_excel(path, **config)

    return loaded

def load_tabular_file(path: Path, reader_config: dict | None = None) -> pd.DataFrame:
    """Load a CSV or Excel file using source-specific reader settings."""

    # make a copy so we can safely inject defaults and pop custom options
    reader_config = dict(reader_config or {})

    suffix = path.suffix.lower()

    # support optional header auto-detection for report-style Excel exports
    find_header_row = reader_config.pop("find_header_row", False)

    # required headers used to identify the real header row
    required_headers = set(reader_config.pop("required_headers", []))

    try:
        if suffix == ".csv":
            return pd.read_csv(path, **reader_config)

        if suffix == ".xls":
            # force xlrd for legacy Excel files
            reader_config.setdefault("engine", "xlrd")

        elif suffix in {".xlsx", ".xlsm"}:
            # force openpyxl for modern Excel files
            reader_config.setdefault("engine", "openpyxl")

        else:
            raise ValueError(f"Unsupported file type: {path}")

        # if header detection is requested, handle single-sheet and multi-sheet cases
        if find_header_row:
            preview_reader_config = dict(reader_config)

            # read without headers so we can inspect raw rows
            preview_reader_config["header"] = None

            # only scan the top section of the sheet
            preview_reader_config["nrows"] = 25

            #print(preview_reader_config)
            #preview_loaded = pd.read_excel(path, **preview_reader_config)
            preview_loaded = read_excel_from_config(path, preview_reader_config)


            # if all sheets were requested, detect header row per sheet and stack results
            if isinstance(preview_loaded, dict):
                frames: list[pd.DataFrame] = []

                for sheet_name, preview_df in preview_loaded.items():
                    header_row = _find_header_row(preview_df, required_headers)

                    sheet_reader_config = dict(reader_config)
                    sheet_reader_config["sheet_name"] = sheet_name
                    sheet_reader_config["header"] = header_row

                    sheet_df = pd.read_excel(path, **sheet_reader_config)
                    sheet_df["source_sheet"] = sheet_name
                    frames.append(sheet_df)

                if not frames:
                    return pd.DataFrame()

                return pd.concat(frames, ignore_index=True)

            # single-sheet header detection
            header_row = _find_header_row(preview_loaded, required_headers)

            # read again using the discovered header row
            reader_config["header"] = header_row

        #loaded = pd.read_excel(path, **reader_config)
        loaded = read_excel_from_config(path, reader_config)

        # if all sheets were requested, stack them into one dataframe
        if isinstance(loaded, dict):
            frames: list[pd.DataFrame] = []

            for sheet_name, sheet_df in loaded.items():
                temp = sheet_df.copy()
                temp["source_sheet"] = sheet_name
                frames.append(temp)

            if not frames:
                return pd.DataFrame()

            return pd.concat(frames, ignore_index=True)

        return loaded

    except ImportError as exc:
        raise ImportError(
            f"Missing dependency while reading {path.name}. "
            f"Install the engine required for {suffix} files."
        ) from exc