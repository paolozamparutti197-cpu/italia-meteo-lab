from __future__ import annotations

from datetime import datetime

from .base import DataSource, FetchResult


class ArpaRegionalStub(DataSource):
    """Stub intenzionale: ogni ARPA richiede licenza, formato ed endpoint verificati."""

    def fetch(self, since: datetime | None = None) -> FetchResult:
        raise RuntimeError(
            "Sorgente ARPA non configurata. Creare un plugin regionale usando esclusivamente "
            "endpoint ufficiali verificati; vedere docs/ADDING_A_SOURCE.md."
        )

