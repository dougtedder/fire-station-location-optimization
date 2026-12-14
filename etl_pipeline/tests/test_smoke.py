from fire_station_etl import config



def test_output_file_name_is_csv() -> None:
    assert config.OUTPUT_FILE_NAME.endswith(".csv")



def test_canonical_columns_contains_incident_number() -> None:
    assert "incident_number" in config.CANONICAL_COLUMNS
