from __future__ import annotations

import logging

import numpy as np
import pandas as pd
from scipy.stats import kendalltau, theilslopes

from ..config import Settings
from ..database import Database


def calculate_climatologies(settings: Settings, database: Database, logger: logging.Logger) -> dict[str, int]:
    """Calcola statistiche mensili e trend sul periodo di riferimento configurato.

    Mann-Kendall (qui tramite tau di Kendall su anno e valore) verifica un trend
    monotono senza assumere normalità. Sen stima la pendenza mediana fra tutte le
    coppie temporali, risultando più robusta agli outlier di una retta OLS.
    """
    config = settings.section("climatology")
    start, end = int(config.get("start_year", 1991)), int(config.get("end_year", 2020))
    minimum = int(config.get("minimum_samples", 5))
    with database.connect(read_only=True) as connection:
        frame = connection.execute("""
            SELECT station_id, day, variable,
              CASE WHEN variable='precipitation' THEN sum_value
                   WHEN variable='temperature_min' THEN min_value
                   WHEN variable='temperature_max' THEN max_value ELSE mean_value END AS value
            FROM daily_summary WHERE year(day) BETWEEN ? AND ?
        """, [start, end]).fetchdf()
    rows: list[dict[str, object]] = []
    if not frame.empty:
        frame["day"] = pd.to_datetime(frame["day"])
        frame["month"] = frame["day"].dt.month
        frame["year"] = frame["day"].dt.year
        for (station, variable, month), group in frame.groupby(["station_id", "variable", "month"]):
            values = group["value"].dropna().astype(float)
            if len(values) < minimum:
                continue
            annual = group.groupby("year")["value"].mean().dropna()
            tau = p_value = slope = trend = None
            if len(annual) >= 3 and annual.index.nunique() >= 3:
                tau_result = kendalltau(annual.index.to_numpy(), annual.to_numpy(), nan_policy="omit")
                tau, p_value = float(tau_result.statistic), float(tau_result.pvalue)
                slope = float(theilslopes(annual.to_numpy(), annual.index.to_numpy()).slope)
                trend = float(np.polyfit(annual.index.to_numpy(), annual.to_numpy(), 1)[0])
            percentiles = np.percentile(values, [1, 2, 5, 10, 90, 95, 98, 99])
            rows.append({
                "station_id": station, "variable": variable, "calendar_month": int(month),
                "baseline_start": start, "baseline_end": end, "sample_count": len(values),
                "mean": float(values.mean()), "median": float(values.median()),
                "stddev": float(values.std(ddof=1)) if len(values) > 1 else 0.0,
                "p01": percentiles[0], "p02": percentiles[1], "p05": percentiles[2],
                "p10": percentiles[3], "p90": percentiles[4], "p95": percentiles[5],
                "p98": percentiles[6], "p99": percentiles[7], "trend_per_year": trend,
                "mann_kendall_tau": tau, "mann_kendall_p": p_value, "sens_slope": slope,
            })
    columns = ["station_id", "variable", "calendar_month", "baseline_start", "baseline_end", "sample_count", "mean", "median", "stddev", "p01", "p02", "p05", "p10", "p90", "p95", "p98", "p99", "trend_per_year", "mann_kendall_tau", "mann_kendall_p", "sens_slope"]
    result = pd.DataFrame(rows, columns=columns)
    with database.connect() as connection:
        connection.execute("DELETE FROM climatologies WHERE baseline_start=? AND baseline_end=?", [start, end])
        if not result.empty:
            connection.register("climatology_frame", result)
            connection.execute("INSERT INTO climatologies SELECT * FROM climatology_frame")
    logger.info("Climatologie %d-%d: %d gruppi", start, end, len(result))
    return {"groups": len(result), "baseline_start": start, "baseline_end": end}


def empirical_return_period(rank_from_high: int, sample_count: int) -> float:
    """Periodo di ritorno empirico con plotting position di Weibull: (n+1)/rango."""
    if rank_from_high < 1 or sample_count < 1:
        return float("nan")
    return (sample_count + 1) / rank_from_high

