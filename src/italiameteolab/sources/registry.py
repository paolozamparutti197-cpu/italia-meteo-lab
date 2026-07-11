from __future__ import annotations

from pathlib import Path

from .arpa_stub import ArpaRegionalStub
from .arpae_realtime import ArpaeRealtimeSource
from .arpav_veneto import ArpavVenetoSource
from .base import DataSource
from .bolzano_realtime import BolzanoRealtimeSource
from .local_csv import LocalCsvSource
from .meteohub import MeteoHubSource
from .osmer_fvg import OsmerFvgSource
from .scia_archive import SciaArchiveSource


def build_source(root: Path, config: dict[str, object]) -> DataSource:
    plugin = str(config.get("plugin", ""))
    source_id = str(config.get("id", plugin))
    if plugin == "local_csv":
        return LocalCsvSource(source_id, config, root)
    if plugin == "arpa_stub":
        return ArpaRegionalStub(source_id, config)
    if plugin == "bolzano_realtime":
        return BolzanoRealtimeSource(source_id, config, root)
    if plugin == "meteohub":
        return MeteoHubSource(source_id, config, root)
    if plugin == "arpae_realtime":
        return ArpaeRealtimeSource(source_id, config, root)
    if plugin == "arpav_veneto":
        return ArpavVenetoSource(source_id, config, root)
    if plugin == "osmer_fvg":
        return OsmerFvgSource(source_id, config, root)
    if plugin == "scia_archive":
        return SciaArchiveSource(source_id, config, root)
    raise ValueError(f"Plugin sorgente sconosciuto: {plugin}")
