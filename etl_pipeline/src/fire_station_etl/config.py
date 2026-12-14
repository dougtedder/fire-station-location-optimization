from __future__ import annotations

import pandas as pd

from pathlib import Path

from .paths import MODEL_INPUT_DIR, RAW_INPUT_DIR, RESULTS_DIR


# -----------------------------------------------------------------------------
# Project-wide directories
# -----------------------------------------------------------------------------
RAW_INPUT_DATA_DIR: Path = RAW_INPUT_DIR
MODEL_INPUT_DATA_DIR: Path = MODEL_INPUT_DIR
RESULTS_BASE_DIR: Path = RESULTS_DIR


# -----------------------------------------------------------------------------
# Canonical schema
# -----------------------------------------------------------------------------
CANONICAL_COLUMNS: list[str] = [
    "source_file",
    "source_name",
    "incident_datetime",
    "incident_date",
    "incident_time",
    "incident_number",
    "dispatch_run_number",
    "address",
    "city_code",
    "call_type_raw",
    "call_type_standard",
    "longitude",
    "latitude",
    "primary_apparatus",
    "external_apparatus",
    "all_apparatus",
    "station",
    "zone",
    "apparatus",
    "alarm_datetime",
    "dispatch_datetime",
    "arrival_datetime",
    "back_in_service_datetime",

    # counts reported by summary-style source files
    "reported_apparatus_count",
    "reported_personnel_count",

    # counts calculated from apparatus lists
    "calculated_primary_apparatus_count",
    "calculated_external_apparatus_count",
    "calculated_total_apparatus_count",

    # validation fields
    "apparatus_count_difference",
    "apparatus_count_match_flag",
]

REQUIRED_COLUMNS: list[str] = [
    "incident_datetime",
    "incident_number",
]


# -----------------------------------------------------------------------------
# Headerless-file support
# -----------------------------------------------------------------------------
SUPPORTED_HEADERLESS_COLUMNS: list[str] = [
    "incident_datetime",
    "address",
    "city_code",
    "call_type_raw",
    "longitude",
    "latitude",
    "incident_number",
    "apparatus_1",
    "apparatus_2",
    "apparatus_3",
    "apparatus_4",
    "apparatus_5",
    "...",
]

HEADERLESS_FIXED_POSITION_MAP: dict[int, str] = {
    0: "incident_datetime",
    1: "address",
    2: "city_code",
    3: "call_type_raw",
    4: "longitude",
    5: "latitude",
    6: "incident_number",
    # 7 and onward are apparatus columns and are handled dynamically.
}

HEADERLESS_FILE_HELP_TEXT: str = (
    "This file appears to have no headers. Supported options are: "
    "(1) use the configured fixed-position parser for the known vendor export, or "
    "(2) add the required headers from SUPPORTED_HEADERLESS_COLUMNS if the export structure changes."
)


# -----------------------------------------------------------------------------
# Source registry
# -----------------------------------------------------------------------------
# Update the match patterns and mappings as you inspect the real source files.
SOURCE_FILE_CONFIGS: list[dict] = [
    {
        "source_name": "basic_incident_info_narrative",
        "match_patterns": [
            "*BasicIncidentInfowithNarrative*.xls",
            "*BasicIncidentInfowithNarrative*.xlsx",
            "*Basic Incident Info with Narrative*.xls",
            "*Basic Incident Info with Narrative*.xlsx",
        ],
        "reader": {
            "sheet_name": 0,
            "find_header_row": True,
            "required_headers": ["Incident #", "Dispatch Run Number"],
        },
        "processor": "standard_columns",
        "header_strategy": "use_headers",
        "column_mapping": {
            "Incident Date": "incident_datetime",
            "Incident #": "incident_number",
            "Dispatch Run Number": "dispatch_run_number",
            "Address": "address",
            "Narrative": "narrative",
            "Station": "station",
            "Zone": "zone",
        },
    },
    {
        "source_name": "basic_incident_info_counts",
        "match_patterns": [
            "*Basic Incident Info with Number of Responding Apparatus and Personnel*.xls",
            "*Basic Incident Info with Number of Responding Apparatus and Personnel*.xlsx",
        ],
        "reader": {
            "sheet_name": 0,

            # find the real header row dynamically
            "find_header_row": True,

            # use these to identify the correct row
            "required_headers": ["DATE", "INCIDENT #", "ADDRESS", "# APP.", "# PERS."],
        },
        "processor": "standard_columns",
        "header_strategy": "use_headers",
        "column_mapping": {
            "DATE": "incident_datetime",
            "INCIDENT #": "incident_number",
            "ADDRESS": "address",
            "INCIDENT TYPE": "call_type_raw",
            "SHIFT": "shift",
            "# APP.": "reported_apparatus_count",
            "# PERS.": "reported_personnel_count",
            "ZONE": "zone",
        },
    },
    {
        "source_name": "incident_response_detail",
        "match_patterns": [
            "*Incident Response Detail for Date Range*.xls",
            "*Incident Response Detail for Date Range*.xlsx",
            "*IncidentResponseDetailforDateRange*.xls",
            "*IncidentResponseDetailforDateRange*.xlsx",
        ],
        "reader": {
            "sheet_name": 0,
            "find_header_row": True,
            "required_headers": ["DATE", "INCIDENT #", "APPARATUS", "ALARM", "DISPATCH"],
        },
        "processor": "standard_columns",
        "header_strategy": "use_headers",
        "column_mapping": {
            "DATE": "incident_datetime",
            "INCIDENT #": "incident_number",
            "APPARATUS": "apparatus",
            "ALARM": "alarm_datetime",
            "DISPATCH": "dispatch_datetime",
            "ARRIVE": "arrival_datetime",
            "BACK IN SERVICE": "back_in_service_datetime",
        },
        # Mark this source as something we want to write separately
        "output": {
            "enabled": True,
            "name": "incident_response_detail",
            "grain": "incident_apparatus",
            # Restrict exported columns for this source-specific table
            "columns": [
                "source_file",
                "incident_number",
                "incident_datetime",
                "incident_date",
                "incident_time",
                "dispatch_run_number",
                "apparatus",
                "alarm_datetime",
                "dispatch_datetime",
                "arrival_datetime",
                "back_in_service_datetime",
            ],
        },
    },
    {
    "source_name": "primary_dispatch_logs",
        "match_patterns": [
            "*DispatchLogs*.xls",
            "*DispatchLogs*.xlsx",
        ],
        "reader": {
            # read every worksheet, not just the first one
            "sheet_name": None,

            # this source has no header row
            "header": None,
        },
        "processor": "headerless_dispatch_logs_positional",
        "column_mapping": {
            0: "incident_datetime",
            1: "address",
            2: "city_code",
            3: "call_type_raw",
            4: "longitude",
            5: "latitude",
            6: "dispatch_run_number",
        },
        "optional_header_signature": {
            0: "Date/Time",
            1: "Address",
            2: "Town",
            3: "Nature Code",
            4: "X",
            5: "Y",
            6: "Call ID",
        },    
        "apparatus_config": {
            "start_index": 7,
            "primary_prefixes": ["GO"],
            "primary_output_col": "primary_apparatus",
            "external_output_col": "external_apparatus",
            "all_output_col": "all_apparatus",
        },
    }
]

DEFAULT_SOURCE_CONFIG: dict = {
    "source_name": "unknown_source",
    "match_patterns": [],
    "reader": {
        "sheet_name": 0,
        "header": 0,
    },
    "processor": "standard_columns",
    "header_strategy": "use_headers",
    "column_mapping": {},
}


# -----------------------------------------------------------------------------
# Domain configuration
# -----------------------------------------------------------------------------
LOCAL_APPARATUS_PREFIXES: tuple[str, ...] = ("GO",)

CITY_CODE_LOOKUP: dict[str, str] = {
    "GOR": "<primary jurisdiction>",
    # Add others as encountered.
}

CALL_TYPE_STANDARDIZATION: dict[str, str] = {
    # Example placeholders. Expand as you discover source-specific call labels.
    "FI Service Call": "Service Call",
}

# Turnout time — seconds from dispatch to truck moving.
# Review input data for actuals; both currently 60 s (placeholder).
TURNOUT_TIME_EMS_SEC: int = 60
TURNOUT_TIME_OTHER_SEC: int = 60


# -----------------------------------------------------------------------------
# Missing data and imputation rules
# -----------------------------------------------------------------------------
# Keep this generic so later files/columns can use the same strategy names.
IMPUTATION_RULES: list[dict] = [
    {
        "column": "latitude",
        "strategy": "leave_missing",
    },
    {
        "column": "longitude",
        "strategy": "leave_missing",
    },
    {
        "column": "call_type_standard",
        "strategy": "copy_from_other_column",
        "source_column": "call_type_raw",
    },
]

SUPPORTED_IMPUTATION_STRATEGIES: tuple[str, ...] = (
    "leave_missing",
    "fill_constant",
    "copy_from_other_column",
    "mode",
    "median",
)


# -----------------------------------------------------------------------------
# Deduplication and output
# -----------------------------------------------------------------------------
DEDUPLICATION_KEYS: list[str] = [
    "incident_number",
]

OUTPUT_FILE_NAME: str = "combined_incidents.csv"
ASSESSOR_FILE_NAME: str = "Assessor.xls"
