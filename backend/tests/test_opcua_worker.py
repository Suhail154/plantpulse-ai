import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import opcua_worker


def test_load_node_mappings_validates_and_parses():
    mappings = opcua_worker.load_node_mappings(json.dumps([
        {
            "node_id": "ns=2;s=Motor01.Temperature",
            "sensor_code": "MTR-001-TEMP",
            "unit": "degC",
        }
    ]))
    assert len(mappings) == 1
    assert mappings[0].sensor_code == "MTR-001-TEMP"


@pytest.mark.parametrize("raw", ["not-json", "{}", "[]", '[{"node_id":"x"}]'])
def test_load_node_mappings_rejects_invalid_config(raw):
    with pytest.raises(ValueError):
        opcua_worker.load_node_mappings(raw)


def test_load_node_mappings_rejects_duplicate_node_ids():
    raw = json.dumps([
        {"node_id": "ns=2;s=x", "sensor_code": "SENSOR-A", "unit": "degC"},
        {"node_id": "ns=2;s=x", "sensor_code": "SENSOR-B", "unit": "degC"},
    ])
    with pytest.raises(ValueError, match="duplicate OPC UA node_id"):
        opcua_worker.load_node_mappings(raw)


def test_extract_numeric_value_rejects_bad_or_non_numeric_values():
    with pytest.raises(ValueError, match="not numeric"):
        opcua_worker.extract_numeric_value(SimpleNamespace(Value=SimpleNamespace(Value="offline")))
    with pytest.raises(ValueError, match="boolean"):
        opcua_worker.extract_numeric_value(SimpleNamespace(Value=SimpleNamespace(Value=True)))
    with pytest.raises(ValueError, match="finite"):
        opcua_worker.extract_numeric_value(SimpleNamespace(Value=SimpleNamespace(Value=float("inf"))))


def test_extract_numeric_value_reads_good_value():
    value = opcua_worker.extract_numeric_value(
        SimpleNamespace(Value=SimpleNamespace(Value=58.75), StatusCode=None)
    )
    assert value == 58.75


def test_extract_timestamp_requires_timezone():
    with pytest.raises(ValueError, match="timezone"):
        opcua_worker.extract_timestamp(
            SimpleNamespace(SourceTimestamp=datetime(2026, 12, 4, 10, 0, 0), ServerTimestamp=None)
        )


def test_poll_once_uses_read_only_node_api_and_opcua_source(monkeypatch):
    calls = []

    class FakeNode:
        async def read_data_value(self):
            return SimpleNamespace(
                Value=SimpleNamespace(Value=61.3),
                StatusCode=None,
                SourceTimestamp=datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc),
                ServerTimestamp=None,
            )

    class FakeClient:
        def get_node(self, node_id):
            calls.append(("get_node", node_id))
            return FakeNode()

    def fake_persist(topic, payload, source):
        calls.append(("persist", topic, payload, source))
        return True

    monkeypatch.setattr(opcua_worker, "persist_message", fake_persist)
    monkeypatch.setattr(opcua_worker.settings, "opcua_gateway_id", "test-gateway")
    mappings = [
        opcua_worker.NodeMapping(
            node_id="ns=2;s=Motor01.Temperature",
            sensor_code="MTR-001-TEMP",
            unit="degC",
        )
    ]

    count = asyncio.run(opcua_worker.poll_once(FakeClient(), mappings))
    assert count == 1
    assert calls[0] == ("get_node", "ns=2;s=Motor01.Temperature")
    assert calls[1][1] == "plantpulse/v1/MTR-001-TEMP/telemetry"
    assert calls[1][3] == "opcua"
    assert calls[1][2]["value"] == 61.3
