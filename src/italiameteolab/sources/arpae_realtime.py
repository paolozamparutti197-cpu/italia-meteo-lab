from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import DataSource, FetchResult


OFFICIAL_ENDPOINT = (
    "https://dati-simc.arpae.it/opendata/osservati/meteo/realtime/realtime.jsonl"
)
VARIABLES = {
    "B12101": ("temperature_mean", "°C"),
    "B13003": ("humidity", "%"),
    "B13011": ("precipitation", "mm"),
    "B11001": ("wind_direction", "degree"),
    "B11002": ("wind_mean", "m/s"),
    "B11041": ("wind_gust", "m/s"),
    "B10004": ("pressure", "hPa"),
    "B10051": ("pressure", "hPa"),
}
COLUMNS = [
    "station_id", "station_name", "network", "region", "latitude", "longitude",
    "elevation_m", "timestamp", "variable", "value", "unit", "source_quality",
]


class ArpaeRealtimeSource(DataSource):
    """Flusso osservativo ufficiale ARPAE Emilia-Romagna in formato DB-All.e."""

    def __init__(self, source_id: str, config: dict[str, object], root: Path) -> None:
        super().__init__(source_id, config)
        self.root = root
        self.session = requests.Session()
        retry = Retry(
            total=3,
            backoff_factor=0.7,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def fetch(self, since: datetime | None = None) -> FetchResult:
        response = self.session.get(
            str(self.config.get("endpoint", OFFICIAL_ENDPOINT)),
            stream=True,
            timeout=float(self.config.get("timeout_seconds", 90)),
        )
        response.raise_for_status()
        raw_dir = self.root / "data" / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        raw_path = raw_dir / f"{self.source_id}_{stamp}.jsonl"
        maximum = int(float(self.config.get("max_download_mb", 30)) * 1024 * 1024)
        written = 0
        with raw_path.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                written += len(chunk)
                if written > maximum:
                    handle.close()
                    raw_path.unlink(missing_ok=True)
                    raise ValueError("Il flusso ARPAE supera il limite di download configurato")
                handle.write(chunk)

        frame = parse_arpae_lines(_read_json_lines(raw_path))
        if since is not None and not frame.empty:
            threshold = pd.Timestamp(since)
            if threshold.tzinfo is None:
                threshold = threshold.tz_localize("UTC")
            threshold -= pd.Timedelta(hours=float(self.config.get("replay_hours", 6)))
            frame = frame[frame["timestamp"] > threshold]
        newest = frame["timestamp"].max().to_pydatetime() if not frame.empty else since
        return FetchResult(
            self.source_id,
            frame,
            [str(raw_path)],
            newest,
            f"Flusso ARPAE realtime: {len(frame)} misure normalizzate",
        )


def _read_json_lines(path: Path) -> Iterator[dict[str, object]]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def parse_arpae_lines(records: Iterator[dict[str, object]]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for record in records:
        timestamp = pd.to_datetime(record.get("date") or record.get("datetime"), utc=True, errors="coerce")
        if pd.isna(timestamp):
            continue
        contexts = record.get("data") or []
        metadata: dict[str, object] = {}
        for context in contexts:
            if not isinstance(context, dict):
                continue
            for code, packed in (context.get("vars") or {}).items():
                if code in {"B01019", "B01194", "B05001", "B06001", "B07030"}:
                    metadata[code] = _packed_value(packed)
        network = str(metadata.get("B01194") or record.get("network") or "ARPAE")
        ident = record.get("ident")
        lon = _coordinate(metadata.get("B06001"), record.get("lon"))
        lat = _coordinate(metadata.get("B05001"), record.get("lat"))
        station_key = str(ident or f"{lat:.5f}_{lon:.5f}").replace(" ", "_")
        common = {
            "station_id": f"arpae:{network}:{station_key}",
            "station_name": str(metadata.get("B01019") or ident or station_key),
            "network": f"ARPAE Emilia-Romagna ({network})",
            "region": "Emilia-Romagna",
            "latitude": lat,
            "longitude": lon,
            "elevation_m": _number(metadata.get("B07030")),
            "timestamp": timestamp,
            "source_quality": "realtime_auto_qc",
        }
        candidates: dict[str, tuple[tuple[int, int], dict[str, object]]] = {}
        for context in contexts:
            if not isinstance(context, dict):
                continue
            timerange = context.get("timerange") or []
            pind = int(timerange[0]) if timerange and timerange[0] is not None else -1
            interval = int(timerange[2]) if len(timerange) > 2 and timerange[2] is not None else 0
            for code, packed in (context.get("vars") or {}).items():
                if code not in VARIABLES:
                    continue
                variable, unit = VARIABLES[code]
                selected_variable = variable
                rank = _selection_rank(code, pind, interval)
                if code == "B12101" and pind == 2:
                    selected_variable, rank = "temperature_max", (0, interval)
                elif code == "B12101" and pind == 3:
                    selected_variable, rank = "temperature_min", (0, interval)
                value = _convert(code, _packed_value(packed))
                if value is None or rank[0] >= 99:
                    continue
                row = {**common, "variable": selected_variable, "value": value, "unit": unit}
                current = candidates.get(selected_variable)
                if current is None or rank < current[0]:
                    candidates[selected_variable] = (rank, row)
        rows.extend(item[1] for item in candidates.values())
    return pd.DataFrame(rows, columns=COLUMNS)


def _selection_rank(code: str, pind: int, interval: int) -> tuple[int, int]:
    if code == "B13011":
        return (0, interval) if pind == 1 and interval == 900 else (99, interval)
    if code == "B12101":
        if pind in (2, 3):
            return (0, interval)
        return (0 if pind == 254 else 1 if pind == 0 else 99, interval)
    return (0 if pind == 254 else 1 if pind == 0 else 2, interval)


def _packed_value(value: object) -> object:
    return value.get("v") if isinstance(value, dict) else value


def _coordinate(primary: object, fallback: object) -> float:
    value = _number(primary)
    if value is None:
        value = _number(fallback) or 0.0
        if abs(value) > 1000:
            value /= 100000.0
    return value


def _number(value: object) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _convert(code: str, packed: object) -> float | None:
    value = _number(packed)
    if value is None:
        return None
    if code == "B12101" and value > 150:
        return value - 273.15
    if code in {"B10004", "B10051"} and value > 2000:
        return value / 100.0
    return value
