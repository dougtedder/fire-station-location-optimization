from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from fire_station_etl import config

import re


def maybe_drop_header_like_first_row(
    df: pd.DataFrame,
    header_signature: dict[int, str] | None = None,
    min_match_ratio: float = 0.6,
) -> pd.DataFrame:
    if df.empty or not header_signature:
        return df

    first_row = df.iloc[0]
    checks = 0
    matches = 0

    for position, expected_value in header_signature.items():
        if position >= len(first_row):
            continue

        checks += 1

        observed = str(first_row.iloc[position]).strip().upper()
        expected = str(expected_value).strip().upper()

        if observed == expected:
            matches += 1

    if checks > 0 and (matches / checks) >= min_match_ratio:
        return df.iloc[1:].reset_index(drop=True)

    return df

def normalize_header_name(value) -> str:
    if pd.isna(value):
        return ""

    text = str(value)

    # convert non-breaking spaces to regular spaces
    text = text.replace("\xa0", " ")

    # trim leading/trailing whitespace
    text = text.strip()

    # collapse repeated internal whitespace
    text = re.sub(r"\s+", " ", text)

    # make matching case-insensitive
    return text.upper()


def standardize_columns(df: pd.DataFrame, mapping: dict[str | int, str]) -> pd.DataFrame:
    out = df.copy()

    # normalize only the string-based mapping keys
    normalized_string_mapping = {
        normalize_header_name(raw_name): canonical_name
        for raw_name, canonical_name in mapping.items()
        if isinstance(raw_name, str)
    }

    rename_map: dict[str, str] = {}

    # apply header-based renaming for string keys
    for raw_col in out.columns:
        normalized_raw_col = normalize_header_name(raw_col)
        if normalized_raw_col in normalized_string_mapping:
            rename_map[raw_col] = normalized_string_mapping[normalized_raw_col]

    out = out.rename(columns=rename_map)

    # apply positional mapping for integer keys
    for raw_key, canonical_name in mapping.items():
        if isinstance(raw_key, int):
            if 0 <= raw_key < df.shape[1]:
                out[canonical_name] = df.iloc[:, raw_key]
            else:
                out[canonical_name] = pd.NA

    return out

def derive_incident_temporal_fields(series: pd.Series) -> pd.DataFrame:
    # preserve the original values for time-presence detection
    raw = series.copy()

    # initialize parsed datetime
    parsed = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")

    # initialize time-presence mask
    has_explicit_time = pd.Series(False, index=series.index)

    if pd.api.types.is_datetime64_any_dtype(raw):
        # if Excel already loaded datetime-like cells, keep them
        parsed = pd.to_datetime(raw, errors="coerce")

        # treat non-zero time parts as explicit time
        has_explicit_time = (
            parsed.dt.hour.fillna(0).ne(0)
            | parsed.dt.minute.fillna(0).ne(0)
            | parsed.dt.second.fillna(0).ne(0)
        )

    else:
        # normalize string inputs
        raw_str = raw.astype("string").str.strip()

        # remove obvious header-like values
        raw_str = raw_str.mask(
            raw_str.isin({"Date/Time", "DATE", "Incident Date", "incident_datetime"})
        )

        # detect whether a time component appears in the raw text
        has_explicit_time = raw_str.str.contains(
            r"\b\d{1,2}:\d{2}(?::\d{2})?\b",
            na=False,
            regex=True,
        )

        # first pass for date+time like 1/5/2022 4:48:24 PM
        mask = raw_str.notna() & parsed.isna()
        parsed.loc[mask] = pd.to_datetime(
            raw_str.loc[mask],
            format="%m/%d/%Y %I:%M:%S %p",
            errors="coerce",
        )

        # second pass for ISO datetime strings
        mask = raw_str.notna() & parsed.isna()
        parsed.loc[mask] = pd.to_datetime(
            raw_str.loc[mask],
            format="ISO8601",
            errors="coerce",
        )

        # third pass for date-only strings
        mask = raw_str.notna() & parsed.isna()
        parsed.loc[mask] = pd.to_datetime(
            raw_str.loc[mask],
            format="%m/%d/%Y",
            errors="coerce",
        )

        # final fallback for anything else parseable
        mask = raw_str.notna() & parsed.isna()
        parsed.loc[mask] = pd.to_datetime(
            raw_str.loc[mask],
            errors="coerce",
        )

    # derive canonical date
    incident_date = parsed.dt.date.astype("string")

    # only populate time when it actually existed in the source
    incident_time = pd.Series(pd.NA, index=series.index, dtype="string")
    incident_time.loc[has_explicit_time & parsed.notna()] = parsed.loc[
        has_explicit_time & parsed.notna()
    ].dt.strftime("%H:%M:%S")

    return pd.DataFrame(
        {
            "incident_datetime": parsed,
            "incident_date": incident_date,
            "incident_time": incident_time,
        },
        index=series.index,
    )
"""
def normalize_incident_datetime(series: pd.Series) -> pd.Series:
    # normalize to clean strings first
    raw = series.astype("string").str.strip()

    # remove obvious header-like values that slipped into the data
    header_like_values = {
        "Date/Time",
        "DATE",
        "Incident Date",
        "incident_datetime",
    }
    raw = raw.mask(raw.isin(header_like_values))

    # first try the dispatch-style format you originally expected
    parsed = pd.to_datetime(
        raw,
        format="%m/%d/%Y %I:%M:%S %p",
        errors="coerce",
    )

    # second pass for ISO-style timestamps
    still_unparsed = raw.notna() & parsed.isna()
    if still_unparsed.any():
        parsed.loc[still_unparsed] = pd.to_datetime(
            raw.loc[still_unparsed],
            format="ISO8601",
            errors="coerce",
        )

    # report anything that still failed after both passes
    bad_mask = raw.notna() & parsed.isna()
    if bad_mask.any():
        print("Unparsed datetime values:")
        print(raw[bad_mask].value_counts(dropna=False).head(20))

    return parsed
"""

def normalize_address_text(series: pd.Series) -> pd.Series:
    replacements = {
        # Directionals — expand before street types so e.g. "N ST" → "NORTH STREET"
        r"\bN\b": "NORTH",
        r"\bS\b": "SOUTH",
        r"\bE\b": "EAST",
        r"\bW\b": "WEST",
        r"\bNE\b": "NORTHEAST",
        r"\bNW\b": "NORTHWEST",
        r"\bSE\b": "SOUTHEAST",
        r"\bSW\b": "SOUTHWEST",
        # Street types
        r"\bRD\b": "ROAD",
        r"\bST\b": "STREET",
        r"\bAVE\b": "AVENUE",
        r"\bAV\b": "AVENUE",
        r"\bDR\b": "DRIVE",
        r"\bLN\b": "LANE",
        r"\bCT\b": "COURT",
        r"\bCIR\b": "CIRCLE",
        r"\bBLVD\b": "BOULEVARD",
        r"\bHWY\b": "HIGHWAY",
        r"\bPKWY\b": "PARKWAY",
        r"\bPL\b": "PLACE",
        r"\bTER\b": "TERRACE",
        r"\bWY\b": "WAY",
        r"\bTRL\b": "TRAIL",
        r"\bRDG\b": "RIDGE",
        r"\bSQ\b": "SQUARE",
        r"\bCTR\b": "CENTER",
        r"\bXING\b": "CROSSING",
        r"\bEXT\b": "EXTENSION",
        r"\bANX\b": "ANNEX",
        r"\bCMN\b": "COMMON",
        r"\bPKY\b": "PARKWAY",
        # Local spelling corrections or mismatches
        r"\bGULLY\b": "GULLEY",
        r"\bLADYS SLIPPER\b": "LADY SLIPPER",
        r"\bFLAGGGY\b": "FLAGGY",
    }

    out = (
        series.astype("string")
        .str.upper()
        .str.replace(r"[.,]", "", regex=True)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )

    for pattern, replacement in replacements.items():
        out = out.str.replace(pattern, replacement, regex=True)

    return out


_UNIT_STRIP_PATTERN = (
    r"\s+(?:APT|APARTMENT|UNIT|STE|SUITE|FL|FLOOR|RM|ROOM|BLDG|BUILDING|LOT|TRLR|SPC)\b.*$"
    r"|\s+#\s*[-\w].*$"
)


def build_assessor_address(series: pd.Series) -> pd.Series:
    """Parcel-level address for assessor file joins.

    Applies full street-type expansion (via normalize_address_text) then strips
    unit designators (APT, UNIT, STE, #, etc.) so multi-unit incidents resolve
    to their parcel record.  The original address column is left untouched.
    """
    # Some sources encode the unit after a semicolon (e.g. "30 White Birch Ln; APT 6")
    # — take only the street portion before the semicolon before any other processing
    out = series.astype("string").str.split(";").str[0].str.strip()
    out = normalize_address_text(out)
    out = out.str.replace(_UNIT_STRIP_PATTERN, "", regex=True).str.strip()
    return out

def count_comma_delimited_items(series: pd.Series) -> pd.Series:
    # normalize to string, but preserve true missingness
    cleaned = series.astype("string").str.strip()

    # start with all values missing
    counts = pd.Series(pd.NA, index=series.index, dtype="Int64")

    # only count rows that actually have a non-empty apparatus string
    has_values = cleaned.notna() & (cleaned != "")
    counts.loc[has_values] = cleaned.loc[has_values].apply(
        lambda x: len([item.strip() for item in x.split(",") if item.strip()])
    ).astype("Int64")

    return counts


def add_apparatus_count_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # derive counts from apparatus list fields when present
    if "primary_apparatus" in df.columns:
        df["calculated_primary_apparatus_count"] = count_comma_delimited_items(df["primary_apparatus"])

    if "external_apparatus" in df.columns:
        df["calculated_external_apparatus_count"] = count_comma_delimited_items(df["external_apparatus"])

    if "all_apparatus" in df.columns:
        df["calculated_total_apparatus_count"] = count_comma_delimited_items(df["all_apparatus"])

    # normalize reported counts from the summary file
    if "reported_apparatus_count" in df.columns:
        df["reported_apparatus_count"] = pd.to_numeric(
            df["reported_apparatus_count"],
            errors="coerce",
        ).astype("Int64")

    if "reported_personnel_count" in df.columns:
        df["reported_personnel_count"] = pd.to_numeric(
            df["reported_personnel_count"],
            errors="coerce",
        ).astype("Int64")

    # add simple validation fields when both reported and calculated totals exist
    if (
        "reported_apparatus_count" in df.columns
        and "calculated_total_apparatus_count" in df.columns
    ):
        both_present = (
            df["reported_apparatus_count"].notna()
            & df["calculated_total_apparatus_count"].notna()
        )

        df["apparatus_count_difference"] = pd.NA
        df.loc[both_present, "apparatus_count_difference"] = (
            df.loc[both_present, "reported_apparatus_count"]
            - df.loc[both_present, "calculated_total_apparatus_count"]
        )

        df["apparatus_count_match_flag"] = pd.NA
        df.loc[both_present, "apparatus_count_match_flag"] = (
            df.loc[both_present, "apparatus_count_difference"] == 0
        )

    return df

def split_datetime_parts(df: pd.DataFrame, column: str = "incident_datetime") -> pd.DataFrame:
    if column not in df.columns:
        return df

    df = df.copy()

    # derive all three temporal fields together
    temporal = derive_incident_temporal_fields(df["incident_datetime"])

    df["incident_datetime"] = temporal["incident_datetime"]
    df["incident_date"] = temporal["incident_date"]
    df["incident_time"] = temporal["incident_time"]

    #df[column] = normalize_incident_datetime(df[column])
    #df["incident_date"] = df[column].dt.date.astype("string")
    #df["incident_time"] = df[column].dt.time.astype("string")
    return df



def normalize_coordinate(value) -> float | None:
    """Best-effort coordinate parsing.

    Notes:
    - This is intentionally conservative for now.
    - Values like '-70,440,560' may represent '-70.440560'.
    - Once the source is confirmed, replace this with a source-specific rule.
    """
    if pd.isna(value):
        return None

    text = str(value).strip()
    if not text:
        return None

    try:
        return float(text)
    except ValueError:
        pass

    # Placeholder heuristic for values that appear to use commas as decimal packing.
    compact = text.replace(",", "")
    if compact.lstrip("-").isdigit() and len(compact.lstrip("-")) >= 6:
        sign = -1 if compact.startswith("-") else 1
        digits = compact.lstrip("-")
        whole = digits[:-6]
        frac = digits[-6:]
        try:
            return sign * float(f"{whole}.{frac}")
        except ValueError:
            return None

    return None



def apply_coordinate_normalization(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if "longitude" in df.columns:
        df["longitude"] = df["longitude"].map(normalize_coordinate)
    if "latitude" in df.columns:
        df["latitude"] = df["latitude"].map(normalize_coordinate)
    return df



def collect_apparatus_values(row: pd.Series, apparatus_columns: Iterable[str]) -> list[str]:
    values: list[str] = []
    for column in apparatus_columns:
        value = row.get(column)
        if pd.isna(value):
            continue
        text = str(value).strip()
        if text:
            values.append(text)
    return values



def split_local_vs_external_apparatus(
    apparatus_values: list[str],
    local_prefixes: tuple[str, ...] | None = None,
) -> tuple[list[str], list[str]]:
    local_prefixes = local_prefixes or config.LOCAL_APPARATUS_PREFIXES
    local: list[str] = []
    external: list[str] = []

    for item in apparatus_values:
        if item.startswith(local_prefixes):
            local.append(item)
        else:
            external.append(item)

    return local, external



_NFIRS_CATEGORIES: dict[str, str] = {
    "1": "Fire",
    "2": "Overpressure / Explosion / Overheat — No Fire",
    "3": "Rescue & EMS",
    "4": "Hazardous Condition — No Fire",
    "5": "Service Call",
    "6": "Canceled / Good Intent",
    "7": "False Alarm / False Call",
    "8": "Severe Weather & Natural Disaster",
    "9": "Special Incident Type",
}


def classify_call_type_category(series: pd.Series) -> pd.Series:
    """Derive NFIRS category from the leading hundreds digit of call_type_raw.

    Matches strings that begin with a 3-digit NFIRS code (e.g. '321 - EMS call...').
    Values without a recognizable code (free-text, missing) get 'Other'.
    """
    hundreds_digit = series.astype("string").str.extract(r"^\s*([1-9])\d{2}", expand=False)
    return hundreds_digit.map(_NFIRS_CATEGORIES).fillna("Other")


_SEASON_MAP: dict[int, str] = {
    12: "winter",  1: "winter",  2: "winter",
     3: "spring",  4: "spring",  5: "spring",
     6: "summer",  7: "summer",  8: "summer",
     9: "fall",   10: "fall",   11: "fall",
}


def add_temporal_features(df: pd.DataFrame, datetime_column: str = "incident_datetime") -> pd.DataFrame:
    """Add hour_of_day, day_of_week, season, time_bucket from a datetime column.

    Rows where the source datetime is NaT get NA / None for all four columns.
    Bucketing matches experience_modifier.py so both layers stay consistent.
    """
    dt = pd.to_datetime(df[datetime_column], errors="coerce")
    df = df.copy()

    df["hour_of_day"] = dt.dt.hour.where(dt.notna()).astype("Int64")
    df["day_of_week"] = dt.dt.dayofweek.where(dt.notna()).astype("Int64")  # 0 = Monday
    df["season"] = dt.dt.month.map(_SEASON_MAP)

    hour = dt.dt.hour
    conditions = [
        (hour < 6) | (hour >= 22),
        (hour >= 6)  & (hour < 9),
        (hour >= 9)  & (hour < 16),
        (hour >= 16) & (hour < 19),
        (hour >= 19) & (hour < 22),
    ]
    choices = ["overnight", "morning_rush", "midday", "evening_rush", "evening"]
    df["time_bucket"] = np.where(dt.isna(), None, np.select(conditions, choices, default="unknown"))

    return df


def apply_imputation_rules(df: pd.DataFrame, rules: list[dict]) -> pd.DataFrame:
    df = df.copy()

    for rule in rules:
        column = rule["column"]
        strategy = rule["strategy"]

        if column not in df.columns:
            continue

        if strategy == "leave_missing":
            continue

        if strategy == "fill_constant":
            df[column] = df[column].fillna(rule.get("value"))
            continue

        if strategy == "copy_from_other_column":
            source_column = rule["source_column"]
            if source_column in df.columns:
                df[column] = df[column].fillna(df[source_column])
            continue

        if strategy == "mode":
            mode = df[column].mode(dropna=True)
            if not mode.empty:
                df[column] = df[column].fillna(mode.iloc[0])
            continue

        if strategy == "median":
            df[column] = df[column].fillna(df[column].median())
            continue

        raise ValueError(f"Unsupported imputation strategy: {strategy}")

    return df
