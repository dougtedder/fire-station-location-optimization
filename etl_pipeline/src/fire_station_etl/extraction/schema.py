from __future__ import annotations

CANONICAL_INCIDENT_SCHEMA: dict[str, str] = {
    "source_file": "string",
    "source_name": "string",
    "incident_datetime": "datetime64[ns]",
    "incident_date": "string",
    "incident_time": "string",
    "incident_number": "string",
    "dispatch_run_number": "string",
    "address": "string",
    "city_code": "string",
    "call_type_raw": "string",
    "call_type_standard": "string",
    "longitude": "float64",
    "latitude": "float64",
    "primary_apparatus": "string",
    "external_apparatus": "string",
    "all_apparatus": "string",
}
