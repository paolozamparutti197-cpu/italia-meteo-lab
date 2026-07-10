from __future__ import annotations

import fnmatch
import gzip
import io
import json
import os
import re
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import DataSource, FetchResult


BASE_URL = "https://meteohub.agenziaitaliameteo.it"
API_URL = f"{BASE_URL}/api"
LOGIN_URL = f"{BASE_URL}/auth/login"

# Descrittori BUFR verificati nella tabella B pubblicata da DB-All.e/ARPAE.
# Il secondo elemento è l'unità nativa, usata per la conversione interna.
BUFR_VARIABLES: dict[str, tuple[str, str]] = {
    "B10004": ("pressure", "Pa"),
    "B10051": ("pressure", "Pa"),
    "B10052": ("pressure", "Pa"),
    "B11001": ("wind_direction", "degree"),
    "B11002": ("wind_mean", "m/s"),
    "B11041": ("wind_gust", "m/s"),
    "B12101": ("temperature_mean", "K"),
    "B12103": ("dew_point", "K"),
    "B12104": ("temperature_mean", "K"),
    "B12106": ("dew_point", "K"),
    "B12111": ("temperature_max", "K"),
    "B12112": ("temperature_min", "K"),
    "B12114": ("temperature_max", "K"),
    "B12115": ("temperature_min", "K"),
    "B13003": ("humidity", "%"),
    "B13011": ("precipitation", "kg/m²"),
}

NAME_VARIABLES = {
    "air_temperature": "temperature_mean",
    "temperature": "temperature_mean",
    "temperatura": "temperature_mean",
    "temperature_min": "temperature_min",
    "minimum_temperature": "temperature_min",
    "temperature_max": "temperature_max",
    "maximum_temperature": "temperature_max",
    "dew_point": "dew_point",
    "dewpoint": "dew_point",
    "relative_humidity": "humidity",
    "humidity": "humidity",
    "pressure": "pressure",
    "air_pressure": "pressure",
    "wind_speed": "wind_mean",
    "wind_mean": "wind_mean",
    "wind_gust": "wind_gust",
    "gust": "wind_gust",
    "wind_direction": "wind_direction",
    "precipitation": "precipitation",
    "total_precipitation": "precipitation",
}

TARGET_UNITS = {
    "temperature_min": "°C", "temperature_max": "°C", "temperature_mean": "°C",
    "dew_point": "°C", "precipitation": "mm", "humidity": "%", "pressure": "hPa",
    "wind_mean": "m/s", "wind_gust": "m/s", "wind_direction": "degree",
}

REGIONS = {
    "basilicata": "Basilicata", "bolzanoboze": "Trentino-Alto Adige/Südtirol",
    "calabria": "Calabria", "campania": "Campania", "lazio": "Lazio",
    "liguria": "Liguria", "lombardia": "Lombardia", "marche": "Marche",
    "molise": "Molise", "piemonte": "Piemonte", "puglia": "Puglia",
    "sardegna": "Sardegna", "sicilia": "Sicilia", "umbria": "Umbria",
    "veneto": "Veneto", "trentino": "Trentino-Alto Adige/Südtirol",
    "toscana": "Toscana",
}

OUTPUT_COLUMNS = [
    "station_id", "station_name", "network", "region", "latitude", "longitude",
    "elevation_m", "timestamp", "variable", "value", "unit", "source_quality",
]


class MeteoHubSource(DataSource):
    """Client asincrono per le osservazioni nazionali di Agenzia ItaliaMeteo.

    Il catalogo OBS viene scoperto dall'API pubblica. Le estrazioni richiedono un
    account; credenziali o token sono letti solo dall'ambiente. Una finestra di
    replay conserva nel raw le correzioni pubblicate nei giorni successivi.
    """

    def __init__(self, source_id: str, config: dict[str, object], root: Path) -> None:
        super().__init__(source_id, config)
        self.root = root
        self.timeout = float(config.get("timeout_seconds", 60))
        self.session = requests.Session()
        retry = Retry(
            total=3, backoff_factor=0.8,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def fetch(self, since: datetime | None = None) -> FetchResult:
        self._authenticate()
        dataset_ids = self._dataset_ids()
        ranges = self._time_ranges(since)
        groups = list(_chunks(dataset_ids, int(self.config.get("dataset_batch_size", 25))))
        jobs: dict[str, dict[str, object]] = {}
        for range_index, (start, end) in enumerate(ranges):
            for group_index, datasets in enumerate(groups):
                request_name = (
                    f"iml_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_"
                    f"{range_index}_{group_index}"
                )
                body: dict[str, object] = {
                    "request_name": request_name,
                    "reftime": {"from": _iso(start), "to": _iso(end)},
                    "dataset_names": datasets,
                    "output_format": "json",
                    "only_reliable": bool(self.config.get("only_reliable", True)),
                }
                filters = self.config.get("filters")
                if isinstance(filters, dict) and filters:
                    body["filters"] = filters
                response = self.session.post(
                    f"{API_URL}/data", json=body, timeout=self.timeout
                )
                response.raise_for_status()
                payload = response.json()
                request_id = payload.get("request_id") or payload.get("id")
                if request_id is None:
                    raise RuntimeError(f"MeteoHub non ha restituito request_id: {payload}")
                jobs[str(request_id)] = {"datasets": datasets, "body": body}

        completed = self._wait_for_jobs(set(jobs))
        frames: list[pd.DataFrame] = []
        raw_files: list[str] = []
        variable_map = self.config.get("variable_map")
        for request_id, filenames in completed.items():
            for filename in filenames:
                download_name = Path(filename).name
                response = self.session.get(
                    f"{API_URL}/data/{quote(download_name, safe='')}",
                    timeout=self.timeout,
                    stream=True,
                )
                response.raise_for_status()
                snapshot = self._download_snapshot(request_id, filename, response)
                raw_files.append(str(snapshot))
                frames.append(
                    parse_meteohub_path(
                        snapshot,
                        variable_map if isinstance(variable_map, dict) else None,
                        "meteohub_reliable" if self.config.get("only_reliable", True)
                        else "meteohub_provisional",
                    )
                )
                response.close()
        frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=OUTPUT_COLUMNS)
        if not frame.empty:
            frame = frame.drop_duplicates(
                ["station_id", "timestamp", "variable", "value", "unit"]
            ).reset_index(drop=True)
        newest = frame["timestamp"].max().to_pydatetime() if not frame.empty else since
        message = (
            f"{len(dataset_ids)} reti OBS, {len(jobs)} richieste, "
            f"{frame['station_id'].nunique() if not frame.empty else 0} stazioni"
        )
        return FetchResult(self.source_id, frame, raw_files, newest, message)

    def _authenticate(self) -> None:
        token = os.getenv("METEOHUB_TOKEN", "").strip()
        if not token:
            username = os.getenv("METEOHUB_USERNAME", "").strip()
            password = os.getenv("METEOHUB_PASSWORD", "")
            if not username or not password:
                raise RuntimeError(
                    "MeteoHub richiede METEOHUB_USERNAME/METEOHUB_PASSWORD oppure "
                    "METEOHUB_TOKEN nel file .env"
                )
            response = self.session.post(
                LOGIN_URL,
                json={"username": username, "password": password},
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, str):
                token = payload.strip()
            elif isinstance(payload, dict):
                token = str(
                    payload.get("access_token") or payload.get("token")
                    or payload.get("accessToken") or ""
                ).strip()
            else:
                token = ""
            if not token:
                raise RuntimeError("Login MeteoHub riuscito ma access token assente")
        self.session.headers.update({"Authorization": f"Bearer {token}"})

    def _dataset_ids(self) -> list[str]:
        configured = self.config.get("dataset_ids")
        if isinstance(configured, list) and configured:
            return [str(value) for value in configured]
        response = self.session.get(f"{API_URL}/datasets", timeout=self.timeout)
        response.raise_for_status()
        datasets = response.json()
        if not isinstance(datasets, list):
            raise RuntimeError("Catalogo MeteoHub inatteso: non è una lista")
        patterns = self.config.get("dataset_patterns", ["dpcn-*", "open-*", "sir-*"])
        patterns = [str(value).lower() for value in patterns] if isinstance(patterns, list) else [str(patterns).lower()]
        selected = sorted({
            str(item.get("id")) for item in datasets
            if isinstance(item, dict)
            and str(item.get("category", "")).upper() == "OBS"
            and bool(item.get("is_public", False))
            and any(fnmatch.fnmatch(str(item.get("id", "")).lower(), pattern) for pattern in patterns)
        })
        if not selected:
            raise RuntimeError(f"Nessuna rete OBS corrisponde ai pattern {patterns}")
        return selected

    def _time_ranges(self, since: datetime | None) -> list[tuple[datetime, datetime]]:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        if since is None:
            start = now - timedelta(days=float(self.config.get("initial_lookback_days", 3)))
        else:
            start = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
            start = start.astimezone(timezone.utc) - timedelta(
                days=float(self.config.get("replay_days", 3))
            )
        if start >= now:
            start = now - timedelta(hours=1)
        window = timedelta(days=float(self.config.get("window_days", 3)))
        result: list[tuple[datetime, datetime]] = []
        cursor = start
        while cursor < now:
            end = min(cursor + window, now)
            result.append((cursor, end))
            cursor = end
        return result

    def _wait_for_jobs(self, pending_ids: set[str]) -> dict[str, list[str]]:
        deadline = time.monotonic() + float(self.config.get("poll_timeout_seconds", 600))
        interval = float(self.config.get("poll_interval_seconds", 5))
        pending = set(pending_ids)
        completed: dict[str, list[str]] = {}
        while pending:
            response = self.session.get(f"{API_URL}/requests", timeout=self.timeout)
            response.raise_for_status()
            items = _request_items(response.json())
            by_id = {
                str(item.get("request_id") or item.get("id")): item
                for item in items if isinstance(item, dict)
            }
            for request_id in list(pending):
                item = by_id.get(request_id)
                if not item:
                    continue
                filenames = _filenames(item.get("fileoutput") or item.get("file_output"))
                state = str(item.get("status") or item.get("state") or "").lower()
                if filenames:
                    completed[request_id] = filenames
                    pending.remove(request_id)
                elif state in {"failed", "error", "cancelled", "canceled", "expired"}:
                    raise RuntimeError(
                        f"Estrazione MeteoHub {request_id} fallita: "
                        f"{item.get('message') or item.get('error') or state}"
                    )
            if pending and time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Timeout MeteoHub: richieste ancora in attesa {sorted(pending)}"
                )
            if pending:
                time.sleep(max(0.1, interval))
        return completed

    def _download_snapshot(
        self, request_id: str, filename: str, response: requests.Response
    ) -> Path:
        raw = self.root / "data" / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name) or "output.jsonl"
        path = raw / f"{self.source_id}_{stamp}_{request_id}_{safe_name}"
        partial = path.with_suffix(path.suffix + ".part")
        max_bytes = int(float(self.config.get("max_download_mb", 250)) * 1024 * 1024)
        announced = _integer(response.headers.get("content-length"))
        if announced is not None and announced > max_bytes:
            raise RuntimeError(
                f"Output MeteoHub troppo grande ({announced / 1024 / 1024:.1f} MB); "
                "ridurre window_days o dataset_batch_size"
            )
        written = 0
        try:
            with partial.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > max_bytes:
                        raise RuntimeError(
                            f"Output MeteoHub oltre max_download_mb "
                            f"({max_bytes / 1024 / 1024:.0f} MB)"
                        )
                    handle.write(chunk)
            partial.replace(path)
        except Exception:
            partial.unlink(missing_ok=True)
            raise
        return path


def discover_official_observation_ids(
    datasets: list[dict[str, object]], patterns: list[str] | None = None
) -> list[str]:
    """Funzione pura usata dai test e dagli strumenti di ispezione catalogo."""
    selected_patterns = [value.lower() for value in (patterns or ["dpcn-*", "open-*", "sir-*"])]
    return sorted({
        str(item.get("id")) for item in datasets
        if str(item.get("category", "")).upper() == "OBS"
        and bool(item.get("is_public", False))
        and any(fnmatch.fnmatch(str(item.get("id", "")).lower(), pattern) for pattern in selected_patterns)
    })


def parse_meteohub_content(
    content: bytes,
    filename: str = "output.jsonl",
    variable_map: dict[str, object] | None = None,
    default_quality: str = "meteohub_provisional",
) -> pd.DataFrame:
    def objects() -> Iterable[object]:
        for part_name, payload in _payload_parts(content, filename):
            yield from _json_objects(payload, part_name)
    return _normalize_objects(objects(), variable_map or {}, default_quality)


def parse_meteohub_path(
    path: Path,
    variable_map: dict[str, object] | None = None,
    default_quality: str = "meteohub_provisional",
) -> pd.DataFrame:
    """Interpreta JSON Lines riga per riga, senza caricare il file raw in memoria."""
    with path.open("rb") as handle:
        signature = handle.read(4)
    if signature.startswith(b"PK") or signature[:2] == b"\x1f\x8b":
        return parse_meteohub_content(
            path.read_bytes(), path.name, variable_map, default_quality
        )

    def objects() -> Iterable[object]:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"JSON Lines non valido in {path.name}, riga {line_number}: {exc}"
                    ) from exc
    return _normalize_objects(objects(), variable_map or {}, default_quality)


def _normalize_objects(
    objects: Iterable[object], variable_map: dict[str, object], default_quality: str
) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for item in objects:
        for record in _root_records(item):
            _expand_record(record, {}, rows, variable_map, default_quality)
    return pd.DataFrame(rows, columns=OUTPUT_COLUMNS)


def _payload_parts(content: bytes, filename: str) -> Iterable[tuple[str, bytes]]:
    stream = io.BytesIO(content)
    if zipfile.is_zipfile(stream):
        with zipfile.ZipFile(stream) as archive:
            for name in archive.namelist():
                if not name.endswith("/"):
                    yield name, archive.read(name)
        return
    if content[:2] == b"\x1f\x8b" or filename.lower().endswith(".gz"):
        yield filename.removesuffix(".gz"), gzip.decompress(content)
        return
    yield filename, content


def _json_objects(content: bytes, name: str) -> Iterable[object]:
    text = content.decode("utf-8-sig", errors="strict").strip()
    if not text:
        return
    try:
        parsed = json.loads(text)
        yield parsed
        return
    except json.JSONDecodeError:
        pass
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON Lines non valido in {name}, riga {line_number}: {exc}") from exc


def _root_records(value: object) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if not isinstance(value, dict):
        return []
    for key in ("records", "rows", "features"):
        nested = value.get(key)
        if isinstance(nested, list):
            if key == "features":
                result = []
                for feature in nested:
                    if isinstance(feature, dict):
                        properties = feature.get("properties", {})
                        geometry = feature.get("geometry", {})
                        merged = dict(properties) if isinstance(properties, dict) else {}
                        if isinstance(geometry, dict) and isinstance(geometry.get("coordinates"), list):
                            coordinates = geometry["coordinates"]
                            if len(coordinates) >= 2:
                                merged.update({"longitude": coordinates[0], "latitude": coordinates[1]})
                        result.append(merged)
                return result
            return [item for item in nested if isinstance(item, dict)]
    return [value]


def _expand_record(
    record: dict[str, object],
    inherited: dict[str, object],
    output: list[dict[str, object]],
    variable_map: dict[str, object],
    default_quality: str,
) -> None:
    merged = {**inherited, **record}
    for key, value in _station_metadata(record).items():
        if merged.get(key) is None:
            merged[key] = value
    variable_code = _first(merged, "variable", "bcode", "quantity", "product", "var", "code")
    value = _first(merged, "value", "v", "val")
    if variable_code is not None and _number(value) is not None:
        _emit(merged, str(variable_code), value, _first(merged, "unit", "units"), output, variable_map, default_quality)

    for key in ("vars", "values", "variables"):
        variables = merged.get(key)
        if isinstance(variables, dict):
            for code, entry in variables.items():
                if isinstance(entry, dict):
                    entry_value = _first(entry, "value", "v", "val")
                    unit = _first(entry, "unit", "units")
                    combined = {**merged, **entry}
                else:
                    entry_value, unit, combined = entry, None, merged
                if _number(entry_value) is not None:
                    _emit(combined, str(code), entry_value, unit, output, variable_map, default_quality)

    base = {key: value for key, value in merged.items() if key not in ("data", "observations", "measurements")}
    for key in ("data", "observations", "measurements"):
        children = record.get(key)
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    _expand_record(child, base, output, variable_map, default_quality)


def _emit(
    record: dict[str, object], code: str, raw_value: object, raw_unit: object,
    output: list[dict[str, object]], variable_map: dict[str, object], default_quality: str,
) -> None:
    timestamp_value = _first(record, "timestamp", "datetime", "date", "observed_at", "reftime", "valid_time")
    timestamp = pd.to_datetime(timestamp_value, errors="coerce")
    if pd.isna(timestamp):
        return
    timestamp = pd.Timestamp(timestamp)
    timestamp = timestamp.tz_localize("UTC") if timestamp.tzinfo is None else timestamp.tz_convert("UTC")
    network = str(_first(record, "network", "dataset", "origin", "report") or "meteohub")
    latitude = _coordinate(_first(record, "latitude", "lat", "station.latitude", "station.lat"), True)
    longitude = _coordinate(_first(record, "longitude", "lon", "station.longitude", "station.lon"), False)
    ident = _first(record, "station_id", "station.code", "station.id", "station.identifier", "ident", "id_station")
    if ident is None and latitude is not None and longitude is not None:
        ident = f"{latitude:.5f}:{longitude:.5f}"
    if ident is None:
        return
    station_id = f"mh:{_slug(network)}:{str(ident).strip()}"
    station_name = str(_first(record, "station_name", "station.name", "name") or ident)
    mapping = _canonical_variable(code, variable_map)
    if mapping is None:
        return
    canonical, native_unit = mapping
    unit = str(raw_unit or native_unit or TARGET_UNITS.get(canonical, ""))
    value = float(_number(raw_value))
    value, unit = _convert_unit(canonical, value, unit)
    reliable = _first(record, "reliable", "is_reliable")
    quality = str(_first(record, "source_quality", "quality") or default_quality)
    if reliable is False or str(reliable).lower() == "false":
        quality = "meteohub_unreliable"
    output.append({
        "station_id": station_id, "station_name": station_name, "network": network,
        "region": _region(network), "latitude": latitude, "longitude": longitude,
        "elevation_m": _number(_first(record, "elevation_m", "elevation", "altitude", "station.elevation")),
        "timestamp": timestamp, "variable": canonical, "value": value, "unit": unit,
        "source_quality": quality,
    })


def _canonical_variable(
    code: str, custom: dict[str, object]
) -> tuple[str, str] | None:
    normalized_code = code.strip().upper()
    custom_value = custom.get(code) or custom.get(normalized_code)
    if custom_value:
        if isinstance(custom_value, dict):
            return str(custom_value.get("variable", _slug(code))), str(custom_value.get("unit", ""))
        return str(custom_value), ""
    if normalized_code in BUFR_VARIABLES:
        return BUFR_VARIABLES[normalized_code]
    slug = _slug(code)
    canonical = NAME_VARIABLES.get(slug)
    return (canonical, "") if canonical else None


def _station_metadata(record: dict[str, object]) -> dict[str, object]:
    metadata: dict[str, object] = {}
    data = record.get("data")
    if not isinstance(data, list):
        return metadata
    code_to_field = {
        "B01019": "station_name", "B01194": "network", "B05001": "latitude",
        "B06001": "longitude", "B07030": "elevation_m",
    }
    for child in data:
        if not isinstance(child, dict) or not isinstance(child.get("vars"), dict):
            continue
        for code, field in code_to_field.items():
            entry = child["vars"].get(code)
            if isinstance(entry, dict):
                value = _first(entry, "value", "v", "val")
            else:
                value = entry
            if value is not None:
                metadata[field] = value
    return metadata


def _convert_unit(variable: str, value: float, unit: str) -> tuple[float, str]:
    normalized = unit.strip().lower().replace(" ", "").replace("**", "^")
    if variable.startswith("temperature") or variable == "dew_point":
        if normalized in {"k", "kelvin"}:
            return value - 273.15, "°C"
        return value, "°C" if normalized in {"c", "°c", "degc", "celsius"} else unit
    if variable == "pressure" and normalized in {"pa", "pascal", "pascals"}:
        return value / 100.0, "hPa"
    if variable in {"wind_mean", "wind_gust"} and normalized in {"km/h", "kmh", "kmh-1"}:
        return value / 3.6, "m/s"
    if variable == "precipitation" and normalized in {"kg/m^2", "kg/m²", "kgm-2"}:
        return value, "mm"
    return value, TARGET_UNITS.get(variable, unit)


def _coordinate(value: object, latitude: bool) -> float | None:
    number = _number(value)
    if number is None:
        return None
    limit = 90 if latitude else 180
    # DB-All.e serializza lat/lon come gradi * 100000.
    if abs(number) >= 1000:
        number /= 100000.0
    return number if abs(number) <= limit else None


def _region(network: str) -> str:
    slug = _slug(network)
    for token, region in REGIONS.items():
        if token in slug:
            return region
    return "Non specificata"


def _first(record: dict[str, object], *paths: str) -> object:
    for path in paths:
        value: object = record
        found = True
        for part in path.split("."):
            if not isinstance(value, dict) or part not in value:
                found = False
                break
            value = value[part]
        if found and value is not None:
            return value
    return None


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).replace(",", "."))
        return number if pd.notna(number) else None
    except (TypeError, ValueError):
        return None


def _integer(value: object) -> int | None:
    try:
        return int(str(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _slug(value: object) -> str:
    text = str(value).strip().lower().replace(" ", "_").replace("-", "_")
    return re.sub(r"[^a-z0-9_àèéìòù]", "", text)


def _request_items(payload: object) -> list[dict[str, object]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("requests", "data", "results", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [payload]
    return []


def _filenames(value: object) -> list[str]:
    if isinstance(value, list):
        result = []
        for item in value:
            if isinstance(item, dict):
                candidate = item.get("filename") or item.get("name") or item.get("fileoutput")
                if candidate:
                    result.append(str(candidate))
            elif item:
                result.append(str(item))
        return result
    if not value:
        return []
    text = str(value).strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item) for item in parsed if item]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in re.split(r"[;,]", text) if part.strip()]


def _chunks(values: list[str], size: int) -> Iterable[list[str]]:
    safe_size = max(1, size)
    for index in range(0, len(values), safe_size):
        yield values[index:index + safe_size]


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
