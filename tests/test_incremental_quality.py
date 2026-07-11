from __future__ import annotations

import inspect

from italiameteolab.quality_control.checks import validate_observations


def test_quality_validation_accepts_a_source_filter() -> None:
    assert "source_id" in inspect.signature(validate_observations).parameters
