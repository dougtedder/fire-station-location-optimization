from __future__ import annotations

from fnmatch import fnmatch
from pathlib import Path

from fire_station_etl import config
from fire_station_etl.extraction.processor_dispatch_headerless import HeaderlessDispatchProcessor
from fire_station_etl.extraction.processor_standard import StandardColumnsProcessor


PROCESSOR_REGISTRY = {
    #"headerless_dispatch": HeaderlessDispatchProcessor,
    "standard_columns": StandardColumnsProcessor,
    "headerless_dispatch_logs_positional": HeaderlessDispatchProcessor,
}



def get_source_config_for_file(path: Path) -> dict:
    for source_config in config.SOURCE_FILE_CONFIGS:
        for pattern in source_config.get("match_patterns", []):
            if fnmatch(path.name.lower(), pattern.lower()):
                return source_config
    return config.DEFAULT_SOURCE_CONFIG



def get_processor_for_file(path: Path):
    source_config = get_source_config_for_file(path)
    processor_name = source_config["processor"]
    processor_cls = PROCESSOR_REGISTRY[processor_name]
    return processor_cls(source_config), source_config
