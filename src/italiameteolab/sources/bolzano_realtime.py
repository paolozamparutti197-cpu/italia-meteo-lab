from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import DataSource, FetchResult


OFFICIAL_ENDPOINT = "https://daten.buergernetz.bz.it/services/weather/station"
CARDINAL_DEGREES = {
    "N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5,
    "SE": 135, "SSE": 157.5, "S": 180, "SSW": 202.5, "SW": 225,
    "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5,
}
FIELDS = {
    "t": ("temperature_mean", "°C", 1.0),
    "n": ("precipitation", "mm", 1.0),
    "ff": ("wind_mean", "m/s", 1 / 3.6),
    "wMax": ("wind_gust", "m/s", 1 / 3.6),
    "rh": ("humidity", "%", 1.0),
    "p": ("pressure", "hPa", 1.0),
}


class BolzanoRealtimeSource(DataSource):
    """Dati realtime ufficiali della Provincia autonoma di Bolzano (CC0).

    Il campo pioggia è l'accumulo dalla mezzanotte, come descritto dal catalogo:
    non va interpretato come incremento del singolo intervallo.
    """

    def __init__(self, source_id: str, config: dict[str, object], root: Path) -> None:
        super().__init__(source_id, config)
        self.root = root
        self.session = requests.Session()
        retry = Retry(total=3, backoff_factor=0.6, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def fetch(self, since: datetime | None = None) -> FetchResult:
        all_rows: list[dict[str, object]] = []
        snapshots: list[str] = []
        for category in self.config.get("categories", [1, 3]):
            response = self.session.get(
                OFFICIAL_ENDPOINT,
                params={"categoryId": int(category), "format": "json", "lang": str(self.config.get("language", "it"))},
                timeout=float(self.config.get("timeout_seconds", 30)),
            )
            response.raise_for_status()
            payload = response.json()
            rows = payload.get("rows", [])
            if not isinstance(rows, list):
                raise ValueError("Formato Bolzano inatteso: 'rows' non è una lista")
            all_rows.extend(rows)
            snapshots.append(self._snapshot(int(category), payload))
        frame = normalize_rows(all_rows)
        if since is not None and not frame.empty:
            threshold = pd.Timestamp(since)
            if threshold.tzinfo is None:
                threshold = threshold.tz_localize("UTC")
            threshold -= pd.Timedelta(hours=float(self.config.get("replay_hours", 2)))
            frame = frame[frame["timestamp"] > threshold]
        newest = frame["timestamp"].max().to_pydatetime() if not frame.empty else since
        return FetchResult(self.source_id, frame, snapshots, newest, f"{len(all_rows)} stazioni realtime lette")

    def _snapshot(self, category: int, payload: dict[str, object]) -> str:
        raw = self.root / "data" / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = raw / f"{self.source_id}_category{category}_{stamp}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)


def normalize_rows(rows: list[dict[str, object]]) -> pd.DataFrame:
    normalized: list[dict[str, object]] = []
    for station in rows:
        timestamp = pd.to_datetime(station.get("lastUpdated"), errors="coerce")
        if pd.isna(timestamp):
            continue
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize(
                "Europe/Rome", ambiguous="NaT", nonexistent="shift_forward"
            )
        if pd.isna(timestamp):
            continue
        raw_station_id = str(station.get("code") or station.get("id"))
        common = {
            # I codici locali possono coincidere con quelli di altre reti.
            "station_id": f"bolzano:{raw_station_id}",
            "station_name": str(station.get("name") or station.get("code") or station.get("id")),
            "network": "Provincia autonoma di Bolzano",
            "region": "Trentino-Alto Adige/Südtirol",
            "latitude": _number(station.get("latitude")), "longitude": _number(station.get("longitude")),
            "elevation_m": _number(station.get("altitude")), "timestamp": timestamp.tz_convert("UTC"),
            "source_quality": "realtime_non_validato",
        }
        for field, (variable, unit, factor) in FIELDS.items():
            value = _number(station.get(field))
            if value is not None:
                normalized.append({**common, "variable": variable, "value": value * factor, "unit": unit})
        direction = CARDINAL_DEGREES.get(str(station.get("dd", "")).upper())
        if direction is not None:
            normalized.append({**common, "variable": "wind_direction", "value": direction, "unit": "degree"})
    columns = ["station_id", "station_name", "network", "region", "latitude", "longitude", "elevation_m", "timestamp", "variable", "value", "unit", "source_quality"]
    return pd.DataFrame(normalized, columns=columns)


def _number(value: object) -> float | None:
    if value is None or str(value).strip() in ("", "--", "nan"):
        return None
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None
