from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone

import pandas as pd

from ..config import Settings
from ..database import Database
from ..sources import build_source


def _observation_id(
    source: str, station: str, timestamp: object, variable: str, value: float, unit: str
) -> str:
    # Valore e unità fanno parte dell'identità: una correzione della fonte crea
    # una nuova versione raw, mentre un replay identico resta idempotente.
    canonical = (
        f"{source}|{station}|{pd.Timestamp(timestamp).isoformat()}|{variable}|"
        f"{float(value):.12g}|{unit}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def update_sources(settings: Settings, database: Database, logger: logging.Logger) -> dict[str, int]:
    """Aggiorna tutte le sorgenti abilitate; un errore non interrompe le altre."""
    run_id = str(uuid.uuid4())
    totals = {"sources_ok": 0, "sources_failed": 0, "stations_updated": 0, "rows_seen": 0, "rows_inserted": 0}
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO update_log(run_id, command, started_at, status, message) VALUES (?, 'update', current_timestamp, 'running', '')",
            [run_id],
        )
    station_ids: set[str] = set()
    for source_config in settings.values.get("sources", []):
        if not source_config.get("enabled", False):
            continue
        source_id = str(source_config.get("id", source_config.get("plugin", "unknown")))
        try:
            source = build_source(settings.root, source_config)
            with database.connect(read_only=True) as connection:
                latest = connection.execute(
                    "SELECT max(observed_at) FROM observations_raw WHERE source_id=?", [source_id]
                ).fetchone()[0]
            result = source.fetch(latest)
            totals["rows_seen"] += len(result.frame)
            inserted, touched = _store_frame(database, source_id, result.frame, result.raw_files)
            totals["rows_inserted"] += inserted
            station_ids.update(touched)
            totals["sources_ok"] += 1
            with database.connect() as connection:
                connection.execute(
                    """INSERT OR REPLACE INTO source_metadata
                    (source_id, plugin, status, last_checked_at, last_success_at, last_observation_at, details_json)
                    VALUES (?, ?, 'ok', current_timestamp, current_timestamp, ?, ?)""",
                    [source_id, source_config.get("plugin"), result.newest_observation, json.dumps({"raw_files": result.raw_files, "message": result.message})],
                )
            logger.info("Sorgente %s: %d righe viste, %d nuove", source_id, len(result.frame), inserted)
        except Exception as exc:  # una sorgente guasta non deve fermare la pipeline
            totals["sources_failed"] += 1
            logger.exception("Sorgente %s non aggiornata: %s", source_id, exc)
            with database.connect() as connection:
                connection.execute(
                    """INSERT OR REPLACE INTO source_metadata
                    (source_id, plugin, status, last_checked_at, details_json)
                    VALUES (?, ?, 'error', current_timestamp, ?)""",
                    [source_id, source_config.get("plugin"), json.dumps({"error": str(exc)})],
                )
    totals["stations_updated"] = len(station_ids)
    status = "ok" if totals["sources_failed"] == 0 else ("partial" if totals["sources_ok"] else "error")
    with database.connect() as connection:
        connection.execute(
            """UPDATE update_log SET finished_at=current_timestamp, status=?, stations_updated=?,
            rows_seen=?, rows_inserted=?, message=? WHERE run_id=? AND command='update'""",
            [status, totals["stations_updated"], totals["rows_seen"], totals["rows_inserted"], json.dumps(totals), run_id],
        )
    return totals


def _store_frame(database: Database, source_id: str, frame: pd.DataFrame, raw_files: list[str]) -> tuple[int, set[str]]:
    if frame.empty:
        return 0, set()
    now = datetime.now(timezone.utc)
    rows: list[dict[str, object]] = []
    for record in frame.to_dict(orient="records"):
        station_id = str(record["station_id"]).strip()
        variable = str(record["variable"]).strip()
        observed_at = pd.Timestamp(record["timestamp"]).to_pydatetime()
        value = float(record["value"])
        unit = str(record.get("unit") or "")
        rows.append({
            "observation_id": _observation_id(
                source_id, station_id, observed_at, variable, value, unit
            ),
            "station_id": station_id,
            "station_name": str(record.get("station_name") or station_id),
            "network": str(record.get("network") or "LOCALE"),
            "region": str(record.get("region") or "Non specificata"),
            "latitude": record.get("latitude"), "longitude": record.get("longitude"),
            "elevation_m": record.get("elevation_m"), "observed_at": observed_at,
            "variable": variable, "value": value,
            "unit": unit,
            "source_quality": str(record.get("source_quality") or "unknown"),
            "source_id": source_id, "ingested_at": now,
            "raw_payload": json.dumps({key: _json_safe(value) for key, value in record.items()}, ensure_ascii=False),
            "source_file": raw_files[-1] if raw_files else None,
        })
    ingest = pd.DataFrame(rows)
    stations = ingest[["station_id", "station_name", "network", "latitude", "longitude", "elevation_m"]].drop_duplicates("station_id")
    region_map = frame.drop_duplicates("station_id").set_index("station_id")["region"].to_dict()
    stations["region"] = stations["station_id"].map(region_map).fillna("Non specificata")
    before = int(database.scalar("SELECT count(*) FROM observations_raw") or 0)
    with database.connect() as connection:
        connection.register("incoming_stations", stations)
        connection.execute("""
            INSERT INTO stations(station_id,name,network,region,latitude,longitude,elevation_m,timezone,metadata_json)
            SELECT station_id,station_name,network,region,latitude,longitude,elevation_m,'Europe/Rome','{}'
            FROM incoming_stations
            ON CONFLICT(station_id) DO UPDATE SET name=excluded.name, network=excluded.network,
              region=excluded.region, latitude=coalesce(excluded.latitude,stations.latitude),
              longitude=coalesce(excluded.longitude,stations.longitude),
              elevation_m=coalesce(excluded.elevation_m,stations.elevation_m), updated_at=now()
        """)
        connection.register("incoming_observations", ingest)
        connection.execute("""
            INSERT INTO observations_raw SELECT observation_id,station_id,station_name,network,latitude,
              longitude,elevation_m,observed_at,variable,value,unit,source_quality,source_id,
              ingested_at,raw_payload,source_file FROM incoming_observations
            ON CONFLICT(observation_id) DO NOTHING
        """)
    after = int(database.scalar("SELECT count(*) FROM observations_raw") or 0)
    return after - before, set(ingest["station_id"].unique())


def _json_safe(value: object) -> object:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    return value
