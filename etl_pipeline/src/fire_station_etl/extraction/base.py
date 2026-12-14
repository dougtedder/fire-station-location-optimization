from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

import pandas as pd


class BaseFileProcessor(ABC):
    """Abstract interface for source-specific processors."""

    def __init__(self, source_config: dict):
        self.source_config = source_config

    @abstractmethod
    def process(self, df: pd.DataFrame, source_path: Path) -> pd.DataFrame:
        """Transform a raw source dataframe into canonical columns."""
        raise NotImplementedError
