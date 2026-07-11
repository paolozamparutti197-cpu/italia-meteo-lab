from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import DataSource, FetchResult


STATIONS_ENDPOINT = "https://api.arpa.veneto.it/REST/v1/meteo_60gg"
DATA_ENDPOINT = "https://api.arpa.veneto.it/REST/v1/meteo_60gg_tabella"
SENSOR_CODES = {
    18: "TARIA2M",
    23: "PREC",
    19: "UMID2M",
    20036: "VVMEDARIT10M",
    22: "RADSOL",
    20: "PRESS",
}
COLUMNS = [
    "station_id", "station_name", "network", "region", "latitude", "longitude",
    "elevation_m", "timestamp", "variable", "value", "unit", "source_quality",
]


@dataclass
class ArpavStation:
    code: str
    sequence_code: str
    name: str
    province: str
    latitude: float
    longitude: float
    elevation_m: float | None
    sensors: set[str] = field(default_factory=set)


class ArpavVenetoSource(DataSource):
    """Dati giornalieri automatici ARPAV degli ultimi 60 giorni."""

    def __init__(self, source_id: str, config: dict[str, object], root: Path) -> None:
        super().__init__(source_id, config)
        self.root = root
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "ItaliaMeteoLab/0.1 ricerca-meteorologica"})
        retry = Retry(
            total=3,
            backoff_factor=0.7,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def fetch(self, since: datetime | None = None) -> FetchResult:
        timeout = float(self.config.get("timeout_seconds", 60))
        catalogs: dict[int, list[dict[str, object]]] = {}
        for coordinate_code in SENSOR_CODES:
            catalogs[coordinate_code] = self._get_json(
                STATIONS_ENDPOINT, {"coordcd": coordinate_code}, timeout
            )
        stations = merge_station_catalogs(catalogs)
        self._write_station_catalog(stations)

        configured = {str(value) for value in self.config.get("station_codes", [])}
        selected = [station for station in stations if not configured or station.code in configured]
        limit = int(self.config.get("station_limit", 0) or 0)
        if limit > 0:
            selected = selected[:limit]

        replay_days = int(self.config.get("replay_days", 10))
        cutoff = pd.Timestamp.now(tz="Europe/Rome").normalize() - pd.Timedelta(days=replay_days - 1)
        if since is not None:
            latest = pd.Timestamp(since)
            if latest.tzinfo is None:
                latest = latest.tz_localize("UTC")
            cutoff = min(cutoff, latest.tz_convert("Europe/Rome").normalize() - pd.Timedelta(days=1))

        frames: list[pd.DataFrame] = []
        raw_tables: list[dict[str, object]] = []
        errors: list[str] = []
        workers = max(1, min(int(self.config.get("max_workers", 6)), 8))

        def fetch_station(station: ArpavStation) -> tuple[ArpavStation, list[dict[str, object]]]:
            records = self._get_json(
                DATA_ENDPOINT, {"codseqst": station.sequence_code}, timeout
            )
            return station, records

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(fetch_station, station): station for station in selected}
            for future in as_completed(futures):
                station = futures[future]
                try:
                    _, records = future.result()
                    raw_tables.append({"station": station.code, "records": records})
                    frame = parse_arpav_records(records, station)
                    if not frame.empty:
                        frames.append(frame[frame["timestamp"] >= cutoff.tz_convert("UTC")])
                except Exception as exc:
                    errors.append(f"{station.code} {station.name}: {exc}")

        if not frames and errors:
            raise RuntimeError(f"Nessun dato ARPAV acquisito; primo errore: {errors[0]}")
        frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)
        if not frame.empty:
            frame = frame.drop_duplicates(["station_id", "timestamp", "variable"], keep="last")

        raw_dir = self.root / "data" / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        raw_path = raw_dir / f"{self.source_id}_{stamp}.json"
        raw_path.write_text(json.dumps({
            "source": "ARPAV - dati meteo ultimi 60 giorni",
            "license": "CC BY 3.0",
            "catalog_station_count": len(stations),
            "selected_station_count": len(selected),
            "errors": errors,
            "tables": raw_tables,
        }, ensure_ascii=False), encoding="utf-8")
        newest = frame["timestamp"].max().to_pydatetime() if not frame.empty else since
        return FetchResult(
            self.source_id, frame, [str(raw_path)], newest,
            f"ARPAV Veneto: catalogo {len(stations)} stazioni, testate {len(selected)}, "
            f"{len(frame)} misure degli ultimi {replay_days} giorni, {len(errors)} errori",
        )

    def _get_json(self, url: str, params: dict[str, object], timeout: float) -> list[dict[str, object]]:
        response = self.session.get(url, params=params, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise ValueError("Risposta ARPAV non valida")
        data = payload.get("data")
        if not isinstance(data, list):
            raise ValueError("Campo data ARPAV mancante")
        return [item for item in data if isinstance(item, dict)]

    def _write_station_catalog(self, stations: list[ArpavStation]) -> None:
        output = self.root / "data" / "processed" / "arpav_veneto_stations.csv"
        output.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([{
            "station_id": f"arpav:{station.code}",
            "arpav_station_code": station.code,
            "arpav_sequence_code": station.sequence_code,
            "station_name": station.name,
            "province": station.province,
            "region": "Veneto",
            "latitude": station.latitude,
            "longitude": station.longitude,
            "elevation_m": station.elevation_m,
            "sensors": ",".join(sorted(station.sensors)),
            "source": "ARPAV",
        } for station in stations]).to_csv(output, index=False)


def merge_station_catalogs(catalogs: dict[int, list[dict[str, object]]]) -> list[ArpavStation]:
    merged: dict[str, ArpavStation] = {}
    for coordinate_code, records in catalogs.items():
        expected_sensor = SENSOR_CODES[coordinate_code]
        for record in records:
            code = str(record.get("codice_stazione", "")).strip()
            sequence_code = str(record.get("codseqst", "")).strip()
            if not code or not sequence_code:
                continue
            station = merged.get(code)
            if station is None:
                station = ArpavStation(
                    code=code,
                    sequence_code=sequence_code,
                    name=str(record.get("nome_stazione") or code),
                    province=str(record.get("provincia") or ""),
                    latitude=_float(record.get("latitudine")) or 0.0,
                    longitude=_float(record.get("longitudine")) or 0.0,
                    elevation_m=_float(record.get("altitude")),
                )
                merged[code] = station
            station.sensors.add(str(record.get("tipo") or expected_sensor))
    return sorted(merged.values(), key=lambda station: (station.province, station.name, station.code))


def parse_arpav_records(records: list[dict[str, object]], station: ArpavStation) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for record in records:
        sensor_type = str(record.get("tipo") or "").upper()
        mappings = _mapped_values(sensor_type, record.get("valore"))
        if not mappings:
            continue
        timestamp = pd.to_datetime(record.get("dataora"), errors="coerce")
        if pd.isna(timestamp):
            continue
        timestamp = timestamp.tz_localize("Europe/Rome").replace(hour=12).tz_convert("UTC")
        common = {
            "station_id": f"arpav:{station.code}",
            "station_name": station.name,
            "network": "ARPAV Veneto",
            "region": "Veneto",
            "latitude": station.latitude,
            "longitude": station.longitude,
            "elevation_m": station.elevation_m,
            "timestamp": timestamp,
            "source_quality": "giornaliero_automatico_non_validato",
        }
        for variable, value, unit in mappings:
            rows.append({**common, "variable": variable, "value": value, "unit": unit})
    return pd.DataFrame(rows, columns=COLUMNS)


def _mapped_values(sensor_type: str, raw_value: object) -> list[tuple[str, float, str]]:
    value = _decode_value(raw_value)
    if sensor_type == "TARIA2M" and isinstance(value, dict):
        return _dict_values(value, {
            "MINIMO": ("temperature_min", "°C"),
            "MEDIO": ("temperature_mean", "°C"),
            "MASSIMO": ("temperature_max", "°C"),
        })
    if sensor_type == "UMID2M" and isinstance(value, dict):
        return _dict_values(value, {
            "MINIMO": ("humidity_min", "%"), "MASSIMO": ("humidity_max", "%")
        })
    if sensor_type == "VRAFFICA10M" and isinstance(value, dict):
        number = _float(value.get("MASSIMO"))
        return [("wind_gust", number, "m/s")] if number is not None else []
    if sensor_type == "DVENTO10M" and isinstance(value, dict):
        number = _float(value.get("GRADI"))
        return [("wind_direction", number, "degree")] if number is not None else []
    simple = {
        "PREC": ("precipitation", "mm"),
        "VVMEDARIT10M": ("wind_mean", "m/s"),
        "PRESS": ("pressure", "hPa"),
        "RADSOL": ("solar_radiation", "MJ/m²"),
    }.get(sensor_type)
    number = _float(value)
    return [(simple[0], number, simple[1])] if simple and number is not None else []


def _decode_value(value: object) -> object:
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return None
    return value


def _dict_values(
    values: dict[str, object], mappings: dict[str, tuple[str, str]]
) -> list[tuple[str, float, str]]:
    result: list[tuple[str, float, str]] = []
    for key, (variable, unit) in mappings.items():
        number = _float(values.get(key))
        if number is not None:
            result.append((variable, number, unit))
    return result


def _float(value: object) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
