import pandas as pd


def build_incident_apparatus_detail(combined: pd.DataFrame) -> pd.DataFrame:
    detail = combined.loc[
        combined["source_name"] == "incident_response_detail",
        [
            "incident_number",
            "apparatus",
            "alarm_datetime",
            "dispatch_datetime",
            "arrival_datetime",
            "back_in_service_datetime",
        ],
    ].copy()

    for col in [
        "alarm_datetime",
        "dispatch_datetime",
        "arrival_datetime",
        "back_in_service_datetime",
    ]:
        detail[col] = pd.to_datetime(detail[col], errors="coerce")

    detail["apparatus"] = detail["apparatus"].astype("string").str.strip()
    detail["is_primary_apparatus"] = detail["apparatus"].str.startswith("GO", na=False)

    detail["apparatus_response_minutes"] = (
        detail["arrival_datetime"] - detail["dispatch_datetime"]
    ).dt.total_seconds() / 60

    detail["apparatus_committed_minutes"] = (
        detail["back_in_service_datetime"] - detail["dispatch_datetime"]
    ).dt.total_seconds() / 60

    return detail