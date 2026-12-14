from __future__ import annotations

from pathlib import Path


SUPPORTED_EXTENSIONS: tuple[str, ...] = (".xlsx", ".xls", ".csv")



def discover_input_files(input_dir: Path) -> list[Path]:
    """Return supported files from the raw input directory."""
    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    files = [
        path
        for path in sorted(input_dir.iterdir())
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return files
