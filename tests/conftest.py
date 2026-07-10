from __future__ import annotations

import logging
from pathlib import Path

import pytest

from italiameteolab.config import Settings, ensure_directories
from italiameteolab.database import Database


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    values = {
        "project": {"timezone": "Europe/Rome"},
        "paths": {
            "database": "data/test.duckdb", "raw": "data/raw", "processed": "data/processed",
            "validated": "data/validated", "exports": "data/exports", "logs": "logs",
        },
        "logging": {"level": "INFO"},
        "sources": [],
        "quality_control": {
            "ranges": {"temperature_min": [-60, 55], "temperature_max": [-60, 55], "precipitation": [0, 1000], "humidity": [0, 100], "pressure": [800, 1100], "wind_gust": [0, 120]},
            "jump_thresholds": {"temperature_max": 18}, "gap_warning_hours": 72,
        },
        "climatology": {"start_year": 1991, "end_year": 2020, "minimum_samples": 5},
        "detection": {"minimum_reference_samples": 5, "heatwave_min_days": 3, "coldwave_min_days": 3, "wet_spell_min_days": 3, "drought_days": 30},
        "dashboard": {"output": "data/exports/dashboard.html", "embed_plotly": True},
        "github_sync": {"enabled": False},
    }
    result = Settings(tmp_path, values, tmp_path / "config.yaml")
    ensure_directories(result)
    return result


@pytest.fixture
def database(settings: Settings) -> Database:
    result = Database(settings.path("database"))
    result.initialize()
    return result


@pytest.fixture
def logger() -> logging.Logger:
    return logging.getLogger("italiameteolab.tests")

