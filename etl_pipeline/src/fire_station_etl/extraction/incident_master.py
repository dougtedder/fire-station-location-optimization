from __future__ import annotations

from fire_station_etl.extraction.transforms import (
    normalize_address_text,
    classify_call_type_category,
    add_temporal_features,
    build_assessor_address,
)
from fire_station_etl.extraction.incident_apparatus_detail import build_incident_apparatus_detail
from fire_station_etl.extraction.assessor_enrichment import enrich_with_assessor
from fire_station_etl.config import TURNOUT_TIME_EMS_SEC, TURNOUT_TIME_OTHER_SEC

import numpy as np
import pandas as pd


MASTER_COLUMN_ORDER: list[str] = [
    # ── Identifiers ───────────────────────────────────────────────────────────
    "master_incident_key",
    "incident_number",
    "dispatch_run_number",

    # ── Incident datetime ─────────────────────────────────────────────────────
    "incident_datetime",
    "incident_date",
    "incident_time",
    "hour_of_day",
    "day_of_week",
    "season",
    "time_bucket",

    # ── Location ──────────────────────────────────────────────────────────────
    "city_code",
    "dispatch_city_code",
    "address",
    "assessor_address",
    "dispatch_address",
    "dispatch_longitude",
    "dispatch_latitude",
    "zone",
    "longitude",
    "latitude",
    "prior_incidents_at_address_12mo",

    # ── Call type ─────────────────────────────────────────────────────────────
    "call_type_raw",
    "call_type_category",
    "dispatch_call_type_raw",
    "dispatch_call_type_standard",

    # ── Assessor / Property ───────────────────────────────────────────────────
    "assessor_building_value",
    "assessor_lot_size",
    "assessor_occupancy",
    "assessor_match_source",

    # ── Apparatus / Resources ─────────────────────────────────────────────────
    "station",
    "dispatch_primary_apparatus",
    "dispatch_external_apparatus",
    "dispatch_all_apparatus",
    "dispatch_primary_apparatus_count",
    "dispatch_external_apparatus_count",
    "dispatch_total_apparatus_count",
    "reported_apparatus_count",
    "reported_personnel_count",
    "response_detail_apparatus_count",
    "response_detail_primary_apparatus_count",
    "response_detail_external_apparatus_count",
    "apparatus_count_difference_vs_dispatch_primary",
    "apparatus_count_match_dispatch_primary",

    # ── Response times ────────────────────────────────────────────────────────
    "response_alarm_datetime",
    "response_first_dispatch_datetime",
    "response_first_arrival_datetime",
    "response_last_arrival_datetime",
    "response_last_back_in_service_datetime",
    "turnout_time_sec",
    "first_unit_travel_time_min",
    "time_to_full_response_min",
    "incident_duration_min",

    # ── Demand analysis ───────────────────────────────────────────────────────
    "mutual_aid_incoming",
    "mutual_aid_outgoing",
    "concurrent_incident_count",

    # ── Source / Quality flags ────────────────────────────────────────────────
    "has_basic_incident_counts_record",
    "has_basic_info_record",
    "has_basic_incident_record",
    "has_dispatch_record",
    "has_dispatch_match",
]


def _normalize_incident_number(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip()


def _first_non_null(series: pd.Series):
    non_null = series.dropna()
    return non_null.iloc[0] if not non_null.empty else pd.NA


def _merge_unique_apparatus(series: pd.Series):
    seen: set[str] = set()
    ordered_items: list[str] = []

    for value in series.dropna():
        for item in str(value).split(","):
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                ordered_items.append(cleaned)

    if not ordered_items:
        return pd.NA

    return ", ".join(ordered_items)


def _count_apparatus_list(value):
    if pd.isna(value):
        #return pd.NA
        return 0

    text = str(value).strip()
    if not text:
        return pd.NA

    return len([item.strip() for item in text.split(",") if item.strip()])


def _count_concurrent_incidents(master: pd.DataFrame) -> pd.Series:
    """Count incidents whose active window overlaps each incident's [dispatch, last_bos].

    O(n log n) via sorted-array searchsorted. Returns Int64; NA when either bound is
    null or when the interval is inverted (last_bos < dispatch — data error).
    """
    n = len(master)
    starts = pd.to_datetime(master["response_first_dispatch_datetime"], errors="coerce").values
    ends   = pd.to_datetime(master["response_last_back_in_service_datetime"], errors="coerce").values

    result = np.empty(n, dtype=object)
    result[:] = pd.NA

    valid = np.where(pd.notna(starts) & pd.notna(ends))[0]
    if len(valid) == 0:
        return pd.Series(result, index=master.index, dtype="Int64")

    v_starts = starts[valid].astype(np.int64)
    v_ends   = ends[valid].astype(np.int64)

    sorted_starts = np.sort(v_starts)
    sorted_ends   = np.sort(v_ends)

    for i, pos in enumerate(valid):
        s, e = v_starts[i], v_ends[i]
        if e < s:
            continue
        before_end   = int(np.searchsorted(sorted_starts, e, side="right"))
        before_start = int(np.searchsorted(sorted_ends,   s, side="left"))
        result[pos]  = max(0, before_end - before_start - 1)

    return pd.Series(result, index=master.index, dtype="Int64")


def _count_prior_address_incidents(master: pd.DataFrame) -> pd.Series:
    """Count incidents at the same normalized address in the 365 days before each incident.

    O(n log n) per address group via numpy searchsorted. Returns Int64; NA when
    address or incident_datetime is null.
    """
    n = len(master)
    dt   = pd.to_datetime(master["incident_datetime"], errors="coerce").values
    addr = normalize_address_text(master["address"]).values

    result = np.empty(n, dtype=object)
    result[:] = pd.NA

    valid_mask = pd.notna(dt) & pd.notna(addr) & (addr != "") & (addr != "nan")
    valid_pos  = np.where(valid_mask)[0]

    if len(valid_pos) == 0:
        return pd.Series(result, index=master.index, dtype="Int64")

    work = pd.DataFrame({
        "pos":  valid_pos,
        "addr": addr[valid_mask],
        "dt":   dt[valid_mask],
    })

    window = np.timedelta64(365, "D")

    for _addr_val, grp in work.groupby("addr"):
        grp_sorted = grp.sort_values("dt")
        dt_arr  = grp_sorted["dt"].to_numpy().astype("datetime64[ns]")
        pos_arr = grp_sorted["pos"].to_numpy()

        dt_365 = dt_arr - window
        counts = (
            np.searchsorted(dt_arr, dt_arr,  side="left") -
            np.searchsorted(dt_arr, dt_365,  side="left")
        )
        for i, pos in enumerate(pos_arr):
            result[pos] = int(counts[i])

    return pd.Series(result, index=master.index, dtype="Int64")


def build_incident_master(combined: pd.DataFrame) -> pd.DataFrame:
    working = combined.copy()

    # helper to determine whether a source is actually present with usable rows
    def _source_has_data(source_name: str, required_key: str = "incident_number") -> bool:
        return (
            "source_name" in working.columns
            and required_key in working.columns
            and not working.loc[
                working["source_name"].eq(source_name)
                & working[required_key].notna()
            ].empty
        )

    # normalize join keys
    working["incident_number"] = _normalize_incident_number(working["incident_number"])
    working["dispatch_run_number"] = _normalize_incident_number(working["dispatch_run_number"])

    # canonical incident-level columns we would like from incident-level sources
    incident_level_cols = [
        "incident_number",
        "incident_datetime",
        "incident_date",
        "incident_time",
        "address",
        "city_code",
        "station",
        "zone",
        "call_type_raw",
        "call_type_standard",
        "reported_apparatus_count",
        "reported_personnel_count",
        "longitude",
        "latitude",
    ]

    # helper to safely select expected columns even if a source does not have all of them
    def _select_source_columns(df, source_name, columns):
        available_cols = [col for col in columns if col in df.columns]

        selected = df.loc[
            df["source_name"] == source_name,
            available_cols,
        ].copy()

        for col in columns:
            if col not in selected.columns:
                selected[col] = pd.NA

        return selected[columns]

    # helper for source-specific incident-level records
    def _build_incident_level_source(source_name, prefix=None):
        source_df = _select_source_columns(
            working,
            source_name=source_name,
            columns=incident_level_cols,
        )

        source_df = source_df.loc[source_df["incident_number"].notna()].copy()

        if source_df.empty:
            output_cols = ["master_incident_key", "incident_number"]

            if prefix is not None:
                output_cols.extend(
                    [
                        f"{prefix}_{col}"
                        for col in incident_level_cols
                        if col != "incident_number"
                    ]
                )
                output_cols.append(f"has_{prefix}_record")
            else:
                output_cols.extend(
                    [
                        col
                        for col in incident_level_cols
                        if col != "incident_number"
                    ]
                )

            return pd.DataFrame(columns=output_cols)

        source_df = (
            source_df
            .sort_values(
                by=["incident_number", "incident_date"],
                na_position="last",
            )
            .drop_duplicates(subset=["incident_number"], keep="first")
        )

        source_df["master_incident_key"] = source_df["incident_number"]

        if prefix is not None:
            rename_map = {
                col: f"{prefix}_{col}"
                for col in incident_level_cols
                if col != "incident_number"
            }

            source_df = source_df.rename(columns=rename_map)
            source_df[f"has_{prefix}_record"] = True

        return source_df

    # preferred incident-level base from counts file
    counts_base = _build_incident_level_source(
        source_name="basic_incident_info_counts",
        prefix=None,
    )

    if not counts_base.empty:
        counts_base["has_basic_incident_counts_record"] = True
    else:
        counts_base["has_basic_incident_counts_record"] = pd.Series(dtype="boolean")

    include_basic_info = _source_has_data(
        source_name="basic_incident_info",
        required_key="incident_number"
    )

    # do not create duplicate basic_info_* columns when source has no data
    if include_basic_info:
        basic_info_base = _build_incident_level_source(
            source_name="basic_incident_info",
            prefix="basic_info",
        )
    else:
        basic_info_base = None

    # build dispatch-run-to-incident crosswalk from narrative rows
    # The direction remains dispatch_run_number -> incident_number.
    narrative_xwalk = working.loc[
        working["source_name"] == "basic_incident_info_narrative",
        ["dispatch_run_number", "incident_number", "station"],
    ].copy()

    narrative_xwalk["_has_station"] = narrative_xwalk["station"].notna()

    narrative_xwalk = (
        narrative_xwalk
        .dropna(subset=["dispatch_run_number", "incident_number"])
        .sort_values(
            by=["dispatch_run_number", "incident_number", "_has_station"],
            ascending=[True, True, False],
        )
        .drop_duplicates(
            subset=["dispatch_run_number", "incident_number"],
            keep="first",
        )
        .drop(columns=["_has_station"])
    )

    # aggregate dispatch log apparatus data to one row per dispatch run
    dispatch = working.loc[
        working["source_name"] == "primary_dispatch_logs",
        [
            "dispatch_run_number",
            "incident_datetime",
            "address",
            "city_code",
            "call_type_raw",
            "call_type_standard",
            "longitude",
            "latitude",
            "primary_apparatus",
            "external_apparatus",
            "all_apparatus",
        ],
    ].copy()

    dispatch = dispatch.loc[dispatch["dispatch_run_number"].notna()].copy()

    if not dispatch.empty:
        dispatch_agg = (
            dispatch.groupby("dispatch_run_number", dropna=True)
            .agg(
                dispatch_incident_datetime=("incident_datetime", _first_non_null),
                dispatch_address=("address", _first_non_null),
                dispatch_city_code=("city_code", _first_non_null),
                dispatch_call_type_raw=("call_type_raw", _first_non_null),
                dispatch_call_type_standard=("call_type_standard", _first_non_null),
                dispatch_longitude=("longitude", _first_non_null),
                dispatch_latitude=("latitude", _first_non_null),
                dispatch_primary_apparatus=("primary_apparatus", _merge_unique_apparatus),
                dispatch_external_apparatus=("external_apparatus", _merge_unique_apparatus),
                dispatch_all_apparatus=("all_apparatus", _merge_unique_apparatus),
            )
            .reset_index()
        )

        dispatch_agg["dispatch_primary_apparatus_count"] = (
            dispatch_agg["dispatch_primary_apparatus"]
            .apply(_count_apparatus_list)
            .astype("Int64")
        )

        dispatch_agg["dispatch_external_apparatus_count"] = (
            dispatch_agg["dispatch_external_apparatus"]
            .apply(_count_apparatus_list)
            .astype("Int64")
        )

        dispatch_agg["dispatch_total_apparatus_count"] = (
            dispatch_agg["dispatch_all_apparatus"]
            .apply(_count_apparatus_list)
            .astype("Int64")
        )

        # crosswalk dispatch runs to incident numbers where possible
        dispatch_with_incident = dispatch_agg.merge(
            narrative_xwalk,
            on="dispatch_run_number",
            how="left",
        )

        # keep dispatch-only records even if no incident_number exists
        dispatch_with_incident["master_incident_key"] = (
            dispatch_with_incident["incident_number"]
            .fillna(dispatch_with_incident["dispatch_run_number"])
        )

        dispatch_with_incident["has_dispatch_record"] = True

        # aggregate to master key, not only incident_number
        dispatch_master_agg = (
            dispatch_with_incident
            .groupby("master_incident_key", dropna=True)
            .agg(
                incident_number=("incident_number", _first_non_null),
                dispatch_run_number=("dispatch_run_number", _merge_unique_apparatus),
                station=("station", _first_non_null),
                dispatch_incident_datetime=("dispatch_incident_datetime", _first_non_null),
                dispatch_address=("dispatch_address", _first_non_null),
                dispatch_city_code=("dispatch_city_code", _first_non_null),
                dispatch_call_type_raw=("dispatch_call_type_raw", _first_non_null),
                dispatch_call_type_standard=("dispatch_call_type_standard", _first_non_null),
                dispatch_longitude=("dispatch_longitude", _first_non_null),
                dispatch_latitude=("dispatch_latitude", _first_non_null),
                dispatch_primary_apparatus=("dispatch_primary_apparatus", _merge_unique_apparatus),
                dispatch_external_apparatus=("dispatch_external_apparatus", _merge_unique_apparatus),
                dispatch_all_apparatus=("dispatch_all_apparatus", _merge_unique_apparatus),
                has_dispatch_record=("has_dispatch_record", "max"),
            )
            .reset_index()
        )

        dispatch_master_agg["dispatch_primary_apparatus_count"] = (
            dispatch_master_agg["dispatch_primary_apparatus"]
            .apply(_count_apparatus_list)
            .astype("Int64")
        )

        dispatch_master_agg["dispatch_external_apparatus_count"] = (
            dispatch_master_agg["dispatch_external_apparatus"]
            .apply(_count_apparatus_list)
            .astype("Int64")
        )

        dispatch_master_agg["dispatch_total_apparatus_count"] = (
            dispatch_master_agg["dispatch_all_apparatus"]
            .apply(_count_apparatus_list)
            .astype("Int64")
        )
    else:
        dispatch_master_agg = pd.DataFrame(
            columns=[
                "master_incident_key",
                "incident_number",
                "dispatch_run_number",
                "station",
                "dispatch_incident_datetime",
                "dispatch_address",
                "dispatch_city_code",
                "dispatch_call_type_raw",
                "dispatch_call_type_standard",
                "dispatch_longitude",
                "dispatch_latitude",
                "dispatch_primary_apparatus",
                "dispatch_external_apparatus",
                "dispatch_all_apparatus",
                "dispatch_primary_apparatus_count",
                "dispatch_external_apparatus_count",
                "dispatch_total_apparatus_count",
                "has_dispatch_record",
            ]
        )

    # build master keys only from sources that actually have data
    master_key_parts = [
        counts_base[["master_incident_key"]],
        dispatch_master_agg[["master_incident_key"]],
    ]

    # include basic_incident_info only when present
    if basic_info_base is not None and not basic_info_base.empty:
        master_key_parts.append(basic_info_base[["master_incident_key"]])

    master_keys = (
        pd.concat(master_key_parts, ignore_index=True)
        .dropna()
        .drop_duplicates()
    )

    if master_keys.empty:
        raise ValueError(
            "No rows found from basic_incident_info_counts, basic_incident_info, "
            "or primary_dispatch_logs. Cannot build incident master."
        )

    master = master_keys.copy()

    # merge preferred counts source first
    master = master.merge(
        counts_base,
        on="master_incident_key",
        how="left",
    )

    # merge basic_incident_info only when source has actual rows
    if basic_info_base is not None and not basic_info_base.empty:
        master = master.merge(
            basic_info_base,
            on="master_incident_key",
            how="left",
            suffixes=("", "_basic_info_merge"),
        )

        # coalesce incident_number after basic_info merge
        if "incident_number_basic_info_merge" in master.columns:
            master["incident_number"] = master["incident_number"].combine_first(
                master["incident_number_basic_info_merge"]
            )
            master = master.drop(columns=["incident_number_basic_info_merge"])

        # fill canonical fields from basic_incident_info only when counts source is missing
        for col in [
            "incident_datetime",
            "incident_date",
            "incident_time",
            "address",
            "city_code",
            "station",
            "zone",
            "call_type_raw",
            "call_type_standard",
            "reported_apparatus_count",
            "reported_personnel_count",
            "longitude",
            "latitude",
        ]:
            basic_col = f"basic_info_{col}"

            if col in master.columns and basic_col in master.columns:
                master[col] = master[col].combine_first(master[basic_col])
    
    # coalesce incident_number after basic_info merge
    if "incident_number_basic_info_merge" in master.columns:
        master["incident_number"] = master["incident_number"].combine_first(
            master["incident_number_basic_info_merge"]
        )
        master = master.drop(columns=["incident_number_basic_info_merge"])

    # fill canonical fields from basic_incident_info only when counts source is missing
    for col in [
        "incident_datetime",
        "incident_date",
        "incident_time",
        "address",
        "city_code",
        "station",
        "zone",
        "call_type_raw",
        "call_type_standard",
        "reported_apparatus_count",
        "reported_personnel_count",
        "longitude",
        "latitude",
    ]:
        basic_col = f"basic_info_{col}"

        if col in master.columns and basic_col in master.columns:
            master[col] = master[col].combine_first(master[basic_col])

    # merge dispatch records into broader master key universe
    master = master.merge(
        dispatch_master_agg,
        on="master_incident_key",
        how="left",
        suffixes=("", "_dispatch_merge"),
    )

    # coalesce incident_number after dispatch merge
    if "incident_number_dispatch_merge" in master.columns:
        master["incident_number"] = master["incident_number"].combine_first(
            master["incident_number_dispatch_merge"]
        )
        master = master.drop(columns=["incident_number_dispatch_merge"])

    # coalesce station after dispatch merge
    if "station_dispatch_merge" in master.columns:
        master["station"] = master["station"].combine_first(
            master["station_dispatch_merge"]
        )
        master = master.drop(columns=["station_dispatch_merge"])

    # source flags
    master["has_basic_incident_counts_record"] = (
        master["has_basic_incident_counts_record"]
        .fillna(False)
        .astype(bool)
    )

    # only create has_basic_info_record if the source was actually used
    if "has_basic_info_record" in master.columns:
        master["has_basic_info_record"] = (
            master["has_basic_info_record"]
            .fillna(False)
            .astype(bool)
        )
    else:
        master["has_basic_info_record"] = False
    
    master["has_basic_incident_record"] = (
        master["has_basic_incident_counts_record"]
        | master["has_basic_info_record"]
    )

    master["has_dispatch_record"] = (
        master["has_dispatch_record"]
        .fillna(False)
        .astype(bool)
    )

    # ensure dispatch columns exist even if dispatch source was empty
    for col in [
        "dispatch_run_number",
        "dispatch_incident_datetime",
        "dispatch_address",
        "dispatch_city_code",
        "dispatch_call_type_raw",
        "dispatch_call_type_standard",
        "dispatch_longitude",
        "dispatch_latitude",
        "dispatch_primary_apparatus",
        "dispatch_external_apparatus",
        "dispatch_all_apparatus",
        "dispatch_primary_apparatus_count",
        "dispatch_external_apparatus_count",
        "dispatch_total_apparatus_count",
    ]:
        if col not in master.columns:
            master[col] = pd.NA

    # Process detailed incident response data
    detail = build_incident_apparatus_detail(combined)

    if not detail.empty:
        detail["incident_number"] = _normalize_incident_number(detail["incident_number"])

        response_agg = (
            detail.groupby("incident_number", dropna=True)
            .agg(
                response_alarm_datetime=("alarm_datetime", "min"),
                response_first_dispatch_datetime=("dispatch_datetime", "min"),
                response_first_arrival_datetime=("arrival_datetime", "min"),
                response_last_arrival_datetime=("arrival_datetime", "max"),
                response_last_back_in_service_datetime=("back_in_service_datetime", "max"),
                response_detail_apparatus_count=("apparatus", "nunique"),
                response_detail_primary_apparatus_count=("is_primary_apparatus", "sum"),
            )
            .reset_index()
        )

        response_agg["response_detail_external_apparatus_count"] = (
            response_agg["response_detail_apparatus_count"]
            - response_agg["response_detail_primary_apparatus_count"]
        )

        # response detail only joins where an incident_number exists
        master = master.merge(
            response_agg,
            on="incident_number",
            how="left",
        )
    else:
        for col in [
            "response_alarm_datetime",
            "response_first_dispatch_datetime",
            "response_first_arrival_datetime",
            "response_last_arrival_datetime",
            "response_last_back_in_service_datetime",
            "response_detail_apparatus_count",
            "response_detail_primary_apparatus_count",
            "response_detail_external_apparatus_count",
        ]:
            master[col] = pd.NA

    master["apparatus_count_difference_vs_dispatch_primary"] = pd.NA
    master["apparatus_count_match_dispatch_primary"] = pd.NA

    comparable = (
        master["reported_apparatus_count"].notna()
        & master["dispatch_primary_apparatus_count"].notna()
    )

    master.loc[comparable, "apparatus_count_difference_vs_dispatch_primary"] = (
        master.loc[comparable, "reported_apparatus_count"]
        - master.loc[comparable, "dispatch_primary_apparatus_count"]
    )

    master.loc[comparable, "apparatus_count_match_dispatch_primary"] = (
        master.loc[comparable, "apparatus_count_difference_vs_dispatch_primary"] == 0
    )

    # parse dispatch datetime for coalescing
    dispatch_dt = pd.to_datetime(master["dispatch_incident_datetime"], errors="coerce")

    # if canonical incident time is missing but dispatch has time, use dispatch datetime
    use_dispatch_time = master["incident_time"].isna() & dispatch_dt.notna()

    master.loc[use_dispatch_time, "incident_datetime"] = dispatch_dt.loc[use_dispatch_time]

    master.loc[use_dispatch_time, "incident_date"] = (
        dispatch_dt.loc[use_dispatch_time]
        .dt.date
        .astype("string")
    )

    master.loc[use_dispatch_time, "incident_time"] = (
        dispatch_dt.loc[use_dispatch_time]
        .dt.strftime("%H:%M:%S")
    )

    # fill canonical fields from dispatch when incident-level fields are missing
    master["address"] = master["address"].fillna(master["dispatch_address"])
    master["city_code"] = master["city_code"].fillna(master["dispatch_city_code"])
    master["call_type_raw"] = master["call_type_raw"].fillna(master["dispatch_call_type_raw"])

    if "call_type_standard" in master.columns:
        master["call_type_standard"] = master["call_type_standard"].fillna(
            master["dispatch_call_type_standard"]
        )

    # preserve existing lat/lon if present, otherwise fill from dispatch logs
    master["longitude"] = master["longitude"].fillna(master["dispatch_longitude"])
    master["latitude"] = master["latitude"].fillna(master["dispatch_latitude"])

    # Parcel-level address for assessor joins — unit designators stripped
    master["assessor_address"] = build_assessor_address(master["address"])

    # ── Assessor enrichment (building value, lot size, occupancy) ─────────────
    master = enrich_with_assessor(master)

    master["has_dispatch_match"] = master["has_dispatch_record"]

    # Call types seem to universally agree - drop the standard one for now unless and until we get a standard list
    if "call_type_standard" in master.columns:
        master = master.drop(columns=["call_type_standard"])

    # Dropping dispatch_incident_datetime as duplicative once canonical datetime is filled
    if "dispatch_incident_datetime" in master.columns:
        master = master.drop(columns=["dispatch_incident_datetime"])

    # Derive NFIRS category from the final coalesced call_type_raw
    master["call_type_category"] = classify_call_type_category(master["call_type_raw"])

    # ── Temporal features ─────────────────────────────────────────────────────
    master = add_temporal_features(master, "incident_datetime")

    # ── Turnout time ──────────────────────────────────────────────────────────
    master["turnout_time_sec"] = np.where(
        master["call_type_category"] == "Rescue & EMS",
        TURNOUT_TIME_EMS_SEC,
        TURNOUT_TIME_OTHER_SEC,
    )

    # ── First unit travel time ────────────────────────────────────────────────
    _dispatch    = pd.to_datetime(master["response_first_dispatch_datetime"], errors="coerce")
    _arrival     = pd.to_datetime(master["response_first_arrival_datetime"],  errors="coerce")
    _raw_diff    = (_arrival - _dispatch).dt.total_seconds() / 60
    _travel      = _raw_diff - master["turnout_time_sec"] / 60
    master["first_unit_travel_time_min"] = (
        _travel.where(_travel > 0, other=_raw_diff)
        .where(_raw_diff.notna())
        .round(2)
    )

    # ── Time to full response ─────────────────────────────────────────────────
    _last_arrival = pd.to_datetime(master["response_last_arrival_datetime"], errors="coerce")
    master["time_to_full_response_min"] = (
        (_last_arrival - _dispatch).dt.total_seconds() / 60
    ).round(2)

    # ── Incident duration ─────────────────────────────────────────────────────
    _last_bos = pd.to_datetime(master["response_last_back_in_service_datetime"], errors="coerce")
    master["incident_duration_min"] = (
        (_last_bos - _dispatch).dt.total_seconds() / 60
    ).round(2)

    # ── Mutual aid flags ──────────────────────────────────────────────────────
    _ext_count = (
        master["dispatch_external_apparatus_count"]
        .fillna(master["response_detail_external_apparatus_count"])
        .fillna(0)
    )
    _primary_count = (
        master["dispatch_primary_apparatus_count"]
        .fillna(master["response_detail_primary_apparatus_count"])
        .fillna(0)
    )
    master["mutual_aid_incoming"] = (master["city_code"] == "GOR") & (_ext_count > 0)
    master["mutual_aid_outgoing"] = (
        master["city_code"].notna()
        & (master["city_code"] != "GOR")
        & (_primary_count > 0)
    )

    # ── Concurrent incident load ───────────────────────────────────────────────
    master["concurrent_incident_count"] = _count_concurrent_incidents(master)

    # ── Prior incidents at same address (12 months) ───────────────────────────
    master["prior_incidents_at_address_12mo"] = _count_prior_address_incidents(master)

    # ── Enforce column order ──────────────────────────────────────────────────
    ordered = [c for c in MASTER_COLUMN_ORDER if c in master.columns]
    extra   = [c for c in master.columns if c not in MASTER_COLUMN_ORDER]
    master  = master[ordered + extra]

    return master