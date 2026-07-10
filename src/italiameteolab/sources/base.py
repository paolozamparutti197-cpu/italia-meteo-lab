from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

import pandas as pd


@dataclass
class FetchResult:
    source_id: str
    frame: pd.DataFrame
    raw_files: list[str]
    newest_observation: datetime | None = None
    message: str = ""


class DataSource(ABC):
    """Contratto stabile dei plugin: acquisizione, normalizzazione e provenienza."""

    def __init__(self, source_id: str, config: dict[str, object]) -> None:
        self.source_id = source_id
        self.config = config

    @abstractmethod
    def fetch(self, since: datetime | None = None) -> FetchResult:
        """Restituisce osservazioni normalizzate; non scrive nel database."""

