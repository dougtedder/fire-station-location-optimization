"""Three-pass assessor join for incident master enrichment."""
from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from fire_station_etl import config
from fire_station_etl.extraction.transforms import normalize_address_text

logger = logging.getLogger(__name__)

ASSESSOR_SOURCE_COLS = ["Total_Building_Value", "Lot_Size", "Occupancy"]
ASSESSOR_RENAME = {
    "Total_Building_Value": "assessor_building_value",
    "Lot_Size":             "assessor_lot_size",
    "Occupancy":            "assessor_occupancy",
}

_UNIT_STRIP = (
    r"\s+(?:APT|APARTMENT|UNIT|STE|SUITE|FL|FLOOR|RM|ROOM|BLDG|BUILDING|LOT|TRLR|SPC)\b.*$"
    r"|\s+#\s*[-\w].*$"
)


def _parcel_key(number: pd.Series, street: pd.Series, strip_units: bool) -> pd.Series:
    raw = (
        pd.to_numeric(number, errors="coerce")
        .fillna(0).astype(int).astype("string")
        .str.replace(r"^0$", "", regex=True).str.strip()
        + " "
        + street.astype("string").str.strip()
    )
    key = normalize_address_text(raw).str.strip()
    if strip_units:
        key = key.str.replace(_UNIT_STRIP, "", regex=True).str.strip()
    return key


def enrich_with_assessor(
    master: pd.DataFrame,
    assessor_path: Path | None = None,
) -> pd.DataFrame:
    """Add assessor_building_value, assessor_lot_size, assessor_occupancy via 3-pass join.

    Returns master unchanged (with warning) when the assessor file is absent
    or missing required columns.
    """
    assessor_path = assessor_path or (config.RAW_INPUT_DATA_DIR / config.ASSESSOR_FILE_NAME)

    if not assessor_path.exists():
        logger.warning("Assessor file not found: %s — skipping enrichment", assessor_path)
        return master

    assessor = pd.read_excel(assessor_path)

    required = ["Parcel_Location_Number", "Parcel_Location_Street",
                "Address_Line_1"] + ASSESSOR_SOURCE_COLS
    missing = [c for c in required if c not in assessor.columns]
    if missing:
        logger.warning("Assessor file missing columns %s — skipping enrichment", missing)
        return master

    # ── Build assessor lookup tables ──────────────────────────────────────────
    assessor["_key_parcel"] = _parcel_key(
        assessor["Parcel_Location_Number"], assessor["Parcel_Location_Street"], strip_units=True,
    )
    assessor["_key_addr1"] = normalize_address_text(assessor["Address_Line_1"])
    assessor["_key_parcel_full"] = _parcel_key(
        assessor["Parcel_Location_Number"], assessor["Parcel_Location_Street"], strip_units=False,
    )

    lookup_p  = assessor.drop_duplicates(subset=["_key_parcel"])
    lookup_a1 = assessor.drop_duplicates(subset=["_key_addr1"])
    lookup_pf = assessor.drop_duplicates(subset=["_key_parcel_full"])

    # ── Pass-3 key: assessor_address + unit extracted from dispatch_address ───
    master = master.copy()
    if "dispatch_address" in master.columns:
        _unit_suffix = (
            master["dispatch_address"].astype("string")
            .str.split(";").str[1:].str.join(" ").str.strip()
        )
    else:
        _unit_suffix = pd.Series("", index=master.index, dtype="string")

    master["_pass3_key"] = (
        normalize_address_text(master["assessor_address"].astype("string") + " " + _unit_suffix)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )

    # ── Three independent left joins — index stays aligned to master ──────────
    j1 = master.merge(
        lookup_p[["_key_parcel"] + ASSESSOR_SOURCE_COLS],
        left_on="assessor_address", right_on="_key_parcel", how="left",
    )
    j2 = master.merge(
        lookup_a1[["_key_addr1"] + ASSESSOR_SOURCE_COLS],
        left_on="assessor_address", right_on="_key_addr1", how="left",
    )
    j3 = master.merge(
        lookup_pf[["_key_parcel_full"] + ASSESSOR_SOURCE_COLS],
        left_on="_pass3_key", right_on="_key_parcel_full", how="left",
    )

    # ── Coalesce: pass 1 wins, then pass 2, then pass 3 ──────────────────────
    for src, dst in ASSESSOR_RENAME.items():
        master[dst] = j1[src].combine_first(j2[src]).combine_first(j3[src])

    # Building value is whole dollars — Int64 avoids scientific notation in output
    master["assessor_building_value"] = (
        pd.to_numeric(master["assessor_building_value"], errors="coerce")
        .round(0)
        .astype("Int64")
    )

    master["assessor_match_source"] = (
        j1["_key_parcel"]
        .combine_first(j2["_key_addr1"])
        .combine_first(j3["_key_parcel_full"])
    )

    master = master.drop(columns=["_pass3_key"])

    matched = master["assessor_match_source"].notna().sum()
    logger.info(
        "Assessor enrichment: %s / %s incidents matched (%.1f%%)",
        matched, len(master), 100 * matched / len(master),
    )
    return master
