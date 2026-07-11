from __future__ import annotations

import numpy as np
import pandas as pd

from italiameteolab.quality_control.checks import _derive_variables


def test_monthly_indicators_are_excluded_from_derived_pivot() -> None:
    raw = pd.DataFrame([
        {
            "station_id": "scia:1", "observed_at": pd.Timestamp("2020-01-01", tz="UTC"),
            "variable": "temperature_mean_monthly", "value": 10.0,
        },
        {
            "station_id": "recent:1", "observed_at": pd.Timestamp("2026-07-10", tz="UTC"),
            "variable": "temperature_mean", "value": 30.0,
        },
        {
            "station_id": "recent:1", "observed_at": pd.Timestamp("2026-07-10", tz="UTC"),
            "variable": "humidity", "value": 60.0,
        },
    ])
    derived = _derive_variables(raw, np.array(["valid", "valid", "valid"], dtype=object))
    assert set(derived["station_id"]) == {"recent:1"}
    assert "dew_point" in set(derived["variable"])
