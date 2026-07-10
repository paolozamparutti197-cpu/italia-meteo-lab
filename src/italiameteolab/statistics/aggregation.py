from __future__ import annotations

import hashlib
import logging

from ..database import Database


def build_summaries(database: Database, logger: logging.Logger) -> dict[str, int]:
    with database.connect() as connection:
        for table in ("daily_summary", "monthly_summary", "annual_summary", "climate_indices", "extremes"):
            connection.execute(f"DELETE FROM {table}")
        connection.execute("""
            INSERT INTO daily_summary
            SELECT station_id, CAST(observed_at AS DATE), variable, min(value), max(value), avg(value),
                   sum(value), count(*), least(1.0, count(*) / 1.0)
            FROM observations_validated WHERE quality != 'rejected'
            GROUP BY station_id, CAST(observed_at AS DATE), variable
        """)
        connection.execute("""
            INSERT INTO monthly_summary
            SELECT station_id, year(day), month(day), variable, min(min_value), max(max_value),
                   avg(mean_value), sum(CASE WHEN variable='precipitation' THEN sum_value ELSE mean_value END), sum(sample_count)
            FROM daily_summary GROUP BY station_id, year(day), month(day), variable
        """)
        connection.execute("""
            INSERT INTO annual_summary
            SELECT station_id, year(day), variable, min(min_value), max(max_value), avg(mean_value),
                   sum(CASE WHEN variable='precipitation' THEN sum_value ELSE mean_value END), sum(sample_count)
            FROM daily_summary GROUP BY station_id, year(day), variable
        """)
        _insert_indices(connection)
        _insert_extremes(connection)
        counts = {
            "daily": connection.execute("SELECT count(*) FROM daily_summary").fetchone()[0],
            "monthly": connection.execute("SELECT count(*) FROM monthly_summary").fetchone()[0],
            "annual": connection.execute("SELECT count(*) FROM annual_summary").fetchone()[0],
            "indices": connection.execute("SELECT count(*) FROM climate_indices").fetchone()[0],
            "extremes": connection.execute("SELECT count(*) FROM extremes").fetchone()[0],
        }
    logger.info("Aggregazioni: %s", counts)
    return counts


def _insert_indices(connection: object) -> None:
    definitions = [
        ("frost_days", "temperature_min", "min_value < 0", "giorni"),
        ("ice_days", "temperature_max", "max_value < 0", "giorni"),
        ("summer_days", "temperature_max", "max_value >= 25", "giorni"),
        ("tropical_days", "temperature_max", "max_value >= 30", "giorni"),
        ("tropical_nights", "temperature_min", "min_value >= 20", "giorni"),
        ("very_warm_nights", "temperature_min", "min_value >= 25", "giorni"),
        ("wet_days_0_2", "precipitation", "sum_value >= 0.2", "giorni"),
        ("wet_days_1", "precipitation", "sum_value >= 1", "giorni"),
        ("rain_events_10", "precipitation", "sum_value >= 10", "giorni"),
        ("rain_events_30", "precipitation", "sum_value >= 30", "giorni"),
        ("rain_events_50", "precipitation", "sum_value >= 50", "giorni"),
        ("rain_events_100", "precipitation", "sum_value >= 100", "giorni"),
    ]
    for name, variable, condition, unit in definitions:
        connection.execute(f"""
            INSERT INTO climate_indices
            SELECT station_id, year(day), ?, count(*)::DOUBLE, ? FROM daily_summary
            WHERE variable=? AND {condition} GROUP BY station_id, year(day)
        """, [name, unit, variable])


def _insert_extremes(connection: object) -> None:
    rows = connection.execute("""
        SELECT station_id, variable, 'maximum', max(max_value), arg_max(day, max_value)
        FROM daily_summary GROUP BY station_id, variable
        UNION ALL
        SELECT station_id, variable, 'minimum', min(min_value), arg_min(day, min_value)
        FROM daily_summary GROUP BY station_id, variable
    """).fetchall()
    for station, variable, kind, value, day in rows:
        key = hashlib.sha256(f"{station}|{variable}|absolute|{kind}".encode()).hexdigest()
        connection.execute("""
            INSERT INTO extremes VALUES (?, ?, ?, 'absolute', 'all-time', ?, ?, ?, 1, current_timestamp)
        """, [key, station, variable, kind, value, day])

