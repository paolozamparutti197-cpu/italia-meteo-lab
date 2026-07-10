from __future__ import annotations

import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import duckdb


SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_info(version INTEGER, applied_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS stations(
  station_id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL, network VARCHAR,
  region VARCHAR, latitude DOUBLE, longitude DOUBLE, elevation_m DOUBLE,
  timezone VARCHAR, active BOOLEAN DEFAULT TRUE, metadata_json JSON,
  created_at TIMESTAMPTZ DEFAULT current_timestamp,
  updated_at TIMESTAMPTZ DEFAULT current_timestamp
);
CREATE TABLE IF NOT EXISTS observations_raw(
  observation_id VARCHAR PRIMARY KEY, station_id VARCHAR NOT NULL, station_name VARCHAR,
  network VARCHAR, latitude DOUBLE, longitude DOUBLE, elevation_m DOUBLE,
  observed_at TIMESTAMPTZ NOT NULL, variable VARCHAR NOT NULL, value DOUBLE,
  unit VARCHAR, source_quality VARCHAR, source_id VARCHAR NOT NULL,
  ingested_at TIMESTAMPTZ DEFAULT current_timestamp, raw_payload JSON,
  source_file VARCHAR
);
CREATE TABLE IF NOT EXISTS observations_validated(
  observation_id VARCHAR PRIMARY KEY, station_id VARCHAR NOT NULL,
  observed_at TIMESTAMPTZ NOT NULL, variable VARCHAR NOT NULL, value DOUBLE,
  unit VARCHAR, quality VARCHAR NOT NULL, quality_score DOUBLE,
  flags_json JSON, is_derived BOOLEAN DEFAULT FALSE, validated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS daily_summary(
  station_id VARCHAR, day DATE, variable VARCHAR, min_value DOUBLE,
  max_value DOUBLE, mean_value DOUBLE, sum_value DOUBLE, sample_count BIGINT,
  completeness DOUBLE, PRIMARY KEY(station_id, day, variable)
);
CREATE TABLE IF NOT EXISTS monthly_summary(
  station_id VARCHAR, year INTEGER, month INTEGER, variable VARCHAR,
  min_value DOUBLE, max_value DOUBLE, mean_value DOUBLE, sum_value DOUBLE,
  sample_count BIGINT, PRIMARY KEY(station_id, year, month, variable)
);
CREATE TABLE IF NOT EXISTS annual_summary(
  station_id VARCHAR, year INTEGER, variable VARCHAR, min_value DOUBLE,
  max_value DOUBLE, mean_value DOUBLE, sum_value DOUBLE, sample_count BIGINT,
  PRIMARY KEY(station_id, year, variable)
);
CREATE TABLE IF NOT EXISTS climatologies(
  station_id VARCHAR, variable VARCHAR, calendar_month INTEGER,
  baseline_start INTEGER, baseline_end INTEGER, sample_count BIGINT,
  mean DOUBLE, median DOUBLE, stddev DOUBLE, p01 DOUBLE, p02 DOUBLE,
  p05 DOUBLE, p10 DOUBLE, p90 DOUBLE, p95 DOUBLE, p98 DOUBLE, p99 DOUBLE,
  trend_per_year DOUBLE, mann_kendall_tau DOUBLE, mann_kendall_p DOUBLE,
  sens_slope DOUBLE,
  PRIMARY KEY(station_id, variable, calendar_month, baseline_start, baseline_end)
);
CREATE TABLE IF NOT EXISTS extremes(
  extreme_id VARCHAR PRIMARY KEY, station_id VARCHAR, variable VARCHAR,
  scope VARCHAR, period_label VARCHAR, extreme_type VARCHAR, value DOUBLE,
  observed_on DATE, rank INTEGER, calculated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS climate_indices(
  station_id VARCHAR, year INTEGER, index_name VARCHAR, value DOUBLE,
  unit VARCHAR, PRIMARY KEY(station_id, year, index_name)
);
CREATE TABLE IF NOT EXISTS detected_events(
  event_id VARCHAR PRIMARY KEY, station_id VARCHAR, region VARCHAR,
  start_date DATE, end_date DATE, variable VARCHAR, observed_value DOUBLE,
  baseline_label VARCHAR, percentile DOUBLE, anomaly DOUBLE, z_score DOUBLE,
  historical_rank INTEGER, explanation VARCHAR, level VARCHAR,
  data_reliability VARCHAR, cautions VARCHAR, event_type VARCHAR,
  detected_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS source_metadata(
  source_id VARCHAR PRIMARY KEY, plugin VARCHAR, status VARCHAR,
  last_checked_at TIMESTAMPTZ, last_success_at TIMESTAMPTZ,
  last_observation_at TIMESTAMPTZ, details_json JSON
);
CREATE TABLE IF NOT EXISTS update_log(
  run_id VARCHAR, command VARCHAR, started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ,
  status VARCHAR, source_id VARCHAR, stations_updated INTEGER,
  rows_seen BIGINT, rows_inserted BIGINT, events_detected BIGINT,
  message VARCHAR
);
"""


class Database:
    def __init__(self, path: Path, retries: int = 4) -> None:
        self.path = path
        self.retries = retries

    @contextmanager
    def connect(self, read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
        error: Exception | None = None
        for attempt in range(self.retries):
            try:
                connection = duckdb.connect(str(self.path), read_only=read_only)
                try:
                    yield connection
                finally:
                    connection.close()
                return
            except duckdb.IOException as exc:
                error = exc
                if attempt + 1 < self.retries:
                    time.sleep(0.25 * (2**attempt))
        assert error is not None
        raise error

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute(SCHEMA_SQL)
            current = connection.execute("SELECT max(version) FROM schema_info").fetchone()[0]
            if current is None:
                connection.execute(
                    "INSERT INTO schema_info VALUES (?, current_timestamp)", [SCHEMA_VERSION]
                )

    def scalar(self, sql: str, params: list[object] | None = None) -> object:
        with self.connect(read_only=True) as connection:
            row = connection.execute(sql, params or []).fetchone()
            return row[0] if row else None

