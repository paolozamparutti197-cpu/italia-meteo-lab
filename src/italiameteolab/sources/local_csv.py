from __future__ import annotations

import csv
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .base import DataSource, FetchResult


COLUMN_ALIASES = {
    "id_stazione": "station_id", "station": "station_id", "codice": "station_id",
    "nome_stazione": "station_name", "nome": "station_name",
    "rete": "network", "regione": "region", "latitudine": "latitude",
    "longitudine": "longitude", "quota": "elevation_m", "data": "timestamp",
    "date": "timestamp", "datetime": "timestamp", "ora": "timestamp",
    "variabile": "variable", "parametro": "variable", "valore": "value",
    "unita": "unit", "unità": "unit", "qualita": "source_quality",
    "qualità": "source_quality",
}

VARIABLE_ALIASES = {
    "tmin": "temperature_min", "temp_min": "temperature_min", "temperatura_minima": "temperature_min",
    "tmax": "temperature_max", "temp_max": "temperature_max", "temperatura_massima": "temperature_max",
    "tmean": "temperature_mean", "tmedia": "temperature_mean", "temperatura_media": "temperature_mean",
    "prec": "precipitation", "prcp": "precipitation", "pioggia": "precipitation",
    "rh": "humidity", "umidita": "humidity", "umidità": "humidity",
    "pressione": "pressure", "press": "pressure", "vento_medio": "wind_mean",
    "raffica": "wind_gust", "direzione_vento": "wind_direction", "dewpoint": "dew_point",
}

DEFAULT_UNITS = {
    "temperature_min": "°C", "temperature_max": "°C", "temperature_mean": "°C",
    "dew_point": "°C", "heat_index": "°C", "wind_chill": "°C",
    "precipitation": "mm", "humidity": "%", "pressure": "hPa",
    "wind_mean": "m/s", "wind_gust": "m/s", "wind_direction": "degree",
}


def _slug(value: object) -> str:
    text = str(value).strip().lower().replace(" ", "_")
    return re.sub(r"[^a-z0-9_àèéìòù]", "", text)


class LocalCsvSource(DataSource):
    def __init__(self, source_id: str, config: dict[str, object], root: Path) -> None:
        super().__init__(source_id, config)
        configured = Path(str(config.get("path", "")))
        self.path = configured if configured.is_absolute() else (root / configured).resolve()
        self.root = root

    def fetch(self, since: datetime | None = None) -> FetchResult:
        if not self.path.exists():
            raise FileNotFoundError(f"CSV locale non trovato: {self.path}")
        delimiter = str(self.config.get("delimiter") or self._detect_delimiter())
        decimal = str(self.config.get("decimal", "."))
        frame = pd.read_csv(self.path, sep=delimiter, dtype=str, encoding="utf-8-sig")
        frame.columns = [COLUMN_ALIASES.get(_slug(col), _slug(col)) for col in frame.columns]
        required = {"station_id", "timestamp", "variable", "value"}
        missing = required - set(frame.columns)
        if missing:
            raise ValueError(f"Colonne CSV obbligatorie mancanti: {', '.join(sorted(missing))}")

        for column in ("station_name", "network", "region", "latitude", "longitude", "elevation_m", "unit", "source_quality"):
            if column not in frame:
                frame[column] = None
        frame["station_name"] = frame["station_name"].fillna(frame["station_id"])
        frame["network"] = frame["network"].fillna(str(self.config.get("default_network", "LOCALE")))
        frame["region"] = frame["region"].fillna("Non specificata")
        frame["variable"] = frame["variable"].map(lambda value: VARIABLE_ALIASES.get(_slug(value), _slug(value)))
        frame["unit"] = frame.apply(
            lambda row: row["unit"] if pd.notna(row["unit"]) and str(row["unit"]).strip() else DEFAULT_UNITS.get(row["variable"], ""),
            axis=1,
        )
        frame["value"] = pd.to_numeric(frame["value"].str.replace(decimal, ".", regex=False), errors="coerce")
        for column in ("latitude", "longitude", "elevation_m"):
            frame[column] = pd.to_numeric(frame[column].str.replace(decimal, ".", regex=False), errors="coerce")
        frame["timestamp"] = self._parse_timestamps(frame["timestamp"])
        frame = frame.dropna(subset=["timestamp", "value"]).copy()
        if since is not None:
            since_utc = pd.Timestamp(since)
            if since_utc.tzinfo is None:
                since_utc = since_utc.tz_localize("UTC")
            frame = frame[frame["timestamp"] > since_utc]

        raw_dir = self.root / "data" / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        snapshot = raw_dir / f"{self.source_id}_{stamp}_{self.path.name}"
        shutil.copy2(self.path, snapshot)
        newest = frame["timestamp"].max().to_pydatetime() if not frame.empty else since
        return FetchResult(self.source_id, frame, [str(snapshot)], newest, f"Letto {self.path.name}")

    def _detect_delimiter(self) -> str:
        with self.path.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(4096)
        return csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter

    def _parse_timestamps(self, values: pd.Series) -> pd.Series:
        timezone_name = str(self.config.get("timezone", "Europe/Rome"))
        parsed = pd.to_datetime(values, errors="coerce", dayfirst=True, format="mixed")
        if getattr(parsed.dt, "tz", None) is None:
            parsed = parsed.dt.tz_localize(timezone_name, ambiguous="NaT", nonexistent="shift_forward")
        return parsed.dt.tz_convert("UTC")
