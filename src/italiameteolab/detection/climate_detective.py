from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone

import pandas as pd

from ..config import Settings
from ..database import Database


VALUE_COLUMN = {
    "temperature_min": "min_value", "temperature_max": "max_value",
    "precipitation": "sum_value", "wind_gust": "max_value",
    "temperature_mean_monthly": "mean_value",
    "temperature_max_monthly_mean": "mean_value",
    "temperature_min_monthly_mean": "mean_value",
}


def detect_events(settings: Settings, database: Database, logger: logging.Logger) -> dict[str, int]:
    config = settings.section("detection")
    minimum = int(config.get("minimum_reference_samples", 5))
    baseline = settings.section("climatology")
    baseline_start = int(baseline.get("start_year", 1991))
    baseline_end = int(baseline.get("end_year", 2020))
    baseline_label = f"{baseline_start}-{baseline_end}"
    with database.connect(read_only=True) as connection:
        daily = connection.execute("""
            SELECT d.*, s.region FROM daily_summary d JOIN stations s USING(station_id)
            WHERE d.variable IN (
              'temperature_min','temperature_max','precipitation','wind_gust',
              'temperature_mean_monthly','temperature_max_monthly_mean',
              'temperature_min_monthly_mean'
            )
            ORDER BY station_id, variable, day
        """).fetchdf()
        reliability = connection.execute("""
            SELECT station_id, CAST(observed_at AS DATE) AS obs_day, variable, avg(quality_score) score
            FROM observations_validated GROUP BY station_id, CAST(observed_at AS DATE), variable
        """).fetchdf()
    if daily.empty:
        with database.connect() as connection:
            connection.execute("DELETE FROM detected_events")
        return {"events": 0}
    daily["day"] = pd.to_datetime(daily["day"])
    reliability = reliability.rename(columns={"obs_day": "day"})
    reliability["day"] = pd.to_datetime(reliability["day"])
    daily = daily.merge(reliability, on=["station_id", "day", "variable"], how="left")
    events: list[dict[str, object]] = []
    lookback_days = int(config.get("lookback_days", 36500))
    daily["frequency_family"] = daily["variable"].map(
        lambda value: "monthly" if "monthly" in str(value) else "daily"
    )
    family_cutoffs = {
        str(family): latest - timedelta(days=lookback_days)
        for family, latest in daily.groupby("frequency_family")["day"].max().items()
    }
    for (station, variable), group in daily.groupby(["station_id", "variable"], sort=False):
        group = group.sort_values("day").copy()
        family = "monthly" if "monthly" in str(variable) else "daily"
        cutoff = family_cutoffs[family]
        value_col = VALUE_COLUMN[str(variable)]
        group["event_value"] = group[value_col]
        baseline_group = group[
            group["day"].dt.year.between(baseline_start, baseline_end)
        ]
        for _, current in group[group["day"] >= cutoff].iterrows():
            reference = baseline_group[
                (baseline_group["day"].dt.month == current["day"].month)
                & (baseline_group["day"] < current["day"])
            ]["event_value"].dropna()
            if len(reference) < minimum:
                continue
            value = float(current["event_value"])
            percentile = float((reference <= value).mean() * 100)
            temperature_variable = str(variable).startswith("temperature")
            low_tail = temperature_variable and percentile <= 5
            high_tail = (
                temperature_variable or variable in ("precipitation", "wind_gust")
            ) and percentile >= 95
            if not (low_tail or high_tail):
                continue
            mean, std = float(reference.mean()), float(reference.std(ddof=1))
            rank = int((reference > value).sum() + 1) if high_tail else int((reference < value).sum() + 1)
            level = _level(percentile, low_tail, rank)
            anomaly = value - mean
            z_score = anomaly / std if std > 0 else None
            all_reference = group[group["day"] < current["day"]]["event_value"].dropna()
            absolute_record = bool(rank == 1 and not all_reference.empty and ((low_tail and value < all_reference.min()) or (not low_tail and value > all_reference.max())))
            event_type = _event_type(str(variable), low_tail, rank, absolute_record)
            explanation = _explanation(str(variable), value, percentile, anomaly, rank, event_type)
            events.append(_event(current, variable, value, baseline_label, percentile, anomaly, z_score, rank, explanation, level, event_type))
        if variable in ("temperature_max", "temperature_min"):
            _detect_temperature_sequences(
                events, group, str(variable), baseline_label, config,
                baseline_start, baseline_end, cutoff, minimum,
            )
        if variable == "precipitation":
            _detect_precipitation_sequences(
                events, group, baseline_label, config,
                baseline_start, baseline_end, cutoff, minimum,
            )
    _detect_annual_records(
        events, daily, baseline_label, minimum, baseline_start, baseline_end
    )
    events = list({event["event_id"]: event for event in events}.values())
    columns = ["event_id", "station_id", "region", "start_date", "end_date", "variable", "observed_value", "baseline_label", "percentile", "anomaly", "z_score", "historical_rank", "explanation", "level", "data_reliability", "cautions", "event_type", "detected_at"]
    frame = pd.DataFrame(events, columns=columns)
    with database.connect() as connection:
        connection.execute("DELETE FROM detected_events")
        if not frame.empty:
            connection.register("events_frame", frame)
            connection.execute("INSERT INTO detected_events SELECT * FROM events_frame")
        connection.execute("UPDATE update_log SET events_detected=? WHERE run_id=(SELECT run_id FROM update_log ORDER BY started_at DESC LIMIT 1)", [len(frame)])
    counts = frame["level"].value_counts().to_dict() if not frame.empty else {}
    logger.info("Climate Detective: %d eventi (%s)", len(frame), counts)
    return {"events": len(frame), **{str(key): int(value) for key, value in counts.items()}}


def _level(percentile: float, low_tail: bool, rank: int) -> str:
    tail = 100 - percentile if low_tail else percentile
    if rank == 1:
        return "potenzialmente record"
    if (low_tail and percentile <= 1) or (not low_tail and percentile >= 99):
        return "eccezionale"
    if (low_tail and percentile <= 2) or (not low_tail and percentile >= 98):
        return "raro"
    if (low_tail and percentile <= 5) or (not low_tail and percentile >= 95):
        return "notevole"
    return "interessante" if tail >= 90 else "normale"


def _event_type(variable: str, low_tail: bool, rank: int, absolute_record: bool = False) -> str:
    if rank == 1 and absolute_record:
        return "nuovo_record_assoluto_potenziale"
    if rank == 1:
        return "nuovo_record_mensile_potenziale"
    if "monthly" in variable:
        return "freddo_mensile_anomalo" if low_tail else "caldo_mensile_anomalo"
    if variable == "precipitation":
        return "precipitazione_intensa"
    if variable == "wind_gust":
        return "raffica_estrema"
    return "freddo_anomalo" if low_tail else "caldo_anomalo"


def _event(row: pd.Series, variable: str, value: float, baseline: str, percentile: float | None,
           anomaly: float | None, z_score: float | None, rank: int | None, explanation: str,
           level: str, event_type: str, start: object | None = None, end: object | None = None) -> dict[str, object]:
    start_date = pd.Timestamp(start if start is not None else row["day"]).date()
    end_date = pd.Timestamp(end if end is not None else row["day"]).date()
    key = f"{row['station_id']}|{event_type}|{start_date}|{end_date}|{variable}"
    raw_score = row.get("score", 0.8)
    score = 0.8 if raw_score is None or pd.isna(raw_score) else float(raw_score)
    reliability = "alta" if score >= 0.9 else "media" if score >= 0.6 else "bassa"
    cautions: list[str] = []
    if rank is None:
        cautions.append("Evento di sequenza: rango puntuale non applicabile.")
    if reliability != "alta":
        cautions.append(f"Affidabilità del dato {reliability}.")
    return {
        "event_id": hashlib.sha256(key.encode()).hexdigest(), "station_id": row["station_id"],
        "region": row.get("region", "Non specificata"), "start_date": start_date, "end_date": end_date,
        "variable": variable, "observed_value": value, "baseline_label": baseline,
        "percentile": percentile, "anomaly": anomaly, "z_score": z_score,
        "historical_rank": rank, "explanation": explanation, "level": level,
        "data_reliability": reliability, "cautions": " ".join(cautions), "event_type": event_type,
        "detected_at": datetime.now(timezone.utc),
    }


def _explanation(variable: str, value: float, percentile: float, anomaly: float, rank: int, kind: str) -> str:
    labels = {
        "temperature_min": "temperatura minima",
        "temperature_max": "temperatura massima",
        "precipitation": "precipitazione giornaliera",
        "wind_gust": "raffica",
        "temperature_mean_monthly": "temperatura media mensile",
        "temperature_max_monthly_mean": "media mensile delle massime giornaliere",
        "temperature_min_monthly_mean": "media mensile delle minime giornaliere",
    }
    return (f"{labels.get(variable, variable).capitalize()} {value:.1f}: percentile {percentile:.1f}, "
            f"anomalia {anomaly:+.1f}, rango storico {rank} ({kind.replace('_', ' ')}).")


def _detect_temperature_sequences(
    events: list[dict[str, object]],
    group: pd.DataFrame,
    variable: str,
    baseline: str,
    config: dict[str, object],
    baseline_start: int,
    baseline_end: int,
    cutoff: pd.Timestamp,
    minimum_reference: int,
) -> None:
    reference = group[group["day"].dt.year.between(baseline_start, baseline_end)].copy()
    recent = group[group["day"] >= cutoff].copy()
    if len(reference) < minimum_reference or recent.empty:
        return
    hot_thresholds: dict[int, float] = {}
    cold_thresholds: dict[int, float] = {}
    for month, month_reference in reference.groupby(reference["day"].dt.month):
        values = month_reference["event_value"].dropna()
        if len(values) >= minimum_reference:
            hot_thresholds[int(month)] = float(values.quantile(0.90))
            cold_thresholds[int(month)] = float(values.quantile(0.10))
    month = recent["day"].dt.month
    hot_mask = recent["event_value"] >= month.map(hot_thresholds)
    cold_mask = recent["event_value"] <= month.map(cold_thresholds)
    for mask, kind, minimum, level in [
        (hot_mask, "ondata_di_calore", int(config.get("heatwave_min_days", 3)), "notevole"),
        (cold_mask, "ondata_di_freddo", int(config.get("coldwave_min_days", 3)), "notevole"),
    ]:
        for segment in _consecutive_segments(recent, mask):
            if len(segment) >= minimum:
                last = segment.iloc[-1]
                observed = float(segment["event_value"].mean())
                threshold_label = "90°" if kind == "ondata_di_calore" else "10°"
                text = (
                    f"{kind.replace('_', ' ').capitalize()} di {len(segment)} giorni; "
                    f"valore medio {observed:.1f}, oltre la soglia del {threshold_label} "
                    f"percentile mensile {baseline}."
                )
                events.append(_event(last, variable, observed, baseline, None, None, None, None, text, level, kind, segment.iloc[0]["day"], last["day"]))


def _detect_precipitation_sequences(
    events: list[dict[str, object]],
    group: pd.DataFrame,
    baseline: str,
    config: dict[str, object],
    baseline_start: int,
    baseline_end: int,
    cutoff: pd.Timestamp,
    minimum_reference: int,
) -> None:
    static_values = {column: group.iloc[-1].get(column) for column in ("station_id", "region", "score")}
    group = group.set_index("day").asfreq("D").reset_index()
    for column, value in static_values.items():
        group[column] = group[column].fillna(value)
    for window in (2, 3, 5, 7, 10, 30):
        rolling = group["event_value"].rolling(window, min_periods=window).sum()
        baseline_mask = group["day"].dt.year.between(baseline_start, baseline_end)
        reference = rolling[baseline_mask].dropna()
        if len(reference) < minimum_reference:
            continue
        threshold = float(reference.quantile(0.98))
        candidates = group[(group["day"] >= cutoff) & (rolling >= threshold)]
        if not candidates.empty:
            row = candidates.iloc[-1]
            end = pd.Timestamp(row["day"])
            start = end - timedelta(days=window - 1)
            value = float(rolling.loc[candidates.index[-1]])
            percentile = float((reference <= value).mean() * 100)
            rank = int((reference > value).sum() + 1)
            level = _level(percentile, False, rank)
            text = (
                f"Accumulo di {value:.1f} mm in {window} giorni: percentile "
                f"{percentile:.1f} e rango {rank} sul riferimento {baseline}."
            )
            events.append(_event(row, f"precipitation_{window}d", value, baseline, percentile, None, None, rank, text, level, "accumulo_multigiornaliero", start, end))
    recent_or_lead = group[
        group["day"] >= cutoff - timedelta(days=int(config.get("drought_days", 30)))
    ].copy()
    wet = recent_or_lead["event_value"].notna() & (recent_or_lead["event_value"] >= 1)
    for segment in _consecutive_segments(recent_or_lead, wet):
        if len(segment) >= int(config.get("wet_spell_min_days", 3)):
            row = segment.iloc[-1]
            if row["day"] < cutoff:
                continue
            value = float(segment["event_value"].sum())
            text = f"Episodio piovoso persistente: {len(segment)} giorni e {value:.1f} mm."
            events.append(_event(row, "precipitation", value, baseline, None, None, None, None, text, "notevole", "pioggia_persistente", segment.iloc[0]["day"], row["day"]))
    dry = recent_or_lead["event_value"].notna() & (recent_or_lead["event_value"] < 0.2)
    for segment in _consecutive_segments(recent_or_lead, dry):
        if len(segment) >= int(config.get("drought_days", 30)):
            row = segment.iloc[-1]
            if row["day"] < cutoff:
                continue
            text = f"Siccità meteorologica: {len(segment)} giorni con precipitazione inferiore a 0,2 mm."
            events.append(_event(row, "precipitation", 0.0, baseline, None, None, None, None, text, "notevole", "siccita_meteorologica", segment.iloc[0]["day"], row["day"]))


def _detect_annual_records(
    events: list[dict[str, object]], daily: pd.DataFrame, baseline: str, minimum: int,
    baseline_start: int, baseline_end: int,
) -> None:
    """Segnala il massimo annuale corrente rispetto ai massimi/somme degli anni precedenti."""
    for (_, variable), group in daily.groupby(["station_id", "variable"], sort=False):
        if "monthly" in str(variable):
            continue
        group = group.copy()
        group["year"] = group["day"].dt.year
        current_year = int(group["year"].max())
        if variable == "precipitation":
            annual = group.groupby("year")["sum_value"].sum(min_count=1)
            label = "accumulo"
        else:
            annual = group.groupby("year")[VALUE_COLUMN[str(variable)]].max()
            label = "estremo"
        reference = annual[
            (annual.index >= baseline_start) & (annual.index <= baseline_end)
        ].dropna()
        current_value = annual.get(current_year)
        if current_value is None or pd.isna(current_value) or len(reference) < minimum or float(current_value) <= float(reference.max()):
            continue
        row = group[group["year"] == current_year].iloc[-1]
        anomaly = float(current_value) - float(reference.mean())
        text = (f"Nuovo record annuale potenziale: {label} {float(current_value):.1f}, "
                f"oltre il precedente massimo annuale {float(reference.max()):.1f}.")
        record = _event(row, str(variable), float(current_value), baseline, 100.0, anomaly, None, 1, text,
                        "potenzialmente record", "nuovo_record_annuale_potenziale",
                        pd.Timestamp(current_year, 1, 1), row["day"])
        record["cautions"] = "Anno eventualmente incompleto; record da confermare con la fonte ufficiale."
        events.append(record)


def _consecutive_segments(frame: pd.DataFrame, mask: pd.Series) -> list[pd.DataFrame]:
    selected = frame.loc[mask.fillna(False)].copy()
    if selected.empty:
        return []
    breaks = selected["day"].diff().dt.days.ne(1).cumsum()
    return [part for _, part in selected.groupby(breaks)]
