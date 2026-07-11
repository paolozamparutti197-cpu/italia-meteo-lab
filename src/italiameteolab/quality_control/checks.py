from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from ..config import Settings
from ..database import Database


def validate_observations(
    settings: Settings, database: Database, logger: logging.Logger,
    source_id: str | None = None,
) -> dict[str, int]:
    """Ricostruisce il livello validato senza modificare il livello grezzo."""
    source_filter = "WHERE source_id=?" if source_id else ""
    parameters = [source_id] if source_id else []
    with database.connect(read_only=True) as connection:
        raw = connection.execute(f"""
            SELECT observation_id, station_id, observed_at, variable, value, unit,
                   source_quality, source_id
            FROM (
              SELECT *, row_number() OVER (
                PARTITION BY source_id, station_id, observed_at, variable
                ORDER BY ingested_at DESC, observation_id DESC
              ) AS revision_rank
              FROM observations_raw {source_filter}
            )
            WHERE revision_rank=1
            ORDER BY station_id, variable, observed_at
        """, parameters).fetchdf()
    if raw.empty:
        logger.warning("Controllo qualità: nessuna osservazione grezza")
        return {"valid": 0, "suspect": 0, "rejected": 0, "derived": 0}

    raw["observed_at"] = pd.to_datetime(raw["observed_at"], utc=True)
    flags: list[list[str]] = [[] for _ in range(len(raw))]
    quality = np.full(len(raw), "valid", dtype=object)
    scores = np.ones(len(raw), dtype=float)
    ranges = settings.section("quality_control").get("ranges", {})
    suspicious_ranges = settings.section("quality_control").get("suspicious_ranges", {})
    now = pd.Timestamp.now(tz="UTC")

    semantic_duplicate = raw.duplicated(["station_id", "observed_at", "variable"], keep=False)
    future = raw["observed_at"] > now + timedelta(hours=1)
    for idx in np.flatnonzero(semantic_duplicate.to_numpy()):
        flags[idx].append("duplicate_semantic")
        _downgrade(quality, scores, idx, "suspect", 0.7)
    for idx in np.flatnonzero(future.to_numpy()):
        flags[idx].append("future_timestamp")
        _downgrade(quality, scores, idx, "rejected", 0.0)

    for variable, bounds in ranges.items():
        mask = raw["variable"].eq(variable)
        if not mask.any():
            continue
        low, high = float(bounds[0]), float(bounds[1])
        impossible = mask & ((raw["value"] < low) | (raw["value"] > high) | raw["value"].isna())
        suspicious_bounds = suspicious_ranges.get(variable)
        if suspicious_bounds:
            suspicious_low, suspicious_high = map(float, suspicious_bounds)
            suspicious = mask & ~impossible & (
                (raw["value"] < suspicious_low) | (raw["value"] > suspicious_high)
            )
        else:
            suspicious = pd.Series(False, index=raw.index)
        for idx in np.flatnonzero(impossible.to_numpy()):
            flags[idx].append("outside_physical_range")
            _downgrade(quality, scores, idx, "rejected", 0.0)
        for idx in np.flatnonzero(suspicious.to_numpy()):
            flags[idx].append("near_physical_limit")
            _downgrade(quality, scores, idx, "suspect", 0.65)

    jumps = settings.section("quality_control").get("jump_thresholds", {})
    raw["previous_value"] = raw.groupby(["station_id", "variable"])["value"].shift()
    raw["previous_time"] = raw.groupby(["station_id", "variable"])["observed_at"].shift()
    elapsed_hours = (raw["observed_at"] - raw["previous_time"]).dt.total_seconds() / 3600
    gap_limit = float(settings.section("quality_control").get("gap_warning_hours", 72))
    # Gli indicatori storici mensili hanno per definizione intervalli molto
    # superiori alle 72 ore: non sono buchi di una serie giornaliera.
    monthly_indicator = raw["variable"].str.contains("monthly", case=False, na=False)
    gaps = (elapsed_hours > gap_limit) & ~monthly_indicator
    for idx in np.flatnonzero(gaps.fillna(False).to_numpy()):
        flags[idx].append(f"time_gap_{elapsed_hours.iloc[idx]:.0f}h")
        _downgrade(quality, scores, idx, "suspect", 0.8)
    for variable, threshold in jumps.items():
        jump = raw["variable"].eq(variable) & elapsed_hours.le(48) & raw["value"].sub(raw["previous_value"]).abs().gt(float(threshold))
        for idx in np.flatnonzero(jump.fillna(False).to_numpy()):
            flags[idx].append("abrupt_jump")
            _downgrade(quality, scores, idx, "suspect", 0.55)

    # Anomalia locale robusta: mediana stagionale e MAD non assumono normalità.
    raw["month"] = raw["observed_at"].dt.month
    # Gli indicatori climatologici mensili SCIA sono già aggregati e non sono
    # confrontabili con il controllo robusto pensato per osservazioni meteo.
    anomaly_candidates = raw[raw["variable"].isin(ranges)]
    for _, group in anomaly_candidates.groupby(["station_id", "variable", "month"]):
        if len(group) < 8:
            continue
        median = float(group["value"].median())
        mad = float((group["value"] - median).abs().median())
        if mad <= 0:
            continue
        robust_z = 0.6745 * (group["value"] - median).abs() / mad
        for idx in group.index[robust_z > 6]:
            flags[idx].append("incompatible_with_local_climatology")
            _downgrade(quality, scores, int(idx), "suspect", 0.5)

    validated = raw[["observation_id", "station_id", "observed_at", "variable", "value", "unit"]].copy()
    validated["quality"] = quality
    validated["quality_score"] = scores
    validated["flags_json"] = [json.dumps(value, ensure_ascii=False) for value in flags]
    validated["is_derived"] = False
    validated["validated_at"] = datetime.now(timezone.utc)
    derived = _derive_variables(raw, quality)
    all_validated = pd.concat([validated, derived], ignore_index=True) if not derived.empty else validated
    with database.connect() as connection:
        if source_id:
            connection.execute("""
                DELETE FROM observations_validated
                WHERE station_id IN (
                  SELECT DISTINCT station_id FROM observations_raw WHERE source_id=?
                )
            """, [source_id])
        else:
            connection.execute("DELETE FROM observations_validated")
        connection.register("validated_frame", all_validated)
        connection.execute("INSERT INTO observations_validated SELECT * FROM validated_frame")
    suffix = f"_{source_id}" if source_id else ""
    output = settings.path("validated") / f"observations_validated{suffix}.csv"
    all_validated.to_csv(output, index=False)
    counts = {name: int((quality == name).sum()) for name in ("valid", "suspect", "rejected")}
    counts["derived"] = len(derived)
    logger.info("Controllo qualità: %s", counts)
    return counts


def _downgrade(quality: np.ndarray, scores: np.ndarray, idx: int, new: str, score: float) -> None:
    order = {"valid": 0, "suspect": 1, "rejected": 2}
    if order[new] > order[str(quality[idx])]:
        quality[idx] = new
    scores[idx] = min(scores[idx], score)


def _derive_variables(raw: pd.DataFrame, quality: np.ndarray) -> pd.DataFrame:
    derivation_inputs = {
        "temperature_min", "temperature_max", "temperature_mean",
        "humidity", "wind_mean",
    }
    good = raw.loc[
        (quality != "rejected") & raw["variable"].isin(derivation_inputs),
        ["station_id", "observed_at", "variable", "value"],
    ]
    if good.empty:
        return pd.DataFrame(columns=["observation_id", "station_id", "observed_at", "variable", "value", "unit", "quality", "quality_score", "flags_json", "is_derived", "validated_at"])
    pivot = good.pivot_table(index=["station_id", "observed_at"], columns="variable", values="value", aggfunc="mean").reset_index()
    results: list[dict[str, object]] = []
    for row in pivot.to_dict(orient="records"):
        temperature = row.get("temperature_mean")
        if temperature is None or pd.isna(temperature):
            tmin, tmax = row.get("temperature_min"), row.get("temperature_max")
            if tmin is not None and tmax is not None and not pd.isna(tmin) and not pd.isna(tmax):
                temperature = (float(tmin) + float(tmax)) / 2
        humidity = row.get("humidity")
        wind = row.get("wind_mean")
        if temperature is not None and not pd.isna(temperature) and humidity is not None and not pd.isna(humidity) and float(humidity) > 0:
            a, b = 17.625, 243.04
            gamma = np.log(float(humidity) / 100) + a * float(temperature) / (b + float(temperature))
            _append_derived(results, row, "dew_point", b * gamma / (a - gamma))
            if float(temperature) >= 27 and float(humidity) >= 40:
                t_f = float(temperature) * 9 / 5 + 32
                rh = float(humidity)
                hi_f = (-42.379 + 2.04901523*t_f + 10.14333127*rh - 0.22475541*t_f*rh
                        - 0.00683783*t_f*t_f - 0.05481717*rh*rh + 0.00122874*t_f*t_f*rh
                        + 0.00085282*t_f*rh*rh - 0.00000199*t_f*t_f*rh*rh)
                _append_derived(results, row, "heat_index", (hi_f - 32) * 5 / 9)
        if temperature is not None and not pd.isna(temperature) and wind is not None and not pd.isna(wind) and float(temperature) <= 10 and float(wind) >= 1.34:
            speed_kmh = float(wind) * 3.6
            wc = 13.12 + 0.6215*float(temperature) - 11.37*speed_kmh**0.16 + 0.3965*float(temperature)*speed_kmh**0.16
            _append_derived(results, row, "wind_chill", wc)
    columns = ["observation_id", "station_id", "observed_at", "variable", "value", "unit", "quality", "quality_score", "flags_json", "is_derived", "validated_at"]
    return pd.DataFrame(results, columns=columns)


def _append_derived(results: list[dict[str, object]], row: dict[str, object], variable: str, value: float) -> None:
    key = f"derived|{row['station_id']}|{pd.Timestamp(row['observed_at']).isoformat()}|{variable}"
    results.append({
        "observation_id": hashlib.sha256(key.encode()).hexdigest(), "station_id": row["station_id"],
        "observed_at": row["observed_at"], "variable": variable, "value": round(float(value), 3),
        "unit": "°C", "quality": "valid", "quality_score": 0.9,
        "flags_json": json.dumps(["derived_value"]), "is_derived": True,
        "validated_at": datetime.now(timezone.utc),
    })
