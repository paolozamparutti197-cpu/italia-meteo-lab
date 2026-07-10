from __future__ import annotations

import json
from pathlib import Path

import pytest

from italiameteolab.sources.meteohub import (
    MeteoHubSource,
    discover_official_observation_ids,
    parse_meteohub_content,
)


DBALLE_LINE = {
    "network": "dpcn-lazio",
    "ident": "L001",
    "lon": 1250000,
    "lat": 4190000,
    "datetime": "2026-07-10T06:00:00Z",
    "data": [
        {"vars": {
            "B01019": {"v": "Roma Test"},
            "B01194": {"v": "dpcn-lazio"},
            "B07030": {"v": 25},
            "B04001": {"v": 2026},
        }},
        {"vars": {
            "B12101": {"v": 303.15},
            "B10004": {"v": 101325},
            "B13003": {"v": 54},
            "B13011": {"v": 12.3},
            "B11002": {"v": 4.5},
        }},
    ],
}


class FakeResponse:
    def __init__(self, payload=None, content: bytes | None = None):
        self.payload = payload
        self.content = content if content is not None else json.dumps(payload).encode()
        self.headers = {"content-length": str(len(self.content))}

    def json(self):
        return self.payload

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=1024 * 1024):
        for index in range(0, len(self.content), chunk_size):
            yield self.content[index:index + chunk_size]

    def close(self):
        return None


class FakeSession:
    def __init__(self, string_token=False):
        self.headers = {}
        self.submitted = []
        self.string_token = string_token

    def post(self, url, **kwargs):
        if url.endswith("/auth/login"):
            return FakeResponse(
                "temporary-test-token" if self.string_token
                else {"access_token": "temporary-test-token"}
            )
        assert url.endswith("/api/data")
        self.submitted.append(kwargs["json"])
        return FakeResponse({"request_id": "req-1"})

    def get(self, url, **kwargs):
        if url.endswith("/api/datasets"):
            return FakeResponse([
                {"id": "dpcn-lazio", "category": "OBS", "is_public": True},
                {"id": "ICON", "category": "FOR", "is_public": True},
            ])
        if url.endswith("/api/requests"):
            return FakeResponse([{"request_id": "req-1", "status": "completed", "fileoutput": "result.jsonl"}])
        if url.endswith("/api/data/result.jsonl"):
            return FakeResponse(content=(json.dumps(DBALLE_LINE) + "\n").encode())
        raise AssertionError(url)


def test_catalog_discovery_keeps_only_official_observations():
    datasets = [
        {"id": "dpcn-lazio", "category": "OBS", "is_public": True},
        {"id": "open-trentino", "category": "OBS", "is_public": True},
        {"id": "sir-toscana", "category": "OBS", "is_public": True},
        {"id": "meteonetwork", "category": "OBS", "is_public": True},
        {"id": "dpcn-private", "category": "OBS", "is_public": False},
        {"id": "ICON", "category": "FOR", "is_public": True},
    ]
    assert discover_official_observation_ids(datasets) == [
        "dpcn-lazio", "open-trentino", "sir-toscana"
    ]


def test_json_lines_dballe_is_normalized_and_converted():
    frame = parse_meteohub_content((json.dumps(DBALLE_LINE) + "\n").encode())
    values = frame.set_index("variable")["value"].to_dict()
    assert values["temperature_mean"] == pytest.approx(30.0)
    assert values["pressure"] == pytest.approx(1013.25)
    assert values["precipitation"] == pytest.approx(12.3)
    assert frame.iloc[0]["latitude"] == pytest.approx(41.9)
    assert frame.iloc[0]["station_id"] == "mh:dpcn_lazio:L001"
    assert frame.iloc[0]["station_name"] == "Roma Test"
    assert frame.iloc[0]["elevation_m"] == 25
    assert set(frame["region"]) == {"Lazio"}
    assert not any(frame["variable"].str.startswith("b04"))


def test_authenticated_async_workflow_creates_raw_snapshot(settings, monkeypatch):
    monkeypatch.setenv("METEOHUB_USERNAME", "user@example.test")
    monkeypatch.setenv("METEOHUB_PASSWORD", "not-a-real-password")
    source = MeteoHubSource(
        "meteohub_test",
        {
            "dataset_patterns": ["dpcn-*"],
            "initial_lookback_days": 1,
            "window_days": 3,
            "poll_interval_seconds": 0,
            "poll_timeout_seconds": 2,
        },
        settings.root,
    )
    fake = FakeSession(string_token=True)
    source.session = fake
    result = source.fetch()
    assert fake.headers["Authorization"] == "Bearer temporary-test-token"
    assert fake.submitted[0]["dataset_names"] == ["dpcn-lazio"]
    assert fake.submitted[0]["output_format"] == "json"
    assert len(result.frame) == 5
    assert Path(result.raw_files[0]).exists()
